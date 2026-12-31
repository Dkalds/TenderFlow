"""Carga del equipo: quién tiene qué abierto y qué de eso pide atención.

Una oferta presentada espera un resultado, no trabajo de oferta: contarla como «sin
próxima acción» acusaría a quien ya hizo su parte.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from services.carga_equipo import CargaEquipo, CargaResponsable, construir_carga
from services.plan_capacidad import TramoOferta, carga_proxima, planificar

HOY = date(2026, 10, 9)


def _abierta(responsable: int | None = 1, **campos: Any) -> dict[str, Any]:
    return {
        "responsible_user_id": responsable,
        "status": "preparing",
        "next_action": "Llamar al órgano",
        **campos,
    }


def _miembro(user_id: int, nombre: str, status: str = "active") -> dict[str, Any]:
    return {"user_id": user_id, "display_name": nombre, "email": "u@x.test", "status": status}


_ANA = _miembro(1, "Ana")


def _carga(*filas: dict[str, Any], miembros: tuple[dict[str, Any], ...] = (_ANA,)) -> CargaEquipo:
    return construir_carga(7, filas, miembros, hoy=HOY)


def _de_ana(*filas: dict[str, Any]) -> CargaResponsable:
    [ana] = _carga(*filas).responsables
    return ana


def test_un_miembro_sin_nada_abierto_tambien_sale() -> None:
    """Que alguien esté libre es parte de la respuesta."""
    carga = _carga(_abierta(), miembros=(_ANA, _miembro(2, "Luis")))
    assert [(r.nombre, r.abiertas) for r in carga.responsables] == [("Ana", 1), ("Luis", 0)]


def test_los_inactivos_no_salen_si_no_tienen_nada() -> None:
    carga = _carga(miembros=(_ANA, _miembro(2, "Luis", status="revoked")))
    assert [r.nombre for r in carga.responsables] == ["Ana"]


def test_sin_responsable_va_al_final() -> None:
    carga = _carga(_abierta(None), _abierta(None), _abierta())
    assert [(r.user_id, r.abiertas) for r in carga.responsables] == [(1, 1), (None, 2)]


def test_un_responsable_que_ya_no_es_miembro_conserva_sus_oportunidades() -> None:
    carga = _carga(_abierta(9, responsible_name="Antigua"))
    assert ("Antigua", 1) in [(r.nombre, r.abiertas) for r in carga.responsables]
    assert carga.total_abiertas == 1


def test_plazos_proximos_y_vencidos() -> None:
    ana = _de_ana(
        _abierta(tender_deadline="2026-10-23"),  # último día del horizonte de 14
        _abierta(tender_deadline="2026-10-24"),  # fuera del horizonte
        _abierta(tender_deadline="2026-10-01"),  # ya pasado, sin presentar
    )
    assert (ana.plazos_proximos, ana.plazos_vencidos) == (1, 1)


def test_las_presentadas_no_piden_trabajo_de_oferta() -> None:
    ana = _de_ana(
        _abierta(
            status="submitted",
            tender_deadline="2026-10-01",
            next_action=None,
            next_action_due="2026-09-01",
        )
    )
    assert (ana.abiertas, ana.presentadas) == (1, 1)
    assert (ana.plazos_vencidos, ana.sin_proxima_accion, ana.acciones_vencidas) == (0, 0, 0)


def test_importe_de_lo_que_esta_sin_presentar() -> None:
    ana = _de_ana(
        _abierta(importe_eur=1_000_000),
        _abierta(importe_eur=None),
        _abierta(status="submitted", importe_eur=500_000),
    )
    assert (ana.importe_en_preparacion_eur, ana.sin_importe) == (1_000_000, 1)


def test_sin_accion_y_accion_vencida() -> None:
    ana = _de_ana(
        _abierta(next_action="  "),
        _abierta(next_action_due="2026-10-08"),
        _abierta(next_action_due="2026-10-09"),
    )
    assert (ana.sin_proxima_accion, ana.acciones_vencidas) == (1, 1)


def _tarea(tid, horas, previas=(), vence=None, usuario=1):
    return {
        "id": tid,
        "pursuit_id": 5,
        "titulo": f"Tarea {tid}",
        "horas_estimadas": horas,
        "responsable_user_id": usuario,
        "dependencias": list(previas),
        "vence": vence,
    }


def test_inversa_desde_el_cierre_con_ausencias_y_dependencias():
    plan = planificar(
        HOY,  # viernes
        {1: "Ana"},
        [{"user_id": 1, "horas_semanales": 20, "ausencias": [date(2026, 10, 12)]}],
        [_tarea(1, 4), _tarea(2, 4, [1])],
        {5: "2026-10-14T08:00:00Z"},
        TramoOferta(user_id=1, horas=6, limite=date(2026, 10, 14)),
    )
    assert [t.inicio for t in plan.tareas] == [HOY, date(2026, 10, 13)]
    primera, segunda = plan.personas[0].semanas[:2]
    assert (primera.disponibles, primera.comprometidas) == (4, 4)
    assert (segunda.disponibles, segunda.comprometidas, segunda.adicionales) == (16, 4, 4)
    assert plan.simulacion.sin_cabida == 2
    assert plan.simulacion.conflicto


def test_a_igual_plazo_reserva_antes_la_tarea_con_previa():
    lunes, martes = date(2026, 10, 12), date(2026, 10, 13)
    plan = planificar(
        lunes,
        {1: "Ana"},
        [{"user_id": 1, "horas_semanales": 40, "ausencias": []}],
        [_tarea(1, 8), _tarea(2, 4), _tarea(3, 4, [2])],
        {5: martes.isoformat()},
    )
    assert all(t.conflicto is None for t in plan.tareas)
    assert {t.tarea_id: (t.inicio, t.fin) for t in plan.tareas} == {
        1: (lunes, martes),
        2: (lunes, lunes),
        3: (martes, martes),
    }


def test_plazo_propio_prevalece_y_no_se_inventa_disponibilidad():
    plan = planificar(
        HOY,
        {1: "Ana", 2: "Luis"},
        [{"user_id": 1, "horas_semanales": 10, "ausencias": []}],
        [
            _tarea(1, 3, vence=HOY.isoformat()),
            _tarea(2, 4, usuario=2),
            _tarea(3, None),
            _tarea(4, 1, usuario=None),
        ],
        {5: "2026-10-15"},
    )
    assert plan.tareas[0].sin_cabida == 1
    assert plan.personas[1].semanas[0].disponibles is None
    assert all(t.conflicto for t in plan.tareas)
    assert all(t.sin_cabida is None for t in plan.tareas[1:])


def test_dos_ofertas_no_reservan_la_misma_hora_y_se_respeta_un_cero_declarado():
    plan = planificar(
        HOY,
        {1: "Ana", 2: "Luis"},
        [
            {"user_id": 1, "horas_semanales": 10, "ausencias": []},
            {"user_id": 2, "horas_semanales": 0, "ausencias": []},
        ],
        [_tarea(1, 1.5), {**_tarea(2, 1), "pursuit_id": 6}, _tarea(3, 2, usuario=2)],
        {5: HOY.isoformat(), 6: HOY.isoformat()},
    )
    assert [t.sin_cabida for t in plan.tareas] == [0, 0.5, 2]
    assert plan.personas[0].semanas[0].comprometidas == 2
    assert plan.personas[0].semanas[0].sin_cabida == 0.5
    assert plan.personas[1].semanas[0].disponibles == 0


def test_la_carga_proxima_suma_por_persona_y_oferta_lo_que_hay_que_terminar():
    lunes = date(2026, 10, 12)
    plan = planificar(
        lunes,
        {1: "Ana", 2: "Luis"},
        [{"user_id": 1, "horas_semanales": 10, "ausencias": []}],
        [
            _tarea(1, 30),
            _tarea(2, 15),
            {**_tarea(3, 4), "pursuit_id": 6},
            {**_tarea(4, 8), "pursuit_id": 7},  # cierra después de las cuatro semanas
            {**_tarea(5, 9), "pursuit_id": 8},  # el plazo ya pasó
            _tarea(6, None),
            {**_tarea(7, 2), "pursuit_id": 9},  # ni la tarea ni la oferta tienen fecha
            _tarea(8, 3, usuario=None),
            _tarea(9, 1, usuario=99),  # ya no está en el equipo
        ],
        {5: "2026-11-06", 6: "2026-10-16", 7: "2026-11-09", 8: "2026-10-01", 9: None},
    )
    carga = carga_proxima(plan, lunes, {i: (f"Oferta {i}", "Adif") for i in range(5, 10)})
    ana, luis = carga.personas
    assert carga.hasta == date(2026, 11, 8)
    # Cuatro semanas de diez horas, y nueve de más.
    assert (ana.disponibles, ana.comprometidas, ana.libres) == (40, 49, -9)
    assert [(o.pursuit_id, o.horas, o.dias, sorted(o.tareas)) for o in ana.ofertas] == [
        (6, 4, 4, [3]),
        (5, 45, 25, [1, 2]),
    ]
    # Sin horas declaradas no se sabe si está libre.
    assert (luis.disponibles, luis.libres, luis.ofertas) == (None, None, [])
    assert [(o.pursuit_id, o.horas, sorted(o.tareas)) for o in carga.sin_asignar] == [
        (5, 4, [8, 9])
    ]
    assert (carga.sin_horas, carga.sin_fecha) == (1, 1)
