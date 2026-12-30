"""Contexto de una licitación para el LLM (resumen y chat contextualizado).

Arma el contexto que ``/api/v1/ask`` (con ``id_externo``) y
``/api/v1/licitaciones/{id}/resumen`` inyectan como documento primario:
metadatos del anuncio + fragmentos de pliego seleccionados con presupuesto
de caracteres.

Se combinan coincidencias de texto (incluidos los documentos aún sin
trocear) y de significado. No se rellena una pregunta con texto arbitrario.
"""

from __future__ import annotations

from collections import Counter
from itertools import zip_longest
from typing import Any, TypedDict

from db.repositories.base import typed_rows
from db.repositories.documentos import ChunkPliego, DocumentoMeta, DocumentosRepository
from observability.logging import get_logger
from shared.palabras_clave import extract_keywords

log = get_logger(__name__)

MAX_PLIEGO_CONTEXT_CHARS = 12_000
MAX_SELECTED_CHUNKS = 8
MAX_CANDIDATE_CHUNKS = 120
_RANK_THRESHOLD = 0.25


class CoberturaDocumento(TypedDict):
    id_externo: str
    documento_id: int
    tipo: str
    filename: str | None
    status: str
    fragmentos: int
    vectores: int
    incluidos: int


class LicitacionContext(TypedDict):
    """Contexto completo de una licitación para consumo del LLM."""

    detail: dict[str, Any]
    documentos: list[DocumentoMeta]
    chunks: list[ChunkPliego]
    has_pliego_text: bool
    truncated: bool
    cobertura: list[CoberturaDocumento]


def _chunks_from_textos(
    repo: DocumentosRepository, licitacion_id: str, palabras: list[str]
) -> list[ChunkPliego]:
    """Fallback: chunkea al vuelo documentos extraídos que el job aún no procesó."""
    from services.rag.chunking import chunk_text

    out: list[ChunkPliego] = []
    for doc in repo.list_textos_by_licitacion(licitacion_id, sin_chunks=True, palabras=palabras):
        # Un trozo que cruza páginas atribuiría a la portada la cláusula de la segunda.
        paginas: list[tuple[str, int | None]] = [
            (doc["texto"][inicio:fin], pagina) for inicio, fin, pagina in doc.get("paginas", [])
        ] or [(doc["texto"], None)]
        partes = ((t, pagina) for contenido, pagina in paginas for t in chunk_text(contenido))
        for i, (texto, numero) in enumerate(partes):
            normalizado = texto.lower()
            if palabras and not any(p in normalizado for p in palabras):
                continue
            out.append(
                {
                    "documento_id": doc["id"],
                    "tipo": doc["tipo"],
                    "filename": doc["filename"],
                    "chunk_index": i,
                    "texto": texto,
                    "page_number": numero,
                }
            )
            if not palabras and i + 1 >= MAX_SELECTED_CHUNKS:
                break
    return out


def _select_chunks_pgvector(
    repo: DocumentosRepository,
    licitacion_id: str,
    question: str,
    *,
    max_chars: int,
    max_chunks: int,
    por_texto: list[ChunkPliego] | None = None,
) -> tuple[list[ChunkPliego], bool] | None:
    """Combina embeddings persistidos y texto. ``None`` = usar solo texto.

    Devuelve ``None`` (y no ``([], False)``) cuando el motor no está
    disponible, la query falla (p.ej. dimensión del vector distinta tras un
    cambio de modelo de embeddings) o no hay embeddings para la licitación:
    en todos esos casos el fallback en Python aún puede producir contexto.
    """
    from services.embeddings import embeddings_available, encode_texts

    if not embeddings_available():
        return None
    try:
        from config.settings import settings

        query_vec = encode_texts([question])[0]
        rows = repo.search_chunks_by_embedding(
            licitacion_id,
            [float(x) for x in query_vec],
            limit=max(max_chunks * 3, 24),
            # C5.7: la consulta se embebe con el modelo vigente, así que pide
            # los chunks de esa misma versión. El repositorio cae a las
            # anteriores cuando el expediente aún no se ha re-embebido — sin
            # esa caída, cambiar de modelo dejaría sin retrieval a todo el
            # corpus hasta terminar la migración.
            embedding_version=settings.EMBEDDING_VERSION,
        )
    except Exception:
        log.warning("rag_context.pgvector_failed", licitacion_id=licitacion_id, exc_info=True)
        return None
    if not rows:
        return None

    # No comparar puntuaciones de escalas distintas. Alternar y deduplicar
    # antes de aplicar el presupuesto común evita que una vía monopolice el lote.
    vectores: list[ChunkPliego] = [r for r in rows if r["score"] >= _RANK_THRESHOLD]
    unicos: dict[tuple[int, int], ChunkPliego] = {}
    for par in zip_longest(por_texto or [], vectores):
        for chunk in par:
            if chunk is not None:
                unicos.setdefault((chunk["documento_id"], chunk["chunk_index"]), chunk)
    selected, truncated = _select_chunks(
        list(unicos.values()), max_chars=max_chars, max_chunks=max_chunks
    )
    return selected, truncated or len(vectores) < len(rows)


def rank_by_question(question: str, candidates: list[ChunkPliego]) -> list[int]:
    """Índices de candidatos ordenados por relevancia; orden documental de relleno."""
    from services.embeddings import smart_match

    corpus = [str(c.get("texto") or "") for c in candidates]
    try:
        matches = smart_match(question, corpus, threshold=_RANK_THRESHOLD)
    except Exception:
        log.warning("rag_context.rank_failed", exc_info=True)
        matches = []
    ranked = [i for i, _score in matches]
    seen = set(ranked)
    return ranked + [i for i in range(len(candidates)) if i not in seen]


def _select_chunks(
    candidates: list[ChunkPliego],
    *,
    max_chars: int,
    max_chunks: int,
) -> tuple[list[ChunkPliego], bool]:
    """Selecciona chunks hasta agotar presupuesto. Devuelve (selección, truncado)."""
    usable = [c for c in candidates if str(c.get("texto") or "").strip()]
    if not usable:
        return [], False

    selected: list[ChunkPliego] = []
    used = 0
    for chunk in usable:
        size = len(str(chunk["texto"]))
        if len(selected) >= max_chunks:
            break
        if used + size > max_chars:
            continue
        selected.append(chunk)
        used += size

    selected.sort(key=lambda c: (c["documento_id"], c["chunk_index"]))
    return selected, len(selected) < len(usable)


def _por_texto(
    repo: DocumentosRepository, id_externo: str, question: str | None, sin_trocear: bool
) -> list[ChunkPliego]:
    palabras = extract_keywords(question) if question else []
    if question and not palabras:
        return []
    candidatos: list[ChunkPliego] = []
    if palabras:
        try:
            filas = repo.search_chunks_fts(
                " or ".join(palabras), licitacion_id=id_externo, limit=MAX_CANDIDATE_CHUNKS
            )
            candidatos = typed_rows(ChunkPliego, filas)
        except Exception:
            log.warning("rag_context.fts_failed", id_externo=id_externo, exc_info=True)
    if not candidatos:
        try:
            candidatos = repo.list_chunks_by_licitacion(
                id_externo, limit=MAX_CANDIDATE_CHUNKS, repartir=True
            )
            if question:
                from services.embeddings import smart_match

                matches = smart_match(
                    " ".join(palabras), [c["texto"] for c in candidatos], threshold=_RANK_THRESHOLD
                )
                candidatos = [candidatos[i] for i, _ in matches]
        except Exception:
            log.warning("rag_context.chunks_failed", id_externo=id_externo, exc_info=True)
            candidatos = []
    if sin_trocear:
        try:
            candidatos.extend(_chunks_from_textos(repo, id_externo, palabras))
        except Exception:
            log.warning("rag_context.textos_failed", id_externo=id_externo, exc_info=True)

    # A igual coincidencia, el primer fragmento de cada documento antes del
    # segundo de otro: un PCAP largo no debe ocultar un anexo aún sin índice.
    por_documento: Counter[int] = Counter()

    def posicion(chunk: ChunkPliego) -> tuple[int, int]:
        por_documento[chunk["documento_id"]] += 1
        normalizado = chunk["texto"].lower()
        return -sum(p in normalizado for p in palabras), por_documento[chunk["documento_id"]]

    candidatos.sort(key=posicion)
    return candidatos[:MAX_CANDIDATE_CHUNKS]


def build_licitacion_context(
    id_externo: str,
    question: str | None,
    *,
    max_chars: int = MAX_PLIEGO_CONTEXT_CHARS,
    max_chunks: int = MAX_SELECTED_CHUNKS,
) -> LicitacionContext | None:
    """Contexto de la licitación ``id_externo`` para el LLM.

    Args:
        id_externo: ID externo de la licitación.
        question: Pregunta del usuario — activa el ranking semántico de chunks.
            ``None`` (modo resumen) usa orden documental: los primeros chunks de
            cada pliego, que suelen contener objeto y criterios.
        max_chars: Presupuesto de caracteres para los chunks seleccionados.
        max_chunks: Máximo de chunks seleccionados.

    Returns:
        ``None`` si la licitación no existe; si existe, el contexto con
        ``has_pliego_text=False`` cuando no hay texto de pliegos disponible.
    """
    from services.licitaciones import get_licitacion_detail

    detail = get_licitacion_detail(id_externo)
    if detail is None:
        return None

    repo = DocumentosRepository()
    documentos: list[DocumentoMeta] = []
    try:
        documentos = repo.list_by_licitacion(id_externo, con_cobertura=True)
    except Exception:
        log.warning("rag_context.documentos_failed", id_externo=id_externo, exc_info=True)

    pliegos = [d for d in documentos if d["tipo"] != "acta"]
    sin_trocear = any(d["status"] == "extracted" and not d["fragmentos"] for d in pliegos)
    texto = _por_texto(repo, id_externo, question, sin_trocear or not documentos)
    via_pgvector = None
    if question:
        via_pgvector = _select_chunks_pgvector(
            repo, id_externo, question, max_chars=max_chars, max_chunks=max_chunks, por_texto=texto
        )
    selected, truncated = via_pgvector or _select_chunks(
        texto, max_chars=max_chars, max_chunks=max_chunks
    )
    incluidos = Counter(c["documento_id"] for c in selected)
    cobertura = [
        CoberturaDocumento(
            id_externo=id_externo,
            documento_id=d["id"],
            tipo=d["tipo"],
            filename=d["filename"],
            status=d["status"],
            fragmentos=d["fragmentos"],
            vectores=d["vectores"],
            incluidos=incluidos[d["id"]],
        )
        for d in pliegos
    ]
    return LicitacionContext(
        detail=detail,
        documentos=documentos,
        chunks=selected,
        has_pliego_text=bool(selected or texto) or any(d["status"] == "extracted" for d in pliegos),
        truncated=truncated or any(d["fragmentos"] > d["incluidos"] for d in cobertura),
        cobertura=cobertura,
    )


# Campos del detalle que viajan en el doc primario del contexto LLM.
_PRIMARY_DOC_FIELDS = (
    "titulo",
    "organo_contratacion",
    "importe",
    "fecha_publicacion",
    "fecha_limite",
    "cpv",
    "ccaa",
    "estado",
    "url",
)


def primary_doc_from_context(id_externo: str, ctx: LicitacionContext) -> dict[str, Any]:
    """Doc primario para ``llm.prompts.build_context_block`` y el evento SSE."""
    detail = ctx["detail"]
    doc: dict[str, Any] = {"id_externo": id_externo}
    for field in _PRIMARY_DOC_FIELDS:
        doc[field] = detail.get(field)
    # 4000 y no 1000: el presupuesto real del extracto lo pone
    # ``llm.prompts._EXCERPT_CHARS_BY_MODE`` (2400 en modo licitación/resumen);
    # este corte solo evita cargar descripciones patológicas en memoria.
    doc["descripcion"] = str(detail.get("descripcion") or "")[:4000]
    doc["chunks"] = ctx["chunks"]
    doc["cobertura"] = ctx.get("cobertura", [])
    doc["_score"] = 2.0
    return doc
