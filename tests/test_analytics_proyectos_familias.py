"""Proyectos y módulos agrupados por familias de la taxonomía (``config/keywords.py``).

Una familia es una categoría de la taxonomía; un fabricante cuenta en la de su
línea de producto y los transversales en ninguna. Los módulos SAP son el
desglose de ERP: ver ``test_analytics_proyectos_modulos.py``.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from config.keywords import (
    FAMILIA_DE_FABRICANTE,
    FAMILIAS_TECNOLOGICAS,
    TECH_CATEGORIAS,
    TECH_LABEL_TIPO,
    codigos_de_familia,
    etiqueta_familia,
)
from services.analytics.proyectos_modulos import ProyectosModulosFilters, get_proyectos_modulos
from tests.analitica_comun import dia, sembrar

TRANSVERSALES = {"ORACLE", "MICROSOFT", "IBM", "SERVICENOW", "SOPRA"}


def test_las_familias_son_las_categorias_de_la_taxonomia_en_su_orden():
    categorias = [label for label, tipo in TECH_LABEL_TIPO.items() if tipo == "categoria"]
    assert list(FAMILIAS_TECNOLOGICAS) == categorias
    assert FAMILIAS_TECNOLOGICAS[:2] == ("ERP", "CRM")
    # Las nueve que nombra el producto.
    assert set(FAMILIAS_TECNOLOGICAS) >= {
        "ERP",
        "CRM",
        "CLOUD_INFRA",
        "CIBERSEGURIDAD",
        "DATOS_IA",
        "DESARROLLO",
        "GIS",
        "SANIDAD_DIGITAL",
        "ADMIN_ELECTRONICA",
    }


def test_la_etiqueta_de_una_familia_no_dice_generico():
    # «ERP (genérico)» nombra el label sin fabricante; la familia incluye a SAP, Unit4…
    assert etiqueta_familia("ERP") == "ERP"
    assert etiqueta_familia("CRM") == "CRM"
    assert etiqueta_familia("CLOUD_INFRA") == TECH_CATEGORIAS["CLOUD_INFRA"]


def test_cada_fabricante_cuenta_en_una_familia_o_en_ninguna():
    assert set(FAMILIA_DE_FABRICANTE.values()) <= set(FAMILIAS_TECNOLOGICAS)
    assert FAMILIA_DE_FABRICANTE["SAP"] == "ERP"
    assert FAMILIA_DE_FABRICANTE["SALESFORCE"] == "CRM"
    # Los que venden en varias familias no se reparten por intuición.
    assert TRANSVERSALES.isdisjoint(FAMILIA_DE_FABRICANTE)
    fabricantes = {label for label, tipo in TECH_LABEL_TIPO.items() if tipo == "fabricante"}
    assert set(FAMILIA_DE_FABRICANTE) | TRANSVERSALES == fabricantes


def test_codigos_de_una_familia_son_su_categoria_y_sus_fabricantes():
    assert codigos_de_familia("ERP") == ["ERP", "SAP", "UNIT4", "SAGE", "INFOR"]
    assert codigos_de_familia("CRM") == ["CRM", "SALESFORCE"]
    assert codigos_de_familia("GIS") == ["GIS"]


def _sembrar(*filas: tuple[str, str, str | None, float | None, int]) -> None:
    """Filas ``(id, título, tecnología, importe, días desde la publicación)``."""
    sembrar(
        *(
            {
                "id_externo": id_externo,
                "titulo": titulo,
                "tecnologia": tecnologia,
                "importe": importe,
                "fecha_publicacion": dia(-hace),
            }
            for id_externo, titulo, tecnologia, importe, hace in filas
        ),
        estado="PUB",
    )


@pytest.fixture()
def corpus(tmp_db) -> None:
    _sembrar(
        ("F1", "Implantación SAP S/4HANA", "SAP", 500_000.0, 30),
        ("F2", "Suministro de un ERP", "ERP", 100_000.0, 30),
        ("F3", "SOC y SAP Ariba", "SAP,CIBERSEGURIDAD", 200_000.0, 30),
        ("F4", "Plataforma Salesforce", "SALESFORCE", 80_000.0, 30),
        ("F5", "Licencias Oracle Database", "ORACLE", 60_000.0, 30),
        ("F6", "Limpieza de edificios", None, 900_000.0, 30),
    )


@pytest.mark.usefixtures("corpus")
def test_agrupa_por_familia_con_los_fabricantes_dentro():
    result = get_proyectos_modulos(ProyectosModulosFilters())

    # De mayor a menor, y una familia sin licitaciones no se pinta como un cero.
    assert result.familias[0].familia == "ERP"
    assert {f.familia: f.count for f in result.familias} == {
        "ERP": 3,  # el ERP genérico y lo de SAP (F1, F2, F3)
        "CRM": 1,
        "CIBERSEGURIDAD": 1,
    }
    erp = result.familias[0]
    assert erp.etiqueta == "ERP"
    assert erp.importe == 800_000.0
    assert erp.importe_medio == round(800_000.0 / 3, 2)

    # F3 cuenta en dos familias y una sola vez en los totales.
    assert result.total == 6
    assert result.total_con_familia == 4  # Oracle es transversal y la limpieza no es TI
    assert result.menciones_familia == 5
    assert result.importe_con_familia == 880_000.0
    assert result.ticket_medio_familia == 220_000.0
    assert result.pct_con_familia == round(4 / 6 * 100, 2)
    assert result.familias_por_licitacion == 1.25
    assert result.fabricantes_sin_familia == sorted(TECH_CATEGORIAS[f] for f in TRANSVERSALES)


@pytest.mark.usefixtures("corpus")
def test_los_modulos_sap_son_un_desglose_de_lo_etiquetado_sap():
    # «financiero» es una keyword de SAP FI, pero esto no es SAP.
    _sembrar(("F7", "Asesoramiento financiero externo", "DESARROLLO", 40_000.0, 30))

    result = get_proyectos_modulos(ProyectosModulosFilters())

    modulos = {m.modulo: m for m in result.modulos}
    assert "FI" not in modulos
    assert modulos["S/4HANA"].count == 1
    assert modulos["Ariba"].count == 1
    assert result.total_sap == 2
    assert result.total_clasificados == 2
    assert result.pct_sap_con_modulo == 100.0


def test_la_familia_que_mas_crece(tmp_db):
    _sembrar(
        ("Y1", "SOC", "CIBERSEGURIDAD", None, 20),
        ("Y2", "SIEM", "CIBERSEGURIDAD", None, 40),
        ("Y3", "EDR", "CIBERSEGURIDAD", None, 400),
        ("Y4", "ERP", "ERP", None, 30),
        ("Y5", "ERP", "ERP", None, 380),
        ("Y6", "ERP", "ERP", None, 390),
    )

    top = get_proyectos_modulos(ProyectosModulosFilters()).top_familia_yoy

    assert top is not None
    assert top.familia == "CIBERSEGURIDAD"
    assert top.etiqueta == "Ciberseguridad"
    assert top.crecimiento_pct == 100.0
    assert top.n_act == 2


@pytest.mark.usefixtures("corpus")
def test_el_filtro_de_fechas_acota_las_familias():
    _sembrar(("F8", "Visor GIS", "GIS", None, 400))

    result = get_proyectos_modulos(
        ProyectosModulosFilters(fecha_desde=(datetime.now(UTC) - timedelta(days=90)).date())
    )

    assert "GIS" not in {f.familia for f in result.familias}
    assert result.total_con_familia == 4
