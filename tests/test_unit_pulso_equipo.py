"""El pulso de Equipo: qué cuenta como quieta y qué se enseña de cada día."""

from __future__ import annotations

import json
from datetime import date
from typing import Any

from services.pulso_equipo import VENTANA_DIAS, construir_pulso

HOY = date(2026, 10, 15)


def _abierta(pursuit_id: int, **campos: Any) -> dict[str, Any]:
    return {
        "pursuit_id": pursuit_id,
        "licitacion_id": f"EXP-{pursuit_id}",
        "titulo": f"Oferta {pursuit_id}",
        "organo": "Órgano",
        "status": "qualifying",
        "tender_deadline": f"2026-11-{pursuit_id:02d}",
        "responsible_user_id": 7,
        "responsible_name": "Ana",
        **campos,
    }


def _movimiento(pursuit_id: int, tipo: str, cuando: str, **campos: Any) -> dict[str, Any]:
    return {
        "pursuit_id": pursuit_id,
        "tipo": tipo,
        "actor_user_id": 7,
        "actor": "Ana",
        "payload_json": None,
        "detalle": None,
        "created_at": cuando,
        **campos,
    }


def _pulso(abiertas: list[Any], filas: list[Any], ultimos: dict[int, str], tareas: Any = ()) -> Any:
    return construir_pulso(1, abiertas, filas, ultimos, tareas, hoy=HOY)


def test_una_oferta_sin_movimiento_en_siete_dias_esta_quieta():
    pulso = _pulso(
        [_abierta(1), _abierta(2), _abierta(3, status="submitted")],
        [_movimiento(2, "comentario", "2026-10-09T10:00:00+00:00")],
        {
            1: "2026-10-08T10:00:00+00:00",
            2: "2026-10-09T10:00:00+00:00",
            3: "2026-09-01T10:00:00+00:00",
        },
    )

    assert {o.pursuit_id: (o.dias_sin_moverse, o.quieta) for o in pulso.ofertas} == {
        1: (7, True),
        2: (6, False),
        # Presentada: espera un resultado, no trabajo.
        3: (44, False),
    }
    assert (pulso.movidas_semana, pulso.quietas) == (1, 1)
    assert pulso.ofertas[-1].pursuit_id == 1, "las quietas van al final"


def test_cada_dia_ensena_lo_que_mas_pesa():
    fase = json.dumps({"changes": {"status": {"from": "qualifying", "to": "preparing"}}})
    pulso = _pulso(
        [_abierta(1)],
        [
            _movimiento(1, "comentario", "2026-10-15T09:00:00+00:00", actor_user_id=8, actor="Leo"),
            _movimiento(1, "pursuit.updated", "2026-10-15T08:00:00+00:00", payload_json=fase),
            _movimiento(1, "tarea_hecha", "2026-10-02T08:00:00+00:00", detalle="Memoria"),
            # Las 22:30 UTC del 1 de octubre ya son del día 2 en la península.
            _movimiento(1, "tarea_creada", "2026-10-01T22:30:00+00:00", detalle="Memoria"),
        ],
        {1: "2026-10-15T09:00:00+00:00"},
    )

    primero, ultimo = pulso.ofertas[0].momentos
    assert (primero.dia, primero.evento, primero.fuerza, primero.movimientos) == (
        0,
        "tarea_hecha",
        2,
        2,
    )
    assert (ultimo.dia, ultimo.actor, ultimo.fuerza) == (VENTANA_DIAS - 1, "Ana", 3)
    assert ultimo.cambios[0].hasta == "preparing"


def test_cuenta_las_de_cada_persona_y_sus_tareas_en_las_de_otra():
    tareas = [
        {"id": 31, "pursuit_id": 2, "responsable_user_id": 8},
        {"id": 32, "pursuit_id": 2, "responsable_user_id": 8},
        {"id": 33, "pursuit_id": 2, "responsable_user_id": None},
    ]
    pulso = _pulso(
        [_abierta(1), _abierta(2), _abierta(3, responsible_user_id=None)], [], {}, tareas
    )

    assert [(p.user_id, p.ofertas) for p in pulso.personas] == [(7, 2)]
    segunda = next(o for o in pulso.ofertas if o.pursuit_id == 2)
    assert [(t.user_id, t.tarea_ids) for t in segunda.tareas] == [(8, [31, 32])]
