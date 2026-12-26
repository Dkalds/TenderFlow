"""Data quality analytics — completeness metrics, scrape freshness.

Agrega en Postgres vía :class:`AggregateRepository` (ADR-023). Además de
retirar la carga full-table (bloqueada en Render), esto CIERRA el ítem del
backlog «quality.py ya no detecta fechas legacy malformadas»: el check ISO
opera en SQL sobre el string crudo de ``fecha_publicacion``, que el camino
pandas perdía al convertir la columna a ``Timestamp``.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pandas as pd
from pydantic import BaseModel, Field, TypeAdapter

from db.repositories import adjudicaciones as repo_adjudicaciones
from db.repositories.aggregates import AggregateRepository
from db.repositories.aggregates.calidad_forecast import CompletitudGlobal, CompletitudMesFila
from observability.logging import get_logger
from services.precalculo import Precalculo
from shared.procedimientos import Familia, no_catalogados

log = get_logger(__name__)

_repo = AggregateRepository()

# Lo que recorre ``licitaciones`` entera y solo cambia con la ingesta, medido en
# producción el 2026-12-25: 5,7 s la pantalla en frío. El resto —colas de
# revisión, DLQ, reportes, documentos— cambia sin ingesta y se lee en vivo.
_COMPLETITUD = Precalculo(
    "q_completitud", TypeAdapter(CompletitudGlobal), lambda: _repo.quality_completitud()
)
_CODELIST = Precalculo(
    "q_codelist", TypeAdapter(dict[str, dict[str, int]]), lambda: _repo.codigos_codelist()
)
_ADJ_POR_FUENTE = Precalculo(
    "q_adj_fuente",
    TypeAdapter(list[repo_adjudicaciones.CompletitudFuenteRow]),
    lambda: repo_adjudicaciones.completitud_por_fuente(),
)
_COMPLETITUD_MENSUAL = Precalculo(
    "q_completitud_mensual",
    TypeAdapter(list[CompletitudMesFila]),
    lambda: _repo.quality_completitud_mensual(desde_iso=inicio_ventana_tendencia()),
)
PRECALCULOS_CALIDAD = (_COMPLETITUD, _CODELIST, _ADJ_POR_FUENTE, _COMPLETITUD_MENSUAL)


# ---------------------------------------------------------------------------
# DTOs
# ---------------------------------------------------------------------------


class ColumnCompleteness(BaseModel):
    """Completeness for a single column."""

    columna: str
    pct: float


class DocumentoFormatoCobertura(BaseModel):
    """Cuántos adjuntos hay de cada formato y cuántos se supieron leer (S8.2).

    Sin este desglose, «los pliegos en DOCX no se leen» era una anécdota: el
    ``status`` mezclaba en ``error`` los formatos no soportados con los PDF
    corruptos y las descargas caducadas. ``unsupported`` (``v103``) los separa
    y esto los publica, así que la decisión de añadir un formato se toma sobre
    el número de expedientes que desbloquea.
    """

    content_type: str | None = None
    total: int = 0
    extracted: int = 0
    unsupported: int = 0
    #: PDF escaneado sin capa de texto que el OCR no leyó (``v161``): cobertura
    #: de OCR pendiente, no un fallo de descarga.
    sin_texto: int = 0
    error: int = 0
    pendientes: int = 0


class CodigoNoCatalogado(BaseModel):
    """Un código de lista controlada que el catálogo no sabe traducir.

    Lleva el ``n`` porque el trabajo que abre depende de él: un código con tres
    expedientes espera; uno con cuarenta mil es una etiqueta que falta en la
    pantalla de mucha gente.
    """

    familia: str = Field(description="procedimiento | tramitacion | tipo_contrato")
    codigo: str
    n: int


class AdjudicacionesPorFuente(BaseModel):
    """Cobertura de los campos de adjudicación en UNA fuente de ingesta (C4.7).

    Existe porque promediar estas cifras entre fuentes miente: medido contra
    producción el 2026-09-06, PLACSP trae el 100 % de `n_ofertas_recibidas` y
    PSCP el 37 %, y ni PSCP ni TED traen **nada** de rango de oferta ni de PYME.
    Un «57 % de cobertura de PYME» global es la media de un 57 % real y de dos
    ceros, y no describe a ninguna de las tres.
    """

    fuente: str
    filas: int
    pct_n_ofertas: float
    pct_oferta_minima: float
    pct_oferta_maxima: float
    pct_es_pyme: float


class CompletitudMes(BaseModel):
    """Completitud de la cohorte de expedientes publicados en un mes."""

    mes: str = Field(description="YYYY-MM (mes de publicación)")
    total: int
    pct_cpv: float
    pct_importe: float
    pct_organo: float
    pct_fecha_limite: float


class QualityResult(BaseModel):
    """Data quality metrics."""

    total_records: int = 0
    pct_cpv: float = 0.0
    pct_importe: float = 0.0
    pct_fecha: float = 0.0
    pct_titulo: float = 0.0
    last_scrape_hours_ago: float | None = None
    dlq_count: int = 0
    completitud_columnas: list[ColumnCompleteness] = Field(default_factory=list)
    # `None` = NO MEDIDO, y la tarjeta se abstiene. Ni `nif` ni `modulo_sap` son
    # columnas de `licitaciones`: el camino pandas caía en el guard
    # `if col in df.columns` y la migración a SQL congeló ese resultado como el
    # literal 0.0. En la pantalla que existe para acreditar la calidad del dato,
    # publicar un 0,0 % medido de una cobertura que nadie mide es peor que no
    # publicar nada — y el 0.0 pasaba la guarda `!= null` del frontend.
    cobertura_nif: float | None = None
    cobertura_modulo_sap: float | None = None
    # Consistencia de FORMATO de fecha (no completitud): de las fechas de
    # publicación presentes, % en ISO-8601 y nº con formato inválido (DD/MM/YYYY…).
    pct_fecha_iso: float = 0.0
    fechas_no_iso: int = 0
    # Cobertura de tenencia por organización (v64) sobre las 7 tablas
    # user-scoped que la soportan. Métrica de cuándo se puede retirar el
    # scope legacy sin organización (ver docs/IMPROVEMENT_BACKLOG.md).
    pct_organization_scoped: float = 100.0
    filas_sin_organizacion: int = 0
    # ── Documentos (S8) ────────────────────────────────────────────────
    documentos_por_formato: list[DocumentoFormatoCobertura] = Field(default_factory=list)
    # Ocupación del almacén de binarios (``shared/object_store.py``). `None` =
    # NO MEDIDO —no hay almacén configurado, o listarlo falló—, con el mismo
    # criterio que `cobertura_nif`: publicar un 0 medido de algo que nadie mide
    # se lee como «el bucket está vacío», que es otra afirmación.
    blob_store_objetos: int | None = None
    blob_store_bytes: int | None = None
    # Campo ADITIVO (F1.7). Un código CODICE sin entrada en el catálogo se
    # pinta tal cual con el aviso «código no catalogado»; esta lista es lo que
    # convierte ese aviso disperso por la consola en una cifra que alguien
    # puede cerrar. Vacía = todo el corpus tiene etiqueta.
    codigos_no_catalogados: list[CodigoNoCatalogado] = Field(default_factory=list)
    # Campo ADITIVO (F6.2). `{tipo: n}` de lo que los usuarios han reportado
    # como incorrecto. Es la otra mitad de esta pantalla: las demás métricas
    # dicen lo que la máquina sabe que falta; esta, lo que una persona ha visto
    # mal.
    reportes_por_tipo: dict[str, int] = Field(default_factory=dict)
    # C4.7 — completitud de adjudicaciones POR FUENTE. Lista vacía = no medido
    # (la consulta falló o no hay adjudicaciones), no «todo a cero»: la misma
    # regla que `cobertura_nif` unas líneas más arriba.
    adjudicaciones_por_fuente: list[AdjudicacionesPorFuente] = Field(default_factory=list)
    # Maestro de órganos (ADR-032 §C): % de expedientes de los últimos 90 días
    # con `organo_id` resuelto y tamaño de la cola de revisión humana. `None` =
    # NO MEDIDO (la consulta falló), misma regla que `cobertura_nif`.
    organos_cobertura_pct: float | None = None
    organos_revision_pendiente: int | None = None
    # Cola de duplicados por revisar (ADR-026): pares `pending` que el detector
    # no pudo confirmar. Se esconden de los listados pero cuentan en las
    # métricas hasta que alguien decide; la cola se trabaja en
    # `/admin/revision/duplicados`. `None` = NO MEDIDO, misma regla que arriba.
    duplicados_pendientes: int | None = None
    # RFC ux-calidad-datos #3 — tendencia de completitud por mes de
    # PUBLICACIÓN, últimos `MESES_TENDENCIA` meses. Cada punto es la cohorte de
    # ese mes medida hoy, no un snapshot histórico (no hay tabla de
    # histórico): sirve para ver si los expedientes de un mes llegan peor que
    # los de los anteriores. Lista vacía = no medido o sin datos.
    tendencia_completitud: list[CompletitudMes] = Field(default_factory=list)


#: Meses de la tendencia de completitud (incluido el mes en curso).
MESES_TENDENCIA = 12


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _last_scrape_hours() -> float | None:
    """Get hours since last extraction run, if available."""
    try:
        from services.extraction_runs import load_runs

        runs = load_runs(limit=1)
        if not runs:
            return None
        last = runs[0]
        ended = last.get("ended_at") or last.get("started_at")
        if not ended:
            return None
        if isinstance(ended, str):
            ts = pd.to_datetime(ended, utc=True)
        else:
            ts = pd.Timestamp(ended, tz="UTC")
        delta = datetime.now(UTC) - ts.to_pydatetime()
        return round(delta.total_seconds() / 3600, 2)
    except Exception:
        log.debug("quality_last_scrape_unavailable")
        return None


def _dlq_count() -> int:
    """Número real de fallos abiertos en la DLQ (best-effort).

    Antes era un stub que devolvía 0: el panel mostraba siempre 0 fallos aunque
    la cola tuviera registros perdidos. Ahora consulta ``failed_extractions``.
    """
    try:
        from db.dlq import count_unresolved

        return count_unresolved()
    except Exception:
        log.debug("quality_dlq_count_unavailable")
        return 0


def _organization_scope_coverage() -> tuple[float, int]:
    """(% de filas con organization_id, nº sin organization_id) en las 7
    tablas escopadas por v64. Independiente de ``licitaciones``."""
    try:
        from db.repositories.organizations import OrganizationRepository

        coverage = OrganizationRepository().scope_coverage()
        total = coverage["total"]
        sin_organizacion = coverage["sin_organizacion"]
        pct = 100.0 if total == 0 else (total - sin_organizacion) / total * 100
        return pct, sin_organizacion
    except Exception:
        log.debug("quality_organization_scope_unavailable")
        return 100.0, 0


def _codigos_no_catalogados() -> list[CodigoNoCatalogado]:
    """Códigos de lista controlada presentes en la tabla y sin etiqueta.

    Best-effort como sus vecinas: la vista de calidad no puede caerse entera
    porque una de sus doce métricas falle. Una consulta caída deja la lista
    vacía, que es lo mismo que «no se detectó ninguno» — aceptable aquí, donde
    el hallazgo es la excepción y no el caso normal, y donde el log deja
    rastro.
    """
    try:
        por_familia = _CODELIST.obtener()
    except Exception:
        log.debug("quality_codelist_unavailable")
        return []

    hallazgos: list[CodigoNoCatalogado] = []
    # Se itera el literal y no las claves del repositorio: así la familia entra
    # tipada en `no_catalogados` y una columna nueva allí no se cuela aquí sin
    # catálogo que la juzgue.
    familias: tuple[Familia, ...] = ("procedimiento", "tramitacion", "tipo_contrato")
    for familia in familias:
        conteos = por_familia.get(familia, {})
        hallazgos.extend(
            CodigoNoCatalogado(familia=familia, codigo=codigo, n=conteos[codigo])
            for codigo in no_catalogados(familia, list(conteos))
        )
    # Por impacto: el código que más expedientes afecta es el que hay que
    # catalogar primero.
    hallazgos.sort(key=lambda h: (-h.n, h.familia, h.codigo))
    return hallazgos


# ---------------------------------------------------------------------------
# Public API
# ---------------------------------------------------------------------------


def _documentos_por_formato() -> list[DocumentoFormatoCobertura]:
    """Desglose de adjuntos por content-type (best-effort).

    Best-effort como ``_dlq_count``: la pantalla de calidad no puede caerse
    entera porque el desglose de un bloque no esté disponible. Una lista vacía
    significa «no hay documentos o no se pudo consultar», y el frontend ya
    distingue una lista vacía de una métrica ausente.
    """
    try:
        from db.repositories.documentos import DocumentosRepository

        return [
            DocumentoFormatoCobertura.model_validate(fila)
            for fila in DocumentosRepository().formato_counts()
        ]
    except Exception:
        log.debug("quality_documentos_por_formato_unavailable")
        return []


def _blob_store_ocupacion() -> tuple[int | None, int | None]:
    """(objetos, bytes) del almacén de binarios, o ``(None, None)`` si no se mide."""
    try:
        from shared.object_store import store_stats

        stats = store_stats()
    except Exception:
        log.debug("quality_blob_store_unavailable")
        return None, None
    if stats is None:
        return None, None
    return stats.objetos, stats.bytes


def _reportes_por_tipo() -> dict[str, int]:
    """Reportes de dato recibidos, por tipo. Best-effort como sus vecinas."""
    try:
        from db.repositories.feedback import FeedbackRepository
        from services.reportes_dato import PREFIJO_SOURCE

        return FeedbackRepository().reportes_abiertos_por_tipo(prefijo=PREFIJO_SOURCE)
    except Exception:
        log.debug("quality_reportes_unavailable")
        return {}


def _organos_cobertura() -> tuple[float | None, int | None]:
    """(% con `organo_id` en 90 días, cola de revisión). Best-effort como sus vecinas."""
    try:
        from datetime import UTC, datetime, timedelta

        from db.repositories import organos as repo_organos

        desde = (datetime.now(UTC) - timedelta(days=90)).date().isoformat()
        cobertura = repo_organos.cobertura(desde=desde)
        total = cobertura["total"]
        pct = None if total == 0 else round(100.0 * cobertura["resueltos"] / total, 1)
        return pct, repo_organos.revision_pendiente_count()
    except Exception:
        log.debug("quality_organos_unavailable")
        return None, None


def _duplicados_pendientes() -> int | None:
    """Pares de duplicados sin revisar. Best-effort como sus vecinas."""
    try:
        from db.repositories import dedupe as repo_dedupe

        return repo_dedupe.pendientes_count()
    except Exception:
        log.debug("quality_duplicados_unavailable")
        return None


def _adjudicaciones_por_fuente() -> list[AdjudicacionesPorFuente]:
    """Cobertura por fuente, tolerante a fallo.

    Un error aquí no puede tumbar la pantalla entera de calidad del dato: se
    devuelve la lista vacía y el resto de métricas se sirve igual, que es el
    mismo criterio que `_dlq_count`.
    """
    try:
        filas = _ADJ_POR_FUENTE.obtener()
    except Exception:
        log.warning("analytics_quality_adjudicaciones_por_fuente_fallo", exc_info=True)
        return []

    salida: list[AdjudicacionesPorFuente] = []
    for fila in filas:
        n = int(fila.get("filas") or 0)
        if n <= 0:
            continue

        def _pct(con_dato: int, total: int = n) -> float:
            return round(100.0 * int(con_dato or 0) / total, 1)

        salida.append(
            AdjudicacionesPorFuente(
                fuente=str(fila.get("fuente") or "(sin fuente)"),
                filas=n,
                pct_n_ofertas=_pct(fila.get("con_n_ofertas", 0)),
                pct_oferta_minima=_pct(fila.get("con_oferta_minima", 0)),
                pct_oferta_maxima=_pct(fila.get("con_oferta_maxima", 0)),
                pct_es_pyme=_pct(fila.get("con_es_pyme", 0)),
            )
        )
    return salida


def inicio_ventana_tendencia(hoy: datetime | None = None, meses: int = MESES_TENDENCIA) -> str:
    """Día 1 del mes que abre una ventana de ``meses`` meses terminada en el actual."""
    hoy = hoy or datetime.now(UTC)
    indice = hoy.year * 12 + (hoy.month - 1) - (meses - 1)
    return f"{indice // 12:04d}-{indice % 12 + 1:02d}-01"


def _tendencia_completitud(hoy: datetime | None = None) -> list[CompletitudMes]:
    """Serie mensual de completitud (best-effort, como sus vecinas)."""
    desde = inicio_ventana_tendencia(hoy)
    try:
        leido = _COMPLETITUD_MENSUAL.leer()
        # Lo calculado antes de cambiar de mes mide la ventana anterior.
        if leido and inicio_ventana_tendencia(datetime.fromisoformat(leido[0])) == desde:
            filas = leido[1]
        else:
            filas = _repo.quality_completitud_mensual(desde_iso=desde)
    except Exception:
        log.debug("quality_tendencia_unavailable")
        return []

    serie: list[CompletitudMes] = []
    for fila in filas:
        total = int(fila.get("total") or 0)
        if total <= 0:
            continue

        def _pct(con_valor: int, n: int = total) -> float:
            return round(100.0 * int(con_valor or 0) / n, 1)

        serie.append(
            CompletitudMes(
                mes=str(fila["mes"]),
                total=total,
                pct_cpv=_pct(fila.get("con_cpv", 0)),
                pct_importe=_pct(fila.get("con_importe", 0)),
                pct_organo=_pct(fila.get("con_organo", 0)),
                pct_fecha_limite=_pct(fila.get("con_fecha_limite", 0)),
            )
        )
    return serie


def get_quality() -> QualityResult:
    """Compute data quality metrics (agregación SQL, ADR-023)."""
    log.info("analytics_quality_start")
    stats = _COMPLETITUD.obtener()
    pct_organization_scoped, filas_sin_organizacion = _organization_scope_coverage()
    documentos_por_formato = _documentos_por_formato()
    blob_objetos, blob_bytes = _blob_store_ocupacion()
    # Se resuelven una sola vez y no una por rama: las dos ramas las publican,
    # y cada una de estas dos llamadas es una consulta.
    codigos_no_catalogados = _codigos_no_catalogados()
    reportes_por_tipo = _reportes_por_tipo()
    organos_cobertura_pct, organos_revision_pendiente = _organos_cobertura()
    duplicados_pendientes = _duplicados_pendientes()

    total = stats["total"]
    if total == 0:
        log.info("analytics_quality_done", total=0)
        return QualityResult(
            dlq_count=_dlq_count(),
            pct_organization_scoped=pct_organization_scoped,
            filas_sin_organizacion=filas_sin_organizacion,
            documentos_por_formato=documentos_por_formato,
            blob_store_objetos=blob_objetos,
            blob_store_bytes=blob_bytes,
            codigos_no_catalogados=codigos_no_catalogados,
            reportes_por_tipo=reportes_por_tipo,
            organos_cobertura_pct=organos_cobertura_pct,
            organos_revision_pendiente=organos_revision_pendiente,
            duplicados_pendientes=duplicados_pendientes,
        )

    cols: dict[str, int] = stats["cols"]

    def _pct(n: int) -> float:
        return float(n / total * 100)

    fechas_presentes = cols.get("fecha_publicacion", 0)
    fecha_iso = stats["fecha_iso"]
    pct_fecha_iso = float(fecha_iso / fechas_presentes * 100) if fechas_presentes else 0.0

    completitud = [
        ColumnCompleteness(columna=col, pct=_pct(cols[col]))
        for col in (
            "id_externo",
            "titulo",
            "organo_contratacion",
        )
    ]
    completitud.append(ColumnCompleteness(columna="importe", pct=_pct(stats["importe"])))
    completitud.extend(
        ColumnCompleteness(columna=col, pct=_pct(cols[col]))
        for col in (
            "estado",
            "fecha_publicacion",
            "ccaa",
            "cpv",
            "url",
            "tecnologia",
            "tipo_contrato",
            "provincia",
        )
    )

    result = QualityResult(
        total_records=total,
        pct_cpv=_pct(cols.get("cpv", 0)),
        pct_importe=_pct(stats["importe"]),
        pct_fecha=_pct(fechas_presentes),
        pct_titulo=_pct(cols.get("titulo", 0)),
        pct_fecha_iso=pct_fecha_iso,
        fechas_no_iso=int(fechas_presentes - fecha_iso),
        last_scrape_hours_ago=_last_scrape_hours(),
        dlq_count=_dlq_count(),
        pct_organization_scoped=pct_organization_scoped,
        filas_sin_organizacion=filas_sin_organizacion,
        completitud_columnas=completitud,
        documentos_por_formato=documentos_por_formato,
        blob_store_objetos=blob_objetos,
        blob_store_bytes=blob_bytes,
        codigos_no_catalogados=codigos_no_catalogados,
        reportes_por_tipo=reportes_por_tipo,
        adjudicaciones_por_fuente=_adjudicaciones_por_fuente(),
        organos_cobertura_pct=organos_cobertura_pct,
        organos_revision_pendiente=organos_revision_pendiente,
        duplicados_pendientes=duplicados_pendientes,
        tendencia_completitud=_tendencia_completitud(),
        # cobertura_nif / cobertura_modulo_sap se quedan en su default `None`
        # (no medidas): ver la nota del DTO.
    )
    log.info("analytics_quality_done", total=result.total_records)
    return result
