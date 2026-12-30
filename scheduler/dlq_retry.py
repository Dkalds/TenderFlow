"""Reintento automático de extracciones fallidas en la Dead Letter Queue.

Para cada entrada no resuelta, aplica backoff exponencial antes de reintentar::

    espera = min(2^retry_count * BASE_BACKOFF_S, MAX_BACKOFF_S)

El backoff se mide desde ``last_attempt_at`` (no ``created_at``), de modo que
cada intento fallido resetea el reloj del backoff.

Cuando una entrada alcanza ``max_retries``:
  1. Se marca como ``exhausted_at = now()`` (sin más reintentos automáticos).
  2. Si su error no es de los que ``scheduler.dlq_agotadas`` cierra o devuelve a
     la cola sin ayuda, se lanza una alerta ERROR.

``python -m scheduler.dlq_retry`` relee UN mes de los pendientes: es el último
paso de ``.github/workflows/reprocesos.yml``. Si no hay ninguno, uno del histórico.

Configuración vía variables de entorno:
  - ``DLQ_MAX_RETRIES``  — máx. reintentos (default 5)
  - ``DLQ_BATCH_SIZE``   — entradas por ciclo (default 10)
"""

from __future__ import annotations

import os
import re as _re
import time
from contextlib import nullcontext
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING

from config import settings
from db.dlq import (
    FalloAbierto,
    get_failure,
    increment_retry,
    list_unresolved,
    mark_exhausted,
    mark_resolved,
    sweep_exhausted,
)
from observability.alerts import AlertLevel, notify
from observability.logging import bind_run_context, configure_logging, get_logger
from scraper.bulk_downloader import descargas_hasta
from shared.dates import instante_utc

if TYPE_CHECKING:
    from scraper.connectors.base import ConnectorRunResult

log = get_logger(__name__)

# Tiempo base de espera entre reintentos (segundos): 2^retry_count * BASE_BACKOFF_S
_BASE_BACKOFF_S = 300  # 5 minutos
_MAX_BACKOFF_S = 86_400  # 24 horas
_DEFAULT_MAX_RETRIES = 5
_DEFAULT_BATCH_SIZE = 10
_MIN_SCAN_LIMIT = 200
_MAX_SCAN_LIMIT = 5_000
#: Segundos para releer el ATOM al reintentarlo. Corre en el step de cierre de
#: ``scrape-daily.yml`` (45 min), que sin reintentos tarda 18 (2026-12-01), más
#: 9 de presupuesto de los pasos que deciden solos, y
#: puede reintentar además ``watched_company_awards`` y las agregadas, que leen
#: del mismo host y caen con él (2026-12-13).
PRESUPUESTO_ATOM_S = 5 * 60.0
#: Tope del ZIP en la relectura nocturna de un mes: del step de 65 min de
#: ``reprocesos.yml`` quedan unos 45 para procesarlo. Lo normal es bajarlo en 2 a 13.
_PLAZO_DESCARGA_S = 20 * 60.0
#: Con menos que esto gastado, la cola no releyó ningún mes y la hora es para la
#: relectura del histórico (``scheduler/relecturas.py``).
_TURNO_LIBRE_S = 5 * 60.0


def _get_max_retries() -> int:
    """Lee DLQ_MAX_RETRIES del entorno; fallback a _DEFAULT_MAX_RETRIES."""
    try:
        return max(1, int(os.environ.get("DLQ_MAX_RETRIES", _DEFAULT_MAX_RETRIES)))
    except (ValueError, TypeError):
        return _DEFAULT_MAX_RETRIES


def _get_batch_size() -> int:
    """Lee DLQ_BATCH_SIZE del entorno; fallback a _DEFAULT_BATCH_SIZE."""
    try:
        return max(1, int(os.environ.get("DLQ_BATCH_SIZE", _DEFAULT_BATCH_SIZE)))
    except (ValueError, TypeError):
        return _DEFAULT_BATCH_SIZE


def _backoff_seconds(retry_count: int) -> float:
    """Calcula el tiempo de espera para un fallo con *retry_count* reintentos previos."""
    return float(min(_BASE_BACKOFF_S * (2**retry_count), _MAX_BACKOFF_S))


def _is_due(failure: FalloAbierto) -> bool:
    """Devuelve True si ya ha pasado suficiente tiempo desde el último intento.

    Usa ``last_attempt_at`` si está disponible; cae back a ``created_at``.
    """
    raw = failure.get("last_attempt_at") or failure.get("created_at")
    if not raw:
        return True
    last_attempt = instante_utc(raw)
    if last_attempt is None:
        return True
    retry_count = int(failure.get("retry_count") or 0)
    due_after = last_attempt + timedelta(seconds=_backoff_seconds(retry_count))
    return datetime.now(UTC) >= due_after


# ---------------------------------------------------------------------------
# Shared dispatch — única fuente de verdad para mapear fuente → scraper
# ---------------------------------------------------------------------------

# Con ``ted_`` o ``cpv_…_`` delante, la pasada solo leyó una parte del mes
# (``pasada_id`` de ``scraper.reproceso_ted`` y de ``PlacspBulkConnector``).
_BULK_SOURCE_RE = _re.compile(r"^(?P<parte>ted_|cpv_[\d_]+_)?bulk_(?P<year>\d{4})(?P<month>\d{2})$")
_WATCHED_BULK_SOURCE_RE = _re.compile(
    r"^placsp_watched_company_awards_bulk_(?P<year>\d{4})(?P<month>\d{2})$"
)

# Prefijos de las fuentes de un mes (``bulk_YYYYMM`` y el backfill mensual de
# empresas vigiladas). Reintentarlas significa descargar y reprocesar el mes
# entero, que es trabajo de horas: el carril diario las excluye y las cubren
# `reprocesos.yml` (un mes por noche) y el workflow manual `scrape-bulk.yml`.
_BULK_SOURCE_PREFIXES = ("bulk_", "ted_bulk_", "cpv_", "placsp_watched_company_awards_bulk_")

# Ámbitos que apuntan a UN aviso ya leído (``payload_ref``), no a la pasada:
# un parseo fallido (``run_connector``) o una adjudicación rechazada al
# persistir (``db.upsert``). Solo un reproceso de mes vuelve a leer ese aviso;
# las fuentes incrementales lo dejaron detrás de su cursor.
AMBITOS_DE_AVISO = frozenset({"parse", "adjudicacion"})

# Errores que no piden código (``error_type`` es el nombre de la excepción). Los
# de esquema son una pasada con el código por delante de la BD; los pasajeros, de
# red o de la BD. ``scheduler.dlq_agotadas`` los cierra o los devuelve a la cola.
ERRORES_DE_ESQUEMA = frozenset({"UndefinedColumn", "UndefinedTable"})
ERRORES_PASAJEROS = frozenset(
    {
        "AdminShutdown",
        "ChunkedEncodingError",
        "CircuitOpenError",
        "ConnectError",
        "ConnectTimeout",
        "ConnectionError",
        "DeadlockDetected",
        "LockNotAvailable",
        "OperationalError",
        "PlazoAgotadoError",
        "PoolTimeout",
        "QueryCanceled",
        "ReadTimeout",
        "RemoteProtocolError",
    }
)


def _pide_codigo(error_type: object) -> bool:
    return settings.DLQ_DESCARTE_DIAS == 0 or (
        error_type not in ERRORES_DE_ESQUEMA and error_type not in ERRORES_PASAJEROS
    )


def _reintento_no_relee(failure: FalloAbierto) -> bool:
    """¿Reintentar esta entrada correría el conector sin volver a leer su aviso?"""
    fuente = str(failure.get("fuente") or "")
    return failure.get("scope") in AMBITOS_DE_AVISO and not fuente.startswith(_BULK_SOURCE_PREFIXES)


def _es_feed_atom(fuente: str) -> bool:
    """``place_live_atom`` y ``atom*`` son etiquetas del carril diario legacy
    (``scraper.pipeline.process_daily``, retirado en 2026-11) para el mismo
    feed que ``placsp``: se reintentan con el mismo conector."""
    return fuente in ("placsp", "place_live_atom") or fuente.startswith("atom")


def clave_de_pasada(fuente: str) -> str:
    """Fuentes que despachan al mismo conector comparten una sola pasada."""
    return "placsp" if _es_feed_atom(fuente) else fuente


class FuenteApagadaError(Exception):
    """La fuente está apagada (sin URL): no hay pasada que reintentar."""


def _pasada_sin_errores(fuente: str, resultado: ConnectorRunResult | None) -> bool:
    if resultado is None:
        raise FuenteApagadaError(fuente)
    return resultado.errores == 0


def _recayo(failure_id: int, desde: datetime) -> bool:
    """¿La pasada que empezó en *desde* volvió a registrar este mismo fallo?

    ``record_failure`` deduplica por (fuente, scope, payload_ref) y actualiza
    ``last_attempt_at`` de la fila abierta, así que tocarla durante la pasada
    es la señal de que el aviso volvió a fallar.
    """
    fila = get_failure(failure_id)
    ultimo = instante_utc(fila.get("last_attempt_at")) if fila else None
    return ultimo is not None and ultimo >= desde


def dispatch_retry(fuente: str, scope: str) -> bool:
    """Ejecuta el scraper correspondiente a *fuente*.

    Returns:
        True si el reintento fue exitoso; False si falló de nuevo.

    Raises:
        ValueError: si *fuente* es desconocida (no se puede reintentar).
        FuenteApagadaError: si la fuente está apagada (sin URL configurada).
    """
    bulk_match = _BULK_SOURCE_RE.match(fuente)
    if bulk_match:
        year = int(bulk_match.group("year"))
        month = int(bulk_match.group("month"))
        if bulk_match.group("parte") == "ted_":
            from scraper.reproceso_ted import reprocesar

            solo_mes = f"{year}-{month:02d}"
            reprocesar(solo_mes, solo_mes, aplicar=True)  # lanza si no pudo leer el ZIP
            return True
        # Reprocesar un mes va por el conector, como el resto de fuentes de
        # esta función (S2.1, 2026-09). Hasta ahora llamaba a
        # ``scraper.pipeline.process_month``, el pipeline legacy: reintentar
        # una entrada de la DLQ reescribía ese mes SIN historial
        # (``upsert_licitaciones``), sin lotes, sin documentos, sin dedupe y
        # sin las columnas de linaje — o sea que el remedio de un fallo de
        # ingesta degradaba las filas que sí habían entrado bien.
        #
        # No se llama a ``scheduler.pipeline_runs`` desde aquí a propósito:
        # ``dlq_retry`` ES un paso post-ingesta, y cualquiera de sus
        # ``run_*_pipeline`` termina en ``_finalize_ingestion`` →
        # ``_run_post_ingestion_steps`` → ``dlq_retry`` otra vez.
        from scraper.connectors.base import run_connector
        from scraper.connectors.placsp import PlacspBulkConnector

        run_result = run_connector(PlacspBulkConnector(year, month))
        # Un mes no publicado no es un fallo: el conector no emite avisos y
        # ``fetch_failed`` queda en False, que es el equivalente del
        # ``no_publicado`` que devolvía ``process_month``.
        return not run_result.fetch_failed

    if _es_feed_atom(fuente):
        from scraper.connectors import watched_company_awards
        from scraper.connectors.base import run_connector
        from scraper.connectors.placsp import PlacspAtomConnector

        connector = PlacspAtomConnector(presupuesto_s=PRESUPUESTO_ATOM_S)
        run_result = run_connector(connector)
        if connector.pasada and not run_result.fetch_failed:
            watched_company_awards.compartir_pasada(connector.pasada)
        return run_result.errores == 0

    # Conectores multi-fuente (ADR-009). Hasta 2026-08 sus entradas DLQ no
    # tenían dispatch: quemaban los 5 ciclos de reintento sin hacer nada y
    # acababan en una alerta de "agotó reintentos" que atribuía mal la causa.
    if fuente == "pscp":
        from scraper.connectors.base import run_connector
        from scraper.connectors.pscp import PscpConnector

        return run_connector(PscpConnector()).errores == 0

    if fuente == "ted":
        from scraper.connectors.base import run_connector
        from scraper.connectors.ted import TedConnector

        return run_connector(TedConnector()).errores == 0

    if fuente == "galicia_rss":
        from scraper.connectors.base import run_connector
        from scraper.connectors.galicia import GaliciaRssConnector

        return run_connector(GaliciaRssConnector()).errores == 0

    if fuente == "euskadi_rss":
        from scraper.connectors.base import run_connector
        from scraper.connectors.euskadi import EuskadiRssConnector

        return run_connector(EuskadiRssConnector()).errores == 0

    if fuente == "tacrc":
        from scraper.connectors.tacrc import run as run_tacrc

        return int(run_tacrc().get("errores") or 0) == 0

    if fuente == "placsp_watched_company_awards":
        from db.repositories.watched_companies import WatchedCompanyRepository
        from scraper.connectors.base import run_connector
        from scraper.connectors.watched_company_awards import (
            PlacspWatchedCompanyAwardsConnector,
        )

        watched_nifs = WatchedCompanyRepository().list_canonical_nifs()
        watched_connector = PlacspWatchedCompanyAwardsConnector(watched_nifs)
        return run_connector(watched_connector).errores == 0

    watched_bulk = _WATCHED_BULK_SOURCE_RE.match(fuente)
    if watched_bulk:
        from db.repositories.watched_companies import WatchedCompanyRepository
        from scraper.connectors.base import run_connector
        from scraper.connectors.watched_company_awards import (
            AMBITO_HUECO,
            PlacspWatchedCompanyAwardsBulkConnector,
        )

        mes = PlacspWatchedCompanyAwardsBulkConnector(
            int(watched_bulk.group("year")),
            int(watched_bulk.group("month")),
            WatchedCompanyRepository().list_canonical_nifs(),
        )
        # Mismo criterio que ``bulk_YYYYMM``: un mes no publicado no es un fallo.
        # Un tramo que el cursor ya saltó sí espera a que el ZIP lo cubra.
        sin_fallo = not run_connector(mes).fetch_failed
        if scope.startswith(AMBITO_HUECO):
            return sin_fallo and mes.cubre(scope.removeprefix(AMBITO_HUECO))
        return sin_fallo

    # Sindicaciones de PLACSP con URL propia: su ``ejecutar`` devuelve None si
    # la fuente está apagada.
    if fuente == "placsp_agregadas":
        from scraper.connectors.placsp_agregadas import ejecutar as ejecutar_agregadas

        return _pasada_sin_errores(fuente, ejecutar_agregadas())

    if fuente == "placsp_menores":
        from scraper.connectors.placsp_menores import ejecutar as ejecutar_menores

        return _pasada_sin_errores(fuente, ejecutar_menores())

    if fuente == "placsp_consultas":
        from scraper.connectors.placsp_consultas import ejecutar as ejecutar_consultas

        return _pasada_sin_errores(fuente, ejecutar_consultas())

    raise ValueError(f"Unsupported DLQ source: {fuente!r}")


def _retry_failure(failure: FalloAbierto) -> bool | str:
    """Intenta re-ejecutar la extracción correspondiente a *failure*.

    Returns:
        True si el reintento fue exitoso; False si falló de nuevo; un texto
        con el motivo si reintentar jamás va a funcionar (fuente sin dispatch
        o apagada) — el caller la marca agotada de inmediato en vez de quemar
        ciclos y acabar en una alerta de «agotó reintentos» que culpa a la
        extracción.
    """
    fuente: str = str(failure.get("fuente") or "")
    scope: str = str(failure.get("scope") or "")

    try:
        return dispatch_retry(fuente, scope)
    except FuenteApagadaError:
        log.warning("dlq_retry_source_off", failure_id=failure["id"], fuente=fuente)
        return (
            "está apagada (sin URL configurada). Al encenderla, reencolar las "
            "entradas desde la consola si siguen haciendo falta."
        )
    except ValueError:
        log.warning(
            "dlq_retry_unknown_source",
            failure_id=failure["id"],
            fuente=fuente,
            scope=scope,
        )
        return (
            "no tiene mapeo en dispatch_retry(). Si la fuente es legítima, "
            "añadir su dispatch en scheduler/dlq_retry.py."
        )
    except Exception as exc:
        log.exception(
            "dlq_retry_exception",
            failure_id=failure["id"],
            fuente=fuente,
            error=str(exc),
        )
        return False


# ---------------------------------------------------------------------------
# Main entry point
# ---------------------------------------------------------------------------


def retry_failed_extractions(
    max_retries: int | None = None,
    batch_size: int | None = None,
    *,
    include_bulk: bool = True,
    un_solo_mes: bool = False,
) -> int:
    """Reintenta extracciones fallidas pendientes en la DLQ.

    Flujo:
    1. Llama a ``sweep_exhausted()`` para marcar y alertar entradas que ya
       superaron ``max_retries``.
    2. Filtra las entradas aún activas cuyo backoff ha expirado.
    3. Reintenta en lotes y actualiza el estado.

    Args:
        max_retries: Máximo de reintentos (default: env ``DLQ_MAX_RETRIES`` o 5).
        batch_size:  Entradas por ciclo (default: env ``DLQ_BATCH_SIZE`` o 10).
        include_bulk: Si es False, ignora las entradas de un mes
            (``bulk_YYYYMM`` y ``placsp_watched_company_awards_bulk_YYYYMM``).
            Reintentar una es correr ``PlacspBulkConnector`` sobre ese mes —
            descarga y reparseo de los ZIP del mes entero. Con el default (True) el
            carril diario se comía su propio timeout drenando meses bulk:
            ``sweep_exhausted`` sigue corriendo igual, sólo se acota **qué**
            se reintenta.
        un_solo_mes: Reintenta solo el mes vencido más antiguo, con todas sus
            entradas. El intento se cuenta antes de empezar: si el tope del job
            corta la relectura a mitad, no se repite sin límite noche tras noche.

    Returns:
        Número de fallos que se han resuelto exitosamente.
    """
    if max_retries is None:
        max_retries = _get_max_retries()
    if batch_size is None:
        batch_size = _get_batch_size()

    # ── Paso 1: marcar y alertar entradas agotadas ───────────────────────────
    exhausted = sweep_exhausted(max_retries)
    if exhausted:
        for entry in exhausted:
            if not _pide_codigo(entry.get("error_type")):
                log.warning(
                    "dlq_agotada_sin_aviso",
                    failure_id=entry["id"],
                    fuente=entry["fuente"],
                    error_type=entry.get("error_type"),
                )
                continue
            notify(
                AlertLevel.ERROR,
                "DLQ: entrada agotada sin resolver",
                (
                    f"La entrada fuente={entry['fuente']!r} scope={entry.get('scope')!r} "
                    f"ha agotado todos los reintentos ({entry['retry_count']} / {max_retries}).\n"
                    f"Último error: {entry.get('error_message', 'desconocido')}"
                ),
                fuente=entry["fuente"],
                scope=entry.get("scope"),
                retry_count=entry["retry_count"],
            )

    # ── Paso 2: cargar candidatos activos ────────────────────────────────────
    # ``list_unresolved`` ordena de más nuevo a más viejo: si hay fallos
    # recientes aún en backoff por delante, una ventana estrecha los devuelve
    # todos en espera y deja sin turno a los antiguos ya vencidos. Ampliamos
    # progresivamente hasta llenar ``batch_size`` o agotar la cola.
    # shortcut: tope _MAX_SCAN_LIMIT=5000 por ciclo, subirlo o filtrar backoff
    # en db/dlq.py si la DLQ supera miles de filas abiertas.
    exclude = () if include_bulk else _BULK_SOURCE_PREFIXES
    scan_limit = min(max(batch_size * 10, _MIN_SCAN_LIMIT), _MAX_SCAN_LIMIT)
    while True:
        unresolved = list_unresolved(limit=scan_limit, exclude_fuente_prefixes=exclude)
        due_all = [
            f
            for f in unresolved
            if _is_due(f)
            and (not un_solo_mes or str(f.get("fuente") or "").startswith(_BULK_SOURCE_PREFIXES))
        ]
        if (
            len(unresolved) < scan_limit
            or len(due_all) >= batch_size
            or scan_limit >= _MAX_SCAN_LIMIT
        ):
            break
        scan_limit = min(scan_limit * 4, _MAX_SCAN_LIMIT)

    if not unresolved:
        log.debug("dlq_retry_nothing_pending", include_bulk=include_bulk)
        return 0

    # Priorizar los fallos vencidos más antiguos (FIFO) para evitar inanición.
    epoch = datetime.min.replace(tzinfo=UTC)
    due_all.sort(
        key=lambda f: instante_utc(f.get("last_attempt_at") or f.get("created_at")) or epoch
    )
    due = due_all[:batch_size]
    if un_solo_mes and due:
        due = [f for f in due_all if f.get("fuente") == due[0].get("fuente")]
        for failure in due:
            increment_retry(int(failure["id"]))

    if not due:
        log.debug("dlq_retry_all_in_backoff", total_unresolved=len(unresolved))
        return 0

    log.info(
        "dlq_retry_starting",
        due=len(due),
        total_unresolved=len(unresolved),
        include_bulk=include_bulk,
    )
    bind_run_context(entrypoint="dlq_retry", batch=len(due))

    # ── Paso 3: reintentar ───────────────────────────────────────────────────
    sin_releer: dict[str, list[int]] = {}
    por_fuente: dict[str, list[FalloAbierto]] = {}
    for failure in due:
        fuente = str(failure.get("fuente") or "")
        if _reintento_no_relee(failure):
            sin_releer.setdefault(fuente, []).append(int(failure["id"]))
        else:
            por_fuente.setdefault(clave_de_pasada(fuente), []).append(failure)

    for fuente, ids in sin_releer.items():
        # Correr el conector daría la entrada por resuelta sin haber vuelto a
        # leer el aviso: se agota ya, con su causa, y la decide una persona.
        for fid in ids:
            mark_exhausted(fid)
        notify(
            AlertLevel.WARN,
            "DLQ: avisos que el reintento no vuelve a leer",
            (
                f"{len(ids)} entrada(s) de la fuente {fuente!r} señalan un aviso que "
                "no se pudo parsear o persistir, y la fuente solo lee hacia delante "
                f"desde su cursor: reintentarla no lo relee. Entradas {ids} marcadas "
                "agotadas: se cierran solas cuando el expediente vuelva a entrar, si el "
                "aviso dejó leer su clave. Si el error es de un formato nuevo, hay que "
                "corregir el lector."
            ),
            fuente=fuente,
        )

    resolved = 0
    for fuente, entradas in por_fuente.items():
        # Una pasada del conector cubre todas las entradas de su fuente.
        inicio = datetime.now(UTC)
        # Con el ámbito mayor: de varios tramos de un mes, el que acaba más tarde.
        with (
            descargas_hasta(time.monotonic() + _PLAZO_DESCARGA_S) if un_solo_mes else nullcontext()
        ):
            success = _retry_failure(max(entradas, key=lambda f: str(f.get("scope") or "")))
        ids = [int(f["id"]) for f in entradas]
        if isinstance(success, str):
            # Reintentar jamás va a funcionar: agotarla ya, con causa exacta,
            # en vez de quemar max_retries ciclos y alertar "agotó reintentos"
            # como si la extracción hubiera fallado max_retries veces.
            for fid in ids:
                mark_exhausted(fid)
            notify(
                AlertLevel.WARN,
                "DLQ: fuente que no se puede reintentar",
                (
                    f"La fuente {fuente!r} {success} Las entradas {ids} se marcan "
                    "agotadas sin reintentos."
                ),
                fuente=fuente,
            )
            continue
        recaidas: list[int] = []
        for failure in entradas:
            fid = int(failure["id"])
            if success and _recayo(fid, inicio):
                # La pasada volvió a registrar este fallo (``record_failure``
                # ya contó el intento). Un aviso que no parsea o no persiste al
                # releerlo es determinista: se agota en vez de reprocesar el mes
                # otra vez; cualquier otro ámbito sigue en su ciclo.
                if failure.get("scope") in AMBITOS_DE_AVISO:
                    mark_exhausted(fid)
                    recaidas.append(fid)
                log.warning("dlq_retry_relapsed", failure_id=fid, fuente=fuente)
            elif success:
                mark_resolved(fid)
                resolved += 1
                log.info("dlq_retry_resolved", failure_id=fid, fuente=fuente)
            else:
                if not un_solo_mes:
                    increment_retry(fid)
                log.warning(
                    "dlq_retry_still_failing",
                    failure_id=fid,
                    fuente=fuente,
                    new_retry_count=int(failure.get("retry_count") or 0) + 1,
                )
                # Si esta actualización lo lleva a max_retries, el siguiente
                # ciclo lo capturará vía sweep_exhausted.
        if recaidas:
            notify(
                AlertLevel.WARN,
                "DLQ: avisos que vuelven a fallar al releerlos",
                (
                    f"El reproceso de {fuente!r} volvió a registrar el mismo fallo de "
                    f"parseo o persistencia en las entradas {recaidas}: reintentarlo no "
                    "lo arregla. Marcadas agotadas: hay que corregir el lector y "
                    "reencolarlas desde la consola."
                ),
                fuente=fuente,
            )

    log.info("dlq_retry_done", resolved=resolved, attempted=len(due))
    return resolved


def main() -> int:
    from scheduler.reprocesos import correr, ingesta_a_la_espera

    configure_logging()
    if ingesta_a_la_espera():
        log.info("dlq_retry_mes_cede_a_la_ingesta")
        return 0
    inicio = time.monotonic()
    retry_failed_extractions(un_solo_mes=True)
    if time.monotonic() - inicio > _TURNO_LIBRE_S:
        return 0
    return 0 if correr(presupuesto_s=_PLAZO_DESCARGA_S, carril="mes") else 1


if __name__ == "__main__":
    raise SystemExit(main())
