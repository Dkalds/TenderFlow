"""Contrato ``Connector`` y runner genérico de ingesta (ADR-009).

Una fuente nueva implementa dos métodos:

- ``fetch(cursor)``: descarga avisos crudos desde el estado del cursor
  (``ingestion_cursors``) y los emite como ``RawNotice``.
- ``parse(raw)``: mapea un aviso crudo al modelo canónico (``ParsedTender``:
  ``Licitacion`` + lista de ``Adjudicacion``), o ``None`` para descartarlo.

``run_connector`` aporta el resto — el mismo esqueleto probado del pipeline
PLACSP: upsert idempotente con historial, persistencia de adjudicaciones,
DLQ por aviso fallido, avance de cursor, resolución de empresas (v35) y
señal de invalidación de caché.

Invariantes que el conector debe respetar:
- ``id_externo`` namespaceado: ``f"{source_id}:{id_natural}"``.
- ``Licitacion.fuente = source_id``.
- ``fetch`` debe ser incremental respecto al cursor que recibe. ``new_cursor()``
  se consulta al final del fetch exitoso; además, para los conectores que
  declaran ``cursor_advances_incrementally = True``, tras cada lote persistido.
  Ese opt-in solo es correcto si el conector procesa de más viejo a más nuevo y
  ``new_cursor()`` refleja el progreso PARCIAL (p.ej. PSCP, para no reiniciar un
  fetch enorme si el job se corta). Un feed newest-first NO debe declararlo: su
  ``new_cursor()`` es el máximo global ya en el primer lote, y avanzarlo por lote
  perdería para siempre las entries viejas aún sin procesar si el run se corta.
"""

from __future__ import annotations

import time
from contextlib import contextmanager
from dataclasses import dataclass, field
from functools import partial
from typing import TYPE_CHECKING, Any, Protocol, runtime_checkable

from db.database import (
    campos_con_historial,
    get_cursor,
    now_utc_iso,
    replace_adjudicaciones_batch,
    replace_lotes_batch,
    set_cursor,
    upsert_licitaciones_with_history,
    versiones_guardadas,
)
from db.dlq import record_failure
from observability import get_logger
from observability.errores import ContadorDeErrores
from observability.runtime_metrics import scraper_conector_errores_total
from shared.numeric import values_equal

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence

    from db.repositories.modificaciones import ModificacionContrato
    from db.repositories.organo_adscripcion import FilaAdscripcion
    from db.upsert import Adjudicacion, DocumentoReferencia, Licitacion, Lote
    from services.dedupe import ReferenciaCruzada

log = get_logger(__name__)

#: ``scraper_conector_errores_total{paso}``: lo que el runner captura sin tumbar
#: la ingesta (salud de la fuente, cierre del lote, aviso que no parsea…). El
#: proceso es efímero: lo que alerta es el evento en ``ops_events`` que lee el
#: healthcheck (``observability/errores.py``).
_contar_error = ContadorDeErrores("scraper_conector", scraper_conector_errores_total)

# Reintentos de un lote ante contención transitoria de Postgres (lock esperando
# a otro writer, deadlock, serialization failure). Observado en producción:
# el DELETE agrupado de replace_adjudicaciones_batch esperó el
# statement_timeout completo (30s) bloqueado detrás de otra transacción sobre
# la misma tabla `adjudicaciones` y tumbó el run entero pese a que la fila no
# tenía ningún problema real. `upsert_licitaciones_with_history` es idempotente
# (ADR-009), así que reintentar el flush completo -- no solo el paso que
# falló -- es seguro.
_FLUSH_MAX_ATTEMPTS = 3
_FLUSH_RETRY_BASE_S = 2.0


def _is_retryable_db_error(exc: BaseException) -> bool:
    """True si ``exc`` es un error transitorio de Postgres (lock/serialization).

    Deliberadamente NO incluye errores de conexión u otros ``OperationalError``
    genéricos: esos suelen ser permanentes dentro del mismo run (credenciales,
    red caída) y reintentarlos solo demora el fallo real.
    """
    try:
        from psycopg import errors as pg_errors
    except ImportError:
        return False
    return isinstance(
        exc,
        (
            pg_errors.QueryCanceled,
            pg_errors.LockNotAvailable,
            pg_errors.DeadlockDetected,
            pg_errors.SerializationFailure,
        ),
    )


#: Estado con el que una fuente declara «estoy apagada a propósito» (le falta
#: su variable de entorno obligatoria). Lo lee el chequeo de frescura de
#: ``scheduler/healthcheck.py``, que sin esto no puede distinguir una fuente
#: desactivada de una rota — las dos se veían igual: sin datos nuevos.
SOURCE_STATUS_DISABLED = "disabled"


def record_source_started(source_id: str) -> None:
    """Best-effort: la observabilidad nunca bloquea la ingesta."""
    try:
        from db.repositories.source_health import SourceHealthRepository

        SourceHealthRepository().mark_started(source_id)
    except Exception:
        _contar_error("salud_inicio")
        log.warning("connector_source_health_start_failed", source=source_id, exc_info=True)


def record_source_health(
    source_id: str,
    *,
    status: str,
    fetched: int = 0,
    parsed: int = 0,
    discarded: int = 0,
    errors: int = 0,
) -> None:
    """Escribe una fila de ``source_ingestion_health`` para una fuente.

    La usan los caminos de ingesta que NO pasan por ``run_connector`` —hoy
    TACRC, que tiene su propio runner ligero (RFC 20260611-1 §5.3)— y los CLIs
    que terminan antes de ingerir nada porque les falta configuración
    (``record_source_disabled``). Sin esto, esas fuentes son invisibles para el
    chequeo de frescura: no tener fila y llevar un mes caída se ven igual.

    Best-effort, como el resto de la observabilidad de este módulo.
    """
    try:
        from db.database import get_cursor
        from db.repositories.source_health import SourceHealthRepository

        cursor = get_cursor(source_id) or {}
        SourceHealthRepository().mark_completed(
            source=source_id,
            status=status,
            fetched=fetched,
            parsed=parsed,
            discarded=discarded,
            errors=errors,
            cursor_value=str(cursor.get("last_seen_updated") or "") or None,
        )
    except Exception:
        _contar_error("salud_escritura")
        log.warning("connector_source_health_write_failed", source=source_id, exc_info=True)


def record_source_disabled(source_id: str, *, motivo: str) -> None:
    """Marca la fuente como apagada a propósito y lo deja escrito.

    Un conector al que le falta su variable de entorno obligatoria no debe ni
    fallar (pondría el job en rojo por una decisión de configuración) ni
    callarse (el healthcheck lo contaría como fuente muerta). Declara
    ``disabled`` y sale con código 0.
    """
    log.info("connector_source_disabled", source=source_id, motivo=motivo)
    record_source_health(source_id, status=SOURCE_STATUS_DISABLED)


def _pasada_de(connector: Connector) -> str:
    """A nombre de quién quedan la salud y los fallos de esta pasada.

    El ``source_id``, salvo en un conector que lee solo una parte de su fuente y
    lo declara en ``pasada_id``: su verde no dice que la fuente entera se leyera.
    El de una relectura tampoco dice que la pasada diaria corra.
    """
    if _es_relectura(connector):
        return f"relectura_{connector.source_id}"
    return str(getattr(connector, "pasada_id", connector.source_id))


def _es_relectura(connector: Connector) -> bool:
    """¿Vuelve a leer lo ya ingerido, en vez de seguir desde el cursor?

    Opt-in por atributo (PSCP con ``desde``, TED con ``ventana``). No escribe nada
    hasta haberlo leído todo: la fuente repite expedientes, y a mitad de camino la
    base se quedaría con una versión vieja. Nada suyo va a la cola de fallos: quien la
    lanza la repite si falla, y reintentar un aviso releería la fuente o el mes sin
    ``solo_existentes``. Lo que falla suelto se cuenta en ``errores``.

    Las que lanza ``scheduler/relecturas.py`` llevan además ``solo_existentes``:
    corrigen lo guardado y no amplían el corpus.
    """
    return bool(getattr(connector, "relectura", False))


def _ref_de_aviso(connector: Connector, raw: RawNotice) -> str:
    """``payload_ref`` de un aviso que no parsea: la clave de su expediente si se puede leer."""
    clave_de = getattr(connector, "clave_de_aviso", None)
    if callable(clave_de):
        try:
            return str(clave_de(raw) or raw.natural_id)
        except Exception:
            # Esperable: el aviso ya falló al parsear. El fallo real va a la DLQ.
            log.debug("connector_clave_de_aviso_ilegible", source=connector.source_id)
    return raw.natural_id


def _record_source_completed(result: ConnectorRunResult) -> None:
    try:
        from db.repositories.source_health import SourceHealthRepository

        cursor = get_cursor(result.source_id) or {}
        status = "failed" if result.fetch_failed else "partial" if result.errores else "success"
        SourceHealthRepository().mark_completed(
            source=result.pasada_id or result.source_id,
            status=status,
            fetched=result.fetched,
            parsed=result.parsed,
            discarded=result.descartadas,
            errors=result.errores,
            cursor_value=str(cursor.get("last_seen_updated") or "") or None,
        )
    except Exception:
        # Sin esta fila el chequeo de frescura ve la fuente como caída aunque
        # la pasada haya ido bien: best-effort, pero que se vea.
        _contar_error("salud_fin")
        log.warning("connector_source_health_finish_failed", source=result.source_id, exc_info=True)


@dataclass
class RawNotice:
    """Aviso crudo tal como llega de la fuente.

    ``natural_id`` es el identificador en la fuente (sin namespace);
    ``payload`` el documento ya decodificado (dict para APIs JSON, bytes/str
    para XML) que ``parse`` sabrá interpretar.
    """

    natural_id: str
    payload: Any


@dataclass
class ParsedTender:
    licitacion: Licitacion
    adjudicaciones: list[Adjudicacion] = field(default_factory=list)
    # Una lista vacía conserva las adjudicaciones guardadas: la fuente puede no
    # traerlas. Con esto, el conector dice que las que hubiera eran falsas.
    borrar_adjudicaciones: bool = False
    # Plan Pliegos+RAG (F6): referencias a adjuntos (pliegos) del CODICE.
    # Campo aditivo — connectores que no lo pueblan siguen funcionando igual
    # (default vacío, run_connector no persiste nada si la lista está vacía).
    documentos: list[DocumentoReferencia] = field(default_factory=list)
    # v65_lotes: lotes del expediente. Campo aditivo — connectores que no lo
    # pueblan siguen funcionando igual (adjudicaciones sin lote_numero_raw
    # resuelven lote_id=None, el "lote único implícito" de siempre).
    lotes: list[Lote] = field(default_factory=list)
    # v180: modificaciones de contrato publicadas en la misma entry (PLACSP).
    # La entry es una foto completa: sustituyen a las de la fuente en el
    # expediente (`db.repositories.modificaciones.reemplazar_de_expedientes`).
    modificaciones: list[ModificacionContrato] = field(default_factory=list)
    # PSCP publica una fila por lote del mismo expediente: cuando es True, el
    # lote pendiente fusiona lotes y adjudicaciones por número de lote en vez
    # de sustituir los lotes previos del mismo expediente en el mismo run.
    acumular_lotes: bool = False
    # v235: de quién depende el órgano, si la fuente publica su jerarquía.
    adscripcion: FilaAdscripcion | None = None


@runtime_checkable
class Connector(Protocol):
    """Contrato mínimo de una fuente de ingesta."""

    @property
    def source_id(self) -> str:
        """Identificador de la fuente. Solo lectura -- nunca se reasigna."""
        ...

    def fetch(self, cursor: dict[str, Any] | None) -> Iterator[RawNotice]:
        """Emite avisos crudos nuevos/modificados desde el estado del cursor."""
        ...

    def parse(self, raw: RawNotice) -> ParsedTender | None:
        """Mapea al modelo canónico; None descarta el aviso (no relevante)."""
        ...

    def new_cursor(self) -> dict[str, Any] | None:
        """Estado de cursor a persistir si la ejecución acaba sin error fatal.

        Claves aceptadas: ``last_seen_updated``, ``last_entry_id``, ``etag``,
        ``last_modified`` (las de ``ingestion_cursors``). None = no avanzar.
        """
        ...


@dataclass
class ConnectorRunResult:
    source_id: str
    fetched: int = 0
    parsed: int = 0
    descartadas: int = 0
    nuevas: int = 0
    actualizadas: int = 0
    adjudicaciones: int = 0
    errores: int = 0
    # IDs afectados por el upsert — mismo contrato que UpsertResult, para que
    # los wrappers de pipeline_runs puedan exponer el shape del pipeline legacy
    # (listas de id_externo, no solo contadores).
    inserted_ids: list[str] = field(default_factory=list)
    modified_ids: list[str] = field(default_factory=list)
    # True solo si fetch() abortó con excepción (fallo fatal de la fuente).
    # Los errores por-aviso (parse → DLQ) NO lo activan: esos son recuperables
    # y no deben marcar el run entero como fallido.
    fetch_failed: bool = False
    #: Las modificaciones sueltas (TED) no se pudieron guardar, y no están en otro sitio.
    modificaciones_perdidas: bool = False
    #: Expedientes que la fuente publica y no están en la base, con ``solo_existentes``.
    ausentes: int = 0
    #: Los que una relectura deja como estaban (``_LoteDeIngesta._quitar_las_repetidas``).
    repetidos: int = 0
    #: Ver :func:`_pasada_de`.
    pasada_id: str = ""
    # Contadores propios del conector, por MOTIVO (C4.1, C4.4).
    #
    # `descartadas` dice cuántos avisos no se persistieron; no dice por qué, y
    # sin el porqué la cifra no es accionable: "PSCP descartó 400.000" puede ser
    # el acotado al universo tecnológico funcionando o el parser roto. Cada
    # conector los expone con `contadores_de_descarte()` y el framework los
    # arrastra al resumen sin saber qué significan.
    detalles: dict[str, int] = field(default_factory=dict)

    def as_dict(self) -> dict[str, int | str]:
        return {
            "source_id": self.source_id,
            "fetched": self.fetched,
            "parsed": self.parsed,
            "descartadas": self.descartadas,
            "nuevas": self.nuevas,
            "actualizadas": self.actualizadas,
            "adjudicaciones": self.adjudicaciones,
            "errores": self.errores,
            **self.detalles,
        }


def _es_reaparicion_mas_vieja(recencia: str, mejor: str | None, *, stream_asc: bool) -> bool:
    """¿Esta aparición del expediente es igual o más vieja que la ya conservada?

    ``mejor`` es la mejor ``fecha_actualizacion_fuente`` vista para ese
    ``id_externo`` en el run, o ``None`` si es la primera vez que aparece.
    ``stream_asc`` es ``cursor_advances_incrementally``: el mismo atributo que
    declara que el conector recorre el feed de más viejo a más nuevo.

    El caso que motiva la función es **las dos recencias vacías**. Con el ``<=``
    a secas, ``"" <= ""`` se cumple siempre, así que la primera aparición ganaba
    y todas las posteriores se descartaban. PSCP nunca puebla el campo hasta el
    arreglo de esta misma tanda, publica una fila por fase del expediente y
    sirve el feed ``:updated_at ASC``: el resultado era que sobrevivía la fase
    **más antigua** del expediente (una «Anunci previ» tapando la adjudicación)
    siempre que dos fases cayeran en el mismo run —raro en régimen diario,
    frecuente en el backfill por lotes.

    Sin dato de recencia el único orden disponible es el del stream, y ese es el
    que decide: en un feed ASC gana la última vista; en uno newest-first
    (ATOM/TED) gana la primera, porque ahí «primera» significa «más reciente».
    Una recencia desconocida no puede contar como «ya tengo algo igual o mejor».
    """
    if mejor is None:
        return False
    if not mejor and not recencia:
        return not stream_asc
    return recencia <= mejor


def _persist_documentos(
    docs_por_lic: dict[str, list[DocumentoReferencia]], *, source_id: str
) -> None:
    """Persiste metadatos de adjuntos (plan Pliegos+RAG, F6). Fail-open: un
    fallo aquí no debe tumbar la ingesta de licitaciones/adjudicaciones, que
    ya se persistieron antes de llamar a esta función.

    El fail-open es **por licitación**: con un único ``try`` alrededor del
    bucle, una fila problemática dejaba sin documentos a todas las que venían
    detrás en el mismo lote, y como el cursor avanza igual no se volvían a
    pedir hasta que PLACSP re-publicara el expediente."""
    try:
        from db.repositories.documentos import DocumentosRepository
    except ImportError:
        # `DocumentosRepository()` no tiene estado que pueda fallar al crearse:
        # lo único que puede romperse aquí es el import.
        _contar_error("documentos")
        log.warning("connector_documentos_persist_failed", source=source_id, exc_info=True)
        return
    repo = DocumentosRepository()
    try:
        # Solo los conectores de PLACSP (principal y agregadas) traen documentos en el feed.
        # shortcut: sin `lista_completa`, un pliego que PLACSP sustituye no se da de baja;
        # activarlo cuando un backfill o reproceso no pueda reescribir una entry anterior
        # a la que escribió la fila (hoy la recencia solo se compara dentro del run).
        fallos = repo.upsert_meta_batch(
            docs_por_lic, origen="placsp" if source_id.startswith("placsp") else None
        )
    except Exception as error_lectura:
        # Ni la lectura ni la conexión: no se escribió ninguna. Se cuentan todas,
        # como cuando cada una fallaba por su lado.
        fallos = dict.fromkeys(docs_por_lic, error_lectura)
    for licitacion_id, fallo in fallos.items():
        _contar_error("documentos")
        log.warning(
            "connector_documentos_persist_failed",
            source=source_id,
            licitacion_id=licitacion_id,
            exc_info=fallo,
        )
    if fallos:
        log.warning(
            "connector_documentos_persist_parcial",
            source=source_id,
            fallidas=len(fallos),
            total=len(docs_por_lic),
        )


def _persistir_adscripciones(filas: Sequence[FilaAdscripcion], *, source_id: str) -> None:
    """Escribe de quién depende cada organismo (v235). Fail-open, como los documentos."""
    from db.repositories import organo_adscripcion as repo

    try:
        repo.guardar(filas)
    except Exception:
        _contar_error("adscripciones")
        log.warning("connector_adscripciones_persist_failed", source=source_id, exc_info=True)


def _persistir_modificaciones(
    modificaciones: Sequence[ModificacionContrato] | dict[str, list[ModificacionContrato]],
    *,
    source_id: str,
) -> None:
    """Escribe las modificaciones de contrato (v180). Fail-open, como los documentos.

    Por expediente (``dict``), las de la entry sustituyen a las que había de
    esa fuente (:func:`db.repositories.modificaciones.reemplazar_de_expedientes`);
    sueltas (TED), upsert por clave. Las licitaciones y adjudicaciones del lote
    ya están escritas: un fallo aquí se cuenta y se registra, y la siguiente
    publicación del expediente lo repite.
    """
    if not modificaciones:
        return
    try:
        from db.repositories import modificaciones as repo

        if isinstance(modificaciones, dict):
            repo.reemplazar_de_expedientes(modificaciones)
        else:
            repo.upsert(modificaciones)
    except Exception:
        _contar_error("modificaciones")
        log.warning(
            "connector_modificaciones_persist_failed",
            source=source_id,
            n=len(modificaciones),
            exc_info=True,
        )


def _modificaciones_sin_licitacion(connector: Connector) -> bool:
    """Escribe y enlaza las modificaciones que el conector no colgó de un expediente.

    Opt-in por atributo, como ``referencias_cruzadas``: hoy solo TED, cuyos
    avisos ``can-modif`` no son una licitación sino la modificación de otra
    (:meth:`scraper.connectors.ted.TedConnector.modificaciones_pendientes`).
    Tras escribirlas se intenta enlazar las que siguen sin expediente, también
    las de pasadas anteriores cuyo expediente ha llegado después.

    Devuelve si se escribieron: si no, el llamador no avanza el cursor. Que el
    enlazado falle no impide avanzar: lo sin enlazar se reintenta en cada pasada.
    """
    pendientes = getattr(connector, "modificaciones_pendientes", None)
    if not callable(pendientes):
        return True
    source_id = connector.source_id
    try:
        from db.repositories import modificaciones as repo

        repo.upsert(list(pendientes()))
    except Exception:
        _contar_error("modificaciones")
        log.warning("connector_modificaciones_persist_failed", source=source_id, exc_info=True)
        return False
    try:
        from services.modificaciones import enlazar_pendientes

        with _cronometro(source_id, "modificaciones"):
            enlazar_pendientes(fuente=source_id)
    except Exception:
        _contar_error("modificaciones")
        log.warning("connector_modificaciones_enlazar_failed", source=source_id, exc_info=True)
    return True


def _contar_dedupe_fallido(source_id: str) -> None:
    """Incrementa ``dedupe_run_failed_total{fuente}``; nunca propaga.

    El import va dentro de la función porque el fallo que se está contando puede
    ser justamente el import de ``services.dedupe``: en ese caso no hay contador
    que tocar y lo único correcto es no apilar una segunda excepción encima de
    la que ya se está gestionando.
    """
    try:
        from services.dedupe import dedupe_run_failed_total

        dedupe_run_failed_total.labels(fuente=source_id).inc()
    except Exception:  # pragma: no cover — la métrica nunca puede tumbar la ingesta
        log.debug("connector_dedupe_metric_failed", source=source_id, exc_info=True)


def _referencias_de(connector: Connector) -> Mapping[str, ReferenciaCruzada]:
    """Las referencias cruzadas que expone el conector, si expone alguna.

    Opt-in por atributo, como ``contadores_de_descarte``: hoy solo TED las
    tiene. Un fallo al leerlas no puede tumbar una ingesta ya persistida.
    """
    referencias = getattr(connector, "referencias_cruzadas", None)
    if not callable(referencias):
        return {}
    try:
        return dict(referencias())
    except Exception:
        _contar_error("referencias")
        log.warning("connector_referencias_fallaron", source=connector.source_id, exc_info=True)
        return {}


def _completar_documentos_de(connector: Connector) -> Callable[[], object] | None:
    """El paso ``completar_documentos`` del conector, si lo tiene.

    Opt-in por atributo, como :func:`_referencias_de`: lo tienen TED, PSCP,
    los dos de PLACSP y el de agregadas, que completan documentos que su feed no
    trae (ver ``scraper.documentos_plataforma``).
    """
    paso = getattr(connector, "completar_documentos", None)
    return paso if callable(paso) else None


def _completar_documentos_primero(connector: Connector) -> bool:
    """¿El conector pide su paso de documentos **antes** del cierre del lote?

    Opt-in por atributo (``completar_documentos_primero = True``), como
    ``cursor_advances_incrementally``. Solo es correcto si el paso no lee nada
    de lo que escriben la resolución de empresas o los dedupes de
    :func:`_post_ingestion`: el de TED sí lo necesita (un aviso recién
    emparejado lee los pliegos de su canónica) y el de PLACSP persiste lo que
    rescató el parseo; los de PSCP y agregadas leen de la BD las convocatorias
    vigentes y nada más, así que son los que lo declaran.
    """
    return bool(getattr(connector, "completar_documentos_primero", False))


@contextmanager
def _cronometro(source_id: str, paso: str) -> Iterator[None]:
    """Deja en el log cuándo empieza y cuánto dura un paso del cierre del lote.

    Hasta 2026-10 el cierre no decía nada de sí mismo: el step de PSCP se
    cortaba a los 10 minutos y solo se veía que el último log era el cursor
    (run 37126368765). Con esto el último ``connector_paso_empieza`` sin su
    ``connector_paso_termina`` dice en qué paso murió, y la duración de cada
    uno se lee del log sin tener que restar marcas de tiempo. No captura nada:
    la excepción sigue hacia el ``except`` fail-open de quien lo usa.
    """
    log.info("connector_paso_empieza", source=source_id, paso=paso)
    inicio = time.monotonic()
    ok = False
    try:
        yield
        ok = True
    finally:
        log.info(
            "connector_paso_termina",
            source=source_id,
            paso=paso,
            ok=ok,
            duracion_s=round(time.monotonic() - inicio, 2),
        )


def _completar_documentos(source_id: str, paso: Callable[[], object] | None) -> None:
    """Ejecuta el paso de documentos del conector. Fail-open: nunca tumba la pasada."""
    if paso is None:
        return
    try:
        with _cronometro(source_id, "documentos"):
            paso()
    except Exception as e:
        _contar_error("completar_documentos")
        log.warning(
            "connector_completar_documentos_failed", source=source_id, error=str(e), exc_info=True
        )


def _post_ingestion(
    source_id: str,
    *,
    referencias: Mapping[str, ReferenciaCruzada] | None = None,
    completar_documentos: Callable[[], object] | None = None,
    extraidas_desde: str = "",
) -> None:
    """Resolución de empresas + dedupe + documentos + eventos de contrato + caché. Fail-open.

    ``referencias`` son las del conector (ver :func:`_referencias_de`). Con
    ellas corre además el dedupe por referencia explícita, que es el único que
    ve una fila TED como copia de la de PLACSP o PSCP.

    ``extraidas_desde`` es cuándo empezó la pasada: acota la primera de las
    reemisiones en una fuente sin cursor (ver ``detect_republicaciones``).

    ``completar_documentos`` va **después** de los dos dedupes: un aviso TED que
    acaba de emparejarse lee los pliegos de su canónica y no necesita los suyos,
    y el paso lo sabe por la marca que el dedupe acaba de escribir.

    Cada paso que toca la BD va cronometrado (:func:`_cronometro`): el log dice
    cuánto tarda cada uno y, si el step se corta, en cuál estaba.
    """
    try:
        from services.entity_resolution import HOOK_TIME_BUDGET_S, resolve_all_unlinked

        # Acotado a la propia fuente (`scope_fuente`), reanudable (`resume`) y
        # con presupuesto de tiempo. Hasta 2026-08 era `resolve_all_unlinked(
        # fuente=source_id)` a secas, y las tres cosas faltaban: `fuente` solo
        # etiquetaba los aliases, así que cada conector barría la tabla entera
        # desde el id 0. Ingerir 112 avisos de TED arrancaba un recorrido del
        # millón largo de filas pendientes de PSCP, se comía los 10 min del
        # step y moría por SIGKILL antes de llegar al dedupe y a los eventos
        # de contrato de más abajo -- que estuvieron una semana sin correr.
        # `source_id` vale como ámbito porque los conectores respetan la
        # invariante `Licitacion.fuente = source_id` (ver docstring del módulo).
        with _cronometro(source_id, "empresas"):
            resolve_all_unlinked(
                fuente=source_id,
                scope_fuente=source_id,
                resume=True,
                time_budget_s=HOOK_TIME_BUDGET_S,
            )
    except Exception as e:
        _contar_error("empresas")
        log.warning(
            "connector_entity_resolution_failed", source=source_id, error=str(e), exc_info=True
        )
    try:
        from services.dedupe import detect_duplicates

        with _cronometro(source_id, "dedupe"):
            detect_duplicates(fuente=source_id)
    except Exception as e:
        # Fail-open a propósito —un dedupe roto no puede tumbar una ingesta cuyas
        # filas ya están escritas— pero NO en silencio: hasta 2026-08 aquí sólo
        # había el log.warning, así que un detect_duplicates que reventara en
        # todas las pasadas dejaba el run marcado como exitoso y sin ninguna
        # serie temporal donde se viera. El contador es lo alertable.
        _contar_dedupe_fallido(source_id)
        _contar_error("dedupe")
        log.warning("connector_dedupe_failed", source=source_id, error=str(e), exc_info=True)
    try:
        from services.dedupe import detect_republicaciones

        # Antes del dedupe por referencia: si este marca `pending` un aviso TED
        # que el siguiente empareja por BT-22, BT-04 o idEvl, la marca se promueve.
        with _cronometro(source_id, "dedupe_republicaciones"):
            detect_republicaciones(fuente=source_id, sin_cursor_desde=extraidas_desde)
    except Exception as e:
        # Mismo trato que el dedupe de arriba: fail-open, pero contado.
        _contar_dedupe_fallido(source_id)
        _contar_error("dedupe_republicaciones")
        log.warning(
            "connector_dedupe_republicaciones_failed",
            source=source_id,
            error=str(e),
            exc_info=True,
        )
    if referencias:
        try:
            from services.dedupe import detect_duplicados_por_referencia

            with _cronometro(source_id, "dedupe_referencias"):
                detect_duplicados_por_referencia(fuente=source_id, referencias=referencias)
        except Exception as e:
            # Mismo trato que el dedupe de arriba: fail-open, pero contado.
            _contar_dedupe_fallido(source_id)
            _contar_error("dedupe_referencias")
            log.warning(
                "connector_dedupe_referencias_failed",
                source=source_id,
                error=str(e),
                exc_info=True,
            )
    try:
        from services.dedupe import FUENTES_EUSKADI, detect_duplicados_euskadi

        # Tras las dos fuentes: la agregada suele llegar días después que el RSS.
        if source_id in FUENTES_EUSKADI:
            with _cronometro(source_id, "dedupe_euskadi"):
                detect_duplicados_euskadi()
    except Exception as e:
        _contar_dedupe_fallido(source_id)
        _contar_error("dedupe_euskadi")
        log.warning(
            "connector_dedupe_euskadi_failed", source=source_id, error=str(e), exc_info=True
        )
    try:
        from services.dedupe import retirar_marcas_que_tapan

        # Después de los tres detectores: una licitación no puede quedar marcada
        # detrás de su anuncio previo, tampoco por una marca de antes.
        with _cronometro(source_id, "dedupe_marcas_que_tapan"):
            retirar_marcas_que_tapan()
    except Exception as e:
        _contar_dedupe_fallido(source_id)
        _contar_error("dedupe_marcas_que_tapan")
        log.warning(
            "connector_dedupe_marcas_que_tapan_failed",
            source=source_id,
            error=str(e),
            exc_info=True,
        )
    try:
        from services.dedupe import retirar_marcas_reciprocas

        # Dos marcas inversas esconden las dos filas: queda la que sigue el orden de canónica.
        with _cronometro(source_id, "dedupe_marcas_reciprocas"):
            retirar_marcas_reciprocas()
    except Exception as e:
        _contar_dedupe_fallido(source_id)
        _contar_error("dedupe_marcas_reciprocas")
        log.warning(
            "connector_dedupe_marcas_reciprocas_failed",
            source=source_id,
            error=str(e),
            exc_info=True,
        )
    _completar_documentos(source_id, completar_documentos)
    try:
        from services.contract_events import derive_new_events

        with _cronometro(source_id, "eventos_contrato"):
            derive_new_events()
    except Exception as e:
        _contar_error("eventos_contrato")
        log.warning(
            "connector_contract_events_failed", source=source_id, error=str(e), exc_info=True
        )
    # `signal_cache_invalidation` no lanza (captura y avisa de lo suyo): lo único
    # que puede fallar aquí es el import.
    try:
        from db.cache_signal import signal_cache_invalidation
    except ImportError:
        _contar_error("senal_cache")
        log.warning("connector_cache_signal_failed", source=source_id, exc_info=True)
    else:
        signal_cache_invalidation()


def resolver_lotes_adjudicaciones(
    adj_por_lic: Mapping[str, Sequence[Adjudicacion]],
    lote_ids_por_lic: Mapping[str, Mapping[str, int]],
) -> tuple[int, int]:
    """Pone ``lote_id`` a cada adjudicación que dice de qué lote es.

    ``lote_ids_por_lic`` es ``{licitacion_id: {numero: lote_id}}``, lo que
    devuelve ``replace_lotes_batch``. Devuelve ``(resueltas, sin_lote)``:
    ``sin_lote`` cuenta solo las adjudicaciones de expedientes con **dos o
    más** lotes que se quedan sin el suyo —en uno de lote único, ``NULL`` es el
    «lote único implícito» de siempre y no falta nada—.
    """
    resueltas = sin_lote = 0
    for licitacion_id, mapping in lote_ids_por_lic.items():
        if not mapping:
            continue
        for adj in adj_por_lic.get(licitacion_id, ()):
            if adj.lote_numero_raw is not None:
                adj.lote_id = mapping.get(adj.lote_numero_raw)
            if adj.lote_id is not None:
                resueltas += 1
            elif len(mapping) >= 2:
                sin_lote += 1
    return resueltas, sin_lote


def _campos_que_cambian(guardada: Mapping[str, object], lic: Licitacion) -> int:
    return sum(not values_equal(antes, getattr(lic, campo)) for campo, antes in guardada.items())


class _LoteDeIngesta:
    """El lote pendiente de escribir de un run, con su dedupe por recencia.

    Colección keyed por ``id_externo`` (no una lista): colapsa el mismo
    expediente publicado varias veces dentro del run quedándose con la versión
    más reciente. Sin esto, un feed newest-first trae el mismo aviso varias
    veces y el ``executemany ... ON CONFLICT DO UPDATE`` procesa la lista en
    orden → gana la ÚLTIMA = la más VIEJA (estado/importe/fecha_limite
    regresados + filas de historial fantasma con diff nuevo→viejo).
    """

    _POR_EXPEDIENTE = (
        "lic_por_id",
        "adj_por_lic",
        "docs_por_lic",
        "lotes_por_lic",
        "modificaciones_por_lic",
        "segun_lote",
        "filas_sin_lote",
    )

    def __init__(
        self,
        connector: Connector,
        result: ConnectorRunResult,
        *,
        advances_incrementally: bool,
    ) -> None:
        self.connector = connector
        self.source_id = connector.source_id
        self.result = result
        self.advances_incrementally = advances_incrementally
        self.lic_por_id: dict[str, Licitacion] = {}
        self.adj_por_lic: dict[str, list[Adjudicacion]] = {}
        self.docs_por_lic: dict[str, list[DocumentoReferencia]] = {}
        self.lotes_por_lic: dict[str, list[Lote]] = {}
        self.modificaciones_por_lic: dict[str, list[ModificacionContrato]] = {}
        self.adscripciones: list[FilaAdscripcion] = []
        # PSCP: la licitación según cada una de sus filas de lote, si hay varias.
        self.segun_lote: dict[str, list[Licitacion]] = {}
        # Cuántas filas de la versión conservada no dicen de qué lote son.
        self.filas_sin_lote: dict[str, int] = {}
        # Mejor recencia (fecha_actualizacion_fuente) vista por id_externo en TODO
        # el run: persiste entre lotes para descartar reapariciones más viejas de
        # un expediente ya escrito en un flush anterior.
        self.mejor_recencia: dict[str, str] = {}

    def __len__(self) -> int:
        return len(self.lic_por_id)

    def anadir(self, parsed: ParsedTender) -> None:
        """Mete en el lote la versión de ``parsed``, salvo que ya haya una más reciente."""
        lic_id = parsed.licitacion.id_externo
        recencia = parsed.licitacion.fecha_actualizacion_fuente or ""
        if _es_reaparicion_mas_vieja(
            recencia, self.mejor_recencia.get(lic_id), stream_asc=self.advances_incrementally
        ):
            # Ya vimos una versión igual o más reciente de este expediente en
            # el run (pendiente en el lote o ya persistida en un flush previo):
            # no la pisamos con una más vieja. Con esto, tanto en feeds
            # newest-first como ASC, gana siempre la versión más reciente
            # —incluso cuando la fuente no dice cuál lo es.
            pendiente = self.lic_por_id.get(lic_id)
            if pendiente is not None and recencia == self.mejor_recencia[lic_id]:
                # La misma versión, no una más vieja: otra fila suya.
                if parsed.acumular_lotes:
                    self.segun_lote.setdefault(lic_id, [pendiente]).append(parsed.licitacion)
                    self._acumular_lote(lic_id, parsed)
                else:
                    self.filas_sin_lote[lic_id] += 1
            return
        self.mejor_recencia[lic_id] = recencia
        self.filas_sin_lote[lic_id] = 0 if parsed.acumular_lotes else 1
        self.lic_por_id[lic_id] = parsed.licitacion
        self.segun_lote.pop(lic_id, None)
        # Companion data sincronizada con la versión conservada: se reemplaza
        # (no se acumula) y se limpia con pop si viene vacía, para no mezclar
        # adjudicaciones/lotes/docs de dos versiones ni borrar en BD las
        # existentes con un replace vacío (los ids sin adj no entran al dict,
        # salvo que el conector pida borrarlas con `borrar_adjudicaciones`).
        if parsed.acumular_lotes:
            self._acumular_lote(lic_id, parsed)
        else:
            if parsed.adjudicaciones or parsed.borrar_adjudicaciones:
                self.adj_por_lic[lic_id] = parsed.adjudicaciones
            else:
                self.adj_por_lic.pop(lic_id, None)
            if parsed.lotes:
                self.lotes_por_lic[lic_id] = parsed.lotes
            else:
                self.lotes_por_lic.pop(lic_id, None)
        if parsed.documentos:
            self.docs_por_lic[lic_id] = parsed.documentos
        else:
            self.docs_por_lic.pop(lic_id, None)
        if parsed.modificaciones:
            self.modificaciones_por_lic[lic_id] = parsed.modificaciones
        else:
            self.modificaciones_por_lic.pop(lic_id, None)
        if parsed.adscripcion:
            self.adscripciones.append(parsed.adscripcion)

    def _acumular_lote(self, lic_id: str, parsed: ParsedTender) -> None:
        """Suma los lotes y las adjudicaciones de ``parsed`` a los que ya había."""
        if parsed.adjudicaciones:
            lotes_nuevos = {a.lote_numero_raw for a in parsed.adjudicaciones}
            previas = [
                a for a in self.adj_por_lic.get(lic_id, []) if a.lote_numero_raw not in lotes_nuevos
            ]
            self.adj_por_lic[lic_id] = [*previas, *parsed.adjudicaciones]
        if parsed.lotes:
            por_num = {lote.numero: lote for lote in self.lotes_por_lic.get(lic_id, [])}
            for lote in parsed.lotes:
                por_num[lote.numero] = lote
            self.lotes_por_lic[lic_id] = list(por_num.values())

    def _elegir_entre_filas_de_lote(self) -> None:
        """De las filas de lote de un expediente, la que menos cambia lo guardado.

        PSCP pone en cada una el presupuesto de su lote, así que cuál llegue antes
        decidiría el ``importe``, y dejaría historial y avisos de un cambio que la
        fuente no hizo.
        """
        guardadas = campos_con_historial(self.segun_lote)
        for lic_id, opciones in self.segun_lote.items():
            if guardada := guardadas.get(lic_id):
                self.lic_por_id[lic_id] = min(opciones, key=partial(_campos_que_cambian, guardada))

    def partes(self, tamano: int) -> Iterator[_LoteDeIngesta]:
        """El lote en trozos de ``tamano`` expedientes, para escribir una relectura."""
        ids = list(self.lic_por_id)
        # Una por organismo: juntas serían tantas como filas leídas.
        adscripciones = list({a.clave: a for a in self.adscripciones}.values())
        for inicio in range(0, len(ids), tamano):
            trozo = ids[inicio : inicio + tamano]
            parte = _LoteDeIngesta(self.connector, self.result, advances_incrementally=False)
            for nombre in self._POR_EXPEDIENTE:
                todo = getattr(self, nombre)
                setattr(parte, nombre, {i: todo[i] for i in trozo if i in todo})
            parte.adscripciones, adscripciones = adscripciones, []
            yield parte

    def _quitar(self, ids: Iterable[str]) -> None:
        for lic_id in ids:
            for nombre in self._POR_EXPEDIENTE:
                getattr(self, nombre).pop(lic_id, None)

    def _apartar(self, evento: str, ids: list[str]) -> int:
        """Saca esos expedientes de la relectura, y deja una muestra en el log."""
        self._quitar(ids)
        if ids:
            log.info(evento, source=self.source_id, expedientes=len(ids), muestra=ids[:20])
        return len(ids)

    def _quitar_las_ausentes(self) -> None:
        """Saca los expedientes que no están en la base, y los cuenta."""
        guardadas = campos_con_historial(self.lic_por_id)
        self.result.ausentes += self._apartar(
            "relectura_ausentes", [i for i in self.lic_por_id if i not in guardadas]
        )

    def _quitar_las_repetidas(self) -> None:
        """Saca los expedientes con varias filas sin lote de la misma versión, y los cuenta.

        Cada una trae su importe y su adjudicatario, y nada dice cuál vale: elegir una
        cambiaría lo guardado sin que la fuente haya cambiado.
        """
        self.result.repetidos += self._apartar(
            "relectura_repetidos", [i for i, n in self.filas_sin_lote.items() if n > 1]
        )

    def _quitar_las_ya_superadas(self) -> None:
        """Saca del lote los expedientes cuya fila guardada es de una versión posterior.

        ``mejor_recencia`` solo ve este run. Un ZIP de hace meses se lee después
        de que el ATOM trajera lo de este mes, y el upsert no compara fechas.
        """
        from scraper.atom_live import _posterior

        guardadas = versiones_guardadas(self.lic_por_id)
        superadas = [
            lic_id
            for lic_id, lic in self.lic_por_id.items()
            if _posterior(guardadas.get(lic_id, ""), lic.fecha_actualizacion_fuente or "")
        ]
        self._quitar(superadas)
        if superadas:
            log.info("connector_version_superada", source=self.source_id, avisos=len(superadas))

    def _flush_once(self) -> tuple[Any, int, int]:
        source_id = self.source_id
        if getattr(self.connector, "conserva_version_mas_nueva", False):
            self._quitar_las_ya_superadas()
        if getattr(self.connector, "solo_existentes", False):
            self._quitar_las_ausentes()
        if not self.advances_incrementally and getattr(
            self.connector, "repite_filas_sin_lote", False
        ):
            self._quitar_las_repetidas()
        if self.segun_lote:
            self._elegir_entre_filas_de_lote()
        upsert_result = upsert_licitaciones_with_history(
            list(self.lic_por_id.values()), source=source_id
        )
        n_adj = n_failed = 0
        if self.lotes_por_lic:
            # Antes de persistir adjudicaciones: lote_id es un FK real a
            # lotes.id (autoincrement), así que hace falta el id que acaba de
            # asignar replace_lotes_batch para resolver lote_numero_raw en
            # cada Adjudicacion del mismo lote de escritura.
            lote_ids_por_lic = replace_lotes_batch(self.lotes_por_lic)
            resueltas, sin_lote = resolver_lotes_adjudicaciones(self.adj_por_lic, lote_ids_por_lic)
            if sin_lote:
                # Un expediente con varios lotes cuyas adjudicaciones no dicen
                # de cuál son: la agenda no puede cerrar la oportunidad de un
                # lote con ellas. Hasta 2026-10 era el 100 % (XPath del lote
                # equivocado); si vuelve a crecer, el formato ha cambiado.
                log.warning(
                    "adj_lote_sin_resolver",
                    source=source_id,
                    sin_lote=sin_lote,
                    resueltas=resueltas,
                )
        if self.adj_por_lic:
            relectura = _es_relectura(self.connector)
            n_adj, n_dropped, n_failed = replace_adjudicaciones_batch(
                self.adj_por_lic, run_id=None, fuente=source_id, a_la_cola=not relectura
            )
            if n_dropped:
                log.warning("adj_rows_dropped", dropped=n_dropped, persisted=n_adj)
            if relectura:
                n_failed += n_dropped
        if self.docs_por_lic:
            _persist_documentos(self.docs_por_lic, source_id=source_id)
        if self.modificaciones_por_lic:
            _persistir_modificaciones(self.modificaciones_por_lic, source_id=source_id)
        if self.adscripciones:
            _persistir_adscripciones(self.adscripciones, source_id=source_id)
        return upsert_result, n_adj, n_failed

    def flush(self) -> None:
        """Escribe el lote pendiente, vuelca sus cifras en ``result`` y lo vacía."""
        # shortcut: los lotes de un expediente de PSCP repartidos entre dos tandas se pisan.
        # A diario no pasa (0 en 129 días); si PSCP republica todo, como el 2026-07-13, sí:
        # `rehacer` de `relectura-pscp`. Esperar a que cambie la marca no vale: ese día la
        # compartieron 1,8 millones de filas, y el `:id` que las ordena es aleatorio.
        if not self.lic_por_id:
            return
        source_id = self.source_id
        result = self.result
        # Reintenta el lote completo (no solo el paso que falló): tanto el
        # upsert de licitaciones como el replace de adjudicaciones son
        # idempotentes, así que repetirlos contra el mismo batch es seguro. El
        # resultado sólo se vuelca a `result` tras el intento que finalmente
        # tiene éxito, para no contar dos veces nuevas/actualizadas/adjudicaciones
        # si un intento anterior falló a mitad de camino.
        attempt = 1
        while True:
            try:
                upsert_result, n_adj, n_failed = self._flush_once()
                break
            except Exception as e:
                if attempt >= _FLUSH_MAX_ATTEMPTS or not _is_retryable_db_error(e):
                    raise
                wait_s = _FLUSH_RETRY_BASE_S * attempt
                log.warning(
                    "connector_flush_retry",
                    source=source_id,
                    attempt=attempt,
                    wait_s=wait_s,
                    error=str(e),
                )
                time.sleep(wait_s)
                attempt += 1
        result.nuevas += len(upsert_result.inserted)
        result.actualizadas += len(upsert_result.modified)
        result.inserted_ids.extend(upsert_result.inserted)
        result.modified_ids.extend(upsert_result.modified)
        result.adjudicaciones += n_adj
        result.errores += n_failed
        for nombre in self._POR_EXPEDIENTE:
            getattr(self, nombre).clear()
        self.adscripciones.clear()
        if self.advances_incrementally:
            # Feeds ASC (PSCP): un id no reaparece más viejo en un lote posterior
            # (el stream avanza monótono por updated_at), así que no hace falta
            # recordar la recencia entre lotes; limpiarla acota la memoria en
            # runs enormes (catch-up de ~1.86M filas). Los feeds newest-first la
            # conservan para deduplicar entre lotes.
            self.mejor_recencia.clear()
        # Avance de cursor por lote SOLO para conectores que lo declaran seguro
        # (``cursor_advances_incrementally``). Es correcto cuando ``new_cursor()``
        # refleja el progreso PARCIAL persistido (feeds procesados de más viejo a
        # más nuevo, p.ej. PSCP: dataset con republicación completa, ~1.86M filas,
        # imposible de recorrer entero dentro del timeout de un run). Para un feed
        # newest-first (ATOM/TED), ``new_cursor()`` es el máximo GLOBAL ya en el
        # primer lote: avanzarlo aquí saltaría al tope y una ejecución cortada a
        # mitad perdería para siempre las entries viejas aún sin procesar. Esos
        # conectores avanzan el cursor solo al final, tras persistir todo el fetch.
        if self.advances_incrementally:
            new_cursor = self.connector.new_cursor()
            if new_cursor:
                set_cursor(source_id, **new_cursor)


def escribir_relectura(connector: Connector, avisos: Iterable[ParsedTender]) -> ConnectorRunResult:
    """Escribe avisos releídos uno a uno, con el mismo camino que la ingesta.

    Licitación con historial, lotes, adjudicaciones y documentos, sin mover el
    cursor de la fuente. El cierre del lote (empresas, dedupe, eventos) no corre:
    lo hace la pasada siguiente de la fuente, que lee de la BD lo que falta.
    """
    result = ConnectorRunResult(source_id=connector.source_id)
    lote = _LoteDeIngesta(connector, result, advances_incrementally=False)
    for parsed in avisos:
        lote.anadir(parsed)
    lote.flush()
    return result


def run_connector(connector: Connector, *, batch_size: int = 200) -> ConnectorRunResult:
    """Ejecuta un ciclo completo de ingesta para una fuente.

    Procesa en lotes de ``batch_size`` para acotar transacciones. Un aviso
    que falla al parsear va a la DLQ y no interrumpe el resto. En un conector
    con ``advances_incrementally`` (PSCP) el cursor avanza después de cada
    lote persistido con éxito: un fallo en ``fetch`` -- o una interrupción
    externa por timeout del job, que no es una excepción Python y corta el
    proceso a mitad de camino -- conserva el progreso hasta el último lote.
    En el resto (feeds del más nuevo al más viejo: ATOM, TED) avanza solo al
    final, tras persistir todo el fetch; el motivo está en
    ``_LoteDeIngesta.flush``. Una relectura (:func:`_es_relectura`) no escribe
    nada hasta haber leído todo.
    """
    inicio = time.monotonic()
    # Toda fila que parsee esta pasada lleva una `fecha_extraccion` posterior.
    extraidas_desde = now_utc_iso()
    source_id = connector.source_id
    pasada = _pasada_de(connector)
    result = ConnectorRunResult(source_id=source_id, pasada_id=pasada)
    cursor = get_cursor(source_id)
    record_source_started(pasada)
    log.info("connector_run_start", source=source_id, cursor=cursor)

    # ¿El conector puede avanzar el cursor por lote (progreso parcial) o solo al
    # final del fetch? Opt-in por atributo; el default seguro es "solo al final"
    # (getattr evita forzar a todos los conectores a declararlo en el Protocol).
    advances_incrementally = bool(getattr(connector, "cursor_advances_incrementally", False))
    lote = _LoteDeIngesta(connector, result, advances_incrementally=advances_incrementally)
    relectura = _es_relectura(connector)

    try:
        for raw in connector.fetch(cursor):
            result.fetched += 1
            try:
                parsed = connector.parse(raw)
            except Exception as e:
                # Un aviso que no parsea va a la DLQ y no para el resto. El
                # contador es lo que distingue «un aviso raro» de «el parser ya
                # no entiende el formato»: lo segundo falla en todos.
                result.errores += 1
                _contar_error("parse")
                ref = _ref_de_aviso(connector, raw)
                if relectura:
                    log.warning("relectura_ilegible", source=source_id, aviso=ref, error=str(e))
                else:
                    record_failure(None, pasada, e, scope="parse", payload_ref=ref)
                continue
            if parsed is None:
                result.descartadas += 1
                continue
            result.parsed += 1
            lote.anadir(parsed)
            if len(lote) >= batch_size and not relectura:
                lote.flush()
        for parte in lote.partes(batch_size) if relectura else (lote,):
            parte.flush()
    except Exception as e:
        # Con ``advances_incrementally`` el cursor ya avanzó (en lote.flush)
        # hasta el último lote persistido: solo se pierde el lote aún sin
        # flushear. Sin él, el cursor no se ha movido y la próxima corrida
        # relee desde el mismo punto (el upsert es idempotente).
        result.errores += 1
        result.fetch_failed = True
        _contar_error("fetch")
        if not relectura:
            record_failure(None, pasada, e, scope="fetch")
        log.error("connector_run_failed", source=source_id, error=str(e), exc_info=True)
        _record_source_completed(result)
        return result

    # Avance de cursor final, SOLO en éxito: el ``except`` de fetch retorna antes
    # de llegar aquí, así que una ejecución cortada a mitad NO avanza el cursor y
    # la próxima corrida re-procesa desde el punto anterior (idempotente). Para
    # los conectores no incrementales (feeds newest-first) este es el único
    # avance; para los incrementales es idempotente (mismo valor que el último
    # lote ya persistido).
    # Antes del cursor: un aviso de modificación ya no entra como licitación,
    # así que si no se escribe aquí no queda en ningún sitio, y el cursor no
    # avanza (la pasada siguiente lo relee; con `v180` sin aplicar, todas).
    # Corre aunque el lote venga vacío: una pasada de TED puede traer solo
    # avisos de modificación.
    result.modificaciones_perdidas = not _modificaciones_sin_licitacion(connector)

    final_cursor = connector.new_cursor()
    if final_cursor and not result.modificaciones_perdidas:
        set_cursor(source_id, **final_cursor)

    completar_documentos = _completar_documentos_de(connector)
    if completar_documentos is not None and _completar_documentos_primero(connector):
        # Antes del cierre del lote, y no detrás: con filas, el step de PSCP se
        # cortaba a los 10 minutos dentro de la resolución de empresas (run
        # 37126368765, 2026-10-03) y el paso, detrás de ella y de los dos
        # dedupes, no llegaba a correr nunca. Aquí lo acota su propio
        # presupuesto, que es lo único que le quita al cierre de detrás; la
        # resolución de empresas ya es reanudable y lleva el suyo.
        _completar_documentos(source_id, completar_documentos)
        completar_documentos = None
    if result.parsed or result.adjudicaciones:
        _post_ingestion(
            source_id,
            referencias=_referencias_de(connector),
            completar_documentos=completar_documentos,
            extraidas_desde=extraidas_desde,
        )
    else:
        # Sin lote no hay empresas que resolver ni filas que deduplicar, pero el
        # paso de documentos no depende del lote: lee de la BD las convocatorias
        # vigentes. Atado solo a `_post_ingestion` no corría casi nunca en PSCP,
        # cuyo dataset se actualiza una vez al día —la mayoría de sus pasadas
        # son de cero filas—: tras la primera pasada con #395 en producción
        # (2026-10-03) no había leído ni una ficha.
        _completar_documentos(source_id, completar_documentos)

    # Contadores por motivo del conector, si los expone (C4.1, C4.4). El
    # `getattr` evita obligar a todos los conectores a declararlo en el Protocol,
    # igual que `cursor_advances_incrementally` unas líneas más arriba.
    contadores = getattr(connector, "contadores_de_descarte", None)
    if callable(contadores):
        try:
            result.detalles.update(contadores())
        except Exception:
            _contar_error("contadores_descarte")
            log.warning("connector_contadores_fallaron", source=source_id, exc_info=True)

    log.info(
        "connector_run_done", duracion_s=round(time.monotonic() - inicio, 2), **result.as_dict()
    )
    _record_source_completed(result)
    return result
