"""``ensure_documents_ready`` y el mensaje 422 de la ficha, acotados por tipo de documento.

Por defecto solo toca pliegos: las actas de la mesa son referencias que la ficha no
descarga. La lectura del acta pide su tipo con ``tipos={"acta"}``.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from db.repositories.documentos import TIPO_ACTA
from services.rag.fact_sheet import _missing_pages_detail, ensure_documents_ready

_SOLO_ACTAS = frozenset({TIPO_ACTA})


def _doc(documento_id: int, tipo: str, status: str = "pending", **marcas: bool) -> dict[str, Any]:
    return {
        "id": documento_id,
        "tipo": tipo,
        "status": status,
        "sin_publicar": False,
        "rechazado": False,
        **marcas,
    }


_CINCO_ACTAS = [_doc(i, TIPO_ACTA) for i in range(1, 6)]


@pytest.fixture()
def repo() -> Any:
    with patch("services.rag.fact_sheet.DocumentosRepository") as clase:
        yield clase.return_value


@pytest.mark.parametrize(
    ("filas", "opciones", "intentados"),
    [
        ([_doc(1, "legal"), _doc(2, TIPO_ACTA), _doc(3, "technical")], {}, [1, 3]),
        ([_doc(1, TIPO_ACTA), _doc(2, TIPO_ACTA, "error")], {}, []),
        # Los ``error`` se reintentan mientras ningún *pliego* haya llegado a
        # ``extracted``: un acta ya leída no cuenta.
        ([_doc(1, "legal", "error"), _doc(2, TIPO_ACTA, "extracted")], {}, [1]),
        (
            [_doc(1, "legal"), _doc(2, TIPO_ACTA), _doc(3, TIPO_ACTA)],
            {"tipos": _SOLO_ACTAS},
            [2, 3],
        ),
        (_CINCO_ACTAS, {"tipos": _SOLO_ACTAS, "max_documentos": 3}, [1, 2, 3]),
        # ``orden`` decide qué entra en el tope: aquí, primero los pares.
        (
            _CINCO_ACTAS,
            {"tipos": _SOLO_ACTAS, "max_documentos": 3, "orden": lambda f: f["id"] % 2},
            [2, 4, 1],
        ),
        # El tipo manda (legal antes que technical); ``orden`` solo desempata dentro.
        (
            [_doc(1, "technical"), _doc(2, "legal"), _doc(3, "legal")],
            {"orden": lambda f: -f["id"]},
            [3, 2, 1],
        ),
        ([_doc(i, "additional") for i in range(1, 12)], {}, list(range(1, 9))),
    ],
    ids=[
        "por-defecto-sin-actas",
        "solo-actas",
        "acta-extraida-no-es-pliego",
        "tipos-acta",
        "tope",
        "tope-con-orden",
        "orden-dentro-del-tipo",
        "tope-por-defecto-ocho",
    ],
)
def test_ensure_documents_ready_descarga(
    repo: MagicMock, filas: list[dict[str, Any]], opciones: dict[str, Any], intentados: list[int]
) -> None:
    repo.list_by_licitacion.return_value = filas
    with (
        patch("services.rag.fact_sheet._pdf_extraction_available", return_value=True),
        patch("scraper.document_fetcher.fetch_and_extract", return_value="extracted") as fetch,
    ):
        counts = ensure_documents_ready("EXP-1", **opciones)

    assert [llamada.args[0]["id"] for llamada in fetch.call_args_list] == intentados
    assert counts["attempted"] == len(intentados)


@pytest.mark.parametrize(
    ("filas", "conteos", "dice", "calla"),
    [
        (
            [_doc(1, TIPO_ACTA, "error"), _doc(2, TIPO_ACTA)],
            {},
            "no referencia ningún pliego descargable",
            ["descargas fallaron"],
        ),
        (
            [_doc(1, "legal", "error"), _doc(2, TIPO_ACTA, sin_publicar=True)],
            {},
            "(1 de 1 descargas fallaron)",
            ["todavía no ha publicado el pliego"],
        ),
        (
            [_doc(1, "legal", "error", rechazado=True), _doc(2, "technical", "error")],
            {},
            "cortafuegos",
            ["caducan", "formato"],
        ),
        # Los rechazos abren el circuito: «no está respondiendo» mandaría a esperar.
        (
            [_doc(1, "legal", "error", rechazado=True)],
            {"skipped": 1},
            "cortafuegos",
            ["no está respondiendo"],
        ),
    ],
    ids=["solo-actas", "acta-sin-publicar", "rechazo-del-cortafuegos", "circuito-abierto"],
)
def test_missing_pages_detail(
    repo: MagicMock,
    filas: list[dict[str, Any]],
    conteos: dict[str, int],
    dice: str,
    calla: list[str],
) -> None:
    repo.list_by_licitacion.return_value = filas

    detalle = _missing_pages_detail("EXP-1", {"attempted": 0, **conteos})

    assert dice in detalle
    assert [frase for frase in calla if frase in detalle] == []
