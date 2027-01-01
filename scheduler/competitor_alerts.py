"""Alertas de movimientos de competidores (watchlist por empresa).

Para cada empresa vigilada a la que ya le toca según su ``frequency``, detecta
desde ``last_notified_at``:

1. **Adjudicaciones nuevas** — con marca de si suponen entrada en una CCAA
   o familia CPV (2 dígitos) donde la empresa no tenía historial previo.
2. **Vencimientos próximos** — contratos de la empresa que han entrado en los
   últimos 90 días antes de vencer (oportunidad de disputa o señal de
   renovación). Cada uno se avisa una vez; la primera vez, todos los que ya
   están dentro.

Un email por destinatario y ejecución, agrupando todas sus empresas. La marca
``last_notified_at`` avanza cuando el correo salió: si falla, la pasada
siguiente lo reintenta. Pensado para correr tras el pipeline de ingesta (mismo
punto que watchlist_alerts.check_and_notify).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import TypedDict, cast

from db.email_supresion import esta_suprimida
from db.repositories import notification_preferences as prefs
from db.repositories.cuentas import MotivoSegmento
from db.repositories.renovaciones import MAX_LIMIT, FilaRenovacion
from db.watchlist_empresas import (
    AdjudicacionNueva,
    EntradaVigilancia,
    list_all,
    nuevas_adjudicaciones_de_empresa,
    update_last_notified,
)
from observability import get_logger
from observability.alerts import enviar_email_transaccional
from scheduler.frecuencia_avisos import toca_avisar
from services.app_urls import frontend_base_url, url_absoluta
from services.email_digest import enlace_ficha, url_de_baja_de_tipo
from services.email_html import (
    contar,
    documento,
    enlace_pie,
    fecha_legible,
    fila_expediente,
    linea_importe,
    lista,
    parrafo,
    seccion,
    subseccion,
)
from services.entrega_avisos import en_pausa
from shared.dates import a_fecha, hoy_peninsular, instante_utc
from shared.numeric import formatear_euros

log = get_logger(__name__)


class _AdjAnotada(AdjudicacionNueva, total=False):
    """La adjudicación con el motivo de segmento de la organización de la entrada (F3.4)."""

    _motivo_segmento: MotivoSegmento


#: Lo que hay que contar de una empresa: su nombre, adjudicaciones y vencimientos.
_Seccion = tuple[str, list[_AdjAnotada], list[FilaRenovacion]]


class _EnSegmento(TypedDict):
    """Un evento «en mi segmento» por (organización, empresa, expediente)."""

    empresa: str
    adjudicacion: _AdjAnotada
    motivo: MotivoSegmento
    seguidores: list[dict[str, int]]
    #: Nadie la comparte con el equipo: el aviso no sale por su webhook.
    personal: bool


# Ventana inicial cuando la entrada nunca ha notificado
_LOOKBACK_DAYS = 30

#: Días antes de vencer en que un contrato pasa a ser noticia.
_VENTANA_VENCIMIENTO_DIAS = 90

#: Filas de cada lista que caben en el correo; las demás se cuentan.
_MAX_POR_LISTA = 10


def _vencimientos_proximos(empresa_id: int) -> list[FilaRenovacion]:
    """Contratos de la empresa a los que les quedan 90 días o menos.

    Se piden cuatro meses y se recorta en días: tres meses de Postgres son entre
    89 y 92 días según la fecha, y :func:`_recien_en_ventana` necesita un borde
    que avance de día en día para no repetir ni saltarse ninguno.
    """
    from services.competitive.renovaciones import proximas_renovaciones

    # shortcut: MAX_LIMIT (1.000) vencimientos por empresa, pedir solo los del
    # borde de la ventana si alguna llega; van por fecha y se perderían los últimos.
    filas = proximas_renovaciones(months_ahead=4, empresa_id=empresa_id, limit=MAX_LIMIT)
    return [
        f
        for f in filas
        if f["dias_restantes"] is not None and f["dias_restantes"] <= _VENTANA_VENCIMIENTO_DIAS
    ]


def _recien_en_ventana(
    vencimientos: list[FilaRenovacion],
    nuevas: list[AdjudicacionNueva],
    ultimo_aviso: str | None,
    ahora: datetime,
) -> list[FilaRenovacion]:
    """Los vencimientos que no pudo contar el aviso anterior; sin él, todos.

    Son los que han cruzado los 90 días desde entonces y los de una adjudicación
    recién vista, que pudo entrar en la base con el plazo ya corriendo.
    """
    # shortcut: un contrato conocido cuya fecha de fin aparece o se adelanta ya
    # dentro de los 90 días no avisa, guardar lo avisado por contrato si se echa en falta.
    ultimo = instante_utc(ultimo_aviso)
    if ultimo is None:
        return vencimientos
    ya_avisado = _VENTANA_VENCIMIENTO_DIAS - (ahora.date() - ultimo.date()).days
    recien_vistas = {adj["licitacion_id"] for adj in nuevas}
    return [
        v
        for v in vencimientos
        if (v["dias_restantes"] or 0) > ya_avisado or v["licitacion_id"] in recien_vistas
    ]


def _build_body(secciones: list[_Seccion]) -> str:
    lines: list[str] = []
    for nombre, nuevas, vencimientos in secciones:
        lines.append(f"\n══ {nombre} ════════════════════")
        if nuevas:
            lines.append(f"\n  Adjudicaciones nuevas ({len(nuevas)}):")
            for adj in nuevas[:_MAX_POR_LISTA]:
                marcas = []
                if adj.get("ccaa_nueva"):
                    marcas.append(f"⚑ CCAA nueva: {adj.get('ccaa')}")
                if adj.get("cpv_nuevo"):
                    marcas.append("⚑ CPV nuevo")
                marca_str = f"  [{' · '.join(marcas)}]" if marcas else ""
                importe = formatear_euros(adj.get("importe_adjudicado") or None)
                lines.append(
                    f"  • [{adj.get('fecha_adjudicacion', '?')}] {adj['titulo']}\n"
                    f"    {adj.get('organo_contratacion') or '—'} | {importe}{marca_str}"
                )
                # F3.4: por qué le toca a quien lo recibe. Sin esta línea el
                # boletín enumera todo lo que hace la empresa vigilada y quien
                # lo lee no puede separar lo suyo del resto.
                if motivo := adj.get("_motivo_segmento"):
                    lines.append(f"    ↳ Te toca: {_motivo_legible(motivo)}")
            if len(nuevas) > _MAX_POR_LISTA:
                lines.append(f"  … y {len(nuevas) - _MAX_POR_LISTA} más.")
        if vencimientos:
            lines.append(f"\n  Contratos que vencen en 90 días ({len(vencimientos)}):")
            for v in vencimientos[:_MAX_POR_LISTA]:
                importe = formatear_euros(v.get("importe_adjudicado") or None)
                lines.append(
                    f"  • vence {v.get('fecha_fin_efectiva', '?')} "
                    f"({v.get('dias_restantes', '?')} días): {v['titulo']} | {importe}"
                )
            # Se avisan una vez: los que no caben hay que contarlos al menos.
            if len(vencimientos) > _MAX_POR_LISTA:
                lines.append(f"  … y {len(vencimientos) - _MAX_POR_LISTA} más.")
    return "\n".join(lines)


def _html_empresa(
    nombre: str, nuevas: list[_AdjAnotada], vencimientos: list[FilaRenovacion]
) -> str:
    """Lo que :func:`_build_body` cuenta de una empresa, en el HTML del correo."""
    hoy = hoy_peninsular()
    base_url = frontend_base_url()

    def _el_dia(valor: str | None) -> str:
        fecha = a_fecha(valor)
        return f"el {fecha_legible(fecha, hoy)}" if fecha else "en fecha no publicada"

    def _grupo(rotulo: str, filas: list[str], total: int) -> str:
        if not filas:
            return ""
        resto = total - len(filas)
        mas = parrafo(f"… y {resto} más.", secundario=True) if resto > 0 else ""
        return f"{subseccion(rotulo)}{lista(filas)}{mas}"

    adjudicaciones = []
    for i, adj in enumerate(nuevas[:_MAX_POR_LISTA]):
        avisos = []
        if adj.get("ccaa_nueva"):
            avisos.append(f"Comunidad nueva para esta empresa: {adj.get('ccaa')}")
        if adj.get("cpv_nuevo"):
            avisos.append("CPV nuevo para esta empresa")
        if motivo := adj.get("_motivo_segmento"):
            avisos.append(f"Te toca: {_motivo_legible(motivo)}")
        ganado, dia = adj.get("importe_adjudicado"), _el_dia(adj.get("fecha_adjudicacion"))
        adjudicaciones.append(
            fila_expediente(
                adj["titulo"],
                url=enlace_ficha({"id_externo": adj["licitacion_id"]}, base_url),
                subtitulo=adj.get("organo_contratacion") or "Órgano no publicado",
                avisos=tuple(avisos),
                detalle=linea_importe(formatear_euros(ganado), f"adjudicados {dia}")
                if ganado
                else linea_importe("", f"Adjudicado {dia}, importe no publicado"),
                primera=i == 0,
                nivel=4,
            )
        )
    contratos = []
    for i, v in enumerate(vencimientos[:_MAX_POR_LISTA]):
        importe, dias = v.get("importe_adjudicado"), v.get("dias_restantes")
        faltan = f", en {contar(dias, 'día', 'días')}" if dias else ""
        contratos.append(
            fila_expediente(
                v["titulo"] or v["licitacion_id"],
                url=enlace_ficha({"id_externo": v["licitacion_id"]}, base_url),
                subtitulo=f"Vence {_el_dia(v.get('fecha_fin_efectiva'))}{faltan}",
                detalle=linea_importe(formatear_euros(importe))
                if importe
                else linea_importe("", "Importe no publicado"),
                primera=i == 0,
                nivel=4,
            )
        )
    return (
        seccion(nombre)
        + _grupo("Adjudicaciones nuevas", adjudicaciones, len(nuevas))
        + _grupo("Contratos que vencen en 90 días", contratos, len(vencimientos))
    )


def _enviar(recipient: str, user_id: int | None, secciones: list[_Seccion]) -> bool:
    """Manda el correo con las novedades; ``False`` si no salió.

    Correo de producto y no ``notify()``: aquello es el canal de operación, con
    asunto ``[Outvey] [INFO]`` y sujeto a ``ALERT_MIN_LEVEL``.
    """
    url_baja = url_de_baja_de_tipo(user_id, prefs.EMPRESAS_VIGILADAS, frontend_base_url())
    enlaces = [
        (rotulo, enlace)
        for rotulo, enlace in (
            ("Elige qué empresas vigilas", url_absoluta("/competencia")),
            ("Dejar de recibir este correo", url_baja),
        )
        if enlace
    ]
    empresas = contar(len(secciones), "empresa que vigilas", "empresas que vigilas")
    nuevas = sum(len(s[1]) for s in secciones)
    vencen = sum(len(s[2]) for s in secciones)
    recuentos = [
        contar(nuevas, "adjudicación nueva", "adjudicaciones nuevas") if nuevas else "",
        contar(vencen, "contrato que vence", "contratos que vencen") + " en 90 días"
        if vencen
        else "",
    ]
    return enviar_email_transaccional(
        to_addr=recipient,
        subject=f"Outvey · Novedades en {empresas}",
        texto=_build_body(secciones).strip() + "".join(f"\n\n{r}: {e}" for r, e in enlaces),
        html=documento(
            f"Novedades en {empresas}",
            intro=f"{' y '.join(r for r in recuentos if r)}.",
            cuerpo="".join(_html_empresa(*s) for s in secciones),
            pie=" · ".join(enlace_pie(r, e) for r, e in enlaces),
        ),
        unsubscribe_url=url_baja,
        tags=["competidores"],
        tipo="empresas_vigiladas",
    )


#: Cruces de segmento ya resueltos en esta pasada, por ``(órgano, cpv)``.
_Segmentos = dict[tuple[object, object], list[tuple[int, MotivoSegmento]]]


def _anotar_segmento(
    adjudicaciones: list[_AdjAnotada],
    organization_id: int | None,
    segmentos: _Segmentos,
) -> None:
    """Marca con ``_motivo_segmento`` las adjudicaciones que tocan a esta
    organización (F3.4).

    Anota, **no filtra**: la entrada de vigilancia la creó alguien que quiere
    ver a esa empresa, y esconderle adjudicaciones porque el cruce no casó
    sería decidir por él. Lo que cambia es que las suyas vienen explicadas.
    """
    if organization_id is None:
        return
    for adj in adjudicaciones:
        clave = (adj.get("organo_contratacion"), adj.get("cpv"))
        if clave not in segmentos:
            segmentos[clave] = _en_mi_segmento(adj)
        for org_id, motivo in segmentos[clave]:
            if org_id == organization_id:
                adj["_motivo_segmento"] = motivo
                break


def check_and_notify() -> int:
    """Revisa las entradas a las que les toca y envía un email por destinatario.

    Devuelve el número de alertas (secciones de empresa con novedades) enviadas.
    """
    entries = list_all()
    if not entries:
        return 0

    now = datetime.now(UTC)
    now_ts = now.isoformat()
    default_since = (now - timedelta(days=_LOOKBACK_DAYS)).isoformat()

    by_recipient: dict[str, list[EntradaVigilancia]] = {}
    # Quién vigila cada empresa en cada organización, le toque hoy correo o no:
    # el evento de segmento sale una sola vez, con todos dentro.
    vigilantes: dict[tuple[int | None, int], list[EntradaVigilancia]] = {}
    # La cuenta de cada correo, que es la que apaga el enlace de baja. De todas
    # las entradas y no solo de las que tocan: una anterior a v129 no lleva `user_id`.
    cuentas = {e["email"]: e["user_id"] for e in entries if e["user_id"] is not None}
    pausados = en_pausa(set(cuentas.values()))
    for entry in entries:
        vigilantes.setdefault((entry["organization_id"], entry["empresa_id"]), []).append(entry)
        if toca_avisar(entry.get("last_notified_at"), entry.get("frequency"), now):
            by_recipient.setdefault(entry["email"], []).append(entry)

    total_alertas = 0
    en_segmento: dict[tuple[int, int, str], _EnSegmento] = {}
    # Cachés de la pasada: varias personas siguen a la misma empresa y antes
    # cada una repetía sus consultas (hasta ~52 por entrada). Por pasada y no
    # por proceso, para no servir datos de ayer.
    nuevas_por: dict[tuple[int, str], list[AdjudicacionNueva]] = {}
    vencimientos_por: dict[int, list[FilaRenovacion]] = {}
    segmentos: _Segmentos = {}
    for recipient, recipient_entries in by_recipient.items():
        secciones: list[_Seccion] = []
        por_marcar: list[int] = []
        user_id = cuentas.get(recipient)
        apagado: dict[int | None, bool] = {}
        for entry in recipient_entries:
            since = entry.get("last_notified_at") or default_since
            empresa_id = int(entry["empresa_id"])
            organization_id = entry["organization_id"]
            try:
                if organization_id not in apagado:
                    apagado[organization_id] = user_id is not None and (
                        prefs.resolver(
                            user_id,
                            tipo=prefs.EMPRESAS_VIGILADAS,
                            canal="email",
                            organization_id=organization_id,
                        )
                        == "off"
                    )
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
            # Una de histórico no se cuenta como nueva; que venza pronto, sí es noticia.
            nuevas = [
                cast("_AdjAnotada", dict(adj))
                for adj in nuevas_por[empresa_id, since]
                if adj["es_noticia"]
            ]
            vencimientos = _recien_en_ventana(
                vencimientos_por[empresa_id],
                nuevas_por[empresa_id, since],
                entry.get("last_notified_at"),
                now,
            )
            _anotar_segmento(nuevas, entry.get("organization_id"), segmentos)
            for vigilante in vigilantes[entry["organization_id"], entry["empresa_id"]]:
                _acumular_en_segmento(en_segmento, vigilante, nuevas)
            # En pausa espera solo el correo: la marca no avanza y al volver le llega todo
            # junto. El evento del equipo ya salió, y no se repite (`_emitir_en_segmento`).
            if user_id in pausados:
                continue
            # Con el correo apagado la marca avanza igual: al volver a encenderlo
            # no le llega de golpe todo lo que pasó mientras tanto.
            if (nuevas or vencimientos) and not apagado[organization_id]:
                secciones.append((entry["nombre_canonico"], nuevas, vencimientos))
                por_marcar.append(int(entry["id"]))
            else:
                update_last_notified(int(entry["id"]), now_ts)

        # La marca avanza cuando el correo salió: si no, sus novedades siguen
        # pendientes y la pasada siguiente las vuelve a encontrar. A una
        # dirección suprimida no le saldrá nunca: se salta sin reintentar.
        if not secciones:
            continue
        if not esta_suprimida(recipient):
            if not _enviar(recipient, user_id, secciones):
                continue
            total_alertas += len(secciones)
        for entry_id in por_marcar:
            update_last_notified(entry_id, now_ts)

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
                "personal": True,
            }
        if entry["visibility"] == "organization":
            acumulado[clave]["personal"] = False
        # Sólo por id (ADR-030): una entrada legada sin `user_id` no tiene a
        # quién pintarle la campana.
        if user_id is not None:
            fila = {"user_id": int(user_id), "organization_id": int(organization_id)}
            if fila not in acumulado[clave]["seguidores"]:
                acumulado[clave]["seguidores"].append(fila)


def _emitir_en_segmento(acumulado: dict[tuple[int, int, str], _EnSegmento]) -> int:
    """Escribe un ``competidor.adjudicacion_en_mi_segmento`` por entrada (F3.4).

    Uno en la vida, no uno por pasada: la misma adjudicación vuelve a pasar por
    aquí si el correo falló o si otra persona del equipo la ve en su día. El que solo
    era de quien vigila en privado no cuenta para el equipo cuando alguien la comparte.

    Best-effort por evento: un fallo al escribir uno no puede impedir los demás
    ni, sobre todo, el correo de competidores, que ya salió arriba.
    """
    from db.events import append_domain_event, get_events

    tipo = "competidor.adjudicacion_en_mi_segmento"
    emitidos = 0
    for (organization_id, empresa_id, licitacion_id), datos in acumulado.items():
        adj = datos["adjudicacion"]
        motivo = datos["motivo"]
        empresa = str(datos.get("empresa") or "Un competidor vigilado")
        try:
            if any(
                previo["payload"].get("organization_id") == organization_id
                and previo["payload"].get("empresa_id") == empresa_id
                and (datos["personal"] or not previo["payload"].get("personal"))
                for previo in get_events("licitacion", licitacion_id, event_type=tipo)
            ):
                continue
            append_domain_event(
                tipo,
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
                    **({"personal": True} if datos["personal"] else {}),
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
