"""Alertas de movimientos de competidores (watchlist por empresa).

Para cada empresa vigilada detecta, desde ``last_notified_at``:

1. **Adjudicaciones nuevas** — con marca de si suponen entrada en una CCAA
   o familia CPV (2 dígitos) donde la empresa no tenía historial previo.
2. **Vencimientos próximos** — contratos de la empresa que vencen en los
   próximos 90 días (oportunidad de disputa o señal de renovación).

Un email por destinatario y ejecución, agrupando todas sus empresas.
Pensado para correr tras el pipeline de ingesta (mismo punto que
watchlist_alerts.check_and_notify).
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import UTC, datetime, timedelta
from typing import TypedDict, cast

from db.repositories.cuentas import MotivoSegmento
from db.watchlist_empresas import (
    AdjudicacionNueva,
    EntradaVigilancia,
    list_all,
    nuevas_adjudicaciones_de_empresa,
    update_last_notified,
)
from observability import AlertLevel, get_logger, notify

log = get_logger(__name__)


class _AdjAnotada(AdjudicacionNueva, total=False):
    """La adjudicación con el motivo de segmento de la organización de la entrada (F3.4)."""

    _motivo_segmento: MotivoSegmento


#: Vencimientos tal como los devuelve el repositorio de renovaciones; solo se leen.
_Vencimientos = Sequence[Mapping[str, object]]


class _EnSegmento(TypedDict):
    """Un evento «en mi segmento» por (organización, empresa, expediente)."""

    empresa: str
    adjudicacion: _AdjAnotada
    motivo: MotivoSegmento
    seguidores: list[dict[str, int]]


# Ventana inicial cuando la entrada nunca ha notificado
_LOOKBACK_DAYS = 30


def _vencimientos_proximos(empresa_id: int) -> _Vencimientos:
    from services.competitive.renovaciones import proximas_renovaciones

    return proximas_renovaciones(months_ahead=3, empresa_id=empresa_id, limit=20)


def _build_body(secciones: list[tuple[str, list[_AdjAnotada], _Vencimientos]]) -> str:
    lines: list[str] = []
    for nombre, nuevas, vencimientos in secciones:
        lines.append(f"\n══ {nombre} ════════════════════")
        if nuevas:
            lines.append(f"\n  Adjudicaciones nuevas ({len(nuevas)}):")
            for adj in nuevas[:10]:
                marcas = []
                if adj.get("ccaa_nueva"):
                    marcas.append(f"⚑ CCAA nueva: {adj.get('ccaa')}")
                if adj.get("cpv_nuevo"):
                    marcas.append("⚑ CPV nuevo")
                marca_str = f"  [{' · '.join(marcas)}]" if marcas else ""
                importe = (
                    f"{adj['importe_adjudicado']:,.0f} €" if adj.get("importe_adjudicado") else "—"
                )
                lines.append(
                    f"  • [{adj.get('fecha_adjudicacion', '?')}] {adj['titulo']}\n"
                    f"    {adj.get('organo_contratacion') or '—'} | {importe}{marca_str}"
                )
                # F3.4: por qué le toca a quien lo recibe. Sin esta línea el
                # boletín enumera todo lo que hace la empresa vigilada y quien
                # lo lee no puede separar lo suyo del resto.
                if motivo := adj.get("_motivo_segmento"):
                    lines.append(f"    ↳ Te toca: {_motivo_legible(motivo)}")
            if len(nuevas) > 10:
                lines.append(f"  … y {len(nuevas) - 10} más.")
        if vencimientos:
            lines.append(f"\n  Contratos que vencen en 90 días ({len(vencimientos)}):")
            for v in vencimientos[:10]:
                importe = (
                    f"{v['importe_adjudicado']:,.0f} €" if v.get("importe_adjudicado") else "—"
                )
                lines.append(
                    f"  • vence {v.get('fecha_fin_efectiva', '?')} "
                    f"({v.get('dias_restantes', '?')} días): {v['titulo']} | {importe}"
                )
    return "\n".join(lines)


#: Cruces de segmento ya resueltos en esta pasada, por ``(órgano, cpv)``.
_Segmentos = dict[tuple[object, object], list[tuple[int, MotivoSegmento]]]


def _anotar_segmento(
    adjudicaciones: list[_AdjAnotada],
    organization_id: int | None,
    segmentos: _Segmentos | None = None,
) -> None:
    """Marca con ``_motivo_segmento`` las adjudicaciones que tocan a esta
    organización (F3.4).

    Anota, **no filtra**: la entrada de vigilancia la creó alguien que quiere
    ver a esa empresa, y esconderle adjudicaciones porque el cruce no casó
    sería decidir por él. Lo que cambia es que las suyas vienen explicadas.
    """
    if organization_id is None or not adjudicaciones:
        return
    try:
        objetivo = int(organization_id)
    except (TypeError, ValueError):
        return
    for adj in adjudicaciones:
        clave = (adj.get("organo_contratacion"), adj.get("cpv"))
        if segmentos is None:
            cruces = _en_mi_segmento(adj)
        elif clave in segmentos:
            cruces = segmentos[clave]
        else:
            cruces = segmentos[clave] = _en_mi_segmento(adj)
        for org_id, motivo in cruces:
            if org_id == objetivo:
                adj["_motivo_segmento"] = motivo
                break


def check_and_notify() -> int:
    """Revisa todas las entradas y envía un email por destinatario.

    Devuelve el número de alertas (secciones de empresa con novedades).
    """
    entries = list_all()
    if not entries:
        return 0

    now_ts = datetime.now(UTC).isoformat()
    default_since = (datetime.now(UTC) - timedelta(days=_LOOKBACK_DAYS)).isoformat()

    by_recipient: dict[str, list[EntradaVigilancia]] = {}
    for entry in entries:
        by_recipient.setdefault(entry["email"], []).append(entry)

    total_alertas = 0
    en_segmento: dict[tuple[int, int, str], _EnSegmento] = {}
    # Cachés de la pasada: varias personas siguen a la misma empresa y antes
    # cada una repetía sus consultas (hasta ~52 por entrada). Por pasada y no
    # por proceso, para no servir datos de ayer.
    nuevas_por: dict[tuple[int, str], list[AdjudicacionNueva]] = {}
    vencimientos_por: dict[int, _Vencimientos] = {}
    segmentos: _Segmentos = {}
    for recipient, recipient_entries in by_recipient.items():
        secciones: list[tuple[str, list[_AdjAnotada], _Vencimientos]] = []
        for entry in recipient_entries:
            since = entry.get("last_notified_at") or default_since
            empresa_id = int(entry["empresa_id"])
            try:
                if (empresa_id, since) not in nuevas_por:
                    nuevas_por[empresa_id, since] = nuevas_adjudicaciones_de_empresa(
                        empresa_id, since
                    )
                if empresa_id not in vencimientos_por:
                    vencimientos_por[empresa_id] = _vencimientos_proximos(empresa_id)
            except Exception as e:
                log.warning(
                    "competitor_alert_query_failed",
                    empresa_id=entry["empresa_id"],
                    error=str(e),
                )
                continue
            # Copias: `_anotar_segmento` marca las filas según la organización
            # de cada entrada, y compartirlas filtraría el motivo de una a otra.
            # cast: la copia es la misma fila; `_motivo_segmento` lo añade luego.
            nuevas = [cast("_AdjAnotada", dict(adj)) for adj in nuevas_por[empresa_id, since]]
            vencimientos = vencimientos_por[empresa_id]
            _anotar_segmento(nuevas, entry.get("organization_id"), segmentos)
            _acumular_en_segmento(en_segmento, entry, nuevas)
            if nuevas or vencimientos:
                secciones.append((entry["nombre_canonico"], nuevas, vencimientos))
            update_last_notified(int(entry["id"]), now_ts)

        if not secciones:
            continue
        total_alertas += len(secciones)
        notify(
            AlertLevel.INFO,
            f"Competidores: novedades en {len(secciones)} empresa(s) vigilada(s)",
            _build_body(secciones),
            to_addr=recipient,
            empresas_con_novedades=len(secciones),
        )

    emitidos = _emitir_en_segmento(en_segmento)
    if total_alertas or emitidos:
        log.info("competitor_alerts_sent", alertas=total_alertas, eventos=emitidos)
    return total_alertas


def _acumular_en_segmento(
    acumulado: dict[tuple[int, int, str], _EnSegmento],
    entry: EntradaVigilancia,
    adjudicaciones: list[_AdjAnotada],
) -> None:
    """Junta las adjudicaciones «en mi segmento» por (organización, empresa, expediente).

    Varias personas de la misma organización pueden vigilar a la misma empresa;
    el evento sale **uno** por organización —el webhook del equipo no debe
    recibir la misma adjudicación tres veces— con todas ellas como seguidores.
    Sólo entran las que ``_anotar_segmento`` marcó: el evento es precisamente
    lo que distingue «le toca a tu organización» del boletín completo, que
    sigue saliendo por correo.
    """
    organization_id = entry.get("organization_id")
    user_id = entry.get("user_id")
    if organization_id is None:
        return
    for adj in adjudicaciones:
        motivo = adj.get("_motivo_segmento")
        if not motivo:
            continue
        clave = (int(organization_id), int(entry["empresa_id"]), str(adj["licitacion_id"]))
        if clave not in acumulado:
            acumulado[clave] = {
                "empresa": entry.get("nombre_canonico"),
                "adjudicacion": adj,
                "motivo": motivo,
                "seguidores": [],
            }
        # Sólo por id (ADR-030): una entrada legada sin `user_id` no tiene a
        # quién pintarle la campana, pero el webhook de su organización sale.
        if user_id is not None:
            fila = {"user_id": int(user_id), "organization_id": int(organization_id)}
            if fila not in acumulado[clave]["seguidores"]:
                acumulado[clave]["seguidores"].append(fila)


def _emitir_en_segmento(acumulado: dict[tuple[int, int, str], _EnSegmento]) -> int:
    """Escribe un ``competidor.adjudicacion_en_mi_segmento`` por entrada (F3.4).

    Best-effort por evento: un fallo al escribir uno no puede impedir los demás
    ni, sobre todo, el correo de competidores, que ya salió arriba.
    """
    from db.events import append_domain_event

    emitidos = 0
    for (organization_id, empresa_id, licitacion_id), datos in acumulado.items():
        adj = datos["adjudicacion"]
        motivo = datos["motivo"]
        empresa = str(datos.get("empresa") or "Un competidor vigilado")
        try:
            append_domain_event(
                "competidor.adjudicacion_en_mi_segmento",
                licitacion_id,
                "licitacion",
                {
                    "id_externo": licitacion_id,
                    "licitacion_id": licitacion_id,
                    "titulo": adj.get("titulo"),
                    "empresa_id": empresa_id,
                    "empresa": datos.get("empresa"),
                    "organo_contratacion": adj.get("organo_contratacion"),
                    "cpv": adj.get("cpv"),
                    "importe_adjudicado": adj.get("importe_adjudicado"),
                    "fecha_adjudicacion": adj.get("fecha_adjudicacion"),
                    "motivo": str(motivo.get("motivo") or ""),
                    "referencia": motivo.get("referencia"),
                    "aviso_titulo": f"{empresa} gana en tu terreno",
                    "aviso_detalle": f"Te toca: {_motivo_legible(motivo)}.",
                    "organization_id": organization_id,
                    "seguidores": datos["seguidores"],
                },
                organization_id=organization_id,
            )
            emitidos += 1
        except Exception as exc:
            log.warning(
                "competitor_segmento_evento_failed",
                organization_id=organization_id,
                empresa_id=empresa_id,
                error=str(exc)[:200],
            )
    return emitidos


def _en_mi_segmento(adjudicacion: AdjudicacionNueva) -> list[tuple[int, MotivoSegmento]]:
    """F3.4 — qué organizaciones tienen esta adjudicación en su terreno.

    Devuelve `(organization_id, motivo)`. La alerta de competidor sin este
    cruce es un boletín de todo lo que hace una empresa: quien vigila a tres
    grandes recibe veinte adjudicaciones al día y ninguna le toca. Con él, el
    aviso puede decir **por qué** le importa —«en un órgano que sigues», «en un
    CPV donde tienes ofertas abiertas»—, que es lo que hace que se abra.

    Una consulta por adjudicación, no una por organización: la inversa la
    resuelve el repositorio.
    """
    from db.repositories.cuentas import SegmentoRepository
    from db.sql_fragments import plegar_organo

    try:
        return SegmentoRepository().organizaciones_en_segmento(
            organo_norm=plegar_organo(adjudicacion.get("organo_contratacion")),
            cpv=adjudicacion.get("cpv"),
        )
    except Exception as exc:
        log.warning("competitor_segmento_error", error=str(exc)[:200])
        return []


def _motivo_legible(motivo: MotivoSegmento) -> str:
    """El «por qué te importa» que acompaña a una adjudicación en el email."""
    referencia = str(motivo.get("referencia") or "").strip()
    if motivo.get("motivo") == "cuenta":
        return f"en {referencia}, que sigues" if referencia else "en un órgano que sigues"
    if referencia:
        return f"mismo CPV que «{referencia[:60]}», que tienes abierta"
    return "en un CPV donde tienes ofertas abiertas"
