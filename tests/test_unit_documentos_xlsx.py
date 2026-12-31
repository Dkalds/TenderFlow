"""Lectura de Excel (``.xlsx``) y formatos que se reconocen sin poder leerse."""

from __future__ import annotations

import io
import tracemalloc
import zipfile
from datetime import date, datetime

import openpyxl
import pytest

from config import settings
from scraper import _document_extractors
from scraper._document_extractors import (
    CONTENT_TYPE_PDF,
    CONTENT_TYPE_XLSX,
    CONTENT_TYPE_ZIP,
    DocumentFetchError,
    UnsupportedDocumentError,
    _resolver_content_type,
    supported_content_types,
)
from scraper.document_fetcher import _extract_paginas


def _guardado(libro: openpyxl.Workbook) -> bytes:
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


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
    return _guardado(libro)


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
    with pytest.raises(DocumentFetchError, match="sin texto extraíble"):
        _extract_paginas(_guardado(openpyxl.Workbook()), CONTENT_TYPE_XLSX)


@pytest.mark.parametrize(
    "contenido",
    [b"esto no es un xlsx", _reescrito(_libro(), "xl/workbook.xml", b"<roto")],
    ids=["no_es_zip", "xml_roto"],
)
def test_un_libro_corrupto_es_error_y_no_falta_de_soporte(contenido):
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


def test_una_hoja_con_otra_extension_no_esquiva_el_tope(monkeypatch):
    """Qué parte es una hoja lo dicen las relaciones: ``openpyxl`` leería ``.dat``."""
    salida = io.BytesIO()
    with zipfile.ZipFile(salida, "w", zipfile.ZIP_DEFLATED) as destino:
        destino.writestr("xl/worksheets/sheet1.dat", b"<c/>" * 50_000)
    monkeypatch.setattr(settings, "MAX_DOCUMENT_SIZE_BYTES", 60_000)
    with pytest.raises(DocumentFetchError, match=r"sheet1\.dat"):
        _extract_paginas(salida.getvalue(), CONTENT_TYPE_XLSX)


@pytest.mark.parametrize(("signo", "filas"), [(b"x", 3), (b" ", 100)], ids=["letras", "blancos"])
def test_una_cadena_repetida_en_muchas_celdas_cuenta_entera_en_cada_una(signo, filas):
    """Medido antes del tope: un libro así de 6 KB ocupaba 3,5 GB."""
    ns = b'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    fila = b"<row>" + b'<c t="s"><v>0</v></c>' * 200 + b"</row>"
    hoja = b"<worksheet %s><sheetData>%s</sheetData></worksheet>" % (ns, fila * filas)
    cadena = b'<sst %s><si><t xml:space="preserve">%s</t></si></sst>' % (ns, signo * 1_000_000)
    tipo = b"application/vnd.openxmlformats-officedocument.spreadsheetml.sharedStrings+xml"
    with zipfile.ZipFile(io.BytesIO(_libro())) as original:
        tipos = original.read("[Content_Types].xml").replace(
            b"</Types>",
            b'<Override PartName="/xl/sharedStrings.xml" ContentType="%s"/></Types>' % tipo,
        )
    libro = _reescrito(_libro(), "xl/worksheets/sheet1.xml", hoja)
    salida = io.BytesIO(_reescrito(libro, "[Content_Types].xml", tipos))
    with zipfile.ZipFile(salida, "a", zipfile.ZIP_DEFLATED) as destino:
        destino.writestr("xl/sharedStrings.xml", cadena)

    tracemalloc.start()
    try:
        with pytest.raises(DocumentFetchError, match="excede el máximo de texto"):
            _extract_paginas(salida.getvalue(), CONTENT_TYPE_XLSX)
        _, pico = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert pico < 50_000_000  # copiadas, las 600 celdas son 600 MB


def test_una_hoja_rellena_con_espacios_se_lee(monkeypatch):
    """Los programas que exportan a ancho fijo rellenan cada celda."""
    libro = openpyxl.Workbook()
    for n in range(10):
        libro.active.append([f"Partida {n}".ljust(100)])
    monkeypatch.setattr(settings, "MAX_DOCUMENT_TEXT_CHARS", 200)

    assert _texto(_guardado(libro), CONTENT_TYPE_XLSX).endswith("Partida 8\nPartida 9")


def test_el_tope_de_filas_es_del_libro_y_no_de_cada_hoja(monkeypatch):
    monkeypatch.setattr(_document_extractors, "_XLSX_MAX_FILAS", 5)
    libro = openpyxl.Workbook()
    libro.active["A3"] = "primera"
    libro.create_sheet()["A3"] = "fuera del tope"

    texto = _texto(_guardado(libro), CONTENT_TYPE_XLSX)
    assert "primera" in texto
    assert "fuera del tope" not in texto


def test_un_libro_largo_se_lee_hasta_el_tope_de_paginas(monkeypatch):
    """Lo que no cabe en las páginas ni se lee ni cuenta como texto de más."""
    libro = openpyxl.Workbook()
    for n in range(100):
        libro.active.append([f"Partida {n}"])
    libro.create_sheet("Otra").append(["fuera del tope"])
    monkeypatch.setattr(settings, "MAX_DOCUMENT_PAGES", 1)
    monkeypatch.setattr(settings, "MAX_DOCUMENT_TEXT_CHARS", 500)

    (pagina,) = _extract_paginas(_guardado(libro), CONTENT_TYPE_XLSX)
    assert pagina.texto.splitlines()[1:] == [f"Partida {n}" for n in range(39)]


@pytest.mark.parametrize(
    ("firma", "tipo"),
    [
        (b"Rar!\x1a\x07\x01\x00", "application/x-rar-compressed"),
        (b"7z\xbc\xaf\x27\x1c", "application/x-7z-compressed"),
        (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "application/x-ole-storage"),
    ],
)
def test_lo_que_se_declara_pdf_y_no_lo_es_dice_su_formato(firma, tipo):
    assert _resolver_content_type(firma + b"resto", CONTENT_TYPE_PDF) == tipo
    with pytest.raises(UnsupportedDocumentError):
        _extract_paginas(firma + b"resto", tipo)
    # Un .doc bien declarado conserva su tipo.
    assert _resolver_content_type(firma + b"resto", "application/msword") == "application/msword"
