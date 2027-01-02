"""El lector del registro público de certificados ENS del CCN (``scraper.registro_ens``)."""

from __future__ import annotations

import json
from datetime import date

import pytest

from scraper.registro_ens import leer

NIF = "B12345674"  # pragma: allowlist secret
ID = "51da0866-e98b-49d1-8219-7b6ddd913c2c"


def fila(**cambios: str | None) -> dict[str, str | None]:
    return {
        "description": "<p>Un sistema;<br>var rowData</p>",
        "grantDate": "17/12/2026",
        "dueDate": "17/12/2028",
        "extensionDate": None,
        "systemCategory": "MEDIA",
        "downloadFilePath": f"/amparo/API/public/certificaciones/{ID}/download",
        "extraDataEntityName": "GRUPO ACME",
        "extraDataCompanyName": " ACME  &amp; HIJOS, S.L. ",
        "extraDataSiteURL": "https://acme.example/",
        "extraDataCifNif": "B-12.345.674",
        "extraDataDirection": "CALLE  SOL, 1 ",
        "extraDataLocality": " GRANADA",
        "extraDataEntityType": "Empresas certificadas",
    } | cambios


def pagina(*filas: dict[str, str | None]) -> str:
    datos = json.dumps(filas, ensure_ascii=False)
    return f"<html><script>\n var rowData = {datos};\n var otra = [];</script></html>"


def test_lee_una_empresa_con_su_categoria_y_sus_fechas():
    (uno,) = leer(pagina(fila()))
    assert uno.certificado_id == ID
    assert uno.nif == NIF
    # La razón social: «extraDataEntityName» es a menudo la marca o el grupo.
    assert uno.nombre == "ACME & HIJOS, S.L."
    assert (uno.domicilio, uno.localidad) == ("CALLE SOL, 1", "GRANADA")
    assert uno.web == "https://acme.example/"
    assert uno.categoria == "MEDIA"
    assert (uno.concedido_en, uno.caduca_en) == (date(2026, 12, 17), date(2028, 12, 17))


def test_la_categoria_basica_pierde_la_tilde_y_lo_vacio_no_es_un_dato():
    (uno,) = leer(
        pagina(
            fila(
                systemCategory="BÁSICA",
                extraDataCompanyName=None,
                extraDataDirection=" ",
                extraDataLocality=None,
                extraDataSiteURL="",
            )
        )
    )
    assert uno.categoria == "BASICA"
    assert uno.nombre == "GRUPO ACME"
    assert (uno.domicilio, uno.localidad, uno.web) == (None, None, None)


@pytest.mark.parametrize(
    "nif",
    [
        "12345678Z",
        "P2807900B",
        "Q2818002D",
        "S2833002E",
        "E12345674",
        "H12345674",
        "DE123456789",  # pragma: allowlist secret -- un identificador de ejemplo
        "",
        None,
        "B12345675",
    ],
)
def test_no_guarda_autonomos_entidades_publicas_ni_nif_invalidos(nif):
    assert [c.nif for c in leer(pagina(fila(extraDataCifNif=nif), fila()))] == [NIF]


def test_el_nif_con_el_prefijo_del_iva_es_el_mismo():
    (uno,) = leer(pagina(fila(extraDataCifNif="ESB12345674")))
    assert uno.nif == NIF


def test_de_las_filas_que_no_son_de_empresas_no_guarda_ninguna():
    assert leer(pagina(fila(extraDataEntityType="Entidades Locales"))) == []


def test_con_prorroga_caduca_en_la_mas_lejana():
    (uno,) = leer(pagina(fila(extensionDate="17/03/2029")))
    assert uno.caduca_en == date(2029, 3, 17)


@pytest.mark.parametrize(
    "rara",
    [
        {"dueDate": "pronto"},
        {"grantDate": None},
        {"systemCategory": "SUPERIOR"},
        {"downloadFilePath": None},
        {"extraDataCompanyName": None, "extraDataEntityName": " "},
    ],
)
def test_una_fila_ilegible_no_tumba_las_demas(rara):
    assert len(leer(pagina(fila(**rara), fila()))) == 1


def test_un_caracter_que_postgres_no_admite_se_quita():
    """Con uno solo, el ``INSERT`` rechazaría la lectura entera."""
    (uno,) = leer(pagina(fila(extraDataCompanyName="AC\x00ME, S.L.")))
    assert uno.nombre == "ACME, S.L."


@pytest.mark.parametrize(
    "html", ["<html>Mantenimiento</html>", "var rowData = [ {", 'var rowData = {"a": 1};']
)
def test_una_pagina_que_no_es_el_registro_lanza(html):
    with pytest.raises(ValueError, match="registro"):
        leer(html)
