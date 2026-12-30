"""Rutas /api/v1/radar/dismissals — triaje del Radar persistido por usuario."""

from __future__ import annotations

from typing import Any
from urllib.parse import quote

import pytest

from tests.claves import clave_de_prueba
from tests.recorridos import exigir, maquina

_RUTA = "/api/v1/radar/dismissals"


@pytest.fixture()
def ana(client) -> Any:
    """Una integración con la clave de un usuario real: el triaje es suyo."""
    return maquina(clave_de_prueba("ana", scopes="*"))


def _descartar(cliente: Any, id_externo: str) -> list[str]:
    return exigir(cliente.post(_RUTA, json={"id_externo": id_externo}), 201)["ids"]


def _descartadas(cliente: Any) -> list[str]:
    return exigir(cliente.get(_RUTA))["ids"]


def test_requires_auth(client):
    exigir(client.get(_RUTA), 401)


# Con barras: el DELETE recibe el id por la ruta y tiene que casar igual.
@pytest.mark.parametrize("id_externo", ["LIC-1", "PA-S 2026/000058"])
def test_dismiss_list_restore_roundtrip(ana, id_externo):
    assert _descartadas(ana) == []

    # Descartar dos veces no duplica: la PK es (user_id, id_externo).
    for _ in range(2):
        assert _descartar(ana, id_externo) == [id_externo]
    assert _descartadas(ana) == [id_externo]

    exigir(ana.delete(f"{_RUTA}/{quote(id_externo, safe='')}"), 204)
    assert _descartadas(ana) == []


def test_restore_inexistente_404(ana):
    exigir(ana.delete(f"{_RUTA}/NO-EXISTE"), 404)


def test_los_descartes_de_distintos_usuarios_no_se_mezclan(ana):
    luis = maquina(clave_de_prueba("luis", scopes="*"))
    _descartar(ana, "SOLO-ANA")

    assert _descartadas(luis) == []
    # Y tampoco puede deshacer el descarte de otra persona.
    exigir(luis.delete(f"{_RUTA}/SOLO-ANA"), 404)
    assert _descartadas(ana) == ["SOLO-ANA"]


def test_un_id_con_byte_nul_es_422_y_no_un_500(ana):
    """Postgres rechaza el NUL con un ``DataError``: lo sanea el DTO (``SafeStr``)."""
    exigir(ana.post(_RUTA, json={"id_externo": "EXP\u0000-1"}), 422)
