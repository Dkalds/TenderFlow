"""Watchlist de instancia (``watchlist_cpv``): coincidencias al outbox y envío de digests.

``check_and_notify`` corre tras cada ingesta. Por cada destinatario con
coincidencias nuevas escribe un ``watchlist_match`` en el outbox
(``domain_events``, ADR-027); lo reparte ``scheduler/jobs/event_dispatch.py``,
que lee el correo y la frecuencia de cada entrada al despachar:

- ``frequency='immediate'``: un correo en el momento por destinatario
  (:func:`avisar_al_momento`).
- ``frequency='daily'`` o ``'weekly'``: las coincidencias se acumulan en
  ``pending_digests`` y salen en batch con ``send_pending_digests()``.
- Los webhooks globales suscritos a ``watchlist_match``.

Siempre se actualiza ``last_notified_at`` para que la próxima ejecución solo vea
licitaciones publicadas después de este momento.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from db.email_supresion import esta_suprimida
from db.events import append_domain_event
from db.repositories import notification_settings, uso_diario
from db.watchlist import list_entries_por_clave, matches_licitacion, update_last_notified
from observability import AlertLevel, get_logger, notify
from observability.alerts import ResultadoAlerta, enviar_email_transaccional
from scheduler.jobs.event_dispatch import anotar_plazos_del_resumen, pasar_plazos_al_relevo
from scheduler.pipeline_pasos import EnvioDeCorreoFallido
from services.entrega_avisos import repartir_cola
from services.watchlist import (
    alguno_enviado,
    load_pending_digests,
    mark_digests_sent,
    query_licitaciones_batch,
    reencolar_digests,
)
from shared.dates import ahora_peninsular
from shared.numeric import formatear_euros
from shared.types import JsonDict
from shared.user_key import user_key

if TYPE_CHECKING:
    from services.email_digest import BloqueDigest

log = get_logger(__name__)

# Ventana de búsqueda inicial cuando no hay last_notified_at previo
_LOOKBACK_DAYS = 30


def _build_body(matches_by_entry: list[tuple[dict[str, Any], list[dict[str, Any]]]]) -> str:
    total = sum(len(lics) for _, lics in matches_by_entry)
    lines: list[str] = [f"Se han encontrado {total} licitación(es) que encajan con tu watchlist:\n"]
    for entry, lics in matches_by_entry:
        parts = [f"CPV: {entry['cpv_prefix']}"]
        if entry.get("keyword"):
            parts.append(f"keyword: {entry['keyword']}")
        if entry.get("min_importe"):
            parts.append(f"importe ≥ {formatear_euros(entry['min_importe'])}")
        if entry.get("ccaa"):
            parts.append(f"CCAA: {entry['ccaa']}")
        lines.append(f"\n── {' | '.join(parts)} ──────────────────")
        for lic in lics[:10]:
            importe_str = formatear_euros(lic.get("importe") or None)
            url = lic.get("url") or ""
            lines.append(
                f"  • [{lic.get('fecha_publicacion', '?')}] {lic['titulo']}\n"
                f"    {lic.get('organo_contratacion') or '—'} | {importe_str}\n"
                f"    {url}"
            )
        if len(lics) > 10:
            lines.append(f"  … y {len(lics) - 10} más.")
    return "\n".join(lines)


def avisar_al_momento(
    recipient: str, matches_by_entry: list[tuple[JsonDict, list[JsonDict]]]
) -> ResultadoAlerta:
    """El correo inmediato de la watchlist de instancia: uno por destinatario.

    Lo llama el despachador al repartir ``watchlist_match`` para las entradas
    con ``frequency='immediate'``.
    """
    n = sum(len(lics) for _, lics in matches_by_entry)
    return notify(
        AlertLevel.INFO,
        f"Watchlist: {n} licitación(es) nueva(s)",
        _build_body(matches_by_entry),
        to_addr=recipient,
        entradas_con_coincidencias=len(matches_by_entry),
        total_coincidencias=n,
    )


def check_and_notify() -> int:
    """Escribe un ``watchlist_match`` por destinatario y modo con coincidencias nuevas.

    El reparto —correo inmediato, digest y webhook— lo hace el despachador con
    el correo y la frecuencia de cada entrada leídos al despachar: el evento no
    los lleva porque se guarda para siempre. Las entradas inmediatas y las de
    digest van en eventos separados, como iban antes en sus dos bucles: el
    webhook sale solo con las inmediatas y ``total_matches`` cuenta solo esas.

    El evento se escribe antes de mover la ventana: si la marca falla, la
    pasada siguiente vuelve a emitir (el digest no duplica; el webhook sí), y
    al revés se perderían las coincidencias. Un grupo que falla no mueve su
    ventana ni frena a los demás ni al resto del paso ``watchlist_notify``.

    Returns:
        Número total de coincidencias emitidas.
    """
    clave = user_key()
    entries = list_entries_por_clave(clave)

    if not entries:
        log.debug("watchlist_empty", user_key=clave)
        return 0

    now_ts = datetime.now(UTC).isoformat()
    default_since = (datetime.now(UTC) - timedelta(days=_LOOKBACK_DAYS)).date().isoformat()

    from collections import defaultdict

    grupos: dict[tuple[str, bool], list[JsonDict]] = defaultdict(list)
    for entry in entries:
        if entry.get("email"):
            inmediata = (entry.get("frequency") or "daily") == "immediate"
            grupos[(entry["email"], inmediata)].append(entry)
        else:
            # Sin correo no hay a quién avisar: solo se mueve la marca.
            update_last_notified(int(entry["id"]), now_ts)

    total_notified = 0
    for recipient_entries in grupos.values():
        try:
            total_notified += _emitir_grupo(recipient_entries, default_since, now_ts)
        except Exception:
            log.error(
                "watchlist_match_fallo",
                entradas=[e.get("id") for e in recipient_entries],
                exc_info=True,
            )

    if total_notified == 0:
        log.info("watchlist_no_new_matches", entries=len(entries))

    return total_notified


def _emitir_grupo(recipient_entries: list[JsonDict], default_since: str, now_ts: str) -> int:
    """Coincidencias de un destinatario y modo al outbox; mueve después su ventana."""
    candidates_by_entry = query_licitaciones_batch(recipient_entries, default_since)
    matches_by_entry: list[tuple[JsonDict, list[JsonDict]]] = []
    for entry in recipient_entries:
        candidates = candidates_by_entry.get(int(entry["id"]), [])
        matched = [lic for lic in candidates if matches_licitacion(entry, lic)]
        log.debug(
            "watchlist_entry_checked",
            cpv=entry["cpv_prefix"],
            keyword=entry.get("keyword"),
            candidates=len(candidates),
            matches=len(matched),
            frequency=entry.get("frequency"),
        )
        if matched:
            matches_by_entry.append((entry, matched))

    n = sum(len(lics) for _, lics in matches_by_entry)
    if matches_by_entry:
        append_domain_event(
            "watchlist_match",
            min(int(e["id"]) for e, _ in matches_by_entry),
            "watchlist_cpv",
            {
                "total_matches": n,
                "entries": [
                    {
                        "entry_id": int(e["id"]),
                        "cpv_prefix": e["cpv_prefix"],
                        "keyword": e.get("keyword"),
                        "matches": [lic.get("id_externo") for lic in lics],
                    }
                    for e, lics in matches_by_entry
                ],
            },
        )
        log.info("watchlist_match_emitido", entradas=len(matches_by_entry), total=n)

    for entry in recipient_entries:
        update_last_notified(int(entry["id"]), now_ts)
    return n


def _con_pliegos(bloques: list[BloqueDigest]) -> list[BloqueDigest]:
    """Añade solvencia y checklist a cada licitación (B3), sin poder tumbar el envío.

    Es un añadido sobre el resumen: si la ficha o la capacidad no se pueden
    leer, el correo sale como antes —plazo, importe y enlace— y queda en el
    log. Un resumen sin requisitos es peor; ninguno, mucho peor.
    """
    from services.digest_pliego import con_pliegos

    try:
        return con_pliegos(bloques)
    except Exception:
        log.warning("watchlist_digest_sin_pliegos", exc_info=True)
        return bloques


#: Frecuencias que ``pending_digests`` puede llevar y que este módulo drena.
FRECUENCIAS_DIGEST: tuple[str, ...] = ("immediate", "daily", "weekly")


def enviar_resumenes_a_su_hora(ahora: datetime | None = None) -> int:
    """El resumen de quien eligió hora y le toca ya. Repetirlo no manda otro."""
    local = ahora_peninsular(ahora)
    quienes = notification_settings.reclamar_resumenes(local.date(), local.hour)
    return send_pending_digests("daily", a_su_hora=quienes) if quienes else 0


def send_pending_digests(
    frequency: str = "daily", *, a_su_hora: Collection[int] | None = None
) -> int:
    """Envía los digests pendientes para la frecuencia indicada.

    Agrupa todas las coincidencias pendientes no enviadas por destinatario,
    construye un único email resumen y marca las suyas como enviadas justo tras
    enviarlo: si el proceso muere a mitad, quien ya lo recibió no lo repite.

    Un destinatario cuyo correo falla no frena a los demás. Sus filas salen en
    la pasada siguiente, sea cual sea ``frequency``, sin reabrir la ventana de
    los que ya lo recibieron; pasados tres días se dan por perdidas con un aviso
    en el log (``services.watchlist.reencolar_digests``).

    Args:
        frequency: ``'immediate'``, ``'daily'`` o ``'weekly'`` — filtra qué
            pending_digests procesar. ``immediate`` existe desde 2026-09: las
            reglas con esa frecuencia encolaban filas que nadie drenaba.
        a_su_hora: solo el resumen de estas personas, a la hora que eligieron
            (:func:`services.entrega_avisos.repartir_cola`).

    Returns:
        Número de emails de digest que el transporte dio por enviados.

    Raises:
        EnvioDeCorreoFallido: si había resúmenes que enviar y no salió ninguno.
            Sus filas ya están de vuelta en la cola cuando se lanza.
    """
    if frequency not in FRECUENCIAS_DIGEST:
        raise ValueError(
            f"frequency debe ser una de {', '.join(FRECUENCIAS_DIGEST)}, no {frequency!r}"
        )

    rows = pasar_plazos_al_relevo(
        repartir_cola(load_pending_digests(frequency), frequency, a_su_hora)
    )

    if not rows:
        log.debug("send_pending_digests_nothing", frequency=frequency)
        return 0

    # Agrupar por destinatario → entry → licitaciones
    from collections import defaultdict

    from services.app_urls import frontend_base_url
    from services.email_digest import (
        BloqueDigest,
        asunto_digest,
        bloques_de_avisos,
        cierra_pronto,
        contar_avisos,
        contar_vencimientos,
        etiqueta_de_regla,
        marca_de_correo,
        primero_lo_que_cierra,
        render_digest,
        url_de_baja_alertas,
    )

    base_url = frontend_base_url()
    by_recipient: dict[str, dict[int, list[dict[str, Any]]]] = defaultdict(
        lambda: defaultdict(list)
    )
    # Filas del despachador de eventos (S4.1, `entry_id` negativo): no son
    # coincidencias de una regla sino avisos sobre lo seguido, y se agrupan por
    # subtipo (F5.3) en vez de por entrada.
    avisos_de: dict[str, list[dict[str, Any]]] = defaultdict(list)
    user_key_de: dict[str, str] = {}
    claves_de: dict[str, set[str]] = defaultdict(set)
    ids_de: dict[str, list[int]] = defaultdict(list)
    for row in rows:
        recipient = str(row["recipient_email"])
        if int(row["entry_id"]) < 0:
            avisos_de[recipient].append(row)
        else:
            by_recipient[recipient][int(row["entry_id"])].append(row)
        user_key_de.setdefault(recipient, str(row.get("user_key") or ""))
        claves_de[recipient].update(row["en_cola"].values())
        ids_de[recipient].extend(row["en_cola"])

    def enviar_a(recipient: str) -> bool:
        by_entry = by_recipient.get(recipient, {})
        bloques: list[BloqueDigest] = []
        for lics in by_entry.values():
            first = lics[0]
            etiqueta = etiqueta_de_regla(
                nombre=first.get("rule_nombre"),
                keyword=first.get("keyword"),
                cpv=first.get("cpv_prefix"),
                min_importe=first.get("min_importe"),
                ccaa=first.get("entry_ccaa"),
            )
            org_regla = first.get("rule_organization_id")
            bloques.append(
                BloqueDigest(
                    etiqueta=etiqueta,
                    organization_id=int(org_regla) if org_regla is not None else None,
                    licitaciones=primero_lo_que_cierra(
                        [
                            {
                                "id_externo": r["licitacion_id"],
                                "titulo": r.get("titulo") or r["licitacion_id"],
                                "organo_contratacion": r.get("organo_contratacion"),
                                "cpv": r.get("cpv"),
                                "importe": r.get("importe"),
                                "importe_tipo": r.get("importe_tipo"),
                                "importe_base_sin_iva": r.get("importe_base_sin_iva"),
                                "importe_con_iva": r.get("importe_con_iva"),
                                "ccaa": r.get("ccaa"),
                                "tecnologia": r.get("tecnologia"),
                                "estado": r.get("estado"),
                                "fecha_publicacion": r.get("fecha_publicacion"),
                                "fecha_limite": r.get("fecha_limite"),
                                "url": r.get("url"),
                            }
                            for r in lics
                        ]
                    ),
                )
            )

        avisos = bloques_de_avisos(avisos_de.get(recipient, []), base_url)
        # Lo que ya trae una regla no se repite entre lo que es para ti: la regla dice más.
        vistas = {lic["id_externo"] for b in bloques for lic in b.licitaciones}
        for bloque in (b for b in avisos if b.del_perfil):
            nuevas = [lic for lic in bloque.licitaciones if lic["id_externo"] not in vistas]
            if nuevas:
                bloques.append(replace(bloque, licitaciones=primero_lo_que_cierra(nuevas)))
                vistas.update(lic["id_externo"] for lic in nuevas)
        # El cupo del correo se reparte por orden de bloque: la regla con algo que
        # cierra pronto va antes, o el asunto anunciaría lo que el recorte tapa.
        bloques.sort(key=lambda b: not cierra_pronto(b.licitaciones[0]))
        bloques.extend(b for b in avisos if not b.del_perfil)
        bloques = _con_pliegos(bloques)

        n = sum(len(b.licitaciones) for b in bloques if not b.es_aviso)
        urgentes = sum(
            cierra_pronto(lic) for b in bloques if not b.es_aviso for lic in b.licitaciones
        )
        n_avisos, n_otros = contar_avisos(bloques)
        baja_url = url_de_baja_alertas(user_key_de.get(recipient) or "", base_url)
        texto, html = render_digest(
            bloques=bloques,
            frecuencia=frequency,
            base_url=base_url,
            baja_url=baja_url,
            marca=marca_de_correo("resumen", frequency),
        )
        # Correo de producto, no alerta de operación: sin prefijo de severidad
        # ni plantilla de monitorización, y no sujeto a ALERT_MIN_LEVEL. La misma
        # URL de baja del pie va en `List-Unsubscribe` (RFC 8058): es lo que
        # Gmail y Yahoo miran para ofrecer «Cancelar suscripción» sin marcar
        # el correo como spam.
        enviado = enviar_email_transaccional(
            to_addr=recipient,
            subject=asunto_digest(
                frequency,
                n,
                avisos=n_avisos,
                otros_avisos=n_otros,
                vencimientos=contar_vencimientos(bloques),
                urgentes=urgentes,
            ),
            texto=texto,
            html=html,
            # Sin reglas en el correo, la baja del cliente apaga el primer aviso:
            # la cabecera admite una sola, y pausar las reglas no apagaría ninguno.
            unsubscribe_url=baja_url if by_entry else bloques[0].url_baja,
            tags=["watchlist-digest"],
            tipo="resumen",
        )
        log.info(
            "watchlist_digest_sent",
            recipient_dominio=recipient.rpartition("@")[2] or "desconocido",
            total=n,
            frequency=frequency,
            enviado=enviado,
        )
        return enviado

    emails_sent = 0
    fallidos = 0
    sin_preparar = 0
    for recipient in sorted(ids_de):
        if esta_suprimida(recipient):
            # No le saldrá nunca: se salta en vez de reintentarse tres días.
            mark_digests_sent(ids_de[recipient])
            continue
        claves = sorted(claves_de[recipient])
        if alguno_enviado(ids_de[recipient], user_keys=claves):
            # El resumen de su hora se ha adelantado: lo que quede sale en la pasada siguiente.
            reencolar_digests(ids_de[recipient], user_keys=claves, fallo=False)
            continue
        dominio = recipient.rpartition("@")[2] or "desconocido"
        try:
            enviado = enviar_a(recipient)
        except Exception:
            # El envío no lanza, devuelve ``False``: lo que falla aquí es componerlo.
            log.error("watchlist_digest_fallo", recipient_dominio=dominio, exc_info=True)
            sin_preparar += 1
            enviado = False
        if enviado:
            mark_digests_sent(ids_de[recipient])
            anotar_plazos_del_resumen(avisos_de.get(recipient, []))
            uso_diario.sumar("resumen_enviado")
            emails_sent += 1
            continue
        fallidos += 1
        perdidas = reencolar_digests(ids_de[recipient], user_keys=claves)
        if perdidas:
            log.warning("watchlist_digest_perdido", recipient_dominio=dominio, filas=perdidas)

    log.info(
        "send_pending_digests_done", emails=emails_sent, fallidos=fallidos, frequency=frequency
    )
    if fallidos and not emails_sent:
        raise EnvioDeCorreoFallido(fallidos, "resúmenes", sin_preparar=sin_preparar)
    return emails_sent
