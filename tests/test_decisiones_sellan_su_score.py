"""Cada decisión conserva el score que la motivó, y sólo el de la primera vez.

El producto vende priorización y hasta la revisión ``v93`` no había forma de
saber si acierta: el score se calcula en vivo y no se persistía, así que ni con
acceso total a la base se podía cruzar «lo que el Radar puso arriba» con «lo que
el equipo ganó». Estas columnas cierran ese bucle.

Lo que estos tests protegen no es que la columna exista —eso lo dice el
schema— sino la propiedad que la hace **útil**: el valor sellado es el del
momento de decidir. Los dos caminos de escritura son idempotentes
(``ON CONFLICT DO NOTHING``), y si un segundo POST reescribiera el score, la
medida quedaría contaminada con la puntuación de un instante en que nadie
decidió nada — que es exactamente el error que haría inservible el análisis de
«qué banda concentra los descartes».
"""

from __future__ import annotations

from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from db import radar_dismissals


@pytest.fixture()
def db(tmp_db: tuple[ModuleType, Path]) -> Any:
    """El módulo de BD ya inicializado. ``tmp_db`` devuelve ``(db_mod, tmp_path)``."""
    db_mod, _ = tmp_db
    return db_mod


def _uid(clave: str) -> int:
    """``users.id`` estable para la clave de prueba, creándolo si falta.

    Desde v135 la PK de ``radar_dismissals`` es ``(user_id, id_externo)`` con
    FK a ``users``: un descarte sin usuario real ya no existe.
    """
    from db.database import connect, now_utc_iso

    email = f"{clave}@decisiones.test"
    with connect() as c:
        fila = c.execute("SELECT id FROM users WHERE email = %s", (email,)).fetchone()
        if fila is None:
            fila = c.execute(
                "INSERT INTO users (email, password_hash, created_at) "
                "VALUES (%s, 'h', %s) RETURNING id",
                (email, now_utc_iso()),
            ).fetchone()
    return int(fila[0])


def _descartar(clave: str, id_externo: str, **kwargs: Any) -> None:
    radar_dismissals.add(id_externo, user_id=_uid(clave), **kwargs)


def _fila(db: Any, clave: str, id_externo: str) -> tuple[Any, Any]:
    with db.connect_read() as c:
        cur = c.execute(
            "SELECT score, banda FROM radar_dismissals WHERE user_id = %s AND id_externo = %s",
            (_uid(clave), id_externo),
        )
        fila = cur.fetchone()
    assert fila is not None, "el descarte no se guardó"
    return fila[0], fila[1]


def test_el_descarte_guarda_el_score_que_el_usuario_tenia_delante(db: Any) -> None:
    _descartar("u-1", "EXP-1", score=82, banda="Caliente")

    assert _fila(db, "u-1", "EXP-1") == (82, "Caliente")


def test_un_segundo_descarte_no_reescribe_el_score_de_la_decision(db: Any) -> None:
    """El ``DO NOTHING`` tiene que conservar el primero, no el último.

    Escenario real: el usuario descarta con score 82, y más tarde el cliente
    reintenta el POST (reconexión, doble pulsación, replay de una mutación
    optimista) cuando el motor ya puntúa esa señal con 31. Si ganase el segundo,
    el análisis diría que descartó algo tibio cuando en realidad descartó algo
    que el Radar le estaba vendiendo como caliente — que es justo la señal de
    que el ranking no sirve.
    """
    _descartar("u-1", "EXP-1", score=82, banda="Caliente")
    _descartar("u-1", "EXP-1", score=31, banda="Tibia")

    assert _fila(db, "u-1", "EXP-1") == (82, "Caliente")


def test_se_puede_descartar_sin_score_y_la_fila_dice_que_no_se_supo(db: Any) -> None:
    """Descartar es la acción; medir es el efecto secundario.

    La agenda de Mi Pipeline descarta sin tener el score en pantalla, y una
    llamada por API tampoco lo manda. Eso no puede impedir el descarte, y la
    fila queda con ``NULL`` —«no se supo»— en vez de con un cero, que se
    confundiría con una señal puntuada bajísima.
    """
    _descartar("u-1", "EXP-2")

    assert _fila(db, "u-1", "EXP-2") == (None, None)


def test_el_score_es_por_usuario_como_el_resto_de_la_tabla(db: Any) -> None:
    """Dos usuarios pueden descartar el mismo expediente con puntuaciones distintas.

    El score depende de los pesos del perfil de cada uno, así que no es una
    propiedad del expediente sino de la decisión. La clave primaria compuesta ya
    lo permitía; esto lo fija.
    """
    _descartar("u-1", "EXP-3", score=90, banda="Caliente")
    _descartar("u-2", "EXP-3", score=12, banda="Descarte")

    assert _fila(db, "u-1", "EXP-3") == (90, "Caliente")
    assert _fila(db, "u-2", "EXP-3") == (12, "Descarte")


def test_listar_descartes_no_cambia_de_forma_al_anadir_las_columnas(db: Any) -> None:
    """``list_ids`` sigue devolviendo sólo ids: el contrato del Radar no se movió.

    Las columnas nuevas son para analítica, no para la pantalla. Si se colaran
    en la respuesta, el frontend tendría que conocerlas y el cambio dejaría de
    ser aditivo.
    """
    _descartar("u-1", "EXP-4", score=55, banda="Atractiva")

    assert radar_dismissals.list_ids(user_id=_uid("u-1")) == ["EXP-4"]


# ── El desglose del descarte (v169) ─────────────────────────────────────────


def _desglose(db: Any, clave: str, id_externo: str) -> Any:
    with db.connect_read() as c:
        fila = c.execute(
            "SELECT desglose FROM radar_dismissals WHERE user_id = %s AND id_externo = %s",
            (_uid(clave), id_externo),
        ).fetchone()
    assert fila is not None, "el descarte no se guardó"
    return fila[0]


def test_el_desglose_se_guarda_y_solo_el_de_la_primera_decision(db: Any) -> None:
    """Igual que el score: es la puntuación que motivó descartar, no la de ahora."""
    import json

    _descartar("u-1", "EXP-5", score=40, banda="Tibia", desglose={"afinidad": 2.0})
    _descartar("u-1", "EXP-5", score=90, banda="Caliente", desglose={"afinidad": 30.0})

    assert json.loads(_desglose(db, "u-1", "EXP-5")) == {"afinidad": 2.0}


def test_sin_desglose_la_fila_queda_en_null(db: Any) -> None:
    _descartar("u-1", "EXP-6", score=40, banda="Tibia")

    assert _desglose(db, "u-1", "EXP-6") is None


def test_la_propuesta_por_triaje_solo_lee_descartes_permanentes_de_su_organizacion(
    db: Any,
) -> None:
    """Silenciar es «ahora no» y posponer, trabajo aplazado: ninguno dice que no
    encaje. Sin desglose o sin organización, la fila no cuenta."""
    _descartar("u-1", "EXP-7", organization_id=7, desglose={"afinidad": 1.0})
    _descartar(
        "u-1",
        "EXP-8",
        organization_id=7,
        desglose={"afinidad": 2.0},
        accion="silenciar",
        hasta="2099-01-01T00:00:00+00:00",
    )
    _descartar("u-1", "EXP-9", organization_id=7)
    _descartar("u-1", "EXP-10", desglose={"afinidad": 3.0})
    _descartar("u-2", "EXP-11", organization_id=8, desglose={"afinidad": 4.0})

    assert radar_dismissals.descartes_con_desglose(7) == ['{"afinidad": 1.0}']
    assert radar_dismissals.descartes_con_desglose(8) == ['{"afinidad": 4.0}']
