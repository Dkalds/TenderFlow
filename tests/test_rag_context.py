"""Tests para services/rag/context.py — contexto de licitación para el LLM."""

from __future__ import annotations

from typing import Any
from unittest.mock import Mock

import numpy as np
import pytest

import services.embeddings as emb
from config.settings import settings
from db.database import DocumentoReferencia
from db.repositories.documentos import DocumentosRepository
from services.rag.context import (
    _select_chunks_pgvector,
    build_licitacion_context,
    primary_doc_from_context,
)
from tests.escenarios import sembrar_licitacion

_LIC = "EXP-1"


@pytest.fixture()
def repo(tmp_db, monkeypatch):
    """Con el expediente sembrado, y el fallback substring de ``smart_match``: ranking fijo."""
    monkeypatch.setattr(emb, "embeddings_available", lambda: False)
    sembrar_licitacion(_LIC, "Implantación S/4HANA", descripcion="Descripción del anuncio")
    return DocumentosRepository()


def _seed_doc(repo: DocumentosRepository, *, texto: str | None, chunks: list[str]) -> None:
    repo.upsert_meta(_LIC, [DocumentoReferencia(tipo="legal", uri="https://x/p.pdf")])
    if texto is None:
        return
    doc = repo.list_pendientes()[0]
    repo.mark_downloaded(
        doc["id"], filename="PCAP.pdf", content_type="application/pdf", size_bytes=1, sha256="h"
    )
    repo.mark_extracted(doc["id"], texto=texto, sha256="h")
    if chunks:
        repo.replace_chunks(doc["id"], chunks)
        repo.guardar_vectores(doc["id"], [[0.1] * 384] * len(chunks), embedding_version="v1")


def _contexto(*chunks: str, repo: DocumentosRepository, question: str | None = None, **tope: int):
    _seed_doc(repo, texto=" ".join(chunks), chunks=list(chunks))
    ctx = build_licitacion_context(_LIC, question, **tope)
    assert ctx is not None
    return ctx


def test_returns_none_for_unknown_licitacion(repo):
    assert build_licitacion_context("EXP-NADA", None) is None


def test_context_without_documentos(repo):
    ctx = build_licitacion_context(_LIC, None)

    assert ctx is not None
    assert ctx["detail"]["titulo"] == "Implantación S/4HANA"
    assert (ctx["documentos"], ctx["chunks"]) == ([], [])
    assert (ctx["has_pliego_text"], ctx["truncated"]) == (False, False)


def test_context_with_pending_documento_has_no_pliego_text(repo):
    """Referencias aún no descargadas: hay documentos pero sin texto."""
    _seed_doc(repo, texto=None, chunks=[])

    ctx = build_licitacion_context(_LIC, None)

    assert ctx is not None
    assert [d["status"] for d in ctx["documentos"]] == ["pending"]
    assert (ctx["has_pliego_text"], ctx["chunks"]) == (False, [])


def test_context_with_chunks_resumen_mode_uses_documental_order(repo):
    ctx = _contexto("objeto del contrato", "criterios de adjudicación", repo=repo, max_chunks=1)

    assert ctx["has_pliego_text"] is True
    [chunk] = ctx["chunks"]
    assert chunk["texto"] == "objeto del contrato"
    assert (chunk["filename"], chunk["tipo"]) == ("PCAP.pdf", "legal")
    assert ctx["truncated"] is True  # quedó un chunk fuera


def test_context_question_ranks_matching_chunk(repo):
    ctx = _contexto(
        "cláusulas generales del contrato",
        "la solvencia técnica exigida es ISO 9001",
        repo=repo,
        question="¿qué solvencia técnica exigida hay?",
        max_chunks=1,
    )

    [chunk] = ctx["chunks"]
    assert "solvencia" in chunk["texto"]


def test_context_respects_char_budget(repo):
    ctx = _contexto("a" * 500, "b" * 500, "c" * 500, repo=repo, max_chars=1100)

    assert len(ctx["chunks"]) == 2  # el tercero no entra en presupuesto
    assert ctx["truncated"] is True


def test_context_falls_back_to_texto_when_no_chunks(repo):
    """Documento extraído sin pasar por el job de chunking: chunkea al vuelo."""
    _seed_doc(repo, texto="texto del pliego sin chunkear todavía", chunks=[])

    ctx = build_licitacion_context(_LIC, None)

    assert ctx is not None
    assert ctx["has_pliego_text"] is True
    [chunk] = ctx["chunks"]
    assert "sin chunkear" in chunk["texto"]


def test_pregunta_combina_vectores_texto_indexado_y_paginas_sin_trocear(repo, monkeypatch):
    textos = {
        "legal": "Prescripciones",
        "technical": "Penalidades por demora",
        "additional": "Penalidades por incumplimiento",
    }
    repo.upsert_meta(
        _LIC,
        [DocumentoReferencia(tipo=t, uri=f"https://x/{t}.pdf") for t in (*textos, "acta")],
    )
    ids = {d["tipo"]: d["id"] for d in repo.list_by_licitacion(_LIC)}
    for tipo, texto in textos.items():
        repo.mark_extracted(ids[tipo], texto=texto, sha256=tipo, pages=[texto])
    repo.replace_chunks(ids["legal"], ["Prescripciones"], paginas=[1])
    repo.guardar_vectores(ids["legal"], [[0.1] * 384], embedding_version="v1")
    repo.replace_chunks(
        ids["technical"],
        ["Introducción"] * 123 + ["Penalidades por demora"],
        paginas=[1] * 123 + [9],
    )
    _con_embeddings(monkeypatch)

    ctx = build_licitacion_context(_LIC, "¿Qué penalidades hay?", max_chunks=3)

    assert ctx is not None
    assert {(c["documento_id"], c["page_number"]) for c in ctx["chunks"]} == {
        (ids["legal"], 1),
        (ids["technical"], 9),
        (ids["additional"], 1),
    }
    cobertura = {c["tipo"]: (c["fragmentos"], c["vectores"]) for c in ctx["cobertura"]}
    assert cobertura == {"legal": (1, 1), "technical": (124, 0), "additional": (0, 0)}
    assert all(d["incluidos"] == 1 for d in ctx["cobertura"])
    assert ctx["truncated"]


def test_una_pregunta_sin_coincidencias_no_recibe_relleno(repo):
    ctx = _contexto("Objeto del contrato", repo=repo, question="¿Qué penalidades hay?")

    assert ctx["has_pliego_text"] and not ctx["chunks"]
    assert ctx["cobertura"][0]["incluidos"] == 0


def test_primary_doc_from_context_shape(repo):
    doc = primary_doc_from_context(_LIC, _contexto("requisitos del pliego", repo=repo))

    assert doc["id_externo"] == _LIC
    assert doc["titulo"] == "Implantación S/4HANA"
    assert doc["organo_contratacion"] == "Ayuntamiento de Pruebas"
    assert doc["descripcion"] == "Descripción del anuncio"
    assert doc["_score"] == 2.0
    assert [c["texto"] for c in doc["chunks"]] == ["requisitos del pliego"]


# Camino pgvector (unit: sin BD — repo falso + embeddings parcheados)


class _FakeRepo:
    def __init__(self, rows: Any) -> None:
        self.rows = rows
        self.calls: list[tuple[str, int, str | None]] = []

    def search_chunks_by_embedding(
        self, licitacion_id, embedding, *, limit, embedding_version=None
    ):
        # La versión es el contrato que impide mezclar dos modelos en la misma
        # consulta: sin ella se compararían vectores de espacios distintos.
        self.calls.append((licitacion_id, limit, embedding_version))
        if isinstance(self.rows, Exception):
            raise self.rows
        return self.rows


def _con_embeddings(monkeypatch, *, available: bool = True) -> None:
    monkeypatch.setattr(emb, "embeddings_available", lambda: available)
    monkeypatch.setattr(emb, "encode_texts", lambda texts: np.asarray([[0.1] * 384]))


def _seleccionar(monkeypatch, repo: _FakeRepo, *, available: bool = True):
    _con_embeddings(monkeypatch, available=available)
    return _select_chunks_pgvector(repo, _LIC, "¿solvencia?", max_chars=10_000, max_chunks=2)


def test_pgvector_selection_orders_documentally_and_respects_budget(monkeypatch):
    repo = _FakeRepo(
        [
            {"documento_id": 2, "chunk_index": 0, "texto": "solvencia técnica ISO", "score": 0.9},
            {"documento_id": 1, "chunk_index": 3, "texto": "criterios", "score": 0.8},
            {"documento_id": 1, "chunk_index": 0, "texto": "objeto del contrato", "score": 0.1},
        ]
    )

    result = _seleccionar(monkeypatch, repo)

    assert result is not None
    selected, truncated = result
    # Entran los 2 mejores por score; el orden final es documental.
    assert [(c["documento_id"], c["chunk_index"]) for c in selected] == [(1, 3), (2, 0)]
    assert truncated is True
    assert repo.calls == [(_LIC, 24, settings.EMBEDDING_VERSION)]


def test_pgvector_selection_returns_none_without_engine(monkeypatch):
    repo = _FakeRepo([{"documento_id": 1, "chunk_index": 0, "texto": "x", "score": 1.0}])

    assert _seleccionar(monkeypatch, repo, available=False) is None
    assert repo.calls == []  # ni siquiera consulta la BD


def test_la_fusion_no_repite_fragmentos_ni_rellena_con_vectores_debiles(monkeypatch):
    comun, vector, debil, anexo = (
        {"documento_id": i, "chunk_index": 0, "texto": texto}
        for i, texto in enumerate(("garantía", "aval", "introducción", "garantía adicional"), 1)
    )
    repo = _FakeRepo([{**comun, "score": 0.9}, {**vector, "score": 0.7}, {**debil, "score": 0.1}])
    _con_embeddings(monkeypatch)

    resultado = _select_chunks_pgvector(
        repo, _LIC, "garantía", max_chars=100, max_chunks=4, por_texto=[comun, anexo]
    )

    assert resultado is not None
    seleccion, truncado = resultado
    assert [c["documento_id"] for c in seleccion] == [1, 2, 4]
    assert truncado


def test_el_anexo_sin_indice_conserva_su_pagina_si_hay_vectores(monkeypatch):
    _con_embeddings(monkeypatch)
    repo = Mock(spec=DocumentosRepository)
    meta = {"status": "extracted", "filename": None}
    repo.list_by_licitacion.return_value = [
        {**meta, "id": 1, "tipo": "legal", "fragmentos": 1, "vectores": 1},
        {**meta, "id": 2, "tipo": "additional", "fragmentos": 0, "vectores": 0},
    ]
    chunk = {"documento_id": 1, "chunk_index": 0, "texto": "Penalidades"}
    repo.search_chunks_fts.return_value = [chunk]
    repo.search_chunks_by_embedding.return_value = [{**chunk, "score": 0.9}]
    repo.list_textos_by_licitacion.return_value = [
        {
            "id": 2,
            "tipo": "additional",
            "filename": None,
            "texto": "Portada\nPenalidades por demora",
            "paginas": [[0, 7, 1], [8, 30, 2]],
        }
    ]
    monkeypatch.setattr("services.rag.context.DocumentosRepository", lambda: repo)
    monkeypatch.setattr("services.licitaciones.get_licitacion_detail", lambda _: {})

    ctx = build_licitacion_context(_LIC, "¿Qué penalidades hay?", max_chunks=2)

    assert ctx is not None
    assert [c["incluidos"] for c in ctx["cobertura"]] == [1, 1]
    _, anexo = ctx["chunks"]
    assert (anexo["texto"], anexo["page_number"]) == ("Penalidades por demora", 2)


@pytest.mark.parametrize(
    "rows",
    [
        # P. ej. una dimensión de vector distinta tras cambiar de modelo.
        pytest.param(RuntimeError("different vector dimensions"), id="falla_la_consulta"),
        pytest.param([], id="sin_embeddings_persistidos"),
    ],
)
def test_pgvector_selection_degrades_to_the_python_path(monkeypatch, rows):
    """``None`` y no ``([], …)``: el fallback aún puede chunkear al vuelo."""
    assert _seleccionar(monkeypatch, _FakeRepo(rows)) is None
