"""Cuotas de la recuperación de contraseña (``_password_reset_rate_allowed``).

Qué claves consulta, con qué tope y qué pasa cuando el almacén falla. Pedir el
enlace y confirmarlo no comparten cubo.
"""

from __future__ import annotations

import asyncio
import hashlib
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from api.app import app
from api.routes.auth import comun as auth_mod

_REQUEST = "/api/v1/auth/password-reset/request"
_CONFIRM = "/api/v1/auth/password-reset/confirm"
_CUERPO_CONFIRM = {
    "token": "x" * 43,
    "password": "NuevaClave-2026-Segura",  # pragma: allowlist secret # gitleaks:allow
}
_IP = "203.0.113.7"
_EMAIL = "persona@example.com"
_CUBO_IP_REQUEST = f"password-reset:ip:{_IP}"
_CUBO_IP_CONFIRM = f"password-reset:confirm:ip:{_IP}"
_CUBO_SUJETO = "password-reset:subject:" + hashlib.sha256(_EMAIL.encode()).hexdigest()[:16]

#: Los argumentos con los que la ruta llama al limitador en cada paso.
_PEDIR: dict[str, Any] = {"email": _EMAIL}
_CONFIRMAR: dict[str, Any] = {"bucket": auth_mod._RESET_CONFIRM_BUCKET}


class _LimitadorEspia:
    """Limitador de pega: apunta cada consulta y deniega las claves agotadas."""

    def __init__(self, *agotadas: str) -> None:
        self.consultas: list[tuple[str, int, float]] = []
        self._agotadas = frozenset(agotadas)

    def check(self, key: str, *, max_calls: int = 120, window_seconds: float = 60.0) -> bool:
        self.consultas.append((key, max_calls, window_seconds))
        return key not in self._agotadas

    @property
    def claves(self) -> list[str]:
        return [clave for clave, _tope, _ventana in self.consultas]


def _permitido(limitador: object, *, email: str | None = None, **kwargs: Any) -> bool:
    """Llama al limitador de la ruta con una IP de cliente fija."""
    with (
        patch("api.middleware._trusted_client_ip", return_value=_IP),
        patch("services.rate_limiting.get_rate_limiter", return_value=limitador),
    ):
        return asyncio.run(auth_mod._password_reset_rate_allowed(MagicMock(), email, **kwargs))


@pytest.mark.parametrize(
    ("paso", "consultas"),
    [
        # Las claves acaban en `rate_limits` o en Redis: ahí va el hash del
        # correo, y la misma cuenta escrita de dos formas cae en el mismo cubo.
        (
            {"email": "  Persona@Example.COM "},
            [(_CUBO_IP_REQUEST, 5, 900), (_CUBO_SUJETO, 3, 3600)],
        ),
        (_CONFIRMAR, [(_CUBO_IP_CONFIRM, 5, 900)]),
    ],
    ids=["pedir", "confirmar"],
)
def test_cada_paso_consulta_sus_cubos(
    paso: dict[str, Any], consultas: list[tuple[str, int, float]]
):
    espia = _LimitadorEspia()
    assert _permitido(espia, **paso) is True
    assert espia.consultas == consultas


@pytest.mark.parametrize(
    ("agotado", "paso", "permitido"),
    [
        (_CUBO_IP_REQUEST, _PEDIR, False),
        (_CUBO_IP_REQUEST, _CONFIRMAR, True),
        (_CUBO_IP_CONFIRM, _CONFIRMAR, False),
        (_CUBO_IP_CONFIRM, _PEDIR, True),
        (_CUBO_SUJETO, _PEDIR, False),
    ],
)
def test_un_cubo_agotado_solo_deniega_su_paso(agotado: str, paso: dict[str, Any], permitido: bool):
    assert _permitido(_LimitadorEspia(agotado), **paso) is permitido


def test_con_la_ip_agotada_no_se_gasta_la_cuota_del_destinatario():
    espia = _LimitadorEspia(_CUBO_IP_REQUEST)
    _permitido(espia, **_PEDIR)
    assert espia.claves == [_CUBO_IP_REQUEST]


@pytest.mark.parametrize("paso", [_PEDIR, _CONFIRMAR], ids=["pedir", "confirmar"])
def test_si_el_limitador_o_su_almacen_fallan_se_deniega(paso: dict[str, Any]):
    from services.rate_limiting import DbRateLimiter

    roto = MagicMock()
    roto.check.side_effect = RuntimeError("redis y postgres caídos")
    assert _permitido(roto, **paso) is False
    # Y con el limitador real, cuando la tabla `rate_limits` no responde.
    with patch("db.rate_limits._connect", side_effect=RuntimeError("sin base de datos")):
        assert _permitido(DbRateLimiter(), **paso) is False


def test_por_http_cada_paso_consulta_su_cubo():
    espia = _LimitadorEspia()
    client = TestClient(app)
    with (
        patch("api.middleware._trusted_client_ip", return_value=_IP),
        patch("services.rate_limiting.get_rate_limiter", return_value=espia),
        patch("services.password_reset.process_password_reset_request"),
        patch("db.password_reset.reset_token_vigente", return_value=True),
        patch("db.password_reset.consume_reset_token", return_value=None),
    ):
        pedido = client.post(_REQUEST, json={"email": _EMAIL})
        tras_pedir = list(espia.claves)
        confirmacion = client.post(_CONFIRM, json=_CUERPO_CONFIRM)

    assert pedido.status_code == 202, pedido.text
    assert confirmacion.status_code == 400, confirmacion.text
    assert tras_pedir == [_CUBO_IP_REQUEST, _CUBO_SUJETO]
    assert espia.claves[len(tras_pedir) :] == [_CUBO_IP_CONFIRM]


@pytest.fixture()
def limitador_en_bd(monkeypatch: pytest.MonkeyPatch) -> None:
    """Fija el backend de BD: el singleton podría haber quedado en Redis en otro test."""
    from services.rate_limiting import DbRateLimiter

    monkeypatch.setattr("services.rate_limiting.get_rate_limiter", lambda: DbRateLimiter())


def test_el_sexto_intento_de_confirmar_en_la_ventana_responde_429(client, limitador_en_bd):
    # El token no existe, pero el intento cuenta: es lo que se limita.
    respuestas = [client.post(_CONFIRM, json=_CUERPO_CONFIRM) for _ in range(6)]

    assert [r.status_code for r in respuestas] == [400] * 5 + [429]
    assert respuestas[-1].headers["Retry-After"] == "900"


def test_pedir_el_enlace_no_gasta_los_intentos_de_confirmarlo(client, limitador_en_bd):
    from db.database import connect

    with patch("services.password_reset.process_password_reset_request") as aplazado:
        for i in range(6):
            pedido = client.post(_REQUEST, json={"email": f"persona{i}@example.com"})
            assert pedido.status_code == 202, pedido.text

    # Cinco por IP cada quince minutos, exista o no la cuenta: la sexta
    # responde igual y ya no emite nada.
    assert aplazado.call_count == 5
    # Confirmar va por su cubo: responde por el token (400), no por la cuota.
    confirmacion = client.post(_CONFIRM, json=_CUERPO_CONFIRM)
    assert confirmacion.status_code == 400, confirmacion.text

    with connect() as connection:
        claves = [fila[0] for fila in connection.execute("SELECT key FROM rate_limits").fetchall()]
    assert any(clave.startswith("password-reset:subject:") for clave in claves)
    assert not any("@" in clave for clave in claves)
