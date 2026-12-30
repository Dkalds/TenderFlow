"""Tests para services/rag/context.py — contexto de licitación para el LLM."""

from __future__ import annotations

import pytest

from db.database import DocumentoReferencia
from db.repositories.documentos import DocumentosRepository
from services.rag.context import (
    LicitacionContext,
    build_licitacion_context,
    primary_doc_from_context,
)


@pytest.fixture()
def repo(tmp_db, monkeypatch):
    _db_mod, _ = tmp_db
    # Ranking determinista en tests: fuerza el fallback substring de smart_match.
    import services.embeddings as emb

    monkeypatch.setattr(emb, "embeddings_available", lambda: False)
    return DocumentosRepository()


def _insert_licitacion(id_externo: str, titulo: str = "Contrato de prueba") -> None:
    from db.database import connect

    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones "
            "(id_externo, titulo, descripcion, organo_contratacion, importe, estado, "
            " fuente, fecha_extraccion) "
            "VALUES (%s, %s, 'Descripción del anuncio', 'Ayuntamiento', 100000.0, 'PUB', "
            "'placsp', CURRENT_TIMESTAMP)",
            (id_externo, titulo),
        )


def _seed_chunked_doc(
    repo: DocumentosRepository,
    licitacion_id: str,
    chunks: list[str],
    *,
    tipo: str = "legal",
    filename: str = "PCAP.pdf",
) -> None:
    repo.upsert_meta(
        licitacion_id,
        [DocumentoReferencia(tipo=tipo, uri=f"https://x/{licitacion_id}-{tipo}.pdf")],
    )
    doc = next(p for p in repo.list_pendientes() if p["licitacion_id"] == licitacion_id)
    repo.mark_downloaded(
        doc["id"], filename=filename, content_type="application/pdf", size_bytes=1, sha256="h"
    )
    repo.mark_extracted(doc["id"], texto=" ".join(chunks), sha256="h")
    repo.replace_chunks(doc["id"], chunks)
    repo.guardar_vectores(doc["id"], [[0.1] * 384] * len(chunks), embedding_version="v1")


# ---------------------------------------------------------------------------
# build_licitacion_context
# ---------------------------------------------------------------------------


def test_returns_none_for_unknown_licitacion(repo):
    assert build_licitacion_context("EXP-NADA", None) is None


def test_context_without_documentos(repo):
    _insert_licitacion("EXP-1")

    ctx = build_licitacion_context("EXP-1", None)

    assert ctx is not None
    assert ctx["detail"]["titulo"] == "Contrato de prueba"
    assert ctx["documentos"] == []
    assert ctx["chunks"] == []
    assert ctx["has_pliego_text"] is False
    assert ctx["truncated"] is False


def test_context_with_pending_documento_has_no_pliego_text(repo):
    """Referencias aún no descargadas: hay documentos pero sin texto."""
    _insert_licitacion("EXP-2")
    repo.upsert_meta("EXP-2", [DocumentoReferencia(tipo="legal", uri="https://x/p.pdf")])

    ctx = build_licitacion_context("EXP-2", None)

    assert ctx is not None
    assert len(ctx["documentos"]) == 1
    assert ctx["documentos"][0]["status"] == "pending"
    assert ctx["has_pliego_text"] is False
    assert ctx["chunks"] == []


def test_context_with_chunks_resumen_mode_uses_documental_order(repo):
    _insert_licitacion("EXP-3")
    _seed_chunked_doc(repo, "EXP-3", ["objeto del contrato", "criterios de adjudicación"])

    ctx = build_licitacion_context("EXP-3", None, max_chunks=1)

    assert ctx is not None
    assert ctx["has_pliego_text"] is True
    assert [c["texto"] for c in ctx["chunks"]] == ["objeto del contrato"]
    assert ctx["truncated"] is True  # quedó un chunk fuera
    assert ctx["chunks"][0]["filename"] == "PCAP.pdf"
    assert ctx["chunks"][0]["tipo"] == "legal"


def test_context_question_ranks_matching_chunk(repo):
    _insert_licitacion("EXP-4")
    _seed_chunked_doc(
        repo,
        "EXP-4",
        ["cláusulas generales del contrato", "la solvencia técnica exigida es ISO 9001"],
    )

    ctx = build_licitacion_context("EXP-4", "¿qué solvencia técnica exigida hay?", max_chunks=1)

    assert ctx is not None
    assert len(ctx["chunks"]) == 1
    assert "solvencia" in ctx["chunks"][0]["texto"]


def test_context_respects_char_budget(repo):
    _insert_licitacion("EXP-5")
    _seed_chunked_doc(repo, "EXP-5", ["a" * 500, "b" * 500, "c" * 500])

    ctx = build_licitacion_context("EXP-5", None, max_chars=1100)

    assert ctx is not None
    assert len(ctx["chunks"]) == 2  # el tercero no entra en presupuesto
    assert ctx["truncated"] is True


def test_context_falls_back_to_texto_when_no_chunks(repo):
    """Documento extraído sin pasar por el job de chunking: chunkea al vuelo."""
    _insert_licitacion("EXP-6")
    repo.upsert_meta("EXP-6", [DocumentoReferencia(tipo="legal", uri="https://x/p.pdf")])
    doc = repo.list_pendientes()[0]
    repo.mark_extracted(doc["id"], texto="texto del pliego sin chunkear todavía", sha256="h")

    ctx = build_licitacion_context("EXP-6", None)

    assert ctx is not None
    assert ctx["has_pliego_text"] is True
    assert len(ctx["chunks"]) == 1
    assert "sin chunkear" in ctx["chunks"][0]["texto"]


def test_pregunta_combina_vectores_texto_indexado_y_paginas_sin_trocear(repo, monkeypatch):
    _insert_licitacion("MIX")
    repo.upsert_meta(
        "MIX",
        [
            DocumentoReferencia(tipo=tipo, uri=f"https://x/{tipo}.pdf")
            for tipo in ("legal", "technical", "additional", "acta")
        ],
    )
    ids = {d["tipo"]: d["id"] for d in repo.list_by_licitacion("MIX")}
    for tipo, texto in (
        ("legal", "Prescripciones"),
        ("technical", "Penalidades por demora"),
        ("additional", "Penalidades por incumplimiento"),
    ):
        repo.mark_extracted(ids[tipo], texto=texto, sha256=tipo, pages=[texto])
    repo.replace_chunks(ids["legal"], ["Prescripciones"], paginas=[1])
    repo.guardar_vectores(ids["legal"], [[0.1] * 384], embedding_version="v1")
    repo.replace_chunks(
        ids["technical"],
        ["Introducción"] * 123 + ["Penalidades por demora"],
        paginas=[1] * 123 + [9],
    )
    _patch_embeddings(monkeypatch)
    monkeypatch.setattr("services.embeddings.encode_texts", lambda texts: [[0.1] * 384])

    ctx = build_licitacion_context("MIX", "¿Qué penalidades hay?", max_chunks=3)

    assert ctx is not None
    assert {(c["documento_id"], c["page_number"]) for c in ctx["chunks"]} == {
        (ids["legal"], 1),
        (ids["technical"], 9),
        (ids["additional"], 1),
    }
    cobertura = {c["tipo"]: c for c in ctx["cobertura"]}
    assert set(cobertura) == {"legal", "technical", "additional"}
    assert cobertura["legal"]["vectores"] == 1
    assert cobertura["technical"]["vectores"] == 0
    assert cobertura["technical"]["fragmentos"] == 124
    assert cobertura["additional"]["fragmentos"] == 0
    assert all(d["incluidos"] == 1 for d in cobertura.values())
    assert ctx["truncated"]


def test_una_pregunta_sin_coincidencias_no_recibe_relleno(repo):
    _insert_licitacion("SIN")
    _seed_chunked_doc(repo, "SIN", ["Objeto del contrato"])
    ctx = build_licitacion_context("SIN", "¿Qué penalidades hay?")
    assert ctx is not None
    assert ctx["has_pliego_text"] and not ctx["chunks"]
    assert ctx["cobertura"][0]["incluidos"] == 0


# ---------------------------------------------------------------------------
# primary_doc_from_context
# ---------------------------------------------------------------------------


def test_primary_doc_from_context_shape(repo):
    _insert_licitacion("EXP-7", titulo="Implantación S/4HANA")
    _seed_chunked_doc(repo, "EXP-7", ["requisitos del pliego"])
    ctx: LicitacionContext | None = build_licitacion_context("EXP-7", None)
    assert ctx is not None

    doc = primary_doc_from_context("EXP-7", ctx)

    assert doc["id_externo"] == "EXP-7"
    assert doc["titulo"] == "Implantación S/4HANA"
    assert doc["organo_contratacion"] == "Ayuntamiento"
    assert doc["descripcion"] == "Descripción del anuncio"
    assert doc["_score"] == 2.0
    assert [c["texto"] for c in doc["chunks"]] == ["requisitos del pliego"]


# ---------------------------------------------------------------------------
# Camino pgvector (unit: sin BD — repo falso + embeddings parcheados)
# ---------------------------------------------------------------------------


class _FakeRepo:
    def __init__(self, rows):
        self.rows = rows
        self.calls: list[tuple[str, int, str | None]] = []

    def search_chunks_by_embedding(
        self, licitacion_id, embedding, *, limit, embedding_version=None
    ):
        # `embedding_version` llegó con C5.7. Se registra en la llamada porque
        # es el contrato que impide mezclar dos modelos en la misma consulta:
        # si el selector dejara de pasarlo, el repositorio buscaría en todo el
        # corpus y compararía vectores de espacios distintos.
        self.calls.append((licitacion_id, limit, embedding_version))
        return self.rows


def _patch_embeddings(monkeypatch, *, available: bool = True):
    import numpy as np

    import services.embeddings as emb

    monkeypatch.setattr(emb, "embeddings_available", lambda: available)
    monkeypatch.setattr(emb, "encode_texts", lambda texts: np.asarray([[0.1] * 4]))


def test_pgvector_selection_orders_documentally_and_respects_budget(monkeypatch):
    from services.rag.context import _select_chunks_pgvector

    _patch_embeddings(monkeypatch)
    rows = [
        {"documento_id": 2, "chunk_index": 0, "texto": "solvencia técnica ISO", "score": 0.9},
        {"documento_id": 1, "chunk_index": 3, "texto": "criterios de adjudicación", "score": 0.8},
        {"documento_id": 1, "chunk_index": 0, "texto": "objeto del contrato", "score": 0.1},
    ]
    repo = _FakeRepo(rows)

    result = _select_chunks_pgvector(repo, "EXP-PGV", "¿solvencia?", max_chars=10_000, max_chunks=2)

    assert result is not None
    selected, truncated = result
    # Entran los 2 mejores por score; el orden final es documental.
    assert [(c["documento_id"], c["chunk_index"]) for c in selected] == [(1, 3), (2, 0)]
    assert truncated is True
    from config.settings import settings

    assert repo.calls == [("EXP-PGV", 24, settings.EMBEDDING_VERSION)]


def test_pgvector_selection_returns_none_without_engine(monkeypatch):
    from services.rag.context import _select_chunks_pgvector

    _patch_embeddings(monkeypatch, available=False)
    repo = _FakeRepo([{"documento_id": 1, "chunk_index": 0, "texto": "x", "score": 1.0}])

    assert _select_chunks_pgvector(repo, "EXP-PGV", "¿?", max_chars=1000, max_chunks=2) is None
    assert repo.calls == []  # ni siquiera consulta la BD


def test_la_fusion_no_repite_fragmentos_ni_rellena_con_vectores_debiles(monkeypatch):
    from services.rag.context import _select_chunks_pgvector

    _patch_embeddings(monkeypatch)
    comun = {"documento_id": 1, "chunk_index": 0, "texto": "garantía"}
    vector = {"documento_id": 2, "chunk_index": 0, "texto": "aval"}
    debil = {"documento_id": 3, "chunk_index": 0, "texto": "introducción"}
    anexo = {"documento_id": 4, "chunk_index": 0, "texto": "garantía adicional"}
    repo = _FakeRepo([{**comun, "score": 0.9}, {**vector, "score": 0.7}, {**debil, "score": 0.1}])
    seleccion, truncado = _select_chunks_pgvector(
        repo, "EXP", "garantía", max_chars=100, max_chunks=4, por_texto=[comun, anexo]
    )
    assert [c["documento_id"] for c in seleccion] == [1, 2, 4]
    assert truncado


def test_el_anexo_sin_indice_conserva_su_pagina_si_hay_vectores(monkeypatch):
    from unittest.mock import Mock

    _patch_embeddings(monkeypatch)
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
    ctx = build_licitacion_context("EXP", "¿Qué penalidades hay?", max_chunks=2)
    assert ctx is not None
    assert [c["incluidos"] for c in ctx["cobertura"]] == [1, 1]
    _, anexo = ctx["chunks"]
    assert anexo["texto"] == "Penalidades por demora"
    assert anexo["page_number"] == 2


def test_pgvector_selection_returns_none_on_query_error(monkeypatch):
    """Un fallo de la query ANN (p.ej. dimensión de vector distinta tras cambiar
    el modelo de embeddings) degrada al camino Python, no rompe el contexto."""
    from services.rag.context import _select_chunks_pgvector

    _patch_embeddings(monkeypatch)

    class _BrokenRepo:
        def search_chunks_by_embedding(self, *args, **kwargs):
            raise RuntimeError("different vector dimensions")

    assert (
        _select_chunks_pgvector(_BrokenRepo(), "EXP-PGV", "¿?", max_chars=1000, max_chunks=2)
        is None
    )


def test_pgvector_selection_returns_none_without_rows(monkeypatch):
    """Sin embeddings persistidos para la licitación, el fallback en Python aún
    puede chunkear al vuelo: ``None``, no ``([], …)``."""
    from services.rag.context import _select_chunks_pgvector

    _patch_embeddings(monkeypatch)
    assert (
        _select_chunks_pgvector(_FakeRepo([]), "EXP-PGV", "¿?", max_chars=1000, max_chunks=2)
        is None
    )
