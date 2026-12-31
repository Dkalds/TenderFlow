"""``extract_keywords`` y la búsqueda híbrida del Investigador, sin BD."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

import services.investigador.search_engine as se
from services.investigador.busqueda import (
    FUENTE_TEXTO,
    SEMANTICA_ERROR,
    Resultado,
    codificar_pregunta,
    completar_con_significado,
    preparar,
)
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


@pytest.mark.parametrize("paso", ["embeddings_available", "document_embeddings_available"])
def test_sin_con_que_fusionar_no_hay_fusion(hibrido: dict[str, MagicMock], paso: str) -> None:
    hibrido[paso].return_value = False
    assert se.hybrid_search("sap", 5) == []


def _semantica() -> tuple[list[Any], str]:
    consulta, ambito = preparar("mantenimiento sap")
    res = completar_con_significado(Resultado([], FUENTE_TEXTO), consulta, ambito, 5)
    return res.hits, res.semantica


def test_un_fallo_al_codificar_se_cuenta_como_error(hibrido: dict[str, MagicMock]) -> None:
    hibrido["encode_texts"].side_effect = RuntimeError("modelo roto")
    assert _semantica() == ([], SEMANTICA_ERROR)


@pytest.mark.parametrize("falla_en", [1, 2], ids=["mirar si hay vectores", "la fusión"])
def test_un_fallo_de_la_base_se_cuenta_como_error(
    monkeypatch: pytest.MonkeyPatch, falla_en: int
) -> None:
    """Se simula en la conexión: ``db.search_backend`` lo devolvía como lista vacía y
    en el log salía ``sin_aporte``, que es lo que dice una instalación sana."""
    ejecuciones = 0

    def _execute(*_: object) -> MagicMock:
        nonlocal ejecuciones
        ejecuciones += 1
        if ejecuciones == falla_en:
            raise RuntimeError("canceling statement due to statement timeout")
        return MagicMock()

    connect_read = MagicMock()
    connect_read.return_value.__enter__.return_value.execute = _execute
    connect_read.return_value.__exit__.return_value = False
    monkeypatch.setattr("db.database.connect_read", connect_read)
    monkeypatch.setattr("services.embeddings.embeddings_available", lambda: True)
    monkeypatch.setattr("services.embeddings.encode_texts", MagicMock())

    assert _semantica() == ([], SEMANTICA_ERROR)
    assert ejecuciones == falla_en
