"""Desglose por módulos SAP: detección, YoY, tipo por estado, CPV y sus denominadores.

La detección corre en el motor (``titulo ~* patrón``). Los conteos son por
licitación salvo ``menciones_modulo``, que cuenta una vez por módulo.
"""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta

import pytest

from services.analytics.proyectos_modulos import (
    _MODULE_SQL_PATTERNS,
    ProyectosModulosFilters,
    get_proyectos_modulos,
)
from tests.analitica_comun import dia, sembrar


@pytest.mark.parametrize(
    ("titulo", "modulo"),
    [
        ("Implantación SAP Ariba", "Ariba"),
        ("Soporte SuccessFactors nómina", "SuccessFactors"),
        ("migración a s/4hana", "S/4HANA"),
        ("Obra civil del edificio", None),
        ("", None),
    ],
)
def test_patrones_de_modulo(titulo, modulo):
    detectados = {
        nombre
        for nombre, patron in _MODULE_SQL_PATTERNS.items()
        if re.search(patron, titulo, re.IGNORECASE)
    }
    assert modulo in detectados if modulo else not detectados


def _sembrar(*filas: tuple[str, str, float], **campos) -> None:
    """Licitaciones SAP de servicios publicadas hace 30 días, por ``(id, título, importe)``."""
    base = {
        "estado": "PUB",
        "fecha_publicacion": dia(-30),
        "tipo_contrato": "2",
        "cpv": "72000000",
        "tecnologia": "SAP",
    }
    sembrar(
        *({"id_externo": i, "titulo": titulo, "importe": imp} for i, titulo, imp in filas),
        **{**base, **campos},
    )


@pytest.fixture()
def ariba(tmp_db) -> None:
    """Tres licitaciones de Ariba, una del año anterior, y una obra sin módulo."""
    _sembrar(("L1", "Implantación SAP Ariba", 100_000.0), estado="ADJ")
    _sembrar(("L2", "Ampliación SAP Ariba fase II", 200_000.0), fecha_publicacion=dia(-60))
    _sembrar(
        ("L3", "Renovación SAP Ariba", 80_000.0),
        estado="ADJ",
        fecha_publicacion=dia(-400),
        cpv="48000000",
    )
    _sembrar(("L4", "Obra civil del edificio", 999_000.0), tipo_contrato="3", cpv="45000000")


@pytest.mark.usefixtures("ariba")
def test_modulos_yoy_tipos_y_cpv():
    result = get_proyectos_modulos(ProyectosModulosFilters())

    (modulo,) = result.modulos
    assert (modulo.modulo, modulo.count, modulo.importe) == ("Ariba", 3, 380_000.0)
    # El importe SAP excluye la obra civil, que no clasifica.
    assert result.total_clasificados == 3
    assert result.importe_total_sap == 380_000.0
    assert result.ticket_medio_sap == round(380_000.0 / 3, 2)

    # Dos menciones el último año contra una el anterior.
    assert result.top_modulo_yoy is not None
    assert result.top_modulo_yoy.modulo == "Ariba"
    assert result.top_modulo_yoy.crecimiento_pct == 100.0
    assert result.top_modulo_yoy.n_act == 2

    assert {t.tipo: t.count for t in result.tipos_proyecto} == {"2": 3, "3": 1}
    # El estado sale con su etiqueta; el tipo, con su código.
    assert {(e.tipo, e.estado): e.n for e in result.tipo_estado} == {
        ("2", "Adjudicada"): 2,
        ("2", "Publicada"): 1,
        ("3", "Publicada"): 1,
    }

    assert (result.cpv[0].cpv, result.cpv[0].count) == ("72000000", 2)
    assert all(c.cpv_desc and isinstance(c.cpv_desc, str) for c in result.cpv)


@pytest.mark.usefixtures("ariba")
def test_filtro_de_fechas():
    hace_90_dias = (datetime.now(UTC) - timedelta(days=90)).date()
    result = get_proyectos_modulos(ProyectosModulosFilters(fecha_desde=hace_90_dias))
    assert result.total_clasificados == 2


def test_un_modulo_sin_historico_lleva_el_sentinel_de_nuevo(tmp_db):
    _sembrar(("L0", "Soporte SuccessFactors", 1.0), ("L1", "Soporte SuccessFactors", 1.0))

    top = get_proyectos_modulos(ProyectosModulosFilters()).top_modulo_yoy

    assert top is not None
    assert top.modulo == "SuccessFactors"
    assert top.crecimiento_pct == 999.0


def test_una_licitacion_de_dos_modulos_cuenta_su_importe_una_vez(tmp_db):
    _sembrar(("M1", "Implantacion SAP FI y CO integrados", 1_000_000.0))

    result = get_proyectos_modulos(ProyectosModulosFilters())

    assert {m.modulo for m in result.modulos} >= {"FI", "CO"}
    assert result.total_clasificados == 1
    assert result.importe_total_sap == 1_000_000.0
    assert result.ticket_medio_sap == 1_000_000.0
    # Sumar las filas de módulo sí lo cuenta dos veces: el KPI no puede salir de ahí.
    assert sum(m.importe for m in result.modulos) == 2_000_000.0


def test_denominadores_de_los_ratios(tmp_db):
    """Con módulo se divide por licitaciones; la densidad sube con las multimódulo."""
    _sembrar(
        ("P1", "Migración SAP HANA y SAP Ariba", 100_000.0),
        ("P2", "Soporte SuccessFactors", 50_000.0),
        ("P3", "Implantación SAP Ariba", 30_000.0),
        ("P4", "Obra civil del edificio", 900_000.0),
    )
    mixto = get_proyectos_modulos(ProyectosModulosFilters())

    assert mixto.total == 4
    assert mixto.total_sap == 4
    assert mixto.total_clasificados == 3
    assert {m.modulo: m.count for m in mixto.modulos} == {
        "Ariba": 2,
        "HANA": 1,
        "SuccessFactors": 1,
    }
    assert mixto.menciones_modulo == 4
    assert mixto.pct_sap_con_modulo == 75.0
    # Deprecado: conserva su contrato hasta que se retire con RFC.
    assert mixto.model_dump()["pct_match_portfolio"] == 75.0
    assert mixto.modulos_por_clasificada == round(4 / 3, 2)

    _sembrar(("P5", "Soporte SAP HANA y SAP Ariba", 10_000.0))
    con_otra_multimodulo = get_proyectos_modulos(ProyectosModulosFilters())

    assert con_otra_multimodulo.menciones_modulo == 6
    assert con_otra_multimodulo.total_clasificados == 4
    assert con_otra_multimodulo.modulos_por_clasificada == 1.5
    assert con_otra_multimodulo.pct_sap_con_modulo == 80.0


def test_sin_licitaciones_no_divide_por_cero(tmp_db):
    result = get_proyectos_modulos(ProyectosModulosFilters())

    assert result.modulos == result.familias == []
    assert result.top_modulo_yoy is None
    assert result.top_familia_yoy is None
    ceros = {
        "total",
        "total_sap",
        "total_clasificados",
        "total_con_familia",
        "menciones_modulo",
        "pct_sap_con_modulo",
        "pct_match_portfolio",
        "pct_con_familia",
        "modulos_por_clasificada",
        "familias_por_licitacion",
        "ticket_medio_familia",
    }
    assert result.model_dump(include=ceros) == dict.fromkeys(ceros, 0)
