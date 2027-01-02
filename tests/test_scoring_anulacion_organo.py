"""F1.4 — riesgo de anulación o desierto por órgano, sin BD.

Tasa ≥ 25 % con al menos diez expedientes resueltos, primero en el CPV-4 y si no en el
órgano entero. El peso vive en ``SCORING_WEIGHTS`` y el perfil puede ponerlo a cero. La
tasa en SQL está en ``tests/test_tasas_anulacion_integration.py``.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pandas as pd
import pytest

from config import settings
from config.scoring_weights import (
    PENALTY_MAX,
    dimension_weights,
    penalty_weights,
    validate_scoring_weights,
)
from services.analytics import _scoring_core as core
from services.analytics import scoring as sc_mod
from services.analytics._scoring_core import (
    ANULACION_MINIMO_EXPEDIENTES,
    FLAG_ANULACION,
    _effective_weights,
    _ScoringContext,
    tasa_anulacion,
)
from services.analytics.scoring_signals import CompetenciaStats, MargenStats

_AHORA = pd.Timestamp("2026-09-19T00:00:00Z")
_ORGANO = "Ayuntamiento de Anulaciones"
_CLAVE = _ORGANO.lower()
_TASAS_40 = {(_CLAVE, "*"): (20, 8)}
_POCOS = ANULACION_MINIMO_EXPEDIENTES - 1


@pytest.mark.parametrize(
    ("organo", "tasas", "esperado"),
    [
        pytest.param(
            _ORGANO,
            {(_CLAVE, "7226"): (10, 1), (_CLAVE, "*"): (50, 25)},
            (0.1, 10),
            id="el_cruce_con_el_cpv_gana",
        ),
        pytest.param(
            _ORGANO,
            {(_CLAVE, "7226"): (3, 3), (_CLAVE, "*"): (20, 8)},
            (0.4, 20),
            id="sin_muestra_en_el_cpv_cae_al_organo",
        ),
        pytest.param(
            _ORGANO,
            {(_CLAVE, "7226"): (_POCOS, _POCOS), (_CLAVE, "*"): (_POCOS, _POCOS)},
            None,
            id="por_debajo_del_minimo",
        ),
        pytest.param(None, _TASAS_40, None, id="organo_none"),
        pytest.param(float("nan"), _TASAS_40, None, id="organo_nan"),
        pytest.param("   ", _TASAS_40, None, id="organo_en_blanco"),
    ],
)
def test_tasa_anulacion(organo: Any, tasas: Any, esperado: tuple[float, int] | None) -> None:
    assert tasa_anulacion(organo, "72260000", tasas) == esperado


def _puntuar(penalizacion: int, tasas: dict[tuple[str, str], tuple[int, int]] | None) -> Any:
    ctx = _ScoringContext(
        imp_p10=10_000.0,
        imp_p90=100_000.0,
        weights={"importe": 25, "plazo": 25, "competencia": 25, "margen": 25},
        keywords=[],
        affinity_scores={},
        affinity_method="unavailable",
        competencia_stats=CompetenciaStats(),
        margen_stats=MargenStats(),
        percentiles_fuente="universo_vivo",
        now=_AHORA,
        penalizacion_anulacion=penalizacion,
        tasas_anulacion=tasas,
    )
    fila = {
        "id_externo": "L1",
        "titulo": "Mantenimiento SAP",
        "importe": 50_000.0,
        "cpv": "72260000",
        "organo_contratacion": f"  {_ORGANO} ",
        "fecha_limite_dt": _AHORA + pd.Timedelta(days=30),
    }
    return core._puntuar(pd.DataFrame([fila]), ctx).fila(0)


@pytest.mark.parametrize(
    ("penalizacion", "tasas", "resta"),
    [
        pytest.param(8, _TASAS_40, 8, id="tasa_del_40"),
        pytest.param(20, _TASAS_40, 20, id="se_resta_el_peso"),
        # Con peso 0 el flag diría «penaliza» sin penalizar.
        pytest.param(0, _TASAS_40, 0, id="peso_cero"),
        pytest.param(8, {(_CLAVE, "*"): (20, 4)}, 0, id="tasa_del_20"),
        pytest.param(8, None, 0, id="consulta_caida"),
    ],
)
def test_la_penalizacion_y_su_flag_van_juntos(penalizacion: int, tasas: Any, resta: int) -> None:
    base = _puntuar(8, {})
    fila = _puntuar(penalizacion, tasas)

    assert FLAG_ANULACION not in base.flags
    assert fila.desglose["riesgo"] == base.desglose["riesgo"] - resta
    assert (FLAG_ANULACION in fila.flags) is (resta > 0)
    assert any("anula o deja desiertos" in frase for frase in fila.explicacion) is (resta > 0)


def test_la_penalizacion_no_cuenta_en_la_suma_ni_en_el_reparto() -> None:
    dimensiones = {"importe": 50, "afinidad": 50}
    pesos = {**dimensiones, FLAG_ANULACION: 8}

    validate_scoring_weights(pesos)
    validate_scoring_weights({**dimensiones, FLAG_ANULACION: 0})  # el perfil puede apagarla
    validate_scoring_weights(settings.SCORING_WEIGHTS, source="SCORING_WEIGHTS")
    assert dimension_weights(pesos) == dimensiones
    assert penalty_weights(pesos) == {FLAG_ANULACION: 8}
    assert _effective_weights(pesos, []) == {"importe": 100}


@pytest.mark.parametrize(("peso", "motivo"), [(PENALTY_MAX + 1, "máximo"), (-1, "negativo")])
def test_la_penalizacion_tiene_limites(peso: int, motivo: str) -> None:
    with pytest.raises(ValueError, match=motivo):
        validate_scoring_weights({"importe": 100, FLAG_ANULACION: peso})


@pytest.mark.parametrize(
    ("pesos_perfil", "apagada"),
    [
        pytest.param(None, False, id="sin_perfil"),
        pytest.param({"importe": 50, "plazo": 50}, False, id="perfil_anterior_hereda"),
        pytest.param({"importe": 50, "plazo": 50, FLAG_ANULACION: 0}, True, id="perfil_a_cero"),
    ],
)
def test_el_contexto_toma_la_global_salvo_que_el_perfil_la_apague(
    pesos_perfil: dict[str, int] | None, apagada: bool
) -> None:
    df = pd.DataFrame(
        [{"id_externo": "L1", "organo_contratacion": _ORGANO, "importe": 1.0, "titulo": "x"}]
    )
    perfil = sc_mod.ScoringProfile(weights=pesos_perfil) if pesos_perfil else None
    with (
        patch.object(sc_mod, "load_competencia_stats", return_value=CompetenciaStats()),
        patch.object(sc_mod, "load_margen_stats", return_value=MargenStats()),
        patch.object(sc_mod._repo, "tech_signal_by_ids", return_value={}),
        patch(
            "db.repositories.tasas_anulacion.tasas_por_organos", return_value=_TASAS_40
        ) as consulta,
    ):
        ctx = sc_mod._build_context(df, profile=perfil)

    assert FLAG_ANULACION not in ctx.weights
    if apagada:  # no paga la consulta
        assert ctx.penalizacion_anulacion == 0
        consulta.assert_not_called()
    else:
        assert ctx.penalizacion_anulacion == settings.SCORING_WEIGHTS[FLAG_ANULACION] > 0
        assert ctx.tasas_anulacion == _TASAS_40
        consulta.assert_called_once_with([_CLAVE])


def test_un_fallo_de_las_tasas_es_parcial_y_no_frena_lo_demas() -> None:
    import scheduler.aggregates_precompute as ap

    with (
        patch.object(ap, "refrescar_vista_canonicas", return_value=5),
        patch.object(ap, "record_event"),
        patch("db.repositories.empresas.refrescar_agregados_empresas", return_value=3),
        patch.object(ap, "_recalcular_tasas_anulacion", side_effect=RuntimeError("x")),
        patch("services.relanzamientos.recalcular_relanzamientos", return_value=2),
    ):
        resultado = ap.run_aggregates_precompute()
    assert (resultado["status"], resultado["error"]) == ("partial", "tasas_anulacion")
    assert (resultado["n_canonicas"], resultado["n_relanzamientos"]) == (5, 2)
