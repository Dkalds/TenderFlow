"""La pausa por cuenta del login no alcanza a la red desde la que esa cuenta ya entró.

Contra Postgres y con la ruta real. La forma de la pausa y el orden de los topes se
prueban sin BD en ``tests/test_unit_login_cuenta_y_bulkhead.py``.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from api.app import app
from api.routes.auth import login as auth
from db.rate_limits import record_failed_login
from db.sessions import create_session, purge_expired_sessions, revoke_all_sessions
from db.users import create_user
from shared.auth_core import hash_password

_CORREO = "ana@example.com"
_BUENA = "La-Buena-2026"  # pragma: allowlist secret # gitleaks:allow
_MALA = "no-es-la-buena-1234"  # pragma: allowlist secret
_SU_IP = "192.0.2.10"
_OTRA_IP = "203.0.113.7"


@pytest.fixture
def ana(client, kdf_barato) -> int:
    """La cuenta de Ana, en pausa por fallos que no salieron de su red."""
    user_id = create_user(email=_CORREO, password_hash=hash_password(_BUENA))
    for _ in range(auth._LOGIN_CUENTA_UMBRAL + 5):
        record_failed_login(
            auth._login_account_key(_CORREO),
            bucket=auth._LOGIN_CUENTA_BUCKET,
            window_seconds=auth._LOGIN_CUENTA_VENTANA_S,
        )
    return user_id


def _login(ip: str, clave: str, correo: str = _CORREO) -> int:
    quien = TestClient(app, client=(ip, 50000))
    return quien.post("/api/v1/auth/login", json={"email": correo, "password": clave}).status_code


@pytest.mark.parametrize(
    ("de_antes", "ahora"),
    [
        (_SU_IP, _SU_IP),
        # Una IPv6 cambia dentro de su /64; el tope por IP la cuenta igual.
        ("2001:db8:1:2::1", "2001:db8:1:2:abcd:ef01:2345:6789"),
    ],
    ids=["ipv4", "mismo-64"],
)
def test_el_titular_entra_desde_su_red_y_los_demas_siguen_en_pausa(ana, de_antes, ahora):
    create_session(ana, ip=de_antes)

    assert _login(_OTRA_IP, _BUENA) == 429
    assert _login("2001:db8:1:3::1", _BUENA) == 429
    assert _login(ahora, _BUENA) == 200


def test_haber_cerrado_la_sesion_no_quita_que_entrara_desde_ahi(ana):
    create_session(ana, ip=_SU_IP)
    revoke_all_sessions(ana)
    purge_expired_sessions()

    assert _login(_SU_IP, _BUENA) == 200


def test_quien_comparte_la_red_del_titular_tiene_los_mismos_cinco_intentos(ana):
    create_session(ana, ip=_SU_IP)

    intentos = [_login(_SU_IP, _MALA) for _ in range(auth._LOGIN_MAX_FALLOS + 2)]

    assert intentos == [401] * auth._LOGIN_MAX_FALLOS + [429, 429]
    assert _login(_SU_IP, _BUENA) == 429


def test_la_sesion_de_otra_cuenta_no_quita_la_pausa(ana):
    otra = create_user(email="otra@example.com", password_hash=hash_password(_BUENA))
    create_session(otra, ip=_OTRA_IP)
    # Sin IP conocida (`unknown` no se guarda) tampoco hay red que reconocer.
    create_session(ana, ip=None)

    assert _login(_OTRA_IP, _BUENA) == 429
    assert _login("unknown", _BUENA) == 429


def test_escribir_el_correo_con_otra_capitalizacion_no_cambia_nada(ana):
    create_session(ana, ip=_SU_IP)

    assert _login(_OTRA_IP, _BUENA, "Ana@example.com") == 429
    assert _login(_SU_IP, _BUENA, "Ana@example.com") == 200
