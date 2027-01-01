"""DOCX con la biblioteca estándar: ``word/document.xml`` sin ``python-docx``.

La imagen de la API no lo trae (arrastra ``lxml``). Los binarios se construyen
aquí para que cada caso diga qué trae el fichero.
"""

from __future__ import annotations

import sys

import pytest

from scraper._document_extractors import (
    CONTENT_TYPE_DOCX,
    DocumentFetchError,
    UnsupportedDocumentError,
)
from tests.documentos_comun import texto_de, zip_de

_NS = (
    'xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main" '
    'xmlns:mc="http://schemas.openxmlformats.org/markup-compatibility/2006" '
    'xmlns:m="http://schemas.openxmlformats.org/officeDocument/2006/math"'
)


def _docx(cuerpo: str, *, prologo: str = "") -> bytes:
    xml = f'<?xml version="1.0"?>{prologo}<w:document {_NS}><w:body>{cuerpo}</w:body></w:document>'
    return zip_de({"[Content_Types].xml": b"<Types/>", "word/document.xml": xml.encode()})


def _p(*runs: str) -> str:
    return "<w:p>" + "".join(f"<w:r>{r}</w:r>" for r in runs) + "</w:p>"


def _sdt(propiedades: str, contenido: str) -> str:
    return (
        f"<w:sdt><w:sdtPr>{propiedades}</w:sdtPr><w:sdtContent>{contenido}</w:sdtContent></w:sdt>"
    )


_CUADRO = "<w:txbxContent>" + _p("<w:t>Cuadro</w:t>") + "</w:txbxContent>"


@pytest.mark.parametrize(
    ("cuerpo", "texto"),
    [
        pytest.param(
            _p("<w:t>Antes</w:t>")
            + "<w:tbl><w:tr>"
            + "".join(f"<w:tc>{_p(f'<w:t>{c}</w:t>')}</w:tc>" for c in ("Lote 1", "120.000", ""))
            + "</w:tr></w:tbl>"
            + _p("<w:t>Después</w:t>"),
            "Antes\nLote 1 | 120.000\nDespués",
            id="tablas-en-orden-documental",
        ),
        pytest.param(
            _p(
                '<w:t xml:space="preserve">Plazo: </w:t>',
                "<w:tab/><w:t>30 días</w:t>",
                "<w:br/><w:t>prorrogable</w:t>",
                "<w:t>no</w:t><w:noBreakHyphen/><w:t>sujeto</w:t>",
            ),
            "Plazo: \t30 días\nprorrogableno-sujeto",
            id="runs-con-tabuladores-y-saltos",
        ),
        # Ni paradas de tabulación, ni lo borrado o movido, ni códigos de campo, ni la
        # copia VML del cuadro de texto (que es un párrafo anidado: sale al cerrarse).
        pytest.param(
            '<w:p><w:pPr><w:tabs><w:tab w:val="left" w:pos="720"/></w:tabs></w:pPr>'
            "<w:r><w:t>Importe 100.000</w:t></w:r>"
            "<w:del><w:r><w:delText>Importe 90.000</w:delText></w:r></w:del>"
            "<w:moveFrom><w:r><w:t>texto movido</w:t></w:r></w:moveFrom>"
            '<w:r><w:instrText xml:space="preserve"> PAGE </w:instrText></w:r>'
            f"<w:r><mc:AlternateContent><mc:Choice>{_CUADRO}</mc:Choice>"
            f"<mc:Fallback>{_CUADRO}</mc:Fallback></mc:AlternateContent></w:r></w:p>",
            "Cuadro\nImporte 100.000",
            id="lo-que-no-es-contenido",
        ),
        pytest.param(
            '<w:p><w:r><w:t xml:space="preserve">Procedimiento: </w:t></w:r>'
            + _sdt("<w:showingPlcHdr/>", "<w:r><w:t>Elija un elemento.</w:t></w:r>")
            + '</w:p><w:p><w:r><w:t xml:space="preserve">Lugar: </w:t></w:r>'
            + _sdt("", "<w:r><w:t>Madrid</w:t></w:r>")
            + "</w:p>",
            "Procedimiento:\nLugar: Madrid",
            id="campo-sin-rellenar",
        ),
        pytest.param(
            _sdt(
                '<w:docPartObj><w:docPartGallery w:val="Table of Contents"/></w:docPartObj>',
                _p("<w:t>CLÁUSULA 12</w:t><w:tab/><w:t>14</w:t>"),
            )
            + _p("<w:t>CLÁUSULA 12</w:t>"),
            "CLÁUSULA 12",
            id="indice-automatico",
        ),
        pytest.param(
            "<w:p><w:r><w:t>Cláusula 5</w:t><w:ptab/><w:t>12</w:t></w:r>"
            '<w:r><w:t xml:space="preserve"> Fórmula: </w:t></w:r>'
            "<m:oMath><m:r><m:t>P=Pmax*(Omin/Oi)</m:t></m:r></m:oMath></w:p>",
            "Cláusula 5\t12 Fórmula: P=Pmax*(Omin/Oi)",
            id="tabulacion-posicional-y-formulas",
        ),
    ],
)
def test_texto_que_se_extrae(monkeypatch: pytest.MonkeyPatch, cuerpo: str, texto: str) -> None:
    monkeypatch.setitem(sys.modules, "docx", None)  # `import docx` lanza ImportError
    assert texto_de(_docx(cuerpo), CONTENT_TYPE_DOCX) == texto


@pytest.mark.parametrize(
    ("contenido", "mensaje"),
    [
        # Sin DTD no hay entidades que expandir.
        (
            _docx(
                _p("<w:t>&b;</w:t>"),
                prologo='<!DOCTYPE lol [<!ENTITY a "aaaaaaaaaa"><!ENTITY b "&a;&a;&a;&a;">]>',
            ),
            "DOCTYPE",
        ),
        (zip_de({"[Content_Types].xml": b"<Types/>"}), r"word/document\.xml"),
        (_docx("<w:p><w:r><w:t>sin cerrar</w:r></w:p>"), "DOCX corrupto"),
        (_docx(_p("<w:t>  </w:t>")), "sin texto"),
        (b"esto no es un docx", "DOCX"),
    ],
    ids=["doctype", "sin-parte-principal", "xml-roto", "vacio", "no-es-un-zip"],
)
def test_un_docx_ilegible_es_error_y_no_un_formato_sin_soporte(
    contenido: bytes, mensaje: str
) -> None:
    with pytest.raises(DocumentFetchError, match=mensaje) as exc:
        texto_de(contenido, CONTENT_TYPE_DOCX)
    assert not isinstance(exc.value, UnsupportedDocumentError)
