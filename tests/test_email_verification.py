"""Servicio del alta cerrada con verificación de correo (``services/email_verification.py``).

Los recorridos por la API viven en ``tests/test_auth_alta_cerrada.py``; aquí, lo
que ese recorrido no deja ver: qué se guarda del token, cuánto vive, qué correo
sale en cada rama del alta y que la tarea en segundo plano nunca lanza.
"""

from __future__ import annotations

import hashlib
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from types import ModuleType
from unittest.mock import MagicMock, patch
from urllib.parse import quote

import pytest

import services.email_verification as ev
from db.email_verification import consume_verification_token
from shared.auth_core import verify_password

_ORIGEN = "https://app.example"
_CORREO = "ana@empresa.example"
_CLAVE = "AltaCerrada2026"  # pragma: allowlist secret # gitleaks:allow


def _sha256(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


@pytest.fixture()
def buzon() -> Iterator[MagicMock]:
    """Origen del frontend conocido y un envío falso que siempre sale."""
    envio = MagicMock(return_value=True)
    with (
        patch.object(ev, "url_absoluta", side_effect=lambda path: f"{_ORIGEN}{path}"),
        patch.object(ev, "enviar_email_transaccional", new=envio),
    ):
        yield envio


@pytest.fixture()
def alta() -> Iterator[dict[str, MagicMock]]:
    """``process_registration`` con la persistencia y los envíos doblados."""
    with (
        patch.object(ev, "register_unverified") as registrar,
        patch.object(ev, "log_event") as auditar,
        patch.object(ev, "create_reset_token_for_user", return_value=True) as crear_reset,
        patch.object(ev, "send_verification_email") as verificar,
        patch.object(ev, "send_existing_account_email") as ya_tienes,
    ):
        yield {
            "registrar": registrar,
            "auditar": auditar,
            "crear_reset": crear_reset,
            "verificar": verificar,
            "ya_tienes": ya_tienes,
        }


def test_el_token_es_unico_caduca_a_las_24_horas_y_se_guarda_como_su_sha256() -> None:
    antes = datetime.now(UTC)
    raw, digest, expires_at = ev.issue_verification_token()

    assert digest == _sha256(raw)
    assert len(raw) >= 43  # 32 bytes en base64url
    assert raw != ev.issue_verification_token()[0]
    caducidad = datetime.fromisoformat(expires_at)
    assert caducidad.tzinfo is not None
    esperado = antes + timedelta(hours=ev.VERIFICACION_TTL_HORAS)
    assert esperado <= caducidad <= esperado + timedelta(seconds=5)


def test_el_correo_de_activacion_lleva_el_token_en_el_fragmento(buzon: MagicMock) -> None:
    token = "a+b/c=d"  # caracteres que hay que escapar en una URL

    assert ev.send_verification_email(_CORREO, token) is True

    kwargs = buzon.call_args.kwargs
    assert f"{_ORIGEN}/verificar-correo#token={quote(token)}" in kwargs["texto"]
    assert "?token=" not in kwargs["texto"]
    assert "elige la contraseña" in kwargs["texto"]
    assert "elige la contraseña" in kwargs["html"]


def test_sin_origen_del_frontend_no_se_envia_correo_de_activacion(buzon: MagicMock) -> None:
    with patch.object(ev, "url_absoluta", return_value=None):
        assert ev.send_verification_email(_CORREO, "tok") is False
    buzon.assert_not_called()


def test_el_correo_ya_tienes_cuenta_enlaza_al_restablecimiento(buzon: MagicMock) -> None:
    ev.send_existing_account_email(_CORREO, "reset-tok")

    kwargs = buzon.call_args.kwargs
    assert kwargs["subject"] == "Ya tienes una cuenta en TenderFlow"
    assert f"{_ORIGEN}/restablecer-contrasena#token=reset-tok" in kwargs["texto"]


def test_el_log_del_envio_no_lleva_ni_el_token_ni_el_correo(buzon: MagicMock) -> None:
    token = "token-secreto-de-prueba"
    with patch.object(ev, "log") as log:
        ev.send_verification_email(_CORREO, token)

    volcado = repr(log.mock_calls)
    assert token not in volcado
    assert _CORREO not in volcado
    assert "empresa.example" in volcado


def test_un_envio_fallido_se_registra_como_aviso(buzon: MagicMock) -> None:
    buzon.return_value = False
    with patch.object(ev, "log") as log:
        assert ev.send_verification_email(_CORREO, "tok") is False

    log.warning.assert_called_once()
    log.info.assert_not_called()


@pytest.mark.parametrize("estado", ["created", "replaced"])
def test_alta_sin_verificar_manda_el_token_cuyo_hash_se_guardo(
    alta: dict[str, MagicMock], estado: str
) -> None:
    alta["registrar"].return_value = (estado, 7)

    ev.process_registration(_CORREO, _CLAVE, "Ana")

    guardado = alta["registrar"].call_args.kwargs
    alta["verificar"].assert_called_once()
    correo, raw = alta["verificar"].call_args.args
    assert correo == _CORREO
    assert _sha256(raw) == guardado["token_hash"]
    assert guardado["password_hash"] != _CLAVE
    assert verify_password(_CLAVE, guardado["password_hash"])
    alta["ya_tienes"].assert_not_called()
    alta["crear_reset"].assert_not_called()
    assert _CORREO not in repr(alta["auditar"].call_args)


def test_alta_sobre_cuenta_verificada_manda_reset_de_30_minutos(
    alta: dict[str, MagicMock],
) -> None:
    alta["registrar"].return_value = ("verified", 7)
    antes = datetime.now(UTC)

    ev.process_registration(_CORREO, _CLAVE, None)

    user_id, guardado, expires_at = alta["crear_reset"].call_args.args
    correo, raw = alta["ya_tienes"].call_args.args
    assert (user_id, correo) == (7, _CORREO)
    assert _sha256(raw) == guardado
    assert datetime.fromisoformat(expires_at) <= antes + timedelta(minutes=30, seconds=5)
    alta["verificar"].assert_not_called()


def test_sin_token_de_reset_no_sale_el_correo_ya_tienes_cuenta(
    alta: dict[str, MagicMock],
) -> None:
    alta["registrar"].return_value = ("verified", 7)
    alta["crear_reset"].return_value = False

    ev.process_registration(_CORREO, _CLAVE, None)

    alta["ya_tienes"].assert_not_called()


def test_alta_sobre_cuenta_desactivada_no_manda_nada_y_audita_fallo(
    alta: dict[str, MagicMock],
) -> None:
    alta["registrar"].return_value = ("deactivated", 7)

    ev.process_registration(_CORREO, _CLAVE, None)

    alta["verificar"].assert_not_called()
    alta["ya_tienes"].assert_not_called()
    auditoria = alta["auditar"].call_args.kwargs
    assert auditoria["outcome"] == "failure"
    assert auditoria["detail"] == {"estado": "deactivated"}


def test_un_fallo_de_la_bd_no_escapa_de_la_tarea(alta: dict[str, MagicMock]) -> None:
    alta["registrar"].side_effect = RuntimeError("bd caída")

    ev.process_registration(_CORREO, _CLAVE, None)  # no lanza

    alta["verificar"].assert_not_called()


def _token_del_alta(buzon: MagicMock) -> str:
    """Hace el alta y devuelve el token bruto que llegó por correo."""
    ev.process_registration(_CORREO, _CLAVE, None)
    texto: str = buzon.call_args.kwargs["texto"]
    return texto.split("#token=", 1)[1].split()[0]


def test_la_bd_guarda_el_hash_y_el_enlace_vale_una_vez(db: ModuleType, buzon: MagicMock) -> None:
    digest = _sha256(_token_del_alta(buzon))

    with db.connect_read() as c:
        guardados = c.execute("SELECT token_hash FROM email_verification_tokens").fetchall()
    assert [f[0] for f in guardados] == [digest]

    assert consume_verification_token(digest, "hash-elegido") is not None
    assert consume_verification_token(digest, "hash-de-otro") is None


def test_un_enlace_caducado_no_verifica_la_cuenta(db: ModuleType, buzon: MagicMock) -> None:
    raw = _token_del_alta(buzon)
    with db.connect() as c:
        c.execute("UPDATE email_verification_tokens SET expires_at = NOW() - interval '1 minute'")

    assert consume_verification_token(ev.token_hash(raw), "hash-elegido") is None
    with db.connect_read() as c:
        assert c.execute("SELECT email_verified_at FROM users").fetchone()[0] is None
