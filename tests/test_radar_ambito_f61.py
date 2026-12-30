"""F6.1 — el Radar aplica el ámbito de mercado completo de la organización."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest

from db.repositories.aggregates import (
    AggregateRepository,
    LicitacionesFilters,
    build_licitaciones_where,
)
from services.analytics.scoring import _ambito_como_filtros
from tests.escenarios import sembrar_licitacion


@pytest.mark.parametrize(
    ("ambito", "tecnologia", "filtros"),
    [
        pytest.param(
            {
                "importe_max": 500_000,
                "procedimientos_excluidos": ["6", " 13 "],
                "tipos_organo": ["Ayuntamiento"],
            },
            None,
            LicitacionesFilters(
                importe_max=500_000, procedimientos_excluidos="6,13", tipos_organo="Ayuntamiento"
            ),
            id="todas_las_dimensiones",
        ),
        # Por prefijo: la igualdad contra "72,48" vaciaba el Radar.
        pytest.param(
            {"cpvs": ["72", "48"]}, None, LicitacionesFilters(cpv_prefijos="72,48"), id="cpvs"
        ),
        pytest.param({}, None, LicitacionesFilters(), id="sin_ambito"),
        pytest.param(
            {"importe_max": 1, "procedimientos_excluidos": ["6"]},
            "SAP",
            LicitacionesFilters(tecnologia="SAP"),
            id="manda_el_filtro_manual",
        ),
    ],
)
def test_del_ambito_al_filtro(
    ambito: dict[str, Any], tecnologia: str | None, filtros: LicitacionesFilters
) -> None:
    settings = "db.repositories.organizations.OrganizationRepository.get_settings"
    with patch(settings, return_value=ambito):
        assert _ambito_como_filtros(7, tecnologia) == filtros


@pytest.mark.parametrize(
    ("filtros", "clausulas", "parametros"),
    [
        pytest.param({"importe_max": 500_000}, ["importe <= %s"], [500_000], id="importe_max"),
        pytest.param(
            {"cpv_prefijos": "72,4_8"},
            ["(cpv LIKE %s ESCAPE '\\' OR cpv LIKE %s ESCAPE '\\')"],
            ["72%", "4\\_8%"],
            id="cpv_escapa_comodines",
        ),
        pytest.param(
            {"procedimientos_excluidos": "06,6,13"},
            [
                "procedimiento IS NULL OR",
                "COALESCE(NULLIF(ltrim(trim(procedimiento), '0'), ''), '0') NOT IN (%s,%s)",
            ],
            ["13", "6"],
            id="procedimientos_normalizados",
        ),
        pytest.param(
            {"tipos_organo": "Ayuntamiento"},
            [
                "NOT EXISTS (SELECT 1 FROM organos o",
                "o.organo_id = licitaciones.organo_id",
                "o.tipo IS NOT NULL AND o.tipo NOT IN (%s)",
            ],
            ["Ayuntamiento"],
            id="tipos_organo_conocidos_y_distintos",
        ),
    ],
)
def test_forma_del_sql(
    filtros: dict[str, Any], clausulas: list[str], parametros: list[Any]
) -> None:
    where, params = build_licitaciones_where(LicitacionesFilters(**filtros))
    assert [clausula for clausula in clausulas if clausula not in where] == []
    assert params == parametros


def test_tipos_organo_con_alias_califica_la_tabla_exterior() -> None:
    where, _ = build_licitaciones_where(LicitacionesFilters(tipos_organo="X"), alias="l")
    assert "o.organo_id = l.organo_id" in where


def test_filtros_vacios_no_anaden_clausulas() -> None:
    vacios = LicitacionesFilters(cpv_prefijos=" , ", procedimientos_excluidos="", tipos_organo=None)
    assert build_licitaciones_where(vacios) == ("1 = 1", [])


def test_scoring_candidates_aplica_el_ambito(tmp_db: Any) -> None:
    for id_externo, importe, cpv, procedimiento in (
        ("F61-1", 100_000, "72000000", "1"),
        ("F61-2", 900_000, "72000000", "1"),  # fuera por importe_max
        ("F61-3", 100_000, "45000000", "1"),  # fuera por CPV
        ("F61-4", 100_000, "48000000", "06"),  # fuera por procedimiento (normalizado)
        ("F61-5", 100_000, "48000000", None),  # sin procedimiento: se queda
    ):
        sembrar_licitacion(
            id_externo,
            f"SAP {id_externo}",
            estado="PUB",
            importe=importe,
            cpv=cpv,
            procedimiento=procedimiento,
            fecha_limite="2999-01-01",
        )

    filtros = LicitacionesFilters(
        cpv_prefijos="72,48", importe_max=500_000, procedimientos_excluidos="6"
    )
    filas = AggregateRepository().scoring_candidates(hoy_iso="2026-09-19", filters=filtros)
    assert {f["id_externo"] for f in filas} == {"F61-1", "F61-5"}
