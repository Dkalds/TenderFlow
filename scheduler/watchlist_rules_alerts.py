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

import time
from datetime import UTC, datetime
from typing import Any

from db.database import get_cursor, set_cursor
from db.events import agregados_pendientes, append_domain_event
from db.repositories.watchlist_rules import (
    encolar_escalados,
    filas_de_reglas_a_evaluar,
    marcar_regla_notificada,
)
from observability import get_logger
from scheduler.frecuencia_avisos import toca_avisar
from scheduler.pipeline_pasos import _contar_error
from services.watchlist_rules import WatchlistRule, buscar_desde, matches_since
from shared.turnos import por_turnos
from shared.types import JsonDict

log = get_logger(__name__)

#: Coincidencias por evento. No es un tope: una regla con más emite varios.
#: Acota el cuerpo del webhook y las filas de campana de cada reparto.
_TAMANO_PAGINA = 500

#: Tiempo de una pasada, que se mira entre regla y regla. El cierre es un proceso con 45
#: minutos y detrás van el reparto de eventos y los resúmenes: lo que no quepa conserva
#: su ventana, y la pasada siguiente sigue por la persona a la que le tocaba.
PRESUPUESTO_PASADA_S = 300

#: Fila de ``ingestion_cursors`` con la última persona atendida en una pasada sin tiempo.
_CURSOR_TURNO = "watchlist_rules_turno"

#: El evento de una regla con matches nuevos, con la regla como agregado.
_EVENTO = "watchlist_rule.matched"
_AGREGADO = "watchlist_rule"


def _row_to_rule(row: dict[str, Any]) -> WatchlistRule:
    # Sin los nulos: `frequency` y `visibility` caen a su valor por defecto.
    return WatchlistRule.model_validate({k: v for k, v in row.items() if v is not None})


def check_rules_and_notify(*, tamano_pagina: int = _TAMANO_PAGINA) -> int:
    """Evalua las reglas activas "due" y escribe los eventos de las que tienen matches nuevos.

    Returns:
        Numero de reglas que emitieron su ``watchlist_rule.matched``.
    """
    now = datetime.now(UTC)

    rules = filas_de_reglas_a_evaluar()
    if not rules:
        log.debug("watchlist_rules_empty")
        return 0

    en_cola = agregados_pendientes(_EVENTO, _AGREGADO)
    alerted = 0
    # El turno es por persona, en orden de id desde la que sigue a la última atendida; las
    # reglas que nadie conserva comparten uno. Las de cada una, por la que más lleva esperando.
    ultima = int((get_cursor(_CURSOR_TURNO) or {}).get("last_entry_id") or 0)
    rules.sort(key=lambda r: ((r.get("user_id") or 0) <= ultima, r.get("user_id") or 0))
    tocan = por_turnos(
        (r for r in rules if toca_avisar(r.get("last_notified_at"), r.get("frequency"), now)),
        lambda r: r.get("user_id"),
    )
    fallos = 0
    limite = time.monotonic() + PRESUPUESTO_PASADA_S
    for miradas, row in enumerate(tocan):
        if time.monotonic() >= limite:
            # Sin lanzar: `digests` depende de este paso, y lo ya evaluado tiene que salir.
            log.warning(
                "watchlist_rules_sin_tiempo",
                miradas=miradas,
                fallos=fallos,
                sin_mirar=len(tocan) - miradas,
            )
            set_cursor(_CURSOR_TURNO, last_entry_id=str(tocan[miradas - 1].get("user_id") or 0))
            break
        try:
            alerted += _evaluar_regla(row, now, tamano_pagina, en_cola)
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
    # Varias y ninguna sale: no es una regla rota, es la evaluación. Con una sola, o si
    # quedaron otras sin mirar, no se distingue, y no puede dejar sin resumen a los
    # demás: la ve el healthcheck (`reglas_sin_evaluar`).
    if fallos > 1 and fallos == len(tocan):
        raise RuntimeError(f"Fallaron las {fallos} reglas que tocaba evaluar")
    return alerted


def _evaluar_regla(
    row: JsonDict,
    now: datetime,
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
    since = buscar_desde(row.get("last_notified_at"), now)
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
    marcar_regla_notificada(rule_id, now.isoformat())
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
