"""Cada descarte conserva el score que lo motivó, y solo el de la primera vez.

Sin eso no se puede medir si el Radar acierta: un reintento del POST reescribiría
la puntuación con la de un instante en que nadie decidió nada.
"""

from __future__ import annotations

import json
from types import ModuleType
from typing import Any

import pytest

from db import radar_dismissals
from tests.usuarios import crear_usuario


@pytest.fixture()
def ana(db: ModuleType) -> int:
    return crear_usuario("ana@decisiones.test")


@pytest.fixture()
def luis(db: ModuleType) -> int:
    return crear_usuario("luis@decisiones.test")


def _fila(db: ModuleType, user_id: int, id_externo: str) -> tuple[Any, ...]:
    with db.connect_read() as c:
        fila = c.execute(
            "SELECT score, banda, desglose FROM radar_dismissals "
            "WHERE user_id = %s AND id_externo = %s",
            (user_id, id_externo),
        ).fetchone()
    assert fila is not None, "el descarte no se guardó"
    return tuple(fila)


def test_un_segundo_descarte_no_reescribe_la_puntuacion_de_la_decision(
    db: ModuleType, ana: int
) -> None:
    radar_dismissals.add(
        "EXP-1", user_id=ana, score=82, banda="Caliente", desglose={"afinidad": 2.0}
    )
    radar_dismissals.add("EXP-1", user_id=ana, score=31, banda="Tibia", desglose={"afinidad": 30.0})

    score, banda, desglose = _fila(db, ana, "EXP-1")
    assert (score, banda, json.loads(desglose)) == (82, "Caliente", {"afinidad": 2.0})


def test_se_puede_descartar_sin_score_y_la_fila_dice_que_no_se_supo(
    db: ModuleType, ana: int
) -> None:
    """``NULL`` y no un cero, que se confundiría con una señal puntuada bajísima."""
    radar_dismissals.add("EXP-2", user_id=ana)
    assert _fila(db, ana, "EXP-2") == (None, None, None)


def test_el_score_es_de_la_decision_de_cada_usuario(db: ModuleType, ana: int, luis: int) -> None:
    """Depende de los pesos del perfil de cada uno, no del expediente."""
    radar_dismissals.add("EXP-3", user_id=ana, score=90, banda="Caliente")
    radar_dismissals.add("EXP-3", user_id=luis, score=12, banda="Descarte")

    assert _fila(db, ana, "EXP-3") == (90, "Caliente", None)
    assert _fila(db, luis, "EXP-3") == (12, "Descarte", None)
    # El listado sigue siendo solo de ids: la puntuación es para analítica.
    assert radar_dismissals.list_ids(user_id=ana) == ["EXP-3"]


def test_la_propuesta_por_triaje_solo_lee_descartes_permanentes_de_su_organizacion(
    ana: int, luis: int
) -> None:
    """Silenciar es «ahora no» y posponer, trabajo aplazado: ninguno dice que no
    encaje. Sin desglose o sin organización, la fila no cuenta."""
    radar_dismissals.add("EXP-7", user_id=ana, organization_id=7, desglose={"afinidad": 1.0})
    radar_dismissals.add(
        "EXP-8",
        user_id=ana,
        organization_id=7,
        desglose={"afinidad": 2.0},
        accion="silenciar",
        hasta="2099-01-01T00:00:00+00:00",
    )
    radar_dismissals.add("EXP-9", user_id=ana, organization_id=7)
    radar_dismissals.add("EXP-10", user_id=ana, desglose={"afinidad": 3.0})
    radar_dismissals.add("EXP-11", user_id=luis, organization_id=8, desglose={"afinidad": 4.0})

    assert radar_dismissals.descartes_con_desglose(7) == ['{"afinidad": 1.0}']
    assert radar_dismissals.descartes_con_desglose(8) == ['{"afinidad": 4.0}']
