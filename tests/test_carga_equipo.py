"""Carga del equipo: quién tiene qué abierto y qué de eso pide atención.

Lo que fijan estos tests es qué cuenta como «pide atención»: una oferta
presentada espera un resultado, no trabajo de oferta, y contarla como «sin
próxima acción» acusaría a quien ya hizo su parte.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from services.carga_equipo import HORIZONTE_CARGA_DIAS, construir_carga
from services.plan_capacidad import TramoOferta, planificar

HOY = date(2026, 10, 9)


def _abierta(
    responsable: int | None,
    *,
    status: str = "preparing",
    plazo: str | None = None,
    accion: str | None = "Llamar al órgano",
    vence: str | None = None,
    nombre: str | None = None,
) -> dict[str, Any]:
    return {
        "responsible_user_id": responsable,
        "responsible_name": nombre,
        "status": status,
        "tender_deadline": plazo,
        "next_action": accion,
        "next_action_due": vence,
    }


def _miembro(user_id: int, nombre: str, status: str = "active") -> dict[str, Any]:
    return {
        "user_id": user_id,
        "display_name": nombre,
        "email": f"u{user_id}@x.test",
        "status": status,
    }


def _carga(filas: list[dict[str, Any]], miembros: list[dict[str, Any]] | None = None) -> Any:
    return construir_carga(7, filas, miembros or [], hoy=HOY)


class TestCarga:
    def test_un_miembro_sin_nada_abierto_tambien_sale(self) -> None:
        """Que alguien esté libre es parte de la respuesta."""
        carga = _carga([_abierta(1)], [_miembro(1, "Ana"), _miembro(2, "Luis")])
        assert [(r.nombre, r.abiertas) for r in carga.responsables] == [("Ana", 1), ("Luis", 0)]

    def test_los_inactivos_no_salen_si_no_tienen_nada(self) -> None:
        carga = _carga([], [_miembro(1, "Ana"), _miembro(2, "Luis", status="revoked")])
        assert [r.nombre for r in carga.responsables] == ["Ana"]

    def test_sin_responsable_va_al_final(self) -> None:
        carga = _carga([_abierta(None), _abierta(None), _abierta(1)], [_miembro(1, "Ana")])
        assert [(r.user_id, r.abiertas) for r in carga.responsables] == [(1, 1), (None, 2)]

    def test_plazos_proximos_y_vencidos(self) -> None:
        filas = [
            _abierta(1, plazo="2026-10-15"),  # dentro del horizonte
            _abierta(1, plazo="2026-10-01"),  # ya pasado, sin presentar
            _abierta(1, plazo="2026-12-31"),  # fuera del horizonte
        ]
        carga = _carga(filas, [_miembro(1, "Ana")]).responsables[0]
        assert (carga.plazos_proximos, carga.plazos_vencidos) == (1, 1)
        assert HORIZONTE_CARGA_DIAS == 14

    def test_las_presentadas_no_piden_trabajo_de_oferta(self) -> None:
        filas = [
            _abierta(1, status="submitted", plazo="2026-10-01", accion=None, vence="2026-09-01")
        ]
        carga = _carga(filas, [_miembro(1, "Ana")]).responsables[0]
        assert (carga.abiertas, carga.presentadas) == (1, 1)
        assert carga.plazos_vencidos == 0
        assert carga.sin_proxima_accion == 0
        assert carga.acciones_vencidas == 0

    def test_importe_de_lo_que_esta_sin_presentar(self) -> None:
        filas = [
            {**_abierta(1), "importe_eur": 1_000_000},
            {**_abierta(1), "importe_eur": None},
            {**_abierta(1, status="submitted"), "importe_eur": 500_000},
        ]
        carga = _carga(filas, [_miembro(1, "Ana")]).responsables[0]
        assert (carga.importe_en_preparacion_eur, carga.sin_importe) == (1_000_000, 1)

    def test_sin_accion_y_accion_vencida(self) -> None:
        filas = [
            _abierta(1, accion="  "),
            _abierta(1, vence="2026-10-08"),
            _abierta(1, vence="2026-10-09"),
        ]
        carga = _carga(filas, [_miembro(1, "Ana")]).responsables[0]
        assert carga.sin_proxima_accion == 1
        assert carga.acciones_vencidas == 1

    def test_un_responsable_que_ya_no_es_miembro_conserva_sus_oportunidades(self) -> None:
        carga = _carga([_abierta(9, nombre="Antigua")], [_miembro(1, "Ana")])
        assert ("Antigua", 1) in [(r.nombre, r.abiertas) for r in carga.responsables]
        assert carga.total_abiertas == 1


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
