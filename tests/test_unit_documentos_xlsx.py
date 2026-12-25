"""Lectura de Excel (``.xlsx``) y formatos que se reconocen sin poder leerse."""

from __future__ import annotations

import io
import zipfile
from datetime import date, datetime

import openpyxl
import pytest

from config import settings
from scraper.document_fetcher import (
    CONTENT_TYPE_PDF,
    CONTENT_TYPE_XLSX,
    CONTENT_TYPE_ZIP,
    DocumentFetchError,
    UnsupportedDocumentError,
    _extract_paginas,
    _resolver_content_type,
    supported_content_types,
)


def _libro() -> bytes:
    libro = openpyxl.Workbook()
    precios = libro.active
    precios.title = "Precios"
    precios.append(["Perfil", "Horas", "Precio/hora", "Desde"])
    precios.append(["Consultor SAP", 1800, 0.1 + 0.2, datetime(2027, 1, 15)])
    precios.append([None, None, None, None])
    precios.append(["Total", 1800.0, "=B2*C2", date(2027, 2, 1)])
    oculta = libro.create_sheet("Calculos")
    oculta.append(["dato interno"])
    oculta.sheet_state = "hidden"
    libro.create_sheet("Vacia")
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


def _texto(contenido: bytes, tipo: str) -> str:
    return "\n".join(p.texto for p in _extract_paginas(contenido, tipo))


def _reescrito(contenido: bytes, parte: str, datos: bytes) -> bytes:
    salida = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(contenido)) as origen, zipfile.ZipFile(salida, "w") as destino:
        for info in origen.infolist():
            destino.writestr(
                info.filename, datos if info.filename == parte else origen.read(info.filename)
            )
    return salida.getvalue()


def test_lee_las_filas_de_las_hojas_visibles():
    texto = _texto(_libro(), CONTENT_TYPE_XLSX)

    assert "Precios" in texto.splitlines()[0]
    assert "Perfil | Horas | Precio/hora | Desde" in texto
    # 0.1 + 0.2 no sale como 0.30000000000000004 ni la fecha con su medianoche.
    assert "Consultor SAP | 1800 | 0.3 | 2027-01-15" in texto
    assert "dato interno" not in texto
    assert "Vacia" not in texto


def test_dentro_de_un_zip_tambien():
    salida = io.BytesIO()
    with zipfile.ZipFile(salida, "w") as archivo:
        archivo.writestr("anexos/precios.xlsx", _libro())
    assert "Consultor SAP" in _texto(salida.getvalue(), CONTENT_TYPE_ZIP)


def test_la_firma_manda_sobre_el_tipo_declarado():
    assert _resolver_content_type(_libro(), "application/octet-stream") == CONTENT_TYPE_XLSX
    assert CONTENT_TYPE_XLSX in supported_content_types()


def test_un_libro_sin_datos_es_error():
    vacio = io.BytesIO()
    openpyxl.Workbook().save(vacio)
    with pytest.raises(DocumentFetchError, match="sin texto extraíble"):
        _extract_paginas(vacio.getvalue(), CONTENT_TYPE_XLSX)


@pytest.mark.parametrize("contenido", [b"esto no es un xlsx", None])
def test_un_libro_corrupto_es_error_y_no_falta_de_soporte(contenido):
    if contenido is None:
        contenido = _reescrito(_libro(), "xl/workbook.xml", b"<roto")
    with pytest.raises(DocumentFetchError, match="XLSX corrupto") as exc:
        _extract_paginas(contenido, CONTENT_TYPE_XLSX)
    assert not isinstance(exc.value, UnsupportedDocumentError)


def test_un_doctype_no_llega_a_openpyxl():
    bomba = b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><worksheet>&a;</worksheet>'
    with pytest.raises(DocumentFetchError, match=r"DTD|DOCTYPE"):
        _extract_paginas(_reescrito(_libro(), "xl/worksheets/sheet1.xml", bomba), CONTENT_TYPE_XLSX)


def test_lo_descomprimido_tiene_tope(monkeypatch):
    monkeypatch.setattr(settings, "MAX_DOCUMENT_SIZE_BYTES", 500)
    with pytest.raises(DocumentFetchError, match="XLSX"):
        _extract_paginas(_libro(), CONTENT_TYPE_XLSX)


@pytest.mark.parametrize(
    ("firma", "tipo"),
    [
        (b"Rar!\x1a\x07\x01\x00", "application/x-rar-compressed"),
        (b"7z\xbc\xaf\x27\x1c", "application/x-7z-compressed"),
        (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "application/x-ole-storage"),
    ],
)
def test_lo_que_se_declara_pdf_y_no_lo_es_dice_su_formato(firma, tipo):
    """Seis de los 20 PDF «corruptos» que se miraron eran esto."""
    assert _resolver_content_type(firma + b"resto", CONTENT_TYPE_PDF) == tipo
    with pytest.raises(UnsupportedDocumentError):
        _extract_paginas(firma + b"resto", tipo)
    # Un .doc bien declarado conserva su tipo.
    assert _resolver_content_type(firma + b"resto", "application/msword") == "application/msword"
