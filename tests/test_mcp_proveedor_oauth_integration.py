"""Proveedor OAuth del MCP contra Postgres: ``AlmacenOAuthPostgres`` y las reglas reales.

Lo que ``tests/test_mcp_proveedor_oauth.py`` fija con dobles se comprueba aquí con lo de
verdad, salvo Google: el almacén, ``users``, ``access_grants`` como allowlist (con la mitad
estática en «no», como en producción) y ``audit_log``.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from unittest.mock import patch

import pytest

from db.access_grants import revoke_access
from db.connection import connect_read
from db.mcp_oauth import hash_token
from db.users import deactivate_user, set_admin
from mcp_server.auth.proveedor import AlmacenOAuthPostgres, ProveedorTenderFlow
from tests.concesiones import conceder
from tests.mcp_comun import ESTADO, Flujo, GoogleFalso, registrar
from tests.usuarios import crear_usuario

pytestmark = pytest.mark.anyio


@pytest.fixture()
def admin(tmp_db: object) -> Iterator[int]:
    user_id = crear_usuario("ana@empresa.example")
    set_admin(user_id, True, granted_by="panel")
    crear_usuario("luis@empresa.example")
    for email in ("ana@empresa.example", "luis@empresa.example"):
        conceder("email", email)
    with patch("services.access_grants.oauth_email_allowed", return_value=False):
        yield user_id


def _proveedor() -> ProveedorTenderFlow:
    google = GoogleFalso(ana="Ana@Empresa.example", luis="luis@empresa.example")
    return ProveedorTenderFlow(AlmacenOAuthPostgres(), google)


@pytest.fixture()
async def flujo(admin: int) -> Flujo:
    proveedor = _proveedor()
    return Flujo(proveedor, await registrar(proveedor))


def _auditoria() -> list[tuple[str, int | None, str]]:
    with connect_read() as c:
        filas = c.execute(
            "SELECT action, user_id, detail FROM audit_log WHERE action LIKE 'mcp.%%' ORDER BY id"
        ).fetchall()
    return [(f[0], f[1], f[2]) for f in filas]


async def test_flujo_completo_y_reutilizacion_contra_postgres(flujo: Flujo, admin: int) -> None:
    assert await flujo.login("g-luis") == {"error": "access_denied", "state": ESTADO}

    t = await flujo.tokens()
    access = await flujo.acceso(t)
    assert access is not None and access.subject == str(admin)

    rotado = await flujo.rotar(t)
    assert await flujo.acceso(rotado) is not None

    # Reutilizar el refresh viejo revoca la familia entera en Postgres.
    assert await flujo.refresco(t) is None
    assert await flujo.acceso(rotado) is None
    assert await flujo.refresco(rotado) is None

    auditoria = _auditoria()
    assert [a for a, _, _ in auditoria] == [
        "mcp.login_denegado",
        "mcp.login_ok",
        "mcp.token_emitido",
        "mcp.token_rotado",
        "mcp.refresh_reutilizado",
        # `revoked_at` no distingue «consumido» de «revocado con su familia»:
        # presentar el rotado se audita igual.
        "mcp.refresh_reutilizado",
    ]
    vista = json.dumps(auditoria)
    for secreto in (t.access_token, t.refresh_token, rotado.access_token, rotado.refresh_token):
        assert secreto not in vista
        assert hash_token(secreto) not in vista
    denegado = json.loads(auditoria[0][2])
    assert denegado["motivo"] == "no_admin" and denegado["email"] == "luis@empresa.example"
    assert {uid for _, uid, _ in auditoria[1:]} == {admin}


def _retirar_concesion(_user_id: int) -> None:
    with connect_read() as c:
        (grant_id,) = c.execute(
            "SELECT id FROM access_grants WHERE value = 'ana@empresa.example'"
        ).fetchone()
    revoke_access(grant_id)


@pytest.mark.parametrize(
    "perder",
    [lambda user_id: set_admin(user_id, False), deactivate_user, _retirar_concesion],
    ids=["is_admin", "desactivado", "concesion"],
)
async def test_el_access_cae_al_perder_el_acceso(
    flujo: Flujo, admin: int, perder: Callable[[int], object]
) -> None:
    t = await flujo.tokens()
    assert await flujo.acceso(t) is not None
    perder(admin)
    # Proveedor nuevo: sin la caché de 60 s del anterior.
    assert await _proveedor().load_access_token(t.access_token) is None
