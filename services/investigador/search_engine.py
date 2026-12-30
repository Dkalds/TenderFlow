"""Piezas compartidas de la búsqueda: la fusión RRF y la noción de palabra relevante.

- ``hybrid_search``: fusión Reciprocal Rank Fusion de la lista de texto completo
  y la de similitud vectorial sobre ``documento_chunks`` (pgvector), con el peso
  relativo de ambas gobernado por ``alpha``. La consume
  :func:`services.investigador.busqueda.buscar`, que con ella completa la
  lista del motor de texto.
- ``FTS5_STOPWORDS``: qué no cuenta como palabra relevante. Se define en
  :mod:`shared.palabras_clave` (la usa también la persistencia) y se reexporta
  aquí.

FAISS se eliminó en la Fase 3 del plan de reducción de superficie
(2026-07-04). El camino FTS → LIKE de ``rag_query`` (con ``escape_fts5``,
``fts5_search``, ``like_search`` y ``fetch_docs``) se retiró el 2026-10-17: la
búsqueda del Investigador y ``/ask`` responden con el motor de
:mod:`services.investigador.busqueda` desde 2026-10-09 y no le quedaban
llamantes.
"""

from __future__ import annotations

from collections.abc import Mapping
from functools import lru_cache
from typing import Any

from observability.logging import get_logger
from shared.palabras_clave import FTS5_STOPWORDS as FTS5_STOPWORDS

log = get_logger(__name__)


@lru_cache(maxsize=256)
def codificar_consulta(texto: str) -> tuple[float, ...]:
    """El vector de una consulta. Se recuerda para codificar una sola vez.

    ``/ask`` la llama antes en el pool de ML y hace el resto en el de la base:
    codificar es lo único de la fusión que ocupa CPU. La misma frase en la
    lista y en el asistente tampoco se codifica dos veces.
    """
    from services.embeddings import encode_texts

    return tuple(encode_texts([texto])[0].tolist())


def hybrid_search(
    question: str,
    top_k: int,
    *,
    alpha: float | None = None,
    filtros: Mapping[str, Any] | None = None,
    raise_on_error: bool = False,
) -> list[dict[str, Any]]:
    """Fusión RRF (FTS + pgvector) para una consulta, o ``[]`` si no aplica.

    Devuelve licitaciones (las columnas del anuncio, más ``tecnologia``,
    ``rrf_score`` y ``chunks``) ya ordenadas por la fusión.

    ``[]`` significa «este camino no está disponible o no encontró nada» y el
    llamador debe degradar a FTS: no hay modelo de embeddings instalado
    (extra ``[ml]``), no hay un solo chunk embebido en la BD, la consulta no
    se pudo codificar, o el SQL falló (``hybrid_search_docs`` es fail-open).
    Las dos comprobaciones previas —modelo y corpus— son lo que permite al
    llamador etiquetar la fuente por el camino REALMENTE ejecutado en vez de
    por configuración.

    ``filtros`` son los del ámbito, en la forma de ``hybrid_search_docs``
    (``services.investigador.busqueda.filtros_de_fusion``): acotan las dos
    listas antes de fusionar. Hasta 2026-10 la ruta filtraba después, contra un
    conjunto de ids con tope, y un ámbito ancho perdía resultados.

    Quién la pide lo decide la flag ``busqueda_semantica``
    (:func:`services.investigador.busqueda.semantica_activa`), la misma para la
    lista del Investigador y para ``/ask``; aquí la única pregunta es si hay
    embeddings con los que fusionar.
    """
    from services.embeddings import embeddings_available

    if not embeddings_available():
        return []

    from db.search_backend import document_embeddings_available, hybrid_search_docs

    if not document_embeddings_available():
        return []

    try:
        query_embedding = list(codificar_consulta(question))
    except Exception as e:
        log.warning("hybrid_search.embed_failed", error=str(e))
        if raise_on_error:
            raise
        return []

    try:
        docs = hybrid_search_docs(
            question,
            query_embedding,
            limit=top_k,
            candidate_k=max(top_k, 50),
            alpha=alpha,
            **(filtros or {}),
        )
    except Exception as e:
        log.warning("hybrid_search.query_failed", error=str(e))
        if raise_on_error:
            raise
        return []
    return docs
