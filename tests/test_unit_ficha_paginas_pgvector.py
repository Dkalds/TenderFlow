"""Selección de páginas de la ficha por pgvector, detrás de ``PLIEGO_FACTS_PAGINAS_PGVECTOR``.

Lo que se fija es el cableado —apagado no toca embeddings; encendido ordena por
la cercanía de los chunks a las consultas de familia; cualquier fallo cae a los
términos— y no la calidad de la selección, que se mide contra el golden de fichas.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

from config import settings
from services.rag import fact_sheet as fs

#: La página 1 gana por términos («solvencia», «criterios»); la 2 no tiene ninguno.
_PAGINAS: list[dict[str, Any]] = [
    {"documento_id": 1, "page_number": numero, "tipo": "additional", "texto": texto}
    for numero, texto in (
        (1, "Criterios de adjudicación y solvencia técnica del contratista."),
        (2, "Texto que ninguna lista de términos reconoce."),
    )
]


@pytest.mark.parametrize(
    ("puntuacion", "elegida"),
    [({(1, 2): 0.9}, 2), (None, 1)],
    ids=["manda_la_puntuacion", "sin_ella_mandan_los_terminos"],
)
def test_orden_de_las_paginas(puntuacion: Any, elegida: int) -> None:
    paginas = fs._select_pages(_PAGINAS, puntuacion=puntuacion, max_paginas=1)
    assert [p["page_number"] for p in paginas] == [elegida]


def test_apagado_no_toca_los_embeddings(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "PLIEGO_FACTS_PAGINAS_PGVECTOR", False, raising=False)
    puntuar = MagicMock()
    monkeypatch.setattr(fs, "_puntuacion_pgvector", puntuar)

    assert [p["page_number"] for p in fs._seleccion_general("L", _PAGINAS)] == [1, 2]
    puntuar.assert_not_called()


@pytest.fixture()
def buscar(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """Enciende el flag y devuelve la búsqueda por embedding del repositorio."""
    monkeypatch.setattr(settings, "PLIEGO_FACTS_PAGINAS_PGVECTOR", True, raising=False)
    monkeypatch.setattr("services.embeddings.embeddings_available", lambda: True)
    monkeypatch.setattr(
        "services.embeddings.encode_texts", lambda textos: [[0.1, 0.2] for _ in textos]
    )
    repo = MagicMock()
    monkeypatch.setattr(fs, "DocumentosRepository", lambda: repo)
    return repo.search_chunks_by_embedding


def _puntuacion_usada(monkeypatch: pytest.MonkeyPatch) -> object:
    """La ``puntuacion`` con la que ``_seleccion_general`` llama a ``_select_pages``."""
    seleccionar = MagicMock(return_value=_PAGINAS)
    monkeypatch.setattr(fs, "_select_pages", seleccionar)
    fs._seleccion_general("L", _PAGINAS)
    return seleccionar.call_args.kwargs.get("puntuacion")


def test_encendido_puntua_cada_pagina_con_su_mejor_chunk(
    monkeypatch: pytest.MonkeyPatch, buscar: MagicMock
) -> None:
    buscar.return_value = [
        {"documento_id": 1, "page_number": pagina, "score": score}
        for pagina, score in ((2, 0.8), (2, 0.3), (None, 0.99))
    ]

    assert fs._puntuacion_pgvector("L") == {(1, 2): 0.8}
    assert buscar.call_count == len(fs._CONSULTAS_FAMILIA)
    assert _puntuacion_usada(monkeypatch) == {(1, 2): 0.8}


@pytest.mark.parametrize(
    "respuesta",
    [{"return_value": []}, {"side_effect": RuntimeError("dimensión distinta")}],
    ids=["sin_chunks", "fallo"],
)
def test_sin_chunks_o_con_fallo_cae_a_los_terminos(
    monkeypatch: pytest.MonkeyPatch, buscar: MagicMock, respuesta: dict[str, Any]
) -> None:
    buscar.configure_mock(**respuesta)

    assert fs._puntuacion_pgvector("L") is None
    assert _puntuacion_usada(monkeypatch) is None


def test_sin_motor_de_embeddings_no_consulta(
    monkeypatch: pytest.MonkeyPatch, buscar: MagicMock
) -> None:
    monkeypatch.setattr("services.embeddings.embeddings_available", lambda: False)

    assert fs._puntuacion_pgvector("L") is None
    buscar.assert_not_called()
