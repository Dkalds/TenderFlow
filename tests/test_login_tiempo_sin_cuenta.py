"""El login hace el mismo trabajo exista o no la cuenta: el tiempo no delata qué correos la tienen.

No se mide el tiempo (sería frágil en CI): se cuenta que cada rama llama una vez a
``PasswordHasher.verify``, con un hash de los parámetros de una cuenta recién creada, y que
todas hacen las mismas consultas.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any
from unittest.mock import patch

import pytest
from argon2 import PasswordHasher
from fastapi import HTTPException, Response
from starlette.requests import Request

from api.routes.auth import login as auth
from db.connection import _PgConnAdapter
from db.users import create_user
from shared.auth_core import hash_password, verify_password_against_dummy

_CORREO = "ana@example.com"
_CONTRASENA = "no-es-la-buena-1234"  # pragma: allowlist secret


def _parametros(pw_hash: str) -> tuple[str, str]:
    """Variante y coste de un hash argon2 (``$argon2id$v=19$m=…,t=…,p=…$sal$hash``)."""
    partes = pw_hash.split("$")
    return partes[1], partes[3]


@pytest.fixture
def hashes_verificados() -> Iterator[list[str]]:
    """Cada hash que pasa por ``PasswordHasher.verify``, en orden."""
    original = PasswordHasher.verify
    vistos: list[str] = []

    def _espia(self: PasswordHasher, pw_hash: str | bytes, password: str | bytes) -> Any:
        vistos.append(pw_hash if isinstance(pw_hash, str) else pw_hash.decode())
        return original(self, pw_hash, password)

    with patch.object(PasswordHasher, "verify", autospec=True, side_effect=_espia):
        yield vistos


def _login_con(usuario: dict[str, Any] | None) -> HTTPException:
    """Ejecuta el handler de login con la BD sustituida y devuelve el rechazo."""
    peticion = Request({"type": "http", "headers": [], "client": ("203.0.113.7", 4321)})
    with (
        patch.object(auth, "get_user_by_email", return_value=usuario),
        patch.object(auth, "log_event"),
        patch("db.rate_limits.is_login_locked_out", return_value=(False, 0)),
        patch("db.rate_limits.fallos_recientes", return_value=(0, 3600.0)),
        patch("db.rate_limits.record_failed_login"),
        pytest.raises(HTTPException) as rechazo,
    ):
        asyncio.run(
            auth.login(auth.LoginRequest(email=_CORREO, password=_CONTRASENA), Response(), peticion)
        )
    return rechazo.value


def test_el_hash_ficticio_tiene_el_kdf_y_el_coste_de_una_cuenta_nueva(hashes_verificados):
    assert verify_password_against_dummy("cualquiera") is False
    assert len(hashes_verificados) == 1
    assert _parametros(hashes_verificados[0]) == _parametros(hash_password("otra"))


@pytest.mark.parametrize(
    "usuario",
    [
        pytest.param(None, id="sin-cuenta"),
        pytest.param({"id": 7, "email": _CORREO, "password_hash": None}, id="solo-oauth"),
        pytest.param({"id": 7, "email": _CORREO, "password_hash": ""}, id="hash-vacio"),
    ],
)
def test_sin_hash_el_login_pasa_igual_por_el_kdf(usuario, hashes_verificados):
    rechazo = _login_con(usuario)

    assert rechazo.status_code == 401
    assert rechazo.detail == "Invalid credentials"
    assert len(hashes_verificados) == 1
    assert _parametros(hashes_verificados[0]) == _parametros(hash_password("otra"))


def test_con_cuenta_y_contrasena_mala_se_verifica_una_sola_vez(hashes_verificados):
    """La rama de control: con hash real, una verificación (la suya), no dos."""
    real = hash_password("la-buena-de-verdad-1234")
    rechazo = _login_con({"id": 7, "email": _CORREO, "password_hash": real})

    assert rechazo.status_code == 401
    assert hashes_verificados == [real]


@pytest.mark.parametrize("en_pausa", [False, True], ids=["sin-pausa", "en-pausa"])
def test_el_login_hace_las_mismas_consultas_haya_o_no_cuenta(
    client, kdf_barato, monkeypatch, en_pausa
):
    """Contra Postgres, y también con el correo escrito con otra capitalización."""
    if en_pausa:
        monkeypatch.setattr(auth, "_pausa_por_cuenta", lambda *_: 60.0)
    create_user(email=_CORREO, password_hash=hash_password("la-buena-de-verdad-1234"))
    # La auditoría de una contraseña mala sale con la respuesta ya en camino.
    monkeypatch.setattr(auth, "_auditar_fallo_despues", lambda _user_id: None)
    ejecutar = _PgConnAdapter.execute
    vistas: list[str] = []

    def _espia(self: _PgConnAdapter, sql: str, params: Any = None) -> _PgConnAdapter:
        vistas.append(sql)
        return ejecutar(self, sql, params)

    monkeypatch.setattr(_PgConnAdapter, "execute", _espia)

    def _sentencias(correo: str) -> list[str]:
        vistas.clear()
        rechazo = client.post("/api/v1/auth/login", json={"email": correo, "password": _CONTRASENA})
        assert rechazo.status_code == (429 if en_pausa else 401)
        return list(vistas)

    sin_cuenta = _sentencias("nadie@example.com")

    assert any("FROM sessions" in sql for sql in sin_cuenta) is en_pausa
    assert _sentencias(_CORREO) == sin_cuenta
    assert _sentencias("Ana@example.com") == sin_cuenta
