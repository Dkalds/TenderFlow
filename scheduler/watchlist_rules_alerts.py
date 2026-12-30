"""Job de alertas para las reglas de watchlist por criterio (mi-watchlist).

Para cada regla **activa** que este "due" segun su frecuencia
(``immediate``/``daily``/``weekly``), busca licitaciones nuevas (las que
entraron en la base desde ``last_notified_at``, menos la gracia, y siguen en
plazo o son recientes) que coincidan con sus criterios y escribe un
``watchlist_rule.matched`` en el outbox (``domain_events``, ADR-027) por cada
:data:`_TAMANO_PAGINA` coincidencias: casi siempre, uno. Lo reparte
``scheduler/jobs/event_dispatch.py``, que en el cierre corre después de este
paso y antes de ``digests``:

1. la campana: una fila de ``user_notifications`` por licitación, con
   ``rule_id``;
2. el correo: ``pending_digests`` con la frecuencia y el correo de la regla,
   leídos de la regla al despachar (no viajan en el evento, que también sale
   por webhook);
3. los webhooks suscritos.

Hasta 2026-11 este job escribía la campana y el digest a mano y el evento
solo llevaba el webhook.

Espeja ``scheduler/watchlist_alerts.py`` (watchlist de instancia) pero sobre la
tabla ``watchlist_rules`` (RFC ux-mi-watchlist, increment 4).
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from db.events import agregados_pendientes, append_domain_event
from db.repositories.watchlist_rules import (
    encolar_escalados,
    filas_de_reglas_a_evaluar,
    marcar_regla_notificada,
)
from observability import get_logger
from scheduler.frecuencia_avisos import toca_avisar
from scheduler.pipeline_pasos import _contar_error
from services.watchlist_rules import WatchlistRule, matches_since
from shared.dates import instante_utc
from shared.types import JsonDict

log = get_logger(__name__)

# Ventana inicial cuando la regla nunca notifico.
_LOOKBACK_DAYS = 30

#: Días que la ventana de búsqueda retrocede sobre la última notificación.
#:
#: La ventana va por cuándo entró el expediente en la base, así que lo publicado
#: hace semanas que llega hoy entra sin necesidad de gracia. Los dos días cubren
#: lo que cambia **después** de entrar: el alta que se confirma mientras el job
#: ya corre, y la que se clasifica o se corrige en una pasada posterior y hasta
#: entonces no casaba con la regla. Volver a mirarlos es gratis: el anti-join
#: contra ``user_notifications`` descarta lo ya avisado.
_VENTANA_GRACIA_DIAS = 2

#: Coincidencias por evento. No es un tope: una regla con más emite varios.
#: Acota el cuerpo del webhook y las filas de campana de cada reparto.
_TAMANO_PAGINA = 500

#: El evento de una regla con matches nuevos, con la regla como agregado.
_EVENTO = "watchlist_rule.matched"
_AGREGADO = "watchlist_rule"


def _since_date(row: dict[str, Any], default_since: str) -> str:
    """Fecha desde la que buscar matches: la última notificación menos la gracia.

    Restar :data:`_VENTANA_GRACIA_DIAS` hace que la ventana **se solape a
    propósito**: el anti-join de ``matches_since`` descarta lo ya notificado
    antes de gastar el ``LIMIT``.
    """
    last = row.get("last_notified_at")
    if not last:
        return default_since
    ultimo = instante_utc(last)
    if ultimo is None:
        # Marca ilegible: se cae al lookback largo en vez de inventar un corte.
        # Con el anti-join, mirar de más es barato; mirar de menos pierde avisos.
        return default_since
    return (ultimo - timedelta(days=_VENTANA_GRACIA_DIAS)).date().isoformat()


def _row_to_rule(row: dict[str, Any]) -> WatchlistRule:
    return WatchlistRule(
        id=row.get("id"),
        nombre=row.get("nombre"),
        keyword=row.get("keyword"),
        cpv=row.get("cpv"),
        min_importe=row.get("min_importe"),
        ccaa=row.get("ccaa"),
        frequency=row.get("frequency") or "daily",
        active=True,
        user_id=row.get("user_id"),
        organization_id=row.get("organization_id"),
        visibility=row.get("visibility") or "private",
        tecnologia=row.get("tecnologia"),
        organo=row.get("organo"),
        procedimiento=row.get("procedimiento"),
        tipo_contrato=row.get("tipo_contrato"),
        banda_min=row.get("banda_min"),
        plazo_min_dias=row.get("plazo_min_dias"),
        max_importe=row.get("max_importe"),
        provincia=row.get("provincia"),
        cierre_desde=row.get("cierre_desde"),
        cierre_hasta=row.get("cierre_hasta"),
        ccaas=list(row.get("ccaas") or []),
        provincias=list(row.get("provincias") or []),
        cpvs=list(row.get("cpvs") or []),
        tecnologias=list(row.get("tecnologias") or []),
        excluir_organos=list(row.get("excluir_organos") or []),
        excluir_cpvs=list(row.get("excluir_cpvs") or []),
        webhook_id=row.get("webhook_id"),
    )


def check_rules_and_notify(*, tamano_pagina: int = _TAMANO_PAGINA) -> int:
    """Evalua las reglas activas "due" y escribe los eventos de las que tienen matches nuevos.

    Returns:
        Numero de reglas que emitieron su ``watchlist_rule.matched``.
    """
    now = datetime.now(UTC)
    now_ts = now.isoformat()
    default_since = (now - timedelta(days=_LOOKBACK_DAYS)).date().isoformat()

    rules = filas_de_reglas_a_evaluar()
    if not rules:
        log.debug("watchlist_rules_empty")
        return 0

    en_cola = agregados_pendientes(_EVENTO, _AGREGADO)
    alerted = 0
    tocan = [r for r in rules if toca_avisar(r.get("last_notified_at"), r.get("frequency"), now)]
    fallos = 0
    for row in tocan:
        try:
            alerted += _evaluar_regla(row, now_ts, default_since, tamano_pagina, en_cola)
        except Exception:
            # Una regla que falla no puede bloquear a las demás. Su ventana no
            # avanzó (ver `_evaluar_regla`), así que la siguiente pasada la
            # reintenta.
            fallos += 1
            log.error("watchlist_rule_fallo", rule_id=row.get("id"), exc_info=True)

    try:
        encolar_escalados([int(r["id"]) for r in rules if r.get("visibility") == "organization"])
    except Exception:
        _contar_error("escalado_reglas_equipo")
        log.warning("watchlist_rules_escalado_failed", exc_info=True)
    # Varias y ninguna sale: no es una regla rota, es la evaluación. Con una sola
    # no se distingue, y no puede dejar sin resumen a los demás: la ve el
    # healthcheck (`reglas_sin_evaluar`).
    if fallos > 1 and fallos == len(tocan):
        raise RuntimeError(f"Fallaron las {fallos} reglas que tocaba evaluar")
    return alerted


def _evaluar_regla(
    row: JsonDict,
    now_ts: str,
    default_since: str,
    tamano_pagina: int,
    en_cola: set[str],
) -> bool:
    """Evalúa una regla; ``True`` si emitió algún evento.

    Recorre **todas** las páginas antes de mover la ventana: con un tope por
    evaluación, las coincidencias que no cabían se perdían en cuanto salían de
    los días de gracia.

    La ventana (``last_notified_at``) avanza **después** de escribir los
    eventos: si una escritura falla, la regla sigue pendiente y la pasada
    siguiente busca lo que falte.

    Una regla con su aviso anterior aún en cola (``en_cola``) no se evalúa: el
    anti-join de ``matches_since`` mira la campana, que escribe el despachador,
    así que reevaluarla antes emitiría las mismas licitaciones otra vez y el
    webhook las recibiría dos veces. Con el cierre canónico el despacho corre
    en la misma pasada y esto no pasa; la guarda cubre el despachador apagado,
    caído o con la cola por encima del lote. Tampoco avanza su ventana: lo que
    se publique mientras tanto entra en la evaluación siguiente.
    """
    rule_id = int(row["id"])
    if str(rule_id) in en_cola:
        log.info("watchlist_rule_aviso_en_cola", rule_id=rule_id)
        return False
    raw_user_id = row.get("user_id")
    if raw_user_id is None:
        # Regla de una clave que ningún usuario conserva (el backfill de v181 no
        # le encontró dueño): sin id no hay anti-join contra la campana, y sin
        # él cada pasada volvería a emitir lo mismo. No avanza su ventana.
        log.warning("watchlist_rule_sin_usuario", rule_id=rule_id)
        return False
    rule = _row_to_rule(row)
    user_id = int(raw_user_id)
    since = _since_date(row, default_since)
    total = 0
    ultimo: str | None = None
    while True:
        pagina = matches_since(rule, since, limit=tamano_pagina, user_id=user_id, despues_de=ultimo)
        if pagina:
            ultimo = str(pagina[-1]["id_externo"])
            total += len(pagina)
            _emitir(row, rule, pagina)
        if len(pagina) < tamano_pagina:
            break

    # La ventana se mueve aunque no haya matches, para no re-escanear. Es
    # seguro justo porque el corte ya no es lo que decide qué es nuevo: la
    # ventana se solapa y la deduplicación la hace el anti-join.
    marcar_regla_notificada(rule_id, now_ts)
    if total:
        log.info("watchlist_rule_alert", rule_id=rule_id, total=total)
    return total > 0


def _emitir(row: JsonDict, rule: WatchlistRule, pagina: list[JsonDict]) -> None:
    """Escribe el ``watchlist_rule.matched`` de una página de coincidencias.

    Sin correo ni frecuencia: los lee el despachador de la regla. El payload es
    también el cuerpo del webhook de la organización.
    """
    # Lo más reciente delante, como espera quien lee el webhook: la página viene
    # por id, que es lo que pide el cursor.
    recientes = sorted(pagina, key=lambda lic: str(lic.get("fecha_publicacion")), reverse=True)
    rule_id = int(row["id"])
    append_domain_event(
        _EVENTO,
        rule_id,
        _AGREGADO,
        {
            "rule_id": rule_id,
            "regla_compartida": rule.visibility == "organization",
            "webhook_id": rule.webhook_id if rule.visibility == "organization" else None,
            "user_key": str(row["user_key"]),
            "nombre": rule.nombre,
            "keyword": rule.keyword,
            "cpv": rule.cpv,
            "total_matches": len(recientes),
            "licitaciones": [lic.get("id_externo") for lic in recientes],
        },
        organization_id=rule.organization_id,
    )
