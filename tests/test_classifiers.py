"""Etiquetas y tipo de proyecto de ``services.classification``."""

from __future__ import annotations

import pytest

from services.classification import (
    CPV_NAMES,
    CPV_SUGERIDOS,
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
        (
            "72000000",
            "72000000 · Servicios TI: consultoría, desarrollo de software, Internet y apoyo",
        ),
        ("30200000", "30200000 · Equipo y material informático"),
        # No es del vocabulario: lleva el nombre de su familia más cercana.
        ("48490001", "48490001 · Paquetes de software de contratación administrativa"),
        (None, "—"),
        ("", "—"),
        ("99999999", "99999999"),
    ],
)
def test_cpv_label(codigo: str | None, etiqueta: str) -> None:
    assert cpv_label(codigo) == etiqueta


def test_el_vocabulario_cpv_esta_entero_y_nombra_lo_que_se_sugiere() -> None:
    assert len(CPV_NAMES) == 9454
    assert all(len(codigo) == 8 and nombre.strip() for codigo, nombre in CPV_NAMES.items())
    assert set(CPV_SUGERIDOS) <= CPV_NAMES.keys()


@pytest.mark.parametrize(
    ("codigo", "etiqueta"), [("2", "Servicios"), ("3", "Obras"), (None, "—"), ("99", "99")]
)
def test_tipo_contrato_label(codigo: str | None, etiqueta: str) -> None:
    assert tipo_contrato_label(codigo) == etiqueta
