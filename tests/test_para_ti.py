"""Qué es para ti según tu perfil, y el Radar sin lo que no quieres ver. Sin BD.

Caso de uso: CU-17 (``docs/casos-de-uso.md``).
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest

from services.analytics._scoring_core import ScoringProfile
from services.analytics.affinity import build_portfolio, score_affinity_batch
from services.analytics.para_ti import clasificar, con_terminos, orden_para_ti, textos
from tests.test_analytics_scoring import _fila, _patch_dismissals, _puntuar

_PERFIL = ScoringProfile(
    afinidad_keywords=["SAP", "C++"],
    cpvs=["72260000"],
    ccaa=["Aragón", "Navarra"],
    importe_min=50_000,
    importe_max=1_000_000,
    excluidas=["hardware"],
)


@pytest.mark.parametrize(
    ("campos", "estado"),
    [
        pytest.param({"titulo": "Soporte SAP"}, "para_ti", id="por_palabra"),
        pytest.param({"cpv": "72262000"}, "para_ti", id="por_cpv"),
        pytest.param({"descripcion": "Aplicación en C++ y Qt"}, "para_ti", id="con_simbolos"),
        pytest.param({"titulo": "Pasaporte biométrico"}, "sin_coincidencia", id="dentro_de_otra"),
        pytest.param({"titulo": "SAP y hardware"}, "excluida", id="lleva_lo_que_no_quieres"),
        pytest.param({"titulo": "Hardware"}, "excluida", id="excluida_antes_que_sin_coincidencia"),
        pytest.param({"titulo": "SAP", "ccaa": "Madrid"}, "zona", id="fuera_de_zona"),
        pytest.param({"titulo": "SAP", "ccaa": None}, "para_ti", id="sin_comunidad_no_se_aparta"),
        pytest.param({"titulo": "SAP", "importe": 2e6}, "importe_max", id="pasa_del_maximo"),
        pytest.param({"titulo": "SAP", "importe": 9_000.0}, "importe_min", id="no_llega"),
        pytest.param({"titulo": "SAP", "importe": None}, "para_ti", id="sin_importe"),
        pytest.param({"titulo": "SAP", "importe": 0.0}, "para_ti", id="cero_es_no_informado"),
    ],
)
def test_por_que_es_o_no_para_ti(campos: dict[str, Any], estado: str) -> None:
    base = {"titulo": "Servicio", "cpv": "90000000", "ccaa": "Aragón", "importe": 100_000.0}
    df = pd.DataFrame([{"id_externo": "L1", "descripcion": None, **base, **campos}])

    assert clasificar(df, _PERFIL).estados == [estado]


def test_sin_palabras_ni_cpv_nada_es_para_ti() -> None:
    df = pd.DataFrame([_fila("L1", titulo="SAP")])

    assert not clasificar(df, ScoringProfile(importe_max=1e9)).para_ti.any()


def test_la_afinidad_y_para_ti_ven_las_mismas_palabras() -> None:
    """Si no, una que encaja por una palabra enseñaría un cero en afinidad."""
    titulos = ["Implantación de Oracle", "Desarrollo en C++ embebido", "Cortafuegos nuevos", "Nada"]
    palabras = ["implantacion", "c++", "cortafuego"]
    df = pd.DataFrame([_fila(f"L{i}", titulo=t, cpv="90") for i, t in enumerate(titulos)])

    encajan = con_terminos(textos(df), palabras).any(axis=1).tolist()
    afinidad = score_affinity_batch(df, build_portfolio(keywords=palabras)).scores

    assert encajan == [True, True, True, False]
    assert [afinidad[f"L{i}"] > 0 for i in range(len(titulos))] == encajan


def test_a_igual_score_primero_la_de_mas_importe() -> None:
    score = np.array([60, 80, 60, 60])
    importes = [10.0, 5.0, 30.0, float("nan")]

    assert orden_para_ti(score, importes, np.arange(4)).tolist() == [1, 2, 0, 3]


def _radar(perfil: dict[str, Any] | None, **filtros: Any) -> list[str]:
    filas = [
        _fila("SAP", titulo="Soporte SAP"),
        _fila("SAP-HW", titulo="SAP y hardware"),
        _fila("OTRA", titulo="Jardines", cpv="77000000"),
    ]
    with (
        _patch_dismissals([]),
        patch("db.repositories.user_profiles.get_user_profile", return_value=perfil),
    ):
        res = _puntuar(filas, organization_id=7, user_id=1, limit=50, **filtros)
    assert res.total_scored == len(res.opportunities)
    return sorted(o.id_externo for o in res.opportunities)


def test_el_radar_no_ensena_lo_que_no_quieres_ver() -> None:
    perfil = {"afinidad_keywords": ["sap"], "excluidas": ["hardware"]}

    assert _radar(None) == ["OTRA", "SAP", "SAP-HW"]
    assert _radar(perfil) == ["OTRA", "SAP"]
    # El listado pide el score de sus filas: las que enseña, las enseña todas.
    assert _radar(perfil, ids=["SAP-HW", "OTRA"]) == ["OTRA", "SAP-HW"]


def test_el_radar_solo_con_lo_que_es_para_ti() -> None:
    assert _radar({"afinidad_keywords": ["sap"]}, para_ti=True) == ["SAP", "SAP-HW"]
    assert _radar({"afinidad_keywords": ["sap"], "excluidas": ["hardware"]}, para_ti=True) == [
        "SAP"
    ]
    assert _radar(None, para_ti=True) == []


@pytest.mark.parametrize(
    ("perfil", "filtros", "terminos"),
    [
        pytest.param({"afinidad_keywords": ["sap"], "cpvs": ["72", "48"]}, {}, 3, id="los_cuenta"),
        pytest.param(None, {}, 0, id="sin_perfil_no_hay_con_que_elegir"),
        pytest.param(RuntimeError("bd"), {}, None, id="ilegible_no_es_vacio"),
        pytest.param({"afinidad_keywords": ["sap"]}, {"para_ti": False}, None, id="sin_el_filtro"),
        pytest.param({"afinidad_keywords": ["sap"]}, {"ids": ["X"]}, None, id="por_ids"),
    ],
)
def test_la_bandeja_vacia_sabe_si_el_perfil_tiene_terminos(
    perfil: Any, filtros: dict[str, Any], terminos: int | None
) -> None:
    leido = {"side_effect": perfil} if isinstance(perfil, Exception) else {"return_value": perfil}
    with patch("db.repositories.user_profiles.get_user_profile", **leido):
        for filas in ([], [_fila("OTRA", titulo="Jardines")]):
            res = _puntuar(filas, organization_id=7, user_id=1, **{"para_ti": True} | filtros)
            assert res.terminos_perfil == terminos
