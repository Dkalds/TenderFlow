"""La fórmula del score, dimensión a dimensión (unit, sin BD).

Cada caso fija un valor concreto pasando al motor un lote de una fila con el contexto a mano:
cambiar un umbral obliga a cambiar el test que lo declara. El servicio está en
``test_analytics_scoring.py``.
"""

from __future__ import annotations

from typing import Any

import pandas as pd
import pytest

from services.analytics import _scoring_core
from services.analytics._scoring_core import _band, _effective_weights, _ScoringContext
from services.analytics.scoring_signals import CompetenciaStats, MargenStats

_AHORA = pd.Timestamp("2026-08-12T00:00:00Z")
_CEROS = {"importe": 0, "plazo": 0, "competencia": 0, "margen": 0}
_PESOS = {"importe": 25, "plazo": 15, "competencia": 25, "margen": 20, "afinidad": 15}


def _puntuar(solo: str | None = None, *, ctx: dict[str, Any] | None = None, **fila: Any) -> Any:
    """Puntúa una fila. ``solo`` pesa 100, para leer su aportación directa en el desglose."""
    contexto: dict[str, Any] = {
        "imp_p10": 10_000.0,
        "imp_p90": 100_000.0,
        "weights": {**_CEROS, **({solo: 100} if solo else {})},
        "keywords": [],
        "affinity_scores": {},
        "affinity_method": "unavailable",
        "competencia_stats": CompetenciaStats(),
        "margen_stats": MargenStats(),
        "percentiles_fuente": "universo_vivo",
        "tech_signal": None,
        "now": _AHORA,
    }
    base = {
        "id_externo": "L1",
        "titulo": "Contrato de prueba",
        "importe": 50_000.0,
        "cpv": "72000000",
        "fecha_limite_dt": _AHORA + pd.Timedelta(days=30),
    }
    lote = pd.DataFrame([{**base, **fila}], dtype=object)
    return _scoring_core._puntuar(lote, _ScoringContext(**{**contexto, **(ctx or {})})).fila(0)


@pytest.mark.parametrize(
    ("importe", "percentiles", "esperado", "sin_importe"),
    [
        pytest.param(500.0, {}, 0.0, False, id="bajo_p10"),
        # El clamp evita que un contrato gigante desborde la dimensión.
        pytest.param(50_000_000.0, {}, 100.0, False, id="sobre_p90"),
        pytest.param(25_000.0, {"imp_p10": 0.0}, 25.0, False, id="interpola"),
        # P90 == P10: el hueco es del universo, no de la fila.
        pytest.param(
            50_000.0, {"imp_p10": 50_000.0, "imp_p90": 50_000.0}, 50.0, False, id="sin_rango_util"
        ),
        # Un 0 es «no informado», no un contrato gratis.
        pytest.param(None, {}, 50.0, True, id="ausente"),
        pytest.param(0.0, {}, 50.0, True, id="cero"),
        pytest.param(-1_000.0, {}, 50.0, True, id="negativo"),
    ],
)
def test_importe(
    importe: float | None, percentiles: dict[str, float], esperado: float, sin_importe: bool
) -> None:
    fila = _puntuar("importe", ctx=percentiles, importe=importe)
    assert fila.desglose["importe"] == pytest.approx(esperado)
    assert ("sin_importe" in fila.flags) is sin_importe


@pytest.mark.parametrize(
    ("dias", "esperado"),
    [
        (-1, 0.0),  # vencido: no hay nada que presentar
        (0, 50.0),  # vence hoy: presentable, pero sin margen para preparar
        (6, 50.0),
        (7, 100.0),  # ventana buena
        (90, 100.0),
        (91, 70.0),  # lejos: la decisión no es de hoy
        (180, 70.0),
        (181, 30.0),
    ],
)
def test_plazo_escalones(dias: int, esperado: float) -> None:
    fila = _puntuar("plazo", fecha_limite_dt=_AHORA + pd.Timedelta(days=dias))
    assert fila.desglose["plazo"] == esperado


def test_plazo_ausente_es_neutral_con_flag() -> None:
    fila = _puntuar("plazo", fecha_limite_dt=pd.NaT)
    assert fila.desglose["plazo"] == 50.0
    assert "sin_plazo" in fila.flags


@pytest.mark.parametrize(
    ("score", "banda"),
    [
        (0, "Descarte"),
        (24, "Descarte"),
        (25, "Tibia"),
        (49, "Tibia"),
        (50, "Atractiva"),
        (74, "Atractiva"),
        (75, "Caliente"),
        (100, "Caliente"),
    ],
)
def test_cortes_de_banda(score: int, banda: str) -> None:
    assert _band(score) == banda


@pytest.mark.parametrize(
    ("rango", "importe", "riesgo", "fuera"),
    [
        pytest.param({"importe_min": 100_000.0}, 5_000.0, -15.0, True, id="bajo_el_minimo"),
        pytest.param({"importe_max": 100_000.0}, 900_000.0, -15.0, True, id="sobre_el_maximo"),
        pytest.param(
            {"importe_min": 10_000.0, "importe_max": 100_000.0}, 50_000.0, 0.0, False, id="dentro"
        ),
        # Lo que no se puede evaluar no penaliza: el -5 es solo de sin_importe.
        pytest.param({"importe_min": 10_000.0}, None, -5.0, False, id="ausente"),
        pytest.param({"importe_min": 10_000.0}, 0.0, -5.0, False, id="cero"),
        pytest.param({"importe_min": 10_000.0}, -1_000.0, -5.0, False, id="negativo"),
    ],
)
def test_salirse_del_rango_del_perfil_penaliza(
    rango: dict[str, float], importe: float | None, riesgo: float, fuera: bool
) -> None:
    fila = _puntuar(ctx=rango, importe=importe)
    assert fila.desglose["riesgo"] == riesgo
    assert ("fuera_de_rango" in fila.flags) is fuera


def test_las_penalizaciones_se_acumulan() -> None:
    fila = _puntuar(importe=None, titulo="", fecha_limite_dt=pd.NaT)
    assert set(fila.flags) >= {"sin_importe", "sin_titulo", "sin_plazo"}
    assert fila.desglose["riesgo"] == -10.0


def test_el_score_nunca_baja_de_cero() -> None:
    fila = _puntuar(ctx={"importe_max": 1.0}, importe=900_000.0, titulo="", fecha_limite_dt=pd.NaT)
    assert (fila.score, fila.band) == (0, "Descarte")


@pytest.mark.parametrize(
    ("senal", "esperado", "flag"),
    [
        pytest.param({"L1": 0.9}, 90.0, False, id="escala_con_la_evidencia"),
        pytest.param({"L1": 4.2}, 100.0, False, id="se_clampa_a_uno"),
        pytest.param({}, 50.0, True, id="sin_evidencia_neutral_con_flag"),
        # None es una avería del sistema: no se culpa a la fila.
        pytest.param(None, 50.0, False, id="consulta_caida"),
    ],
)
def test_senal_tecnica(senal: dict[str, float] | None, esperado: float, flag: bool) -> None:
    fila = _puntuar("senal_tecnica", ctx={"tech_signal": senal})
    assert fila.desglose["senal_tecnica"] == pytest.approx(esperado)
    assert ("sin_senal_tecnica" in fila.flags) is flag


def test_un_perfil_sin_la_dimension_no_ve_una_barra_muerta() -> None:
    """Perfil anterior a la dimensión: la clave se omite, no sale en cero."""
    assert "senal_tecnica" not in _puntuar(ctx={"tech_signal": {"L1": 0.9}}).desglose


def test_pesos_con_keywords_se_dejan_intactos() -> None:
    assert _effective_weights(_PESOS, ["sap"]) == _PESOS


def test_la_afinidad_sin_portfolio_se_reparte_y_conserva_la_suma() -> None:
    eff = _effective_weights(_PESOS, [])

    assert "afinidad" not in eff
    assert sum(eff.values()) == 100
    # El reparto es proporcional: quien más pesaba sigue pesando más.
    assert eff["importe"] >= eff["margen"] >= eff["plazo"]


def test_el_residuo_del_redondeo_cae_en_la_dimension_mayor() -> None:
    """Donde menos distorsiona en términos relativos."""
    plazo, competencia = 17 + round(30 * 17 / 70), 3 + round(30 * 3 / 70)
    pesos = {"importe": 50, "plazo": 17, "competencia": 3, "afinidad": 30}

    assert _effective_weights(pesos, []) == {
        "importe": 100 - plazo - competencia,
        "plazo": plazo,
        "competencia": competencia,
    }


def test_la_redistribucion_conserva_una_suma_distinta_de_cien() -> None:
    eff = _effective_weights({"importe": 30, "plazo": 10, "afinidad": 10}, [])
    assert sum(eff.values()) == 50


def test_la_redistribucion_es_determinista_con_empates() -> None:
    pesos = dict.fromkeys(_PESOS, 20)
    eff = _effective_weights(pesos, [])

    assert eff == _effective_weights(dict(reversed(pesos.items())), [])
    assert sum(eff.values()) == 100


def test_un_perfil_de_solo_afinidad_no_deja_pesos_inventados() -> None:
    assert _effective_weights({"afinidad": 100}, []) == {}
