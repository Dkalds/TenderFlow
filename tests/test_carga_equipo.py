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
            {**_tarea(4, 8), "pursuit_id": 7},  # cierra el lunes siguiente a las cuatro semanas
            {**_tarea(5, 9), "pursuit_id": 8},  # el plazo ya pasó
            _tarea(6, None),
            {**_tarea(7, 2), "pursuit_id": 9},  # ni la tarea ni la oferta tienen fecha
            _tarea(8, 3, usuario=None),
            _tarea(9, 1, usuario=99),  # ya no está en el equipo
        ],
        {5: "2026-11-06", 6: "2026-10-16", 7: "2026-11-09", 8: "2026-10-01", 9: None},
    )
    responsables = {5: 2, 7: 99}  # Luis, y alguien que ya no está en el equipo
    carga = carga_proxima(
        plan, lunes, {i: (f"Oferta {i}", "Adif", responsables.get(i), i) for i in range(5, 10)}
    )
    ana, luis = carga.personas
    assert carga.hasta == date(2026, 11, 8)
    # Cuatro semanas de diez horas, y quince de más: de la oferta 7, dos se hacen el
    # mismo lunes en que cierra y seis, antes.
    assert (ana.disponibles, ana.comprometidas, ana.libres) == (40, 55, -15)
    assert [(o.pursuit_id, o.horas, o.dias, sorted(o.tareas)) for o in ana.ofertas] == [
        (6, 4, 4, [3]),
        (5, 45, 25, [1, 2]),
        (7, 6, 28, [4]),
    ]
    assert [o.faltarian for o in ana.ofertas] == [11, 0, 9]
    assert [(o.responsable_user_id, o.version) for o in ana.ofertas] == [
        (None, 6),
        (2, 5),
        (None, 7),
    ]
    # Sin horas declaradas no se sabe si está libre.
    assert (luis.disponibles, luis.libres, luis.ofertas) == (None, None, [])
    assert [(o.pursuit_id, o.horas, sorted(o.tareas)) for o in carga.sin_asignar] == [
        (5, 4, [8, 9])
    ]
    assert (carga.sin_horas, carga.sin_fecha) == (1, 1)


def _proxima(horas_semanales: dict[int, int], tareas, cierres, hoy=date(2026, 10, 12)):
    plan = planificar(
        hoy,
        dict.fromkeys(horas_semanales, "Alguien"),
        [
            {"user_id": uid, "horas_semanales": horas, "ausencias": []}
            for uid, horas in horas_semanales.items()
        ],
        tareas,
        cierres,
    )
    return carga_proxima(plan, hoy, dict.fromkeys(cierres, ("Oferta", None, None, 1)))


def test_no_esta_libre_quien_ya_reserva_estas_semanas_para_una_oferta_posterior():
    # Cierra en la sexta semana: 20 h se hacen en las dos últimas y 38, en estas cuatro.
    carga = _proxima({1: 10}, [_tarea(1, 58)], {5: "2026-11-20"})
    [ana] = carga.personas
    assert (ana.disponibles, ana.comprometidas, ana.libres) == (40, 38, 2)
    assert [(o.pursuit_id, o.horas) for o in ana.ofertas] == [(5, 38)]


def test_va_pasado_quien_no_llega_al_plazo_aunque_le_sobren_horas_despues():
    """Y no se le puede pasar a quien tampoco llega."""
    tareas = [
        _tarea(1, 60),
        {**_tarea(2, 30), "pursuit_id": 6},
        {**_tarea(3, 5, usuario=None), "pursuit_id": 7},
    ]
    cierres = {5: "2026-10-16", 6: "2026-10-30", 7: "2026-10-30"}
    carga = _proxima({1: 40, 2: 40, 3: 80}, tareas, cierres)
    ana, luis, eva = carga.personas
    assert (ana.disponibles, ana.comprometidas, ana.libres) == (160, 90, -20)
    assert (luis.libres, eva.libres) == (160, 320)
    # Quitarle la que cierra después no le hace sitio a la de esta semana.
    assert [(o.pursuit_id, o.caben_en, o.faltarian) for o in ana.ofertas] == [
        (5, [3], 0),
        (6, [2, 3], 20),
    ]
    # Lo que no lleva nadie, a cualquiera menos a quien ya va pasado.
    assert carga.sin_asignar[0].caben_en == [2, 3]


def test_una_tarea_atrasada_se_puede_hacer_mientras_la_oferta_siga_abierta():
    tareas = [_tarea(1, 6, vence="2026-10-08"), _tarea(2, 6, vence="2026-10-08", usuario=2)]
    ana, luis = _proxima({1: 10, 2: 5}, tareas, {5: "2026-10-16"}).personas
    assert (ana.libres, ana.ofertas[0].horas) == (34, 6)
    # A cinco horas por semana, una se queda fuera.
    assert luis.libres == -1


def test_una_tarea_atrasada_que_no_cabe_en_estas_semanas_sigue_hasta_el_cierre():
    tareas = [_tarea(1, 40), {**_tarea(2, 8, vence="2026-10-08"), "pursuit_id": 6}]
    [ana] = _proxima({1: 10}, tareas, {5: "2026-11-06", 6: "2026-12-04"}).personas
    assert (ana.libres, ana.comprometidas) == (0, 40)


def test_la_previa_sin_dias_antes_de_la_siguiente_no_cabe():
    """Luis necesita la semana entera: a Ana no le queda ni un día para la suya."""
    tareas = [_tarea(1, 16), _tarea(2, 40, [1], usuario=2)]
    ana, luis = _proxima({1: 40, 2: 40}, tareas, {5: "2026-10-16"}).personas
    assert (ana.libres, luis.libres) == (-16, 120)


def test_lo_que_cierra_hoy_a_una_hora_aun_se_puede_hacer_hasta_que_pasa():
    lejos = date(2099, 10, 12)  # lunes; la hora de corte se compara con el reloj
    tareas = [_tarea(1, 1), {**_tarea(2, 10, usuario=None), "pursuit_id": 6}]
    cierres = {5: "2099-10-12T21:30:00Z", 6: "2099-10-30"}
    carga = _proxima({1: 40, 2: 40}, tareas, cierres, hoy=lejos)
    assert carga.personas[0].libres == 159
    assert carga.sin_asignar[0].caben_en == [1, 2]

    vencida = _proxima({1: 40}, [_tarea(1, 1)], {5: "2026-10-12T08:00:00Z"})
    assert (vencida.personas[0].libres, vencida.personas[0].ofertas) == (160, [])


def test_pasar_una_oferta_recoloca_sus_tareas_en_la_agenda_de_quien_la_recibe():
    """La agenda llena de Ana adelanta sus tareas; en la de Luis no hace falta."""
    tareas = [
        {**_tarea(3, 8), "pursuit_id": 6},
        {**_tarea(4, 8, [3]), "pursuit_id": 6},
        _tarea(1, 32),
        _tarea(2, 8, [1]),
    ]
    ana, luis = _proxima({1: 40, 2: 40}, tareas, {5: "2026-10-16", 6: "2026-10-16"}).personas
    assert ana.libres < 0
    assert {o.pursuit_id: (o.caben_en, o.faltarian) for o in ana.ofertas} == {
        5: ([2], 0),
        6: ([2], 0),
    }
    # Pasada de verdad, sale lo mismo que se había dicho.
    pasada = [{**t, "responsable_user_id": 2} if t["pursuit_id"] == 5 else t for t in tareas]
    ana, luis = _proxima({1: 40, 2: 40}, pasada, {5: "2026-10-16", 6: "2026-10-16"}).personas
    assert (ana.libres, luis.libres) == (144, 120)
