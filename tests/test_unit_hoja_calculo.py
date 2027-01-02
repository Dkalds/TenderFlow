"""Leer la hoja que sube cualquiera (``shared.hoja_calculo``): formatos y topes."""

from __future__ import annotations

import io
import zipfile
from datetime import datetime
from typing import Any

import openpyxl
import pytest

from shared import hoja_calculo
from shared.hoja_calculo import HojaDemasiadoGrandeError, HojaIlegibleError, leer_hojas


def _xlsx(filas: list[list[Any]], **hojas_ocultas: list[list[Any]]) -> bytes:
    libro = openpyxl.Workbook()
    for fila in filas:
        libro.active.append(fila)
    for nombre, contenido in hojas_ocultas.items():
        oculta = libro.create_sheet(nombre)
        oculta.sheet_state = "hidden"
        for fila in contenido:
            oculta.append(fila)
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


def _con_parte(nombre: str, contenido: bytes) -> bytes:
    salida = io.BytesIO(_xlsx([["a"]]))
    with zipfile.ZipFile(salida, "a", zipfile.ZIP_DEFLATED) as archivo:
        archivo.writestr(nombre, contenido)
    return salida.getvalue()


def _con_pestanas(**pestanas: list[list[Any]]) -> bytes:
    libro = openpyxl.Workbook()
    libro.remove(libro.active)
    for nombre, filas in pestanas.items():
        hoja = libro.create_sheet(nombre)
        for fila in filas:
            hoja.append(fila)
    salida = io.BytesIO()
    libro.save(salida)
    return salida.getvalue()


def test_un_excel_sale_como_texto_a_la_espanola() -> None:
    fecha = datetime(2025, 4, 3)
    datos = _xlsx(
        [["Exp", "Fecha", "Precio"], [], ["007/25", fecha, 12.345], [5.0, None, 1e6]],
        apuntes=[["no", "se", "lee"]],
    )
    [hoja] = leer_hojas(datos)
    assert [(fila.n, fila.celdas) for fila in hoja.filas] == [
        (1, ["Exp", "Fecha", "Precio"]),
        (3, ["007/25", "03/04/2025", "12,35"]),
        (4, ["5", "", "1000000"]),
    ]


def test_cada_pestana_sale_con_su_nombre_y_la_que_no_se_abre_sale_sin_filas() -> None:
    pestanas = {str(anio): [["Exp"], [f"1/{anio}"]] for anio in range(2014, 2026)}
    hojas = leer_hojas(_con_pestanas(**pestanas))
    assert [hoja.nombre for hoja in hojas] == list(pestanas)
    assert [hoja.nombre for hoja in hojas if not hoja.filas] == ["2024", "2025"]
    # Una vacía de las que sí se abren no es una que se quedó sin leer.
    assert [hoja.nombre for hoja in leer_hojas(_con_pestanas(a=[["x"]], b=[]))] == ["a"]


def test_la_dimension_que_declara_la_hoja_no_recorta_lo_que_trae() -> None:
    """Hay programas que la dejan en «A1»: se leía una fila y el resto se perdía sin aviso."""
    salida = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(_xlsx([["Exp", "Estado"], ["1/25", "Ganada"]]))) as buena,
        zipfile.ZipFile(salida, "w") as mala,
    ):
        for parte in buena.namelist():
            contenido = buena.read(parte)
            if parte == "xl/worksheets/sheet1.xml":
                assert b'<dimension ref="A1:B2"' in contenido
                contenido = contenido.replace(b'ref="A1:B2"', b'ref="A1"')
            mala.writestr(parte, contenido)
    [hoja] = leer_hojas(salida.getvalue())
    assert [fila.celdas for fila in hoja.filas] == [["Exp", "Estado"], ["1/25", "Ganada"]]


def test_un_texto_citado_en_miles_de_celdas_tiene_tope_entre_todas_las_pestanas() -> None:
    """Excel guarda el texto una vez y lo cita: 99 KB se convertían en más de un giga."""
    una = [["x" * hoja_calculo.MAX_CELDA] * 50] * 40
    assert len(leer_hojas(_con_pestanas(a=una))) == 1
    datos = _con_pestanas(a=una, b=una, c=una)
    assert len(datos) < 50_000
    with pytest.raises(HojaDemasiadoGrandeError, match="demasiado texto"):
        leer_hojas(datos)


def test_una_formula_no_se_evalua_y_sin_resultado_guardado_queda_vacia() -> None:
    [(_, [fila])] = leer_hojas(_xlsx([["a", '=WEBSERVICE("http://x")', "b"]]))
    assert fila.celdas == ["a", "", "b"]


@pytest.mark.parametrize("codificacion", ["utf-8-sig", "cp1252", "utf-16"])
def test_un_csv_de_excel_se_lee_en_sus_tres_codificaciones(codificacion: str) -> None:
    datos = 'Órgano;Precio €\r\n"Ayto.; de Ávila";1.000,50\r\n;\r\n'.encode(codificacion)
    [hoja] = leer_hojas(datos)
    assert [fila.celdas for fila in hoja.filas] == [
        ["Órgano", "Precio €"],
        ["Ayto.; de Ávila", "1.000,50"],
    ]


def test_el_separador_puede_venir_declarado() -> None:
    [hoja] = leer_hojas(b"sep=|\r\na;1|b\r\n")
    assert hoja.filas[0].celdas == ["a;1", "b"]


@pytest.mark.parametrize(
    "datos",
    [
        b"\xd0\xcf\x11\xe0" + b"\0" * 600,  # .xls
        b"PK\x03\x04 no es un zip",
        b"%PDF-1.7\x00\x01",
        b"\r\n;;\r\n",
        _con_parte("xl/extra.xml", b'<!DOCTYPE x [<!ENTITY a "aaaa">]><x>&a;</x>'),
    ],
    ids=["xls", "zip_roto", "pdf", "vacio", "doctype"],
)
def test_lo_que_no_es_una_hoja_se_rechaza_con_su_motivo(datos: bytes) -> None:
    with pytest.raises(HojaIlegibleError):
        leer_hojas(datos)


def test_una_bomba_de_compresion_no_llega_a_abrirse() -> None:
    bomba = _con_parte("xl/media/image1.bin", b"\0" * (41 * 1024 * 1024))
    assert len(bomba) < 100_000
    with pytest.raises(HojaDemasiadoGrandeError, match="al abrirlo"):
        leer_hojas(bomba)


def test_pasarse_de_filas_o_de_tamano_es_un_error_y_no_un_recorte() -> None:
    de_mas = hoja_calculo.MAX_FILAS + hoja_calculo.MARGEN_TITULOS + 1
    with pytest.raises(HojaDemasiadoGrandeError, match="filas"):
        leer_hojas(b"a;b\r\n" * de_mas)
    with pytest.raises(HojaDemasiadoGrandeError, match="MB"):
        leer_hojas(b"a" * (hoja_calculo.MAX_BYTES + 1))
