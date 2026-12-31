"""Vista previa del Radar con un perfil sin guardar (``previsualizar_scoring``), sin BD.

Responde «¿qué cambia si muevo esto?»: se comparan el perfil de prueba y el
guardado sobre el mismo universo.
"""

from __future__ import annotations

from unittest.mock import patch

import pytest

import services.analytics.scoring as sc_mod
from services.analytics.scoring import ScoringProfile, previsualizar_scoring
from tests.test_analytics_scoring import _patch_dismissals, _patch_signals, _repo_data, _rows

#: Todo el peso en lo que distingue a las filas impares de `_rows`: su título
#: lleva «consultoría» y el de las pares no.
_PRUEBA = ScoringProfile(
    weights={"afinidad": 70, "importe": 30},
    afinidad_keywords=["consultoría"],
)
_PRUEBA_GUARDADA = {
    "weights": {"afinidad": 70, "importe": 30},
    "afinidad_keywords": ["consultoría"],
    "cpvs": None,
    "importe_min": None,
    "importe_max": None,
}


def _previa(perfil: ScoringProfile, *, guardado: dict | None = None, filas: int = 30, **kwargs):
    comp, marg = _patch_signals()
    with (
        _repo_data(_rows(filas)),
        comp,
        marg,
        _patch_dismissals(kwargs.pop("descartadas", [])),
        patch.object(sc_mod, "_ambito_como_filtros", return_value=sc_mod.LicitacionesFilters()),
        patch("db.repositories.user_profiles.get_user_profile", return_value=guardado),
    ):
        return previsualizar_scoring(perfil, user_id=1, organization_id=4, **kwargs)


@pytest.mark.parametrize(
    ("perfil", "guardado"),
    [
        pytest.param(ScoringProfile(), None, id="los pesos globales"),
        pytest.param(_PRUEBA, _PRUEBA_GUARDADA, id="el perfil ya guardado"),
    ],
)
def test_probar_lo_que_ya_aplica_no_mueve_nada(perfil: ScoringProfile, guardado: dict | None):
    previa = _previa(perfil, guardado=guardado)

    assert previa.total_scored == 30
    assert previa.salen == []
    assert [o.posicion for o in previa.opportunities] == list(range(1, 11))
    assert all(o.posicion_actual == o.posicion for o in previa.opportunities)
    assert all(o.score_actual == o.score for o in previa.opportunities)


def test_el_perfil_de_prueba_reordena_y_dice_quien_sale():
    previa = _previa(_PRUEBA)

    impares = {f"L{i:03d}" for i in range(1, 30, 2)}
    assert {o.id_externo for o in previa.opportunities} <= impares
    assert [o.posicion for o in previa.opportunities] == list(range(1, 11))
    scores = [o.score for o in previa.opportunities]
    assert scores == sorted(scores, reverse=True)
    assert previa.afinidad_origen == "perfil"

    # Hoy (pesos globales, sin palabras clave) manda el importe, que crece con
    # el índice: entre las diez primeras hay pares, y esas son las que salen.
    assert previa.salen
    for desplazada in previa.salen:
        assert desplazada.id_externo not in impares
        assert desplazada.posicion_actual <= 10 < desplazada.posicion
    puestos_actuales = [o.posicion_actual for o in previa.salen]
    assert puestos_actuales == sorted(puestos_actuales)


def test_el_puesto_actual_es_el_del_ranking_que_sirve_el_radar():
    comp, marg = _patch_signals()
    with _repo_data(_rows(30)), comp, marg:
        radar = sc_mod.get_scoring(sc_mod.ScoringFilters(limit=500))
    en_radar = {o.id_externo: (n, o.score) for n, o in enumerate(radar.opportunities, start=1)}

    previa = _previa(_PRUEBA)

    for o in [*previa.opportunities, *previa.salen]:
        assert (o.posicion_actual, o.score_actual) == en_radar[o.id_externo]


def test_lo_descartado_en_el_radar_no_entra_en_la_vista_previa():
    descartadas = ["L029", "L027", "L025"]

    previa = _previa(_PRUEBA, descartadas=descartadas)

    assert previa.total_scored == 27
    assert not {o.id_externo for o in previa.opportunities} & set(descartadas)


def test_lo_que_ya_tiene_oportunidad_no_entra_en_la_vista_previa():
    """La Bandeja no lo enseña: la muestra prometería filas que no van a salir."""
    with patch(
        "db.repositories.pursuits.PursuitRepository.licitacion_ids", return_value={"L029", "L027"}
    ):
        previa = _previa(_PRUEBA)

    assert previa.total_scored == 28
    assert not {o.id_externo for o in previa.opportunities} & {"L029", "L027"}


def test_el_limite_acota_las_dos_listas():
    previa = _previa(_PRUEBA, limit=3)

    assert len(previa.opportunities) == 3
    assert len(previa.salen) <= 3


def test_fuera_de_rango_baja_el_score_de_la_prueba_y_no_el_actual():
    """El rango de importe solo existe en el perfil de prueba: resta ahí."""
    previa = _previa(ScoringProfile(importe_max=50_000.0), limit=25)

    por_id = {o.id_externo: o for o in [*previa.opportunities, *previa.salen]}
    # L029 vale 300.000 €: fuera del rango de la prueba, dentro de «sin rango».
    assert por_id["L029"].score < por_id["L029"].score_actual


def test_sin_universo_la_vista_previa_sale_vacia():
    previa = _previa(_PRUEBA, filas=0)

    assert (previa.opportunities, previa.salen, previa.total_scored) == ([], [], 0)
