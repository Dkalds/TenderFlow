"""Servicio de licitaciones — acceso de lectura para API y jobs.

Centraliza la lógica de carga, filtrado y paginación de licitaciones,
delegando en ``db/repositories/licitaciones.py`` para queries SQL. Las
analíticas ya NO pasan por aquí: agregan en Postgres vía
``db/repositories/aggregates/`` (ADR-023) — los loaders full-table
(``load_stats_base_df``/``load_dataframe`` y sus cachés) se retiraron al
migrar el último consumidor, junto con el cortacircuitos de Render que los
bloqueaba.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence
from typing import Any

from pydantic import TypeAdapter

from db.repositories.licitaciones import DriftRow, LicitacionRepository, RecienteRow
from observability.histograms import timed_query
from services.investigador.consulta import Filtro
from services.precalculo import Precalculo
from shared.dto import FiltrosLicitacion

_repo = LicitacionRepository()

#: Cuántas licitaciones recorre el listado sin filtros, contadas en la ingesta.
TOTAL_LISTADO = Precalculo("ls_total", TypeAdapter(int), _repo.count_cursor)


def total_del_listado(filtros: FiltrosLicitacion) -> int:
    """El total de ``GET /licitaciones/cursor`` con esos filtros."""
    if filtros == FiltrosLicitacion():
        return TOTAL_LISTADO.obtener()
    return _repo.count_cursor(filtros)


def get_licitacion_detail(id_externo: str) -> dict[str, Any] | None:
    """Las columnas de la ficha de una licitación por ID (``get_by_id``)."""
    with timed_query("svc_get_licitacion_detail"):
        return _repo.get_by_id(id_externo)


# ── Búsqueda avanzada (POST /licitaciones/search) ────────────────────────


#: Búsqueda con criterios complejos (multi-CCAA, rangos de importe...) de
#: POST ``/licitaciones/search`` y de la tool MCP ``buscar_licitaciones``.
search_advanced = timed_query("svc_search_advanced")(_repo.search_advanced)

#: Filas de la exportación (CSV, Excel y PDF).
fetch_for_pdf = _repo.fetch_for_pdf


# ── Carga para drift detection ───────────────────────────────────────────


def load_drift_window(days: int, offset_days: int = 0) -> list[DriftRow]:
    """Carga licitaciones de un rango de días para drift detection."""
    from datetime import UTC, datetime, timedelta

    cutoff = (datetime.now(UTC) - timedelta(days=offset_days + days)).isoformat()[:10]
    end = (datetime.now(UTC) - timedelta(days=offset_days)).isoformat()[:10]
    return _repo.load_drift_window(cutoff, end)


def fetch_recent(since_iso: str, limit: int = 20) -> list[RecienteRow]:
    """Licitaciones publicadas/actualizadas desde ``since_iso`` (para SSE stream)."""
    return _repo.fetch_recent(
        since_extraccion=since_iso,
        since_actualizacion=since_iso,
        limit=limit,
    )


def search_for_ask(
    question: str,
    top_k: int,
    ccaa: str | Sequence[str] | None = None,
    tecnologia: str | Sequence[str] | None = None,
    fecha_desde: str | None = None,
    fecha_hasta: str | None = None,
    interpretar: bool = True,
    *,
    omitir: Collection[Filtro] = (),
    semantica: bool = False,
) -> list[dict[str, Any]]:
    """Los expedientes de contexto de una pregunta de ``/ask`` sobre el corpus.

    Responde la búsqueda del Investigador (:func:`services.investigador.busqueda.buscar`),
    la misma que pinta la lista de ``/search/semantic``: el asistente se apoya
    en los expedientes que la pantalla enseña, con los filtros que diga la
    propia pregunta. ``semantica`` es la flag ``busqueda_semantica`` de quien
    pregunta (:func:`services.investigador.busqueda.semantica_activa`): con
    ella, la lista del texto se completa con lo que se parece por significado,
    igual que en la pantalla.

    Hasta 2026-11 había un segundo camino: con ``RAG_HYBRID_ENABLED`` la fusión
    **sustituía** al texto —sin los filtros de la frase— y, si el texto fallaba,
    respondía la tsquery estricta con un ``LIKE`` sin orden. Una flag para la
    lista y otra para el asistente dejaban que se contradijeran.

    Un fallo de la base se propaga: ``/ask`` lo distingue de «no hay
    expedientes que respondan» (``api.routes._ask_contexto._RecuperacionFallida``).
    """
    from services.investigador.busqueda import buscar, documentos_de_contexto, preparar

    consulta, ambito = preparar(
        question,
        ccaa=_lista(ccaa),
        tecnologia=_lista(tecnologia),
        fecha_desde=fecha_desde,
        fecha_hasta=fecha_hasta,
        interpretar_filtros=interpretar,
        omitir=omitir,
    )
    resultado = buscar(consulta, ambito, top_k, semantica=semantica)
    return documentos_de_contexto(resultado.hits, consulta)


def _lista(valor: str | Sequence[str] | None) -> list[str]:
    """Un filtro multi-valor como lista, llegue como CSV, lista o ``None``."""
    if valor is None:
        return []
    if isinstance(valor, str):
        return [v.strip() for v in valor.split(",") if v.strip()]
    return [v for v in valor if v]
