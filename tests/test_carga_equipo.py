"""Carga del equipo: quién tiene qué abierto y qué de eso pide atención.

Una oferta presentada espera un resultado, no trabajo de oferta: contarla como «sin
próxima acción» acusaría a quien ya hizo su parte.
"""

from __future__ import annotations

from datetime import date
from typing import Any

from services.carga_equipo import CargaEquipo, CargaResponsable, construir_carga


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
    return construir_carga(7, filas, miembros, hoy=date(2026, 10, 9))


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
