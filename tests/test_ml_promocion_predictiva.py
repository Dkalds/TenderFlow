"""Criterio de promoción de los modelos predictivos.

La mejora sobre el baseline tiene que superar la dispersión de esa misma métrica
entre folds. Los casos llevan los números reales de las versiones que el
criterio tuvo que juzgar.
"""

from __future__ import annotations

from typing import Any

import numpy as np
import pytest

from services.ml.promotion import evaluar_promocion_predictiva
from services.ml.retencion_labels import ParRetencion
from services.ml.retencion_model import (
    ECE_MAX,
    _ece,
    _ece_por_azar,
    _pr_auc_por_bloques,
    _pr_auc_ranking_antiguedad,
)

_COBERTURA = ["cobertura del intervalo 80% 0.4200 fuera de (0.75, 0.85)"]
_MAYOR = {"mejor_es_mayor": True}


def _decidir(metrica: float, baseline: float, dispersion: float | None, **kwargs: Any):
    nombre = "pr_auc" if kwargs.get("mejor_es_mayor") else "mae_p50"
    return evaluar_promocion_predictiva(
        metrica=metrica, baseline=baseline, dispersion=dispersion, nombre_metrica=nombre, **kwargs
    )


@pytest.mark.parametrize(
    ("args", "kwargs", "promocionable", "motivo"),
    [
        # Baja: mejor es menor.
        pytest.param((0.10, 0.13, 0.01), {}, True, "promocionable", id="supera_la_dispersion"),
        pytest.param((0.14, 0.13, 0.001), {}, False, "no bate al baseline", id="peor"),
        # Una mejora sin error asociado no se distingue del ruido.
        pytest.param((0.10, 0.13, None), {}, False, "sin dispersion medida", id="sin_dispersion"),
        # Los criterios del RFC bloquean por mucho que gane al baseline.
        pytest.param(
            (0.05, 0.13, 0.001), {"motivos_extra": _COBERTURA}, False, "cobertura", id="cobertura"
        ),
        pytest.param((0.11, 0.13, 0.015), {}, True, "", id="factor_por_defecto"),
        pytest.param(
            (0.11, 0.13, 0.015),
            {"min_improvement_over_fold_dispersion": 2.0},
            False,
            "",
            id="factor_exigente",
        ),
        # Retención: mejor es mayor. El PR-AUC del ranking al azar ES la prevalencia.
        pytest.param(
            (0.1099, 0.1099, 0.01), _MAYOR, False, "no bate al baseline", id="retencion_al_azar"
        ),
        pytest.param(
            (0.45, 0.11, 0.03), {**_MAYOR, "motivos_extra": []}, True, "", id="retencion_estable"
        ),
        # 0,808 bate al azar (0,642), pero ordenar por antigüedad ya daba 0,748.
        pytest.param((0.8079, 0.6415, 0.07992), _MAYOR, True, "", id="v10_contra_el_azar"),
        pytest.param((0.8079, 0.7477, 0.07992), _MAYOR, False, "", id="v10_contra_la_antiguedad"),
    ],
)
def test_evaluar_promocion_predictiva(args, kwargs, promocionable, motivo) -> None:
    decision = _decidir(*args, **kwargs)
    assert decision.promocionable is promocionable
    assert decision.promotion_reason.startswith("promocionable") is promocionable
    assert motivo in decision.promotion_reason
    if args[2] is None:
        assert decision.margen_exigido is None


def test_una_mejora_que_cabe_en_el_ruido_no_se_promociona_y_queda_anotada() -> None:
    """La nota va a ``model_versions`` y las cifras a ``metrics_json``."""
    decision = _decidir(0.12494, 0.12999, 0.01287)
    assert "indistinguible de ruido" in decision.promotion_reason

    volcado = decision.as_dict()
    assert volcado["promotion_reason"] == decision.promotion_reason
    assert volcado["mejora_sobre_baseline"] == 0.00505
    assert volcado["dispersion_entre_folds"] == 0.01287
    assert volcado["margen_exigido"] == 0.01287
    assert volcado["promocionable"] is False


def test_retencion_no_se_decide_con_una_dispersion_mayor_que_su_mejora() -> None:
    decision = _decidir(0.2453, 0.1099, 0.20, mejor_es_mayor=True)
    assert decision.promocionable is False
    assert round(decision.mejora, 4) == 0.1354


# Dispersión por bloques: retención no hace folds


def test_bloques_con_las_dos_clases_dan_desviacion() -> None:
    y = np.array([0.0, 1.0] * 45)
    # El primer tercio se predice bien, el segundo es indiferente y el último va al revés.
    proba = np.concatenate([0.1 + 0.8 * y[:30], np.full(30, 0.5), 0.9 - 0.8 * y[60:]])
    desviacion, valores = _pr_auc_por_bloques(y, proba)
    assert desviacion is not None
    assert desviacion > 0
    assert len(valores) == 3


def test_sin_filas_suficientes_no_hay_dispersion() -> None:
    """Y entonces el gate rechaza, en vez de leer la ausencia como cero."""
    y = np.array([0.0, 1.0] * 10)
    assert _pr_auc_por_bloques(y, np.linspace(0, 1, 20)) == (None, [])


def test_un_bloque_de_una_sola_clase_se_descarta() -> None:
    y = np.array([0.0, 1.0] * 30 + [0.0] * 30)
    desviacion, valores = _pr_auc_por_bloques(y, np.full(90, 0.6))
    assert len(valores) == 2
    assert desviacion is not None


# El límite del ECE sube con pocas filas solo lo que explica el azar


def _probabilidades(n: int) -> np.ndarray:
    return np.random.default_rng(0).beta(3.2, 1.8, n)


def test_con_pocas_filas_un_modelo_perfecto_no_se_rechaza() -> None:
    proba = _probabilidades(106)
    limite = _ece_por_azar(proba)
    rng = np.random.default_rng(7)
    eces = [_ece((rng.random(106) < proba).astype(np.float64), proba) for _ in range(300)]
    # Con el límite fijo caía más de la mitad de las veces.
    assert np.mean([e >= ECE_MAX for e in eces]) > 0.5
    assert np.mean([e >= limite for e in eces]) < 0.12


def test_un_modelo_muy_mal_calibrado_se_rechaza_aunque_haya_pocas_filas() -> None:
    proba = np.full(106, 0.18)
    y = np.array([1.0] * 80 + [0.0] * 26)
    assert _ece(y, proba) > _ece_por_azar(proba)


def test_con_muchas_filas_manda_el_limite_del_rfc() -> None:
    assert _ece_por_azar(_probabilidades(500)) < ECE_MAX


# Rival del gate: ordenar por antigüedad de la relación, sin modelo


@pytest.mark.parametrize(
    ("pares", "esperado"),
    [
        pytest.param([(1, 60.0), (1, 48.0), (0, 6.0), (0, 3.0)], 1.0, id="separa_las_clases"),
        # El positivo sin antigüedad queda el último: precisiones 1/1 y 2/3.
        pytest.param([(1, 24.0), (0, 12.0), (1, None)], 5 / 6, id="sin_antiguedad_al_fondo"),
        pytest.param([(1, None), (0, None)], None, id="ninguna_antiguedad"),
        pytest.param([(1, 5.0), (1, 9.0)], None, id="una_sola_clase"),
    ],
)
def test_pr_auc_del_ranking_por_antiguedad(pares, esperado) -> None:
    filas = [
        ParRetencion(
            licitacion_id="L",
            sucesor_id="S",
            empresa_id=1,
            organo="O",
            fecha_fin="2025-01-01",
            fecha_sucesor="2025-06-01",
            label=label,
            features={"antiguedad_relacion_meses": antiguedad},
        )
        for label, antiguedad in pares
    ]
    valor = _pr_auc_ranking_antiguedad(filas, np.array([float(label) for label, _ in pares]))
    assert valor == (None if esperado is None else pytest.approx(esperado))
