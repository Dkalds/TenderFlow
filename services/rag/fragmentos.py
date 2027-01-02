"""Fragmentos de pliego relevantes para una pregunta (lo que consume el MCP interno).

Busca primero directamente en el índice FTS en español de ``documento_chunks``
(``DocumentosRepository.search_chunks_fts``), tanto dentro de un expediente
concreto como en todo el corpus de pliegos cuando no se da ``id_externo``.
Así una pregunta sobre cláusulas que no aparecen en el título del anuncio
(penalidades, ISO, solvencia) encuentra los fragmentos reales del pliego.

Si el FTS directo sobre chunks no devuelve nada (p. ej. la pregunta nombra el
órgano o título del anuncio y no términos literales del pliego, o un código sin
raíz en español), cae al camino anterior: buscar expedientes por
``search_fts_docs`` y rankear sus chunks con ``rank_by_question``.
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from db.repositories.documentos import DocumentosRepository
from db.repositories.investigador import Ambito
from db.repositories.licitaciones import LicitacionRepository
from services.rag.context import rank_by_question
from shared.palabras_clave import extract_keywords

__all__ = ["MAX_CHARS_FRAGMENTO", "Fragmento", "FragmentosDePliego", "fragmentos_de_pliego"]

#: Tope del texto de cada fragmento devuelto.
MAX_CHARS_FRAGMENTO = 1_500
#: Expedientes que se exploran cuando la pregunta no fija uno (camino fallback).
_MAX_EXPEDIENTES = 5
#: Chunks leídos por expediente en el fallback en Python.
_MAX_CANDIDATOS = 200


@dataclass(frozen=True)
class Fragmento:
    """Un trozo de un documento de pliego."""

    id_externo: str
    documento: str | None
    tipo: str | None
    pagina: int | None
    texto: str


@dataclass(frozen=True)
class FragmentosDePliego:
    """Los fragmentos encontrados y si hubo que dejar coincidencias sin puntuar."""

    fragmentos: list[Fragmento]
    #: Casaban más de los que se puntúan: alguno de fuera podría ser más relevante.
    recortado: bool = False


def _repo_documentos() -> DocumentosRepository:
    return DocumentosRepository()


def _repo_licitaciones() -> LicitacionRepository:
    return LicitacionRepository()


def _a_fragmento(id_externo: str, chunk: Mapping[str, Any]) -> Fragmento:
    pagina = chunk.get("page_number")
    documento = chunk.get("filename")
    tipo = chunk.get("tipo")
    return Fragmento(
        id_externo=id_externo,
        documento=str(documento) if documento is not None else None,
        tipo=str(tipo) if tipo is not None else None,
        pagina=int(pagina) if pagina is not None else None,
        texto=str(chunk.get("texto") or "").strip()[:MAX_CHARS_FRAGMENTO],
    )


def _clave_chunk(chunk: dict[str, Any]) -> tuple[object, object]:
    return (chunk.get("documento_id"), chunk.get("chunk_index"))


def _buscar_chunks_fts(
    pregunta: str, *, id_externo: str | None, limite: int, ambito: Ambito | None
) -> FragmentosDePliego:
    """FTS directo sobre ``documento_chunks`` (con relajación OR si faltan resultados)."""
    buscar = _repo_documentos().search_chunks_fts
    filas = buscar(pregunta, licitacion_id=id_externo, limit=limite, ambito=ambito)
    claves = extract_keywords(pregunta)
    if len(filas) < limite and len(claves) > 1:
        # Si la consulta con todos los términos devolvió menos del límite (o nada),
        # completamos con cualquiera de las palabras clave sin repetir chunks.
        vistos = {_clave_chunk(f) for f in filas}
        extra = buscar(" or ".join(claves), licitacion_id=id_externo, limit=limite, ambito=ambito)
        filas = filas + [f for f in extra if _clave_chunk(f) not in vistos]
    filas = filas[:limite]
    return FragmentosDePliego(
        [
            _a_fragmento(str(f.get("licitacion_id") or id_externo or ""), f)
            for f in filas
            if str(f.get("texto") or "").strip()
        ],
        recortado=any(f.get("recortado") for f in filas),
    )


def _ordenados(pregunta: str, id_externo: str) -> list[Fragmento]:
    """Chunks del expediente de más a menos relevante (los vacíos se descartan)."""
    candidatos = [
        c
        for c in _repo_documentos().list_chunks_by_licitacion(id_externo, limit=_MAX_CANDIDATOS)
        if str(c.get("texto") or "").strip()
    ]
    orden = rank_by_question(pregunta, candidatos)
    return [_a_fragmento(id_externo, candidatos[i]) for i in orden]


def fragmentos_de_pliego(
    pregunta: str,
    *,
    id_externo: str | None = None,
    limite: int = 10,
    ambito: Ambito | None = None,
) -> FragmentosDePliego:
    """Los ``limite`` fragmentos de pliego más relevantes para ``pregunta``.

    ``ambito`` acota en qué expedientes se busca; con ``id_externo`` no se aplica.

    1. Busca primero en el índice FTS de ``documento_chunks`` (en el expediente
       si ``id_externo`` está fijado, o en todo el corpus de pliegos si no).
    2. Si no encuentra nada por FTS en chunks, cae al fallback: con
       ``id_externo`` rankea sus chunks con ``rank_by_question``; sin él, busca
       los 5 expedientes más cercanos por el anuncio (``search_fts_docs``) y
       mezcla sus chunks por rango.
    """
    if limite < 1:
        return FragmentosDePliego([])
    por_fts = _buscar_chunks_fts(pregunta, id_externo=id_externo, limite=limite, ambito=ambito)
    if por_fts.fragmentos:
        return por_fts
    if id_externo is not None:
        return FragmentosDePliego(_ordenados(pregunta, id_externo)[:limite])
    return FragmentosDePliego(_por_el_anuncio(pregunta, limite, ambito))


def _por_el_anuncio(pregunta: str, limite: int, ambito: Ambito | None) -> list[Fragmento]:
    """Los fragmentos de los expedientes cuyo anuncio casa con ``pregunta``, mezclados."""
    repo = _repo_licitaciones()
    filas = repo.search_fts_docs(pregunta, limit=_MAX_EXPEDIENTES, ambito=ambito)
    claves = extract_keywords(pregunta)
    if not filas and len(claves) > 1:
        # La búsqueda exige todos los términos; una pregunta en lenguaje natural
        # rara vez los reúne. Segunda pasada con cualquiera de ellos (``or`` de
        # ``websearch_to_tsquery``): el rango premia a quien casa con más.
        filas = repo.search_fts_docs(" or ".join(claves), limit=_MAX_EXPEDIENTES, ambito=ambito)
    por_expediente = [_ordenados(pregunta, str(f["id_externo"])) for f in filas]
    mezclados: list[Fragmento] = []
    for rango in range(max((len(lista) for lista in por_expediente), default=0)):
        for lista in por_expediente:
            if rango < len(lista):
                mezclados.append(lista[rango])
                if len(mezclados) >= limite:
                    return mezclados
    return mezclados
