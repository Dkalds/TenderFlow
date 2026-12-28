"""La afinidad deja de ser neutral cuando la organización sí tiene perfil.

Siempre por el fallback sin embeddings: se comprueba que la señal existe y
discrimina, no que el modelo semántico funcione.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

import services.analytics.scoring as sc_mod
from services.analytics import affinity
from services.analytics._scoring_models import ScoringSignalsHealth
from services.analytics.affinity import (
    AffinityPortfolio,
    build_portfolio_from_capabilities,
    resolve_portfolio,
)
from services.analytics.scoring_signals import CompetenciaStats, ImportePercentiles, MargenStats
from shared.dto import OrganizationCapabilities

_CAPACIDAD = OrganizationCapabilities.model_validate(
    {
        "referencias": [
            {
                "organo": "Ayuntamiento de Zaragoza",
                "importe_eur": 450000,
                "anio": 2024,
                "tecnologia": "SAP",
                "expediente_id": "EXP-2024-1",
            }
        ]
    }
)


@pytest.fixture(autouse=True)
def capacidad() -> Iterator[MagicMock]:
    """El portfolio de la organización, leído de su capacidad. Cada test lo cambia."""
    with patch.object(affinity, "build_organization_portfolio") as leer:
        leer.return_value = build_portfolio_from_capabilities(_CAPACIDAD)
        yield leer


def test_las_familias_declaradas_tambien_entran_en_el_portfolio() -> None:
    portfolio = build_portfolio_from_capabilities(OrganizationCapabilities(), ["MICROSOFT"])
    assert portfolio.keywords == ("MICROSOFT",)
    assert portfolio.available


def test_una_referencia_viaja_como_keyword_y_como_contrato() -> None:
    portfolio = build_portfolio_from_capabilities(_CAPACIDAD)
    assert portfolio.available
    assert portfolio.keywords == ("SAP",)
    assert portfolio.contracts == ("Ayuntamiento de Zaragoza · SAP · EXP-2024-1",)


# ── De quién es el portfolio ────────────────────────────────────────────────


def _resolver(keywords: list[str], *, tiene_perfil: bool = False) -> tuple[str, tuple[str, ...]]:
    resolucion = resolve_portfolio(keywords=keywords, organization_id=9, tiene_perfil=tiene_perfil)
    return resolucion.origen, resolucion.portfolio.keywords


def test_usuario_sin_perfil_hereda_el_portfolio_de_su_organizacion() -> None:
    assert _resolver([]) == ("organizacion", ("SAP",))


def test_el_perfil_personal_manda_y_ni_se_lee_el_de_la_organizacion(capacidad: MagicMock) -> None:
    assert _resolver(["ERP"], tiene_perfil=True) == ("perfil", ("ERP",))
    capacidad.assert_not_called()


def test_sin_perfil_ni_capacidad_el_origen_es_ninguno(capacidad: MagicMock) -> None:
    """Las keywords globales de configuración no describen a nadie en concreto."""
    capacidad.return_value = AffinityPortfolio()
    assert _resolver(["sap"]) == ("ninguno", ("sap",))


def test_si_la_capacidad_no_se_puede_leer_el_radar_no_se_cae(capacidad: MagicMock) -> None:
    capacidad.side_effect = RuntimeError("Postgres caído")
    resolucion = resolve_portfolio(keywords=[], organization_id=9, tiene_perfil=False)
    assert resolucion.origen == "ninguno"
    assert resolucion.portfolio.available is False


# ── El motor está enchufado al scorer ───────────────────────────────────────

_FILA_SAP: dict[str, Any] = {
    "id_externo": "EXP-A",
    "titulo": "Mantenimiento de SAP para el ayuntamiento",
    "descripcion": "Servicios de soporte",
    "organo_contratacion": "Ayuntamiento de Zaragoza",
    "importe": 400000.0,
    "cpv": "72000000",
    "fecha_limite": "2099-04-15T00:00:00+00:00",
    "estado": "PUB",
    "ccaa": "Aragón",
    "tecnologia": "SAP",
    "fecha_publicacion": "2026-03-01T00:00:00+00:00",
}
_FILA_MOBILIARIO = {
    **_FILA_SAP,
    "id_externo": "EXP-B",
    "titulo": "Suministro de mobiliario escolar",
    "descripcion": "Mesas y sillas",
    "importe": 120000.0,
    "cpv": "39160000",
    "tecnologia": None,
}


@pytest.fixture()
def puntuar() -> Iterator[Any]:
    """``get_scoring`` sin Postgres ni embeddings.

    Por ``ids``: es el único camino que no resuelve el ámbito de mercado de la
    organización, que sería una lectura ajena a lo que aquí se mide.
    """
    percentiles = ImportePercentiles(p10=100000.0, p90=500000.0, fuente="universo_vivo")

    def _puntuar(**quien: int) -> tuple[dict[str, Any], Any]:
        resultado = sc_mod.get_scoring(sc_mod.ScoringFilters(ids=["EXP-A", "EXP-B"]), **quien)
        return {o.id_externo: o for o in resultado.opportunities}, resultado.signals

    with (
        patch.object(
            sc_mod._repo, "licitaciones_by_ids", return_value=[_FILA_SAP, _FILA_MOBILIARIO]
        ),
        patch.object(sc_mod._repo, "tech_signal_by_ids", return_value={}),
        patch.object(sc_mod, "load_importe_percentiles", return_value=percentiles),
        patch.object(sc_mod, "load_competencia_stats", return_value=CompetenciaStats()),
        patch.object(sc_mod, "load_margen_stats", return_value=MargenStats()),
        patch("services.embeddings.embeddings_available", return_value=False),
    ):
        yield _puntuar


def test_el_scorer_puntua_con_la_capacidad_de_la_organizacion(puntuar: Any) -> None:
    """Sin portfolio la dimensión ni siquiera se emite: el peso se redistribuye."""
    por_id, signals = puntuar(organization_id=9)

    assert por_id["EXP-A"].desglose["afinidad"] > 0.0
    assert por_id["EXP-B"].desglose["afinidad"] == 0.0
    assert por_id["EXP-A"].score > por_id["EXP-B"].score
    assert signals.afinidad_origen == "organizacion"
    assert signals.afinidad_metodo == "keyword_cpv_fallback"


def test_sin_organizacion_el_scorer_no_inventa_afinidad(puntuar: Any) -> None:
    por_id, signals = puntuar(organization_id=None)

    assert len(por_id) == 2
    assert all("afinidad" not in oportunidad.desglose for oportunidad in por_id.values())
    assert signals.afinidad_origen == "ninguno"


def test_el_perfil_personal_gana_tambien_en_el_scorer(puntuar: Any, capacidad: MagicMock) -> None:
    with patch(
        "db.repositories.user_profiles.get_user_profile",
        return_value={"afinidad_keywords": ["mobiliario"], "cpvs": None},
    ):
        por_id, signals = puntuar(organization_id=9, user_id=1)

    capacidad.assert_not_called()
    assert por_id["EXP-B"].desglose["afinidad"] > 0.0
    assert por_id["EXP-A"].desglose["afinidad"] == 0.0
    assert signals.afinidad_origen == "perfil"


def test_afinidad_origen_no_marca_el_score_como_degradado() -> None:
    """``ninguno``, el valor por defecto, describe: no denuncia una avería."""
    salud = ScoringSignalsHealth(
        competencia="ok",
        margen="ok",
        percentiles_fuente="universo_vivo",
        afinidad_metodo="unavailable",
    )
    assert salud.afinidad_origen == "ninguno"
    assert (salud.perfil, salud.senal_tecnica, salud.anulacion_organo) == ("ok", "ok", "ok")
