"""El 403 de «vuelve a entrar» se distingue de un 403 de permiso.

El primero tiene arreglo (cerrar sesión y volver a entrar) y el segundo no: la
consola los separa por el ``type``, no por el texto del ``detail``.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from api.errors import TIPO_REAUTENTICACION, ReautenticacionRequerida, register_exception_handlers
from api.routes.dual_auth import require_recent_session
from config import settings


def _responder(error: HTTPException) -> Any:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/sensible")
    def sensible() -> None:
        raise error

    return TestClient(app).get("/sensible")


def test_el_403_de_reautenticacion_lleva_su_propio_tipo() -> None:
    detalle = "Reauthenticate before performing this sensitive operation."
    resp = _responder(ReautenticacionRequerida(detalle))

    assert resp.status_code == 403
    assert resp.headers["content-type"].startswith("application/problem+json")
    assert (resp.json()["type"], resp.json()["detail"]) == (TIPO_REAUTENTICACION, detalle)


def test_un_403_de_permiso_sigue_siendo_forbidden() -> None:
    resp = _responder(HTTPException(status_code=403, detail="Admin required."))
    assert resp.json()["type"].endswith("/forbidden")


def _comprobar(metodo: str = "session", **hace_segundos: int) -> bool:
    """Pasa por ``require_recent_session`` un principal con esas marcas de tiempo."""
    ctx: dict[str, Any] = {
        "auth_method": metodo,
        "mfa_required": "mfa_verified_at" in hace_segundos,
    }
    for campo, segundos in hace_segundos.items():
        ctx[campo] = (datetime.now(UTC) - timedelta(seconds=segundos)).isoformat()
    return asyncio.run(require_recent_session()(ctx)) is ctx


@pytest.mark.parametrize(
    "marcas",
    [
        pytest.param({"authenticated_at": 901}, id="sesion"),
        # Volver a entrar vuelve a pedir el código: el arreglo es el mismo.
        pytest.param({"authenticated_at": 10, "mfa_verified_at": 901}, id="segundo_factor"),
    ],
)
def test_lo_antiguo_pide_reautenticarse(
    monkeypatch: pytest.MonkeyPatch, marcas: dict[str, int]
) -> None:
    monkeypatch.setattr(settings, "SENSITIVE_ACTION_MAX_AGE_SECONDS", 900)
    monkeypatch.setattr(settings, "MFA_STEP_UP_MAX_AGE_SECONDS", 900)

    with pytest.raises(ReautenticacionRequerida) as exc:
        _comprobar(**marcas)
    assert exc.value.status_code == 403


def test_una_clave_de_api_no_se_arregla_reautenticando() -> None:
    """No hay sesión que renovar: es un 403 de permiso."""
    with pytest.raises(HTTPException) as exc:
        _comprobar("api_key")
    assert exc.value.status_code == 403
    assert not isinstance(exc.value, ReautenticacionRequerida)


def test_sesion_reciente_pasa() -> None:
    assert _comprobar(authenticated_at=5)
