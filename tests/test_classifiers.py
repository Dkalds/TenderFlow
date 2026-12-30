"""Etiquetas y tipo de proyecto de ``services.classification``."""

from __future__ import annotations

import pytest

from services.classification import (
    cpv_label,
    detect_project_type,
    estado_label,
    tipo_contrato_label,
)


@pytest.mark.parametrize(
    ("titulo", "tipo"),
    [
        ("Servicio de mantenimiento SAP", "Mantenimiento"),
        ("Servicio de soporte técnico SAP", "Mantenimiento"),
        ("Implantación SAP S/4HANA", "Implantación"),
        ("Migración a SAP S/4HANA", "Implantación"),
        ("Suministro de licencias SAP", "Licencias"),
        ("Consultoría SAP especializada", "Consultoría"),
        ("Desarrollo de programación ABAP", "Desarrollo"),
        ("Formación en SAP para empleados", "Formación"),
        ("Proyecto SAP genérico sin más", "Sin clasificar"),
        (None, "Sin clasificar"),
        ("", "Sin clasificar"),
    ],
)
def test_detect_project_type(titulo: str | None, tipo: str) -> None:
    assert detect_project_type(titulo) == tipo


@pytest.mark.parametrize(
    ("codigo", "etiqueta"),
    [
        ("PUB", "Publicada"),
        (" PUB ", "Publicada"),
        ("RES", "Resuelta"),
        ("ADJ", "Adjudicada"),
        ("XYZ", "XYZ"),
        (None, "Desconocido"),
    ],
)
def test_estado_label(codigo: str | None, etiqueta: str) -> None:
    assert estado_label(codigo) == etiqueta


@pytest.mark.parametrize(
    ("codigo", "etiqueta"),
    [
        ("72000000", "72000000 · Servicios TI: consultoría, desarrollo, internet"),
        (None, "—"),
        ("", "—"),
        ("99999999", "99999999"),
    ],
)
def test_cpv_label(codigo: str | None, etiqueta: str) -> None:
    assert cpv_label(codigo) == etiqueta


@pytest.mark.parametrize(
    ("codigo", "etiqueta"), [("2", "Servicios"), ("3", "Obras"), (None, "—"), ("99", "99")]
)
def test_tipo_contrato_label(codigo: str | None, etiqueta: str) -> None:
    assert tipo_contrato_label(codigo) == etiqueta
