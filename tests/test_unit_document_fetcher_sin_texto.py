"""PDF escaneado: cuándo no hay capa de texto y qué se le dice a quien pide la ficha.

Que la fila acabe en ``sin_texto``, en ``test_document_fetcher.py``.
"""

from __future__ import annotations

from typing import Any

import pytest

import scraper.document_fetcher as df
from scraper.document_fetcher import CONTENT_TYPE_ZIP, PdfSinTextoError, _tiene_texto
from services.rag import fact_sheet
from tests.documentos_comun import FRASE, binario, texto_de, zip_de


@pytest.mark.parametrize(
    ("paginas", "hay_texto"),
    [
        # Vacío, paginación estampada o puntuación: sin letras no hay texto.
        ([], False),
        (["", "   ", "\n"], False),
        (["1", "2", "3", "- 4 -", "...."], False),
        (["12345678901234567890"], False),
        (["Objeto del contrato"], True),
        (["", "", "Cláusula primera"], True),
        (["Pág", "ina uno"], True),
    ],
)
def test_que_cuenta_como_capa_de_texto(paginas, hay_texto):
    assert _tiene_texto(paginas) is hay_texto


def test_un_zip_solo_con_escaneados_es_sin_texto_y_con_uno_legible_se_extrae(monkeypatch):
    monkeypatch.setattr(df, "_ocr_pdf", lambda _datos: None)
    escaneado = binario("pliego_escaneado.pdf")
    with pytest.raises(PdfSinTextoError, match="2 de 2 entradas"):
        texto_de(zip_de({"1.pdf": escaneado, "2.pdf": escaneado}), CONTENT_TYPE_ZIP)

    legible = {"a-escaneado.pdf": escaneado, "b-texto.pdf": binario("pliego_con_texto.pdf")}
    texto = texto_de(zip_de(legible), CONTENT_TYPE_ZIP)
    assert "b-texto.pdf" in texto.splitlines()[0]
    assert FRASE in texto


@pytest.mark.parametrize(
    ("estados", "dice", "calla"),
    [
        (["sin_texto"], ["escaneado sin capa de texto", "OCR"], "caducan"),
        (["sin_texto", "sin_texto", "pending"], ["2 de los 3 pliegos"], "caducan"),
        # Con errores de descarga manda el mensaje de siempre.
        (["sin_texto", "error"], ["descargas fallaron"], "OCR"),
    ],
)
def test_la_ficha_dice_que_falta_ocr(monkeypatch, estados, dice, calla):
    class _Repo:
        def list_by_licitacion(self, _licitacion_id: str) -> list[dict[str, Any]]:
            return [{"tipo": "legal", "status": estado} for estado in estados]

    monkeypatch.setattr(fact_sheet, "DocumentosRepository", _Repo)
    detalle = fact_sheet._missing_pages_detail("EXP-1", {"attempted": 0})
    assert all(frase in detalle for frase in dice)
    assert calla not in detalle
