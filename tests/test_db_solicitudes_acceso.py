"""``db/solicitudes_acceso.py``: CRUD de la cola de solicitudes."""

from __future__ import annotations

import pytest

from db.solicitudes_acceso import (
    actualizar_estado,
    contar_pendientes,
    crear_solicitud,
    listar_solicitudes,
)


def _crear(email: str, **extra: str) -> int:
    return crear_solicitud(
        email=email, **{"empresa": None, "mensaje": None, "origen": None} | extra
    )


def test_una_solicitud_nueva_nace_pendiente(api_db):
    solicitud_id = _crear("ana@empresa.example", empresa="Empresa SL", origen="landing")

    (fila,) = listar_solicitudes()
    assert fila["id"] == solicitud_id
    assert fila["estado"] == "pendiente"
    assert fila["empresa"] == "Empresa SL"
    assert fila["origen"] == "landing"


def test_atender_una_la_saca_de_las_pendientes(api_db):
    atendida, pendiente = _crear("a@e.example"), _crear("b@e.example")
    assert contar_pendientes() == 2

    actualizar_estado(atendida, "atendida")

    assert contar_pendientes() == 1
    assert [f["id"] for f in listar_solicitudes(estado="atendida")] == [atendida]
    assert [f["id"] for f in listar_solicitudes(estado="pendiente")] == [pendiente]


def test_actualizar_una_solicitud_inexistente_devuelve_false(api_db):
    assert actualizar_estado(999_999, "atendida") is False


def test_un_estado_fuera_del_conjunto_no_llega_a_la_consulta(api_db):
    """El CHECK de la tabla lo rechazaría igual; esto falla antes y más claro."""
    with pytest.raises(ValueError, match="estado no válido"):
        actualizar_estado(_crear("ana@empresa.example"), "aprobada")
