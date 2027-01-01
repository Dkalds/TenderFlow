"""Límites de rutas pesadas, cabeceras en los cortocircuitos y ``ValueError`` sin filtrar.

Se monta el stack sobre apps efímeras, con el rate limiter sustituido. El orden de las
capas y las cabeceras de un 429 están en ``tests/test_unit_middleware_asgi.py``.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from starlette.applications import Starlette
from starlette.testclient import TestClient

from api.app import app as app_real
from api.app import register_middlewares
from api.errors import register_exception_handlers
from api.middleware import RateLimitMiddleware, _CierreSinCuerpoMiddleware, _regla_pesada

_ORIGIN = "https://app.example.test"


@pytest.fixture
def limiter(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    doble = MagicMock()
    doble.check.return_value = True
    monkeypatch.setattr("api.middleware.get_rate_limiter", lambda: doble)
    return doble


@pytest.mark.parametrize(
    ("path", "tope"),
    [
        ("/api/v1/licitaciones/ABC-123/resumen", 10),
        # id_externo usa el conversor ``:path`` y admite '/' ("PA-S 2026/000058").
        ("/api/v1/licitaciones/PA-S%202026/58/resumen", 10),
        ("/api/v1/models/relevancia/activate/7", 10),
        ("/api/v1/exports/download", 10),
        ("/api/v1/licitaciones", 120),
    ],
)
def test_tope_que_aplica_el_middleware(limiter: MagicMock, path: str, tope: int) -> None:
    # Sin rutas: el middleware corre antes del routing y el 404 da igual.
    app = Starlette(routes=[])
    app.add_middleware(RateLimitMiddleware)
    TestClient(app).get(path)

    limiter.check.assert_called_once()
    assert limiter.check.call_args.kwargs["max_calls"] == tope


@pytest.mark.parametrize(
    ("path", "regla"),
    [
        # Gana el límite más restrictivo.
        ("/api/v1/exports/download", ("/api/v1/exports/download", 10)),
        ("/api/v1/exports", ("/api/v1/exports", 20)),
        # Las rutas vecinas no heredan el límite bajo.
        ("/api/v1/licitaciones/ABC-123", None),
        ("/api/v1/licitaciones/ABC-123/eventos", None),
        ("/api/v1/models/relevancia", None),
        ("/api/v1/models/relevancia/versions", None),
        ("/api/v1/exports/42", None),
        ("/api/v1/exports/calendario.ics", None),
    ],
)
def test_regla_pesada(path: str, regla: tuple[str, int] | None) -> None:
    assert _regla_pesada(path) == regla


def test_cors_envuelve_a_todo_lo_que_responde_en_la_app_real() -> None:
    """Lo que se añada después de ``register_middlewares`` la envolvería.

    Por fuera solo está la capa que cierra la conexión, que no responde nada.
    """
    capas = [m.cls for m in app_real.user_middleware[:2]]
    assert capas == [_CierreSinCuerpoMiddleware, CORSMiddleware]


def test_413_lleva_cabeceras_cors_y_de_seguridad(limiter: MagicMock) -> None:
    app = FastAPI()
    register_middlewares(app, cors_origins=[_ORIGIN])
    resp = TestClient(app).post(
        "/api/v1/probe",
        content=b"x" * (2 * 1024 * 1024),
        headers={"Origin": _ORIGIN, "Content-Type": "application/json"},
    )

    assert resp.status_code == 413
    assert resp.headers["access-control-allow-origin"] == _ORIGIN
    for cabecera in (
        "x-content-type-options",
        "x-frame-options",
        "referrer-policy",
        "content-security-policy",
    ):
        assert cabecera in resp.headers


def test_un_value_error_es_un_400_que_no_filtra_su_mensaje() -> None:
    app = FastAPI()
    register_exception_handlers(app)

    @app.get("/boom")
    async def _boom() -> None:
        raise ValueError("Host resuelve a una dirección no global: 10.0.0.7")

    resp = TestClient(app, raise_server_exceptions=False).get("/boom")

    assert resp.status_code == 400
    cuerpo = resp.json()
    assert (cuerpo["status"], cuerpo["title"]) == (400, "Bad Request")
    assert cuerpo["detail"] == "La solicitud contiene un valor inválido."
    assert "10.0.0.7" not in resp.text
    assert "no global" not in resp.text
