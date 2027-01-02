"""Cuándo la mediana del modelo de baja se enseña como cifra: lo dicen sus métricas."""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from db.model_registry import VersionModelo
from services.ml.vigilancia import version_con_cifra

HOY = date(2027, 1, 2)
#: Lo que midió la v8 al entrenarse.
V8 = {"promocionable": True, "mejora_relativa": 0.18013}


def _version(version: int, *, activa: bool = False, **metricas: Any) -> VersionModelo:
    return VersionModelo(
        id=version,
        name="baja_model",
        version=version,
        path="",
        sha256="",
        metrics=metricas,
        trained_at="",
        trained_on_n_samples=None,
        trained_on_n_feedbacks=None,
        is_active=int(activa),
        notes=None,
    )


def _vigilancia(n: int, activa: float, segmento: float, en: str = "2027-01-01") -> dict[str, Any]:
    comparacion = {
        "alternativa": 0,
        "n": n,
        "perdida_activa": activa,
        "perdida_alternativa": segmento,
        "error_estandar": 0.004,
    }
    return {"en": en, "comparaciones": [comparacion]}


def _entrenamiento(version: int, mae_v8: float | None, **metricas: Any) -> VersionModelo:
    """Uno posterior que midió a la v8. ``mae_baseline`` es la media de sus folds."""
    return _version(
        version,
        promocionable=False,
        version_activa=8,
        mae_p50_activa=mae_v8,
        mae_baseline=0.126,
        **metricas,
    )


@pytest.mark.parametrize(
    ("metricas", "posteriores", "esperada"),
    [
        pytest.param(
            V8, [_entrenamiento(9, 0.11, mae_baseline_activa=0.125)], 8, id="una_medida_lo_confirma"
        ),
        pytest.param(V8, [], None, id="solo_con_lo_que_midio_al_entrenarse"),
        pytest.param(
            {**V8, "promocionable": False},
            [_entrenamiento(9, 0.11, mae_baseline_activa=0.125)],
            None,
            id="activada_a_mano_sin_pasar_el_gate",
        ),
        # Desde #1205 el gate no pide el 10 %: la v9 habría pasado con menos de un 4 %.
        pytest.param(
            {"promocionable": True, "mejora_relativa": 0.03474},
            [_entrenamiento(9, 0.11, mae_baseline_activa=0.125)],
            None,
            id="paso_el_gate_con_menos_del_minimo",
        ),
        # Sobre los contratos de la comparación el segmento falla 0,115: la v8 gana un 4 %.
        # Contra la media de los folds (0,126) parecía ganar un 12 %.
        pytest.param(
            V8,
            [_entrenamiento(9, 0.11, mae_baseline_activa=0.115)],
            None,
            id="el_segmento_se_mide_sobre_los_mismos_contratos",
        ),
        # Las versiones 9 a 12 de producción: se compararon, pero sin el segmento.
        pytest.param(
            V8, [_entrenamiento(9, 0.11)], None, id="sin_el_segmento_sobre_ellos_no_hay_cifra"
        ),
        pytest.param(
            V8,
            [
                _entrenamiento(9, 0.11, mae_baseline_activa=0.125),
                _entrenamiento(12, 0.12, mae_baseline_activa=0.125),
            ],
            None,
            id="manda_la_ultima_comparacion",
        ),
        pytest.param(
            {**V8, "vigilancia": _vigilancia(100, 0.12, 0.136)},
            [_entrenamiento(9, None)],
            8,
            id="lo_confirman_sus_predicciones_resueltas",
        ),
        pytest.param(
            {**V8, "vigilancia": _vigilancia(100, 0.13, 0.136)},
            [_entrenamiento(9, 0.11, mae_baseline_activa=0.125)],
            None,
            id="lo_desmienten_sus_predicciones_resueltas",
        ),
        pytest.param(
            {**V8, "vigilancia": _vigilancia(99, 0.12, 0.136)},
            [],
            None,
            id="con_pocas_resueltas_no_se_juzga",
        ),
        pytest.param(
            {**V8, "vigilancia": _vigilancia(500, 0.12, 0.136, "2026-12-01")},
            [],
            None,
            id="una_medida_vieja_no_cuenta",
        ),
    ],
)
def test_la_cifra_sale_de_las_metricas_de_la_version_activa(
    metricas: dict[str, Any], posteriores: list[VersionModelo], esperada: int | None
) -> None:
    versiones = [*posteriores, _version(8, activa=True, **metricas)]
    assert version_con_cifra(versiones, hoy=HOY) == esperada


def test_sin_version_activa_no_hay_cifra() -> None:
    assert version_con_cifra([_version(8, **V8)], hoy=HOY) is None
