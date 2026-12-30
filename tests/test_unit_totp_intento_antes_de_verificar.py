"""El intento de segundo factor se apunta ANTES de verificar el código.

Con «mirar el bloqueo, verificar, apuntar el fallo», N peticiones en paralelo
pasaban el control antes de que se apuntara ninguna y ``MFA_MAX_FAILURES`` no
limitaba nada. Es el mismo arreglo que el login
(``tests/test_unit_login_cuenta_y_bulkhead.py``), en las cuatro rutas.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Coroutine
from typing import Any
from unittest.mock import patch

import pytest
from fastapi import HTTPException, Response

from api.routes.auth import totp as auth
from db.totp import use_totp_code

_MAX = auth.settings.MFA_MAX_FAILURES
_CODIGO = auth.TotpCodeRequest(code="123456")
_USUARIO = {"user_id": 7, "session_token": "t", "mfa_required": False}

#: ruta → (llamada, ¿el secreto ya está confirmado?)
_RUTAS: dict[str, tuple[Callable[[], Coroutine[Any, Any, Any]], bool]] = {
    "confirm": (lambda: auth.confirm_totp(_CODIGO, Response(), dict(_USUARIO)), False),
    "verify": (lambda: auth.verify_totp_login(_CODIGO, dict(_USUARIO)), True),
    "recovery-codes": (
        lambda: auth.regenerate_recovery_codes(_CODIGO, Response(), dict(_USUARIO)),
        True,
    ),
    "delete": (lambda: auth.remove_totp(_CODIGO, dict(_USUARIO)), True),
}


def _ejecutar(ruta: str, *bloqueos: bool) -> tuple[int, list[Any]]:
    """Estado de la respuesta y, en orden, los topes consultados, ``record`` y ``verify``."""
    llamada, confirmado = _RUTAS[ruta]
    secreto = {"secret": "JBSWY3DPEHPK3PXP", "confirmed": confirmado}  # pragma: allowlist secret
    eventos: list[Any] = []
    pendientes = iter(bloqueos)

    def bloqueado(user_id: int, *, max_attempts: int, **_: object) -> tuple[bool, float]:
        eventos.append(max_attempts)
        return next(pendientes), 10.0

    def espia(nombre: str, valor: Any) -> Callable[..., Any]:
        return lambda *_, **__: (eventos.append(nombre), valor)[1]

    with (
        patch("db.rate_limits.is_mfa_locked_out", bloqueado),
        patch("db.rate_limits.record_failed_mfa", espia("record", 1)),
        patch("db.rate_limits.clear_mfa_attempts", espia("clear", None)),
        patch("db.totp.get_totp_secret", return_value=secreto),
        patch("db.totp.use_totp_code", espia("verify", False)),
        patch("db.totp.use_recovery_code", return_value=False),
        pytest.raises(HTTPException) as exc,
    ):
        asyncio.run(llamada())
    return exc.value.status_code, eventos


@pytest.mark.parametrize("ruta", sorted(_RUTAS))
def test_el_intento_mfa_se_apunta_antes_de_verificar(ruta: str) -> None:
    estado, eventos = _ejecutar(ruta, False, False)

    assert estado in {400, 401}
    # Control previo (tope) y control tras apuntar (tope + 1: deja pasar los mismos).
    assert eventos == [_MAX, "record", _MAX + 1, "verify"]


@pytest.mark.parametrize("ruta", sorted(_RUTAS))
def test_en_paralelo_quien_ve_el_tope_tras_apuntar_no_verifica(ruta: str) -> None:
    estado, eventos = _ejecutar(ruta, False, True)

    assert estado == 429
    assert "verify" not in eventos


def test_un_codigo_totp_con_digitos_no_ascii_es_incorrecto_y_no_un_error() -> None:
    """Los dígitos arábigo-índicos son ``isdecimal`` y hacían lanzar a ``compare_digest``."""
    codigo = "".join(map(chr, range(0x661, 0x667)))
    assert codigo.isdecimal() and len(codigo) == 6

    assert use_totp_code(1, "JBSWY3DPEHPK3PXP", codigo) is False
