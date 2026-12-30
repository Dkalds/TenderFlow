"""Tests para services/classification — clasificadores de datos."""

from __future__ import annotations

import pytest

from services.classification import (
    cpv_label,
    detect_project_type,
    estado_label,
    tipo_contrato_label,
)
from shared.geo import nuts_to_ccaa


@pytest.mark.parametrize(
    ("codigo", "ccaa"),
    [
        pytest.param("ES300", "Madrid", id="nuts3"),
        pytest.param("ES211", "País Vasco", id="nuts3-pais-vasco"),
        pytest.param("ES611", "Andalucía", id="nuts3-andalucia"),
        pytest.param("ES30", "Madrid", id="nuts2-por-prefijo"),
        pytest.param("es300", "Madrid", id="minusculas"),
        pytest.param(" ES300 ", "Madrid", id="espacios"),
        pytest.param("XX999", None, id="inexistente"),
        pytest.param("", None, id="vacio"),
        pytest.param(None, None, id="none"),
    ],
)
def test_nuts_to_ccaa(codigo, ccaa):
    assert nuts_to_ccaa(codigo) == ccaa


@pytest.mark.parametrize(
    ("texto", "tipo"),
    [
        pytest.param("Servicio de mantenimiento SAP", "Mantenimiento", id="mantenimiento"),
        pytest.param("Servicio de soporte técnico SAP", "Mantenimiento", id="soporte"),
        pytest.param("Implantación SAP S/4HANA", "Implantación", id="implantacion"),
        pytest.param("Migración a SAP S/4HANA", "Implantación", id="migracion"),
        pytest.param("Suministro de licencias SAP", "Licencias", id="licencias"),
        pytest.param("Consultoría SAP especializada", "Consultoría", id="consultoria"),
        pytest.param("Desarrollo de programación ABAP", "Desarrollo", id="desarrollo"),
        pytest.param("Formación en SAP para empleados", "Formación", id="formacion"),
        pytest.param("Proyecto SAP genérico sin más", "Sin clasificar", id="sin-tipo"),
        pytest.param("", "Sin clasificar", id="vacio"),
        pytest.param(None, "Sin clasificar", id="none"),
    ],
)
def test_detect_project_type(texto, tipo):
    assert detect_project_type(texto) == tipo


class TestEstadoLabel:
    def test_pub(self):
        assert estado_label("PUB") == "Publicada"

    def test_res(self):
        assert estado_label("RES") == "Resuelta"

    def test_adj(self):
        assert estado_label("ADJ") == "Adjudicada"

    def test_codigo_desconocido_devuelve_codigo(self):
        assert estado_label("XYZ") == "XYZ"

    def test_none_devuelve_desconocido(self):
        assert estado_label(None) == "Desconocido"

    def test_con_espacios(self):
        assert estado_label(" PUB ") == "Publicada"


class TestCpvLabel:
    def test_codigo_exacto(self):
        label = cpv_label("72000000")
        assert "72000000" in label
        assert "TI" in label or "consultoría" in label.lower() or "Servicios" in label

    def test_codigo_none_devuelve_dash(self):
        assert cpv_label(None) == "—"

    def test_codigo_vacio_devuelve_dash(self):
        assert cpv_label("") == "—"

    def test_codigo_desconocido_devuelve_codigo(self):
        assert cpv_label("99999999") == "99999999"


class TestTipoContratoLabel:
    def test_servicios(self):
        assert tipo_contrato_label("2") == "Servicios"

    def test_obras(self):
        assert tipo_contrato_label("3") == "Obras"

    def test_none_devuelve_dash(self):
        assert tipo_contrato_label(None) == "—"

    def test_codigo_desconocido(self):
        result = tipo_contrato_label("99")
        assert "99" in result
