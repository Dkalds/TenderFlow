"""Baseline de retención del batch de scoring (``services/ml/scoring.py``), sin Postgres.

Sin versión activa del modelo se sirve la tasa de retención histórica del segmento
``(órgano normalizado, CPV-4)``, encogida hacia la de su CPV-4 y esta hacia la global
(shrinkage empirical-Bayes): dos segmentos con retención distinta tienen que salir con
probabilidades distintas.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest

import services.ml.retencion_labels as rl
import services.ml.scoring as scoring
from config import settings
from services.competitive.renovaciones import RIESGO_ALTO
from services.dedupe import normalize_organo
from tests.retencion_comun import RepoRetencion, adjudicacion, cerrar_ventanas, por_fecha


@pytest.fixture(autouse=True)
def _ventanas_cerradas(monkeypatch):
    cerrar_ventanas(monkeypatch)


_CPV4 = "7200"
_INCUMBENTE = 7
_K = scoring._SHRINKAGE_K_RETENCION

_ORGANO_FIEL = "Ayuntamiento de Fidelia"
_ORGANO_ROTATORIO = "Diputacion de Rotacion"


def _pares(
    prefijo: str, organo: str, *, retenidos: int, n: int = 5, cpv: str = "72000000"
) -> list[dict[str, Any]]:
    """``n`` pares vencimiento→sucesora; los ``retenidos`` primeros, retenidos.

    Van separados cinco años para que la sucesora más cercana a cada vencimiento
    sea siempre la suya.
    """
    filas: list[dict[str, Any]] = []
    for i in range(n):
        fecha, fin, sig = f"{2000 + 5 * i}-01-01", f"{2002 + 5 * i}-01-01", f"{2002 + 5 * i}-04-01"
        ganador = _INCUMBENTE if i < retenidos else 99
        filas += [
            adjudicacion(f"{prefijo}{i}", _INCUMBENTE, fecha, fin, organo=organo, cpv=cpv),
            adjudicacion(f"{prefijo}{i}-SIG", ganador, sig, organo=organo, cpv=cpv),
        ]
    return filas


def _historico(*otros: dict[str, Any]) -> list[dict[str, Any]]:
    """Dos segmentos del mismo CPV-4: uno retiene siempre (5/5) y otro nunca (0/5)."""
    return por_fecha(
        [
            *_pares("F", _ORGANO_FIEL, retenidos=5),
            *_pares("R", _ORGANO_ROTATORIO, retenidos=0),
            *otros,
        ]
    )


def _vencimiento(lic_id: str, organo: str, cpv4: str = _CPV4) -> rl.ParRetencion:
    """Fila de scoring tal como la devuelve ``vencimientos_proximos``."""
    return rl.ParRetencion(
        licitacion_id=lic_id,
        sucesor_id="",
        empresa_id=_INCUMBENTE,
        organo=organo,
        fecha_fin="2026-12-01",
        fecha_sucesor="",
        label=-1,
        features={},
        cpv4=cpv4,
    )


def test_los_conteos_por_segmento_miden_la_retencion():
    """Retención, no vinculación al maestro. Un segmento con un solo par también
    cuenta: el shrinkage decide cuánto pesa."""
    historico = _historico(*_pares("U", "Organo Unico", retenidos=1, n=1))

    # (retenidos, pares)
    assert rl.etiquetas_por_segmento(historico).conteos == {
        (normalize_organo(_ORGANO_FIEL), _CPV4): (5, 5),
        (normalize_organo(_ORGANO_ROTATORIO), _CPV4): (0, 5),
        (normalize_organo("Organo Unico"), _CPV4): (1, 1),
    }


# ── Shrinkage jerárquico ─────────────────────────────────────────────────────


def _baseline(conteos: dict[tuple[str, str], tuple[int, int]]) -> Any:
    return scoring._baseline_retencion(
        rl.EtiquetasPorSegmento(conteos=conteos, con_sucesora=frozenset())
    )


def test_el_shrinkage_sigue_la_formula_en_los_tres_niveles():
    """``p_g = Σ/N``; ``p_c = (Σ_c + k·p_g)/(n_c + k)``; ``p_s = (Σ_s + k·p_c)/(n_s + k)``."""
    baseline = _baseline({("a", "7200"): (8, 10), ("b", "7200"): (1, 5), ("c", "4500"): (0, 1)})

    p_g = 9 / 16  # agregada sobre TODOS los pares, no media de tasas
    p_7200 = (9 + _K * p_g) / (15 + _K)
    p_4500 = (0 + _K * p_g) / (1 + _K)
    assert baseline.pares == 16
    assert baseline.tasa_global == pytest.approx(p_g)
    assert baseline.por_cpv4 == pytest.approx({"7200": p_7200, "4500": p_4500})
    assert baseline.por_segmento == pytest.approx(
        {
            ("a", "7200"): (8 + _K * p_7200) / (10 + _K),
            ("b", "7200"): (1 + _K * p_7200) / (5 + _K),
            ("c", "4500"): (0 + _K * p_4500) / (1 + _K),
        }
    )


def test_la_busqueda_cae_de_segmento_a_cpv4_y_a_global():
    baseline = _baseline({("a", "7200"): (8, 10), ("c", "4500"): (0, 1)})

    assert baseline.tasa("a", "7200") == (baseline.por_segmento[("a", "7200")], "segmento")
    assert baseline.tasa("otro", "7200") == (baseline.por_cpv4["7200"], "cpv4")
    assert baseline.tasa("a", "9999") == (baseline.tasa_global, "global")
    assert baseline.tasa(None, None) == (baseline.tasa_global, "global")


@pytest.mark.parametrize(
    "etiquetas",
    [None, rl.EtiquetasPorSegmento(conteos={}, con_sucesora=frozenset())],
    ids=["sin etiquetas", "sin pares"],
)
def test_sin_ningun_par_se_sirve_el_default_conservador(etiquetas):
    baseline = scoring._baseline_retencion(etiquetas)
    assert baseline.tasa_global == scoring._PROB_RETENCION_SIN_PARES == 0.75
    assert baseline.tasa("a", "7200") == (0.75, "global")
    # Si no, un emparejamiento fallido pondría todos los contratos en alto riesgo.
    assert 1 - baseline.tasa_global < RIESGO_ALTO


# ── El serving aplica la tasa del segmento de cada fila ──────────────────────


def _filas_escritas(
    *vencimientos: rl.ParRetencion, historico: list[dict[str, Any]] | None = None
) -> tuple[list[tuple[Any, ...]], dict[str, Any]]:
    """Ejecuta el batch sin modelo activo y devuelve lo que iba a la BD."""
    repo = RepoRetencion()
    with (
        patch.object(settings, "ML_RETENCION_EXCLUIR_RESUELTOS", False),
        patch.object(rl, "_cargar_adjudicaciones", return_value=historico or _historico()),
        patch.object(rl, "vencimientos_proximos", return_value=list(vencimientos)),
        patch("db.model_registry.get_active", return_value=None),
        patch("services.ml.model_artifacts.resolve_active_artifact", return_value=None),
        patch.object(scoring, "PrediccionesRepository", return_value=repo),
        patch("services.ml.calibration.PrediccionesRepository", return_value=repo),
    ):
        resultado = scoring.score_predicciones_retencion()

    assert resultado["status"] == "baseline"
    assert resultado["filas"] == len(vencimientos)
    return repo.llamadas[0][0], resultado


def test_el_baseline_distingue_segmentos_con_retencion_distinta():
    """Una probabilidad igual para tasas 1.0 y 0.0 es la firma de un lookup por
    segmento que no se aplica."""
    filas, resultado = _filas_escritas(
        _vencimiento("V-FIEL", _ORGANO_FIEL), _vencimiento("V-ROTATORIO", _ORGANO_ROTATORIO)
    )

    prob = {r[0]: r[2] for r in filas}
    p_c = (5 + _K * 0.5) / (10 + _K)
    assert prob["V-FIEL"] == pytest.approx((5 + _K * p_c) / (5 + _K), abs=1e-5)
    assert prob["V-ROTATORIO"] == pytest.approx((0 + _K * p_c) / (5 + _K), abs=1e-5)
    assert prob["V-FIEL"] > prob["V-ROTATORIO"]
    # Y el riesgo de cambio es el complementario.
    assert {r[0]: r[3] for r in filas} == pytest.approx({lic: 1.0 - p for lic, p in prob.items()})
    assert resultado["tasa_global"] == pytest.approx(0.5)
    assert resultado["niveles_baseline"] == {"segmento": 2}


def test_un_segmento_desconocido_cae_a_su_cpv4_y_sin_cpv4_a_la_global():
    # Con dos CPV-4, la tasa global (10/15) y la del 7200 (5/10) difieren.
    obras = _pares("O", "Consejeria de Obras", retenidos=5, cpv="45000000")
    filas, resultado = _filas_escritas(
        _vencimiento("V-OTRO-ORGANO", "Organo Sin Historia"),
        _vencimiento("V-OTRO-CPV", "Organo Sin Historia", cpv4="9999"),
        historico=_historico(*obras),
    )

    prob = {r[0]: r[2] for r in filas}
    p_g = 10 / 15
    assert prob["V-OTRO-ORGANO"] == pytest.approx((5 + _K * p_g) / (10 + _K), abs=1e-5)
    assert prob["V-OTRO-CPV"] == pytest.approx(p_g, abs=1e-5)
    assert resultado["niveles_baseline"] == {"cpv4": 1, "global": 1}


def test_el_baseline_es_fail_open_si_el_etiquetado_revienta():
    """Sin etiquetas se sirve el caso degenerado en vez de no publicar nada."""
    with patch.object(rl, "_emparejar", side_effect=RuntimeError("heurística rota")):
        filas, resultado = _filas_escritas(_vencimiento("V-FIEL", _ORGANO_FIEL))

    assert [r[2] for r in filas] == [pytest.approx(0.75)]
    # No es lo mismo «ningún resuelto» que «no se pudo buscar».
    assert resultado["resueltos_detectados"] is None
    assert resultado["tasa_global"] == pytest.approx(0.75)
