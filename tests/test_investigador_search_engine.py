"""``extract_keywords`` y la búsqueda híbrida del Investigador, sin BD."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

import services.investigador.search_engine as se
from services.investigador.busqueda import codificar_pregunta, preparar
from shared.palabras_clave import extract_keywords


def test_extract_keywords_quita_stopwords_tokens_cortos_y_metacaracteres() -> None:
    palabras = extract_keywords("¿Cuántas licitaciones de SAP S/4HANA hay en Madrid?")

    # «licitaciones» define el corpus: no discrimina. La barra parte el token.
    assert not {"cuántas", "licitaciones", "de"} & set(palabras)
    assert {"sap", "4hana", "madrid"} <= set(palabras)
    assert all(len(p) > 2 for p in palabras)


@pytest.mark.parametrize(
    ("consulta", "esperadas"),
    [
        # Los términos más largos primero, sin repetir.
        ("mantenimiento sap sap Mantenimiento hana", ["mantenimiento", "hana", "sap"]),
        ("¿Qué hay de las licitaciones?", []),
    ],
)
def test_extract_keywords_deduplica_y_ordena_por_longitud(
    consulta: str, esperadas: list[str]
) -> None:
    assert extract_keywords(consulta) == esperadas


def test_extract_keywords_limita_a_doce_terminos() -> None:
    assert len(extract_keywords(" ".join(f"termino{i:02d}" for i in range(30)))) == 12


@pytest.fixture
def hibrido(monkeypatch: pytest.MonkeyPatch) -> dict[str, MagicMock]:
    """Los cuatro pasos de ``hybrid_search``, sustituidos y con éxito."""
    vector = MagicMock()
    vector.tolist.return_value = [0.1, 0.2]
    pasos = {
        "services.embeddings.embeddings_available": MagicMock(return_value=True),
        "db.search_backend.document_embeddings_available": MagicMock(return_value=True),
        "services.embeddings.encode_texts": MagicMock(return_value=[vector]),
        "db.search_backend.hybrid_search_docs": MagicMock(
            return_value=[{"id_externo": "A", "rrf_score": 0.03}]
        ),
    }
    for ruta, doble in pasos.items():
        monkeypatch.setattr(ruta, doble)
    return {ruta.rsplit(".", 1)[1]: doble for ruta, doble in pasos.items()}


@pytest.mark.parametrize(("limite", "candidatos"), [(5, 50), (80, 80)])
def test_hybrid_search_devuelve_la_fusion(
    hibrido: dict[str, MagicMock], limite: int, candidatos: int
) -> None:
    assert se.hybrid_search("sap", limite, alpha=0.3) == [{"id_externo": "A", "rrf_score": 0.03}]
    hibrido["hybrid_search_docs"].assert_called_once_with(
        "sap", [0.1, 0.2], limit=limite, candidate_k=candidatos, alpha=0.3
    )


def test_lo_que_codifica_ask_ya_esta_hecho_al_fusionar(hibrido: dict[str, MagicMock]) -> None:
    """``/ask`` codifica en el pool de modelos y consulta en el de la base: si las
    dos frases no fueran la misma, el modelo correría en el de la base."""
    pregunta = "¿Qué hay de mantenimiento sap abierto en Madrid?"
    codificar_pregunta(pregunta)
    se.hybrid_search(preparar(pregunta)[0].texto, 5)

    hibrido["encode_texts"].assert_called_once()


def test_codificar_la_pregunta_no_tumba_la_respuesta(hibrido: dict[str, MagicMock]) -> None:
    hibrido["encode_texts"].side_effect = RuntimeError("modelo roto")
    codificar_pregunta("mantenimiento sap")


@pytest.mark.parametrize(
    ("paso", "fallo"),
    [
        ("embeddings_available", {"return_value": False}),
        ("document_embeddings_available", {"return_value": False}),
        ("encode_texts", {"side_effect": RuntimeError("modelo roto")}),
        ("hybrid_search_docs", {"side_effect": RuntimeError("pgvector caído")}),
    ],
)
def test_hybrid_search_degrada_a_lista_vacia(
    hibrido: dict[str, MagicMock], paso: str, fallo: dict[str, Any]
) -> None:
    """`[]` es la señal para degradar a FTS; una excepción tumbaría la búsqueda."""
    hibrido[paso].configure_mock(**fallo)
    assert se.hybrid_search("sap", 5) == []


@pytest.mark.parametrize("paso", ["encode_texts", "hybrid_search_docs"])
def test_hybrid_search_propaga_error_si_se_pide(hibrido: dict[str, MagicMock], paso: str) -> None:
    """Con ``raise_on_error=True``, ``busqueda.py`` distingue fallo de «sin aporte»."""
    hibrido[paso].side_effect = RuntimeError("fallo real")

    with pytest.raises(RuntimeError, match="fallo real"):
        se.hybrid_search("sap", 5, raise_on_error=True)
