"""Tests de services/rag/chunking.py (plan Pliegos+RAG, F8)."""

from __future__ import annotations

import pytest

from services.rag.chunking import chunk_text


@pytest.mark.parametrize("texto", ["", "   \n  "])
def test_empty_text_returns_empty_list(texto):
    assert chunk_text(texto) == []


def test_short_text_returns_single_chunk():
    texto = "Cláusula primera: objeto del contrato."
    assert chunk_text(texto) == [texto]


def test_chunks_stay_within_size_and_lose_no_word():
    """El recorte por límite de palabra acorta el chunk, nunca lo alarga ni parte
    una palabra; y entre todos cubren el texto entero."""
    texto = " ".join(f"palabra{i:04d}" for i in range(300))
    chunks = chunk_text(texto, chunk_size=150, overlap_ratio=0.1)
    assert len(chunks) > 1
    assert all(0 < len(c) <= 150 for c in chunks)
    # El solape puede abrir un chunk a mitad de palabra, y tapa la que se cortó antes: el
    # corte se mira en la última de cada uno.
    assert {c.split()[-1] for c in chunks} <= set(texto.split())
    assert set(texto.split()) <= {palabra for c in chunks for palabra in c.split()}


@pytest.mark.parametrize(("ratio", "comparten"), [(0.2, True), (0.0, False)])
def test_overlap_shares_content_between_consecutive_chunks(ratio, comparten):
    """El solape es real, no solo nominal: el final de un chunk abre el siguiente."""
    texto = " ".join(f"palabra{i}" for i in range(500))
    primero, segundo, *_ = chunk_text(texto, chunk_size=200, overlap_ratio=ratio)
    assert bool(set(primero.split()[-5:]) & set(segundo.split()[:15])) is comparten
    assert bool(set(primero.split()) & set(segundo.split())) is comparten


@pytest.mark.parametrize(
    "parametros",
    [{"chunk_size": 0}, {"chunk_size": -10}, {"overlap_ratio": 1.0}, {"overlap_ratio": -0.1}],
    ids=str,
)
def test_invalid_parameters_raise(parametros):
    [nombre] = parametros
    with pytest.raises(ValueError, match=nombre):
        chunk_text("texto de sobra " * 200, **parametros)


def test_very_long_document_terminates():
    """Guarda anti-loop-infinito: una palabra gigante, sin espacios cerca del límite."""
    texto = "x" * 50 + " " + "y" * 50000
    chunks = chunk_text(texto, chunk_size=1000, overlap_ratio=0.5)
    assert sum(len(c) for c in chunks) >= len(texto.replace(" ", ""))
