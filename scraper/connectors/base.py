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

from config import settings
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
from db.repositories import modificaciones, resultados
from db.upsert import ERRORES_DE_VALOR, ERRORES_DEL_DATO, escribir_aislando
from observability import get_logger
from observability.errores import ContadorDeErrores
from observability.runtime_metrics import scraper_conector_errores_total
from shared.estados import ESTADOS_CERRADOS
from shared.fuentes import ESTADO_FUENTE_APAGADA
from shared.identidad_placsp import FUENTE_AGREGADAS, FUENTE_EUSKADI, es_fuente_placsp
from shared.numeric import values_equal

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Iterator, Mapping, Sequence

    from db.repositories.modificaciones import ModificacionContrato
    from db.repositories.organo_adscripcion import FilaAdscripcion
    from db.repositories.resultados import ResultadoSinAdjudicar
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
    cursor_de: str | None = None,
) -> None:
    """Escribe una fila de ``source_ingestion_health`` para una fuente.

    La usan ``run_connector``, los caminos de ingesta que no pasan por él y los
    CLIs que terminan antes de ingerir nada porque les falta configuración
    (``record_source_disabled``). Sin esto, esas fuentes son invisibles para el
    chequeo de frescura: no tener fila y llevar un mes caída se ven igual.

    Best-effort, como el resto de la observabilidad de este módulo.
    """
    try:
        from db.repositories.source_health import SourceHealthRepository

        cursor = get_cursor(cursor_de or source_id) or {}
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
    record_source_health(source_id, status=ESTADO_FUENTE_APAGADA)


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


def _apartar_aviso(connector: Connector, error: Exception, *, scope: str, ref: str) -> None:
    """Deja rastro de un aviso que no entra: en la DLQ o, si es una relectura, en el log."""
    if _es_relectura(connector):
        log.warning("relectura_ilegible", source=connector.source_id, aviso=ref, error=str(error))
    else:
        record_failure(None, _pasada_de(connector), error, scope=scope, payload_ref=ref)


def _es_cosa_del_aviso(rechazos: Sequence[Exception]) -> bool:
    """Si no ha entrado ninguno, ¿el fallo es del aviso y no de la fuente o la base?

    Solo cuando es uno y su error no puede venir de otra parte. Frenar por él pararía la
    fuente hasta que coincidiera con otro sano.
    """
    return len(rechazos) == 1 and isinstance(rechazos[0], ERRORES_DE_VALOR)


def _record_source_completed(result: ConnectorRunResult) -> None:
    record_source_health(
        result.pasada_id or result.source_id,
        status="failed" if result.fetch_failed else "partial" if result.errores else "success",
        fetched=result.fetched,
        parsed=result.parsed,
        discarded=result.descartadas,
        errors=result.errores,
        cursor_de=result.source_id,
    )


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
    # Lotes, o el expediente entero, que la fuente da por cerrados sin ganador.
    # También borran las adjudicaciones guardadas que la misma lectura ya no trae.
    sin_adjudicar: list[ResultadoSinAdjudicar] = field(default_factory=list)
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
    #: Avisos que la base admitió, también los que ya estaban igual.
    guardados: int = 0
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
    from db.repositories.documentos import DocumentosRepository

    try:
        # Solo los conectores de PLACSP (principal y agregadas) traen documentos en el feed.
        # shortcut: sin `lista_completa`, un pliego que PLACSP sustituye no se da de baja;
        # activarlo cuando un backfill o reproceso no pueda reescribir una entry anterior
        # a la que escribió la fila (hoy la recencia solo se compara dentro del run).
        fallos = DocumentosRepository().upsert_meta_batch(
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
        rechazadas = escribir_aislando(filas, repo.guardar)
    except Exception:
        _contar_error("adscripciones")
        log.warning("connector_adscripciones_persist_failed", source=source_id, exc_info=True)
        return
    for fila, error in rechazadas:
        _contar_error("adscripciones")
        log.warning(
            "connector_adscripcion_rechazada", source=source_id, clave=fila.clave, error=str(error)
        )


def _persistir_por_expediente[T](
    paso: str,
    por_expediente: dict[str, list[T]],
    reemplazar: Callable[[dict[str, list[T]]], int],
    *,
    source_id: str,
) -> int:
    """Escribe lo que cuelga de cada expediente: modificaciones (v180) y desiertos.

    Lo de la entry sustituye a lo que había de esa fuente en el expediente.
    Fail-open, como los documentos: las licitaciones y adjudicaciones del lote ya
    están escritas, así que un fallo aquí se cuenta y se registra, y la siguiente
    publicación del expediente lo repite. Devuelve cuántos expedientes se quedaron sin lo
    suyo: a uno cerrado hace un año solo lo repite otra relectura, que tiene que saberlo.
    """
    try:
        rechazadas = escribir_aislando(
            list(por_expediente.items()), lambda expedientes: reemplazar(dict(expedientes))
        )
    except Exception:
        _contar_error(paso)
        log.warning(
            f"connector_{paso}_persist_failed",
            source=source_id,
            n=len(por_expediente),
            exc_info=True,
        )
        return len(por_expediente)
    for (licitacion_id, _), error in rechazadas:
        _contar_error(paso)
        log.warning(
            f"connector_{paso}_rechazadas",
            source=source_id,
            licitacion_id=licitacion_id,
            error=str(error),
        )
    return len(rechazadas)


def _modificaciones_sin_licitacion(connector: Connector, guardados: int = 0) -> int | None:
    """Escribe y enlaza las modificaciones que el conector no colgó de un expediente.

    Opt-in por atributo, como ``referencias_cruzadas``: hoy solo TED, cuyos
    avisos ``can-modif`` no son una licitación sino la modificación de otra
    (:meth:`scraper.connectors.ted.TedConnector.modificaciones_pendientes`).
    Tras escribirlas se intenta enlazar las que siguen sin expediente, también
    las de pasadas anteriores cuyo expediente ha llegado después.

    Devuelve cuántas rechaza la base por su contenido, que se apartan como en
    :meth:`_LoteDeIngesta.flush`, o ``None`` si no se escribieron: entonces el
    llamador no avanza el cursor. Con avisos ya ``guardados`` en la pasada, la base y
    la fuente funcionan: se apartan aunque se rechacen todas. Que el enlazado falle no
    impide avanzar: lo sin enlazar se reintenta en cada pasada.
    """
    pendientes = getattr(connector, "modificaciones_pendientes", None)
    if not callable(pendientes):
        return 0
    source_id = connector.source_id
    try:
        from db.repositories import modificaciones as repo

        sueltas: list[ModificacionContrato] = list(pendientes())
        rechazadas = escribir_aislando(sueltas, repo.upsert)
        errores = [error for _, error in rechazadas]
        ninguna = bool(sueltas) and len(rechazadas) == len(sueltas)
        if ninguna and not guardados and not _es_cosa_del_aviso(errores):
            raise errores[0]
        for modificacion, error in rechazadas:
            _contar_error("modificaciones")
            _apartar_aviso(connector, error, scope="licitacion", ref=modificacion.clave)
    except Exception:
        _contar_error("modificaciones")
        log.warning("connector_modificaciones_persist_failed", source=source_id, exc_info=True)
        return None
    try:
        from services.modificaciones import enlazar_pendientes

        with _cronometro(source_id, "modificaciones"):
            enlazar_pendientes(fuente=source_id)
    except Exception:
        _contar_error("modificaciones")
        log.warning("connector_modificaciones_enlazar_failed", source=source_id, exc_info=True)
    return len(rechazadas)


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


@contextmanager
def _paso_fail_open(
    source_id: str, paso: str, evento: str | None = None, *, error: str | None = None
) -> Iterator[None]:
    """Un paso del cierre, cronometrado, cuyo fallo no propaga pero se cuenta como *error*.

    Fail-open a propósito —un dedupe roto no puede tumbar una ingesta cuyas
    filas ya están escritas— pero NO en silencio: con solo el ``log.warning``,
    un paso que reventara en todas las pasadas dejaba el run marcado como
    exitoso y sin ninguna serie temporal donde se viera. El contador es lo
    alertable.
    """
    try:
        with _cronometro(source_id, paso):
            yield
    except Exception as e:
        if paso.startswith("dedupe"):
            _contar_dedupe_fallido(source_id)
        _contar_error(error or paso)
        evento = f"connector_{evento or error or paso}_failed"
        log.warning(evento, source=source_id, error=str(e), exc_info=True)


def _completar_documentos(source_id: str, paso: Callable[[], object] | None) -> None:
    """Ejecuta el paso de documentos del conector. Fail-open: nunca tumba la pasada."""
    if paso is not None:
        with _paso_fail_open(source_id, "documentos", error="completar_documentos"):
            paso()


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
    with _paso_fail_open(source_id, "empresas", "entity_resolution"):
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
        resolve_all_unlinked(
            fuente=source_id,
            scope_fuente=source_id,
            resume=True,
            time_budget_s=HOOK_TIME_BUDGET_S,
        )
    with _paso_fail_open(source_id, "dedupe"):
        from services.dedupe import detect_duplicates

        detect_duplicates(fuente=source_id)
    if settings.DEDUPE_REVISION_BUDGET_S:
        with _paso_fail_open(source_id, "dedupe_revision"):
            from services.dedupe_revision import resolver_cola

            # Aquí y no solo en el cierre de la pasada: un contrato que acaba de llegar
            # por dos fuentes contaría doble en las métricas hasta entonces. Y antes de
            # las republicaciones, que no toman como canónica una fila ya confirmada.
            resolver_cola(presupuesto_s=float(settings.DEDUPE_REVISION_BUDGET_S))
    with _paso_fail_open(source_id, "dedupe_republicaciones"):
        from services.dedupe import detect_republicaciones

        # Antes del dedupe por referencia: si este marca `pending` un aviso TED
        # que el siguiente empareja por BT-22, BT-04 o idEvl, la marca se promueve.
        detect_republicaciones(fuente=source_id, sin_cursor_desde=extraidas_desde)
    if referencias:
        with _paso_fail_open(source_id, "dedupe_referencias"):
            from services.dedupe import detect_duplicados_por_referencia

            detect_duplicados_por_referencia(fuente=source_id, referencias=referencias)
    # Tras las dos fuentes de la plataforma vasca: la agregada suele llegar días
    # después que el RSS.
    if source_id in (FUENTE_EUSKADI, FUENTE_AGREGADAS):
        with _paso_fail_open(source_id, "dedupe_euskadi"):
            from services.dedupe import detect_duplicados_euskadi

            detect_duplicados_euskadi()
    if es_fuente_placsp(source_id):
        with _paso_fail_open(source_id, "dedupe_varios_perfiles"):
            from services.dedupe import detect_contratos_en_varios_perfiles

            detect_contratos_en_varios_perfiles()
    with _paso_fail_open(source_id, "dedupe_marcas_que_tapan"):
        from services.dedupe import retirar_marcas_que_tapan

        # Después de los detectores: una licitación no puede quedar marcada
        # detrás de su anuncio previo, tampoco por una marca de antes.
        retirar_marcas_que_tapan()
    with _paso_fail_open(source_id, "dedupe_marcas_reciprocas"):
        from services.dedupe import retirar_marcas_reciprocas

        # Dos marcas inversas esconden las dos filas: queda la que sigue el orden de canónica.
        retirar_marcas_reciprocas()
    _completar_documentos(source_id, completar_documentos)
    with _paso_fail_open(source_id, "eventos_contrato", "contract_events"):
        from services.contract_events import derive_new_events

        derive_new_events()
    # No lanza: captura y avisa de lo suyo.
    from db.cache_signal import signal_cache_invalidation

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


#: Los datos del plazo que un expediente guarda una vez; la cifra no vale sin su unidad.
_PLAZO = (("fecha_inicio",), ("fecha_fin",), ("duracion_valor", "duracion_unidad"))


def _vaciar_plazo_discrepante(filas: Sequence[Licitacion]) -> None:
    """Quita del plazo lo que no digan igual todas las filas de lote del expediente."""
    for campos in _PLAZO:
        if len({tuple(getattr(lic, c) for c in campos) for lic in filas}) > 1:
            for lic in filas:
                for campo in campos:
                    setattr(lic, campo, None)


def _sin_ganador(
    sin_adjudicar: Iterable[ResultadoSinAdjudicar], adjudicaciones: Iterable[Adjudicacion]
) -> list[ResultadoSinAdjudicar]:
    """Un lote con ganador en la misma lectura se adjudicó, diga lo que diga otro resultado suyo.

    PSCP publica filas desiertas, desistidas o renunciadas con adjudicatario (414 de
    23.135 el 2027-01-02): cuál de los dos vale no se sabe, y quitar un adjudicatario
    publicado sería peor que no contar el desierto. Con cualquier ganador, el expediente
    entero tampoco quedó desierto.
    """
    ganados = {a.lote_numero_raw or "" for a in adjudicaciones}
    return [
        r for r in sin_adjudicar if r.lote_numero not in ganados and (r.lote_numero or not ganados)
    ]


def _sigue_en_marcha(lic: Licitacion) -> bool:
    """Lo leído dice que aún no ha acabado: si constaba desierto, se reabrió y ya no vale."""
    return bool(lic.estado) and lic.estado not in ESTADOS_CERRADOS


def _marcar_lotes_que_faltan(connector: Connector) -> None:
    """La fila descartada puede llegar después de escribir lo demás de su expediente."""
    if ids := getattr(connector, "con_lotes_descartados", None):
        with _paso_fail_open(connector.source_id, "sin_adjudicar"):
            resultados.marcar_faltan_lotes(ids)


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
        "sin_adjudicar_por_lic",
        "reabiertos",
        "segun_lote",
        "filas_de_lote",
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
        self.sin_adjudicar_por_lic: dict[str, list[ResultadoSinAdjudicar]] = {}
        # PSCP: los lotes leídos que siguen en marcha y no dicen ningún resultado.
        self.reabiertos: dict[str, set[str]] = {}
        self.adscripciones: list[FilaAdscripcion] = []
        # PSCP: la licitación según cada una de sus filas de lote, si hay varias.
        self.segun_lote: dict[str, list[Licitacion]] = {}
        # PSCP: todas sus filas de lote, sean de la versión que sean, para comparar el plazo.
        # shortcut: solo las de esta tanda. Un lote que llegue solo otro día pone el suyo;
        # mirar los guardados si pasa (2 de 3.449 expedientes con marcas distintas, 0 de TI).
        self.filas_de_lote: dict[str, list[Licitacion]] = {}
        # Cuántas filas de la versión conservada no dicen de qué lote son.
        self.filas_sin_lote: dict[str, int] = {}
        # Mejor recencia (fecha_actualizacion_fuente) vista por id_externo en TODO
        # el run: persiste entre lotes para descartar reapariciones más viejas de
        # un expediente ya escrito en un flush anterior.
        self.mejor_recencia: dict[str, str] = {}
        # Lo que el upsert ya confirmó, por id: si un paso posterior falla, el
        # intento siguiente lo ve sin cambios y dejaría de contarlo.
        self.insertadas: dict[str, None] = {}
        self.modificadas: dict[str, None] = {}

    def __len__(self) -> int:
        return len(self.lic_por_id)

    def anadir(self, parsed: ParsedTender) -> None:
        """Mete en el lote la versión de ``parsed``, salvo que ya haya una más reciente."""
        lic_id = parsed.licitacion.id_externo
        recencia = parsed.licitacion.fecha_actualizacion_fuente or ""
        if parsed.acumular_lotes:
            self.filas_de_lote.setdefault(lic_id, []).append(parsed.licitacion)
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
                    if parsed.adjudicaciones and not self.adj_por_lic.get(lic_id):
                        # El adjudicatario publicado vale más que la fila que no lo trae.
                        # shortcut: si cada una cae en una tanda, manda la última. Hoy ningún
                        # expediente publica las dos; mirar lo guardado si aparece alguno.
                        self._acumular_lote(lic_id, parsed)
            return
        self.mejor_recencia[lic_id] = recencia
        self.filas_sin_lote[lic_id] = 0 if parsed.acumular_lotes else 1
        self.lic_por_id[lic_id] = parsed.licitacion
        self.segun_lote.pop(lic_id, None)
        # Companion data sincronizada con la versión conservada: se reemplaza
        # (no se acumula) y se limpia con pop si viene vacía, para no mezclar
        # adjudicaciones/lotes/docs de dos versiones ni borrar en BD las
        # existentes con un replace vacío (los ids sin adj no entran al dict,
        # salvo que el conector pida borrarlas con `borrar_adjudicaciones` o diga
        # que el expediente se cerró sin adjudicar).
        if parsed.acumular_lotes:
            self._acumular_lote(lic_id, parsed, mas_nueva=True)
        else:
            if parsed.adjudicaciones or parsed.sin_adjudicar or parsed.borrar_adjudicaciones:
                # Con un resultado en la entry, la foto es completa: lo que no trae ya no vale.
                self.adj_por_lic[lic_id] = parsed.adjudicaciones
                self.sin_adjudicar_por_lic[lic_id] = _sin_ganador(
                    parsed.sin_adjudicar, parsed.adjudicaciones
                )
            else:
                self.adj_por_lic.pop(lic_id, None)
                if _sigue_en_marcha(parsed.licitacion):
                    self.sin_adjudicar_por_lic[lic_id] = []
                else:
                    self.sin_adjudicar_por_lic.pop(lic_id, None)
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

    def _acumular_lote(self, lic_id: str, parsed: ParsedTender, *, mas_nueva: bool = False) -> None:
        """Suma los lotes y los resultados de ``parsed`` a los que ya había.

        Si es de una versión ``mas_nueva``, de sus lotes manda ella, como en la pasada diaria
        que solo la recibe a ella: se adjudicó y luego se desistió, o quedó desierto y se reabrió.
        """
        if parsed.adjudicaciones or parsed.sin_adjudicar:
            nuevos = {a.lote_numero_raw for a in parsed.adjudicaciones}
            if mas_nueva:
                nuevos |= {r.lote_numero for r in parsed.sin_adjudicar}
            adjudicaciones = [
                *(a for a in self.adj_por_lic.get(lic_id, []) if a.lote_numero_raw not in nuevos),
                *parsed.adjudicaciones,
            ]
            self.adj_por_lic[lic_id] = adjudicaciones
            # Contra lo acumulado: la fila con el ganador puede ser otra, antes o después.
            self.sin_adjudicar_por_lic[lic_id] = _sin_ganador(
                [*self.sin_adjudicar_por_lic.get(lic_id, []), *parsed.sin_adjudicar],
                adjudicaciones,
            )
        elif _sigue_en_marcha(parsed.licitacion):
            reabiertos = {lote.numero for lote in parsed.lotes}
            self.reabiertos.setdefault(lic_id, set()).update(reabiertos)
            self.sin_adjudicar_por_lic[lic_id] = [
                r
                for r in self.sin_adjudicar_por_lic.get(lic_id, [])
                if not (mas_nueva and r.lote_numero in reabiertos)
            ]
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
        """El lote en trozos de ``tamano`` expedientes."""
        ids = list(self.lic_por_id)
        # Una por organismo: juntas serían tantas como filas leídas.
        adscripciones = list({a.clave: a for a in self.adscripciones}.values())
        for inicio in range(0, len(ids), tamano):
            trozo = ids[inicio : inicio + tamano]
            parte = _LoteDeIngesta(
                self.connector, self.result, advances_incrementally=self.advances_incrementally
            )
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
        cambiaría lo guardado sin que la fuente haya cambiado. Salvo el desierto: con un
        ganador en alguna de ellas, el que guardara la pasada diaria se borra.
        """
        repetidos = [i for i, n in self.filas_sin_lote.items() if n > 1]
        resultados.reemplazar_de_expedientes({i: [] for i in repetidos if self.adj_por_lic.get(i)})
        self.result.repetidos += self._apartar("relectura_repetidos", repetidos)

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

    def _flush_once(self) -> tuple[int, int]:
        """Un intento de escribir el lote: ``(adjudicaciones, fallidas)``."""
        source_id = self.source_id
        if getattr(self.connector, "conserva_version_mas_nueva", False):
            self._quitar_las_ya_superadas()
        if getattr(self.connector, "solo_existentes", False):
            self._quitar_las_ausentes()
        if not self.advances_incrementally and getattr(
            self.connector, "repite_filas_sin_lote", False
        ):
            self._quitar_las_repetidas()
        for filas in self.filas_de_lote.values():
            _vaciar_plazo_discrepante(filas)
        if self.segun_lote:
            self._elegir_entre_filas_de_lote()
        upsert_result = upsert_licitaciones_with_history(
            list(self.lic_por_id.values()), source=source_id
        )
        self.insertadas |= dict.fromkeys(upsert_result.inserted)
        self.modificadas |= dict.fromkeys(upsert_result.modified)
        n_adj = n_failed = 0
        relectura = _es_relectura(self.connector)
        # De PSCP llega una fila por lote, y no siempre las de todos el mismo día: se
        # sustituyen los leídos. shortcut: el lote que PSCP deja de publicar se queda hasta
        # la relectura siguiente, que las trae todas si no va filtrada por CPV; retirarlo
        # antes si eso se queda corto.
        parciales = (
            set()
            if relectura and not getattr(self.connector, "solo_cpv", ())
            else self.filas_de_lote.keys() & self.lotes_por_lic.keys()
        )
        # De ellos, los que dicen cómo acabaron: el que no dice nada conserva lo suyo.
        con_resultado = {
            i: {a.lote_numero_raw or "" for a in self.adj_por_lic.get(i, ())}
            | {r.lote_numero for r in self.sin_adjudicar_por_lic.get(i, ())}
            for i in parciales
        }
        lote_ids_por_lic: dict[str, dict[str, int]] = {}
        if self.lotes_por_lic:
            # Antes de persistir adjudicaciones: lote_id es un FK real a
            # lotes.id (autoincrement), así que hace falta el id que acaba de
            # asignar replace_lotes_batch para resolver lote_numero_raw en
            # cada Adjudicacion del mismo lote de escritura.
            lote_ids_por_lic = replace_lotes_batch(self.lotes_por_lic, parciales=parciales)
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
            n_adj, n_dropped, n_failed = replace_adjudicaciones_batch(
                self.adj_por_lic,
                run_id=None,
                fuente=source_id,
                a_la_cola=not relectura,
                lotes_leidos={
                    i: [id_ for lote, id_ in lote_ids_por_lic[i].items() if lote in lotes]
                    for i, lotes in con_resultado.items()
                },
            )
            if n_dropped:
                log.warning("adj_rows_dropped", dropped=n_dropped, persisted=n_adj)
            if relectura:
                n_failed += n_dropped
        if self.docs_por_lic:
            _persist_documentos(self.docs_por_lic, source_id=source_id)
        sin_lo_suyo = 0
        if self.modificaciones_por_lic:
            sin_lo_suyo += _persistir_por_expediente(
                "modificaciones",
                self.modificaciones_por_lic,
                modificaciones.reemplazar_de_expedientes,
                source_id=source_id,
            )
        if self.sin_adjudicar_por_lic:
            sin_lo_suyo += _persistir_por_expediente(
                "sin_adjudicar",
                self.sin_adjudicar_por_lic,
                partial(
                    resultados.reemplazar_de_expedientes,
                    lotes_leidos={
                        i: lotes | self.reabiertos.get(i, set())
                        for i, lotes in con_resultado.items()
                    },
                    faltan_lotes=getattr(self.connector, "con_lotes_descartados", ()),
                ),
                source_id=source_id,
            )
        if self.adscripciones:
            _persistir_adscripciones(self.adscripciones, source_id=source_id)
        return n_adj, n_failed + (sin_lo_suyo if relectura else 0)

    def _escribir(self) -> tuple[int, int]:
        """:meth:`_flush_once`, repetido ante contención transitoria de Postgres.

        Reintenta el lote completo (no solo el paso que falló): tanto el upsert de
        licitaciones como el replace de adjudicaciones son idempotentes, así que
        repetirlos contra el mismo batch es seguro.
        """
        attempt = 1
        while True:
            try:
                return self._flush_once()
            except Exception as e:
                if attempt >= _FLUSH_MAX_ATTEMPTS or not _is_retryable_db_error(e):
                    raise
                wait_s = _FLUSH_RETRY_BASE_S * attempt
                log.warning(
                    "connector_flush_retry",
                    source=self.source_id,
                    attempt=attempt,
                    wait_s=wait_s,
                    error=str(e),
                )
                time.sleep(wait_s)
                attempt += 1

    def _escribir_uno_a_uno(self, error: Exception, avisos: int) -> tuple[int, int]:
        """El lote aviso por aviso: los sanos se guardan y los que la base rechaza se apartan.

        ``avisos`` son los que traía, con los que se sacaron por no tocar escribirlos. Si
        se rechazan todos, no es cosa del aviso (:func:`_es_cosa_del_aviso`) y la pasada
        no ha guardado ninguno, relanza ``error``: darlos por leídos avanzaría el cursor y
        no volverían a pedirse.
        """
        log.warning(
            "connector_flush_uno_a_uno", source=self.source_id, avisos=avisos, error=str(error)
        )
        # Son del lote, no de un aviso: no se van con el que se aparte.
        adscripciones, self.adscripciones = self.adscripciones, []
        rechazados: dict[str, Exception] = {}
        n_adj = n_failed = 0
        for parte in self.partes(1):
            aviso = next(iter(parte.lic_por_id))
            try:
                adjudicaciones, fallidas = parte._escribir()
                n_adj += adjudicaciones
                n_failed += fallidas
            except ERRORES_DEL_DATO as e:
                rechazados[aviso] = e
            self.insertadas |= parte.insertadas
            self.modificadas |= parte.modificadas
        ninguno = len(rechazados) == avisos and not self.result.guardados
        if ninguno and not _es_cosa_del_aviso(list(rechazados.values())):
            raise error
        self.result.guardados += avisos - len(rechazados)
        for aviso, rechazo in rechazados.items():
            _contar_error("aviso_rechazado")
            _apartar_aviso(self.connector, rechazo, scope="licitacion", ref=aviso)
        if adscripciones:
            _persistir_adscripciones(adscripciones, source_id=self.source_id)
        return n_adj, n_failed + len(rechazados)

    def flush(self) -> None:
        """Escribe el lote pendiente, vuelca sus cifras en ``result`` y lo vacía.

        Un aviso cuyo contenido rechaza la base no se lleva a los demás: el lote se
        repite uno a uno. Se propaga, y el cursor no se mueve, un fallo de la base o un
        lote de dos o más del que no entra nada si la pasada tampoco había guardado otros:
        con alguno guardado, la base y la fuente funcionan.
        """
        if not self.lic_por_id:
            return
        source_id = self.source_id
        result = self.result
        avisos = len(self)
        try:
            n_adj, n_failed = self._escribir()
            result.guardados += avisos
        except ERRORES_DEL_DATO as e:
            if avisos < 2 and not result.guardados and not _es_cosa_del_aviso([e]):
                raise
            n_adj, n_failed = self._escribir_uno_a_uno(e, avisos)
        result.nuevas += len(self.insertadas)
        result.actualizadas += len(self.modificadas)
        result.inserted_ids.extend(self.insertadas)
        result.modified_ids.extend(self.modificadas)
        result.adjudicaciones += n_adj
        result.errores += n_failed
        for nombre in self._POR_EXPEDIENTE:
            getattr(self, nombre).clear()
        self.insertadas.clear()
        self.modificadas.clear()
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
            _marcar_lotes_que_faltan(self.connector)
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
    que falla al parsear, o que la base rechaza por su contenido, va a la DLQ y
    no interrumpe el resto (:meth:`_LoteDeIngesta.flush`). En un conector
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
                _apartar_aviso(connector, e, scope="parse", ref=_ref_de_aviso(connector, raw))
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
    rechazadas = _modificaciones_sin_licitacion(connector, result.guardados)
    result.modificaciones_perdidas = rechazadas is None
    result.errores += rechazadas or 0
    _marcar_lotes_que_faltan(connector)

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


def errores_de_pasada(resultado: object) -> int:
    """Errores que declara una pasada; ``None`` es fuente apagada o sin trabajo.

    El histórico de agregadas, que suma varias pasadas, devuelve un dict.
    """
    if isinstance(resultado, dict):
        return int(resultado.get("errores") or 0)
    return int(getattr(resultado, "errores", 0) or 0)


def correr_cli(pasada: Callable[[], object]) -> int:
    """La pasada de un CLI: abre la BD, la corre, la cierra y da el código de salida.

    El resumen no se imprime: ya lo deja la pasada en el log. Abrir y cerrar va
    aquí y no en ``ejecutar()`` de cada conector: el worker comparte el pool con
    la cola, y ``close_pool()`` se la llevaría por delante.
    """
    from db.database import close_pool, init_db

    init_db()
    try:
        resultado = pasada()
    finally:
        close_pool()
    return 1 if errores_de_pasada(resultado) else 0
