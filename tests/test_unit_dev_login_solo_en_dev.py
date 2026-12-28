"""``POST /auth/dev-login`` solo existe con ``ENV=dev``.

Abre sesión como el usuario 1 sin credenciales: en cualquier otro entorno sería
una puerta trasera. La ruta se registra al importar el módulo según
``settings.ENV``, así que se ejecuta de nuevo con cada ``ENV``, en un módulo
aparte: ni ``sys.modules`` ni el ``app`` que comparte la suite se tocan.
"""

from __future__ import annotations

import importlib.util

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

import api.routes.auth.dev_login as original
from config import settings


# «dev» es el control: sin él, el resto pasaría también si la ruta cambiara de sitio.
@pytest.mark.parametrize(
    ("env", "rutas"),
    [("prod", []), ("staging", []), ("dev", [("/dev-login", {"POST"})])],
)
def test_dev_login_solo_se_registra_en_dev(
    monkeypatch: pytest.MonkeyPatch, env: str, rutas: list[tuple[str, set[str]]]
) -> None:
    monkeypatch.setattr(settings, "ENV", env)
    spec = importlib.util.spec_from_file_location(f"_dev_login_{env}", original.__file__)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)

    assert [(r.path, r.methods) for r in modulo.router.routes] == rutas
    if not rutas:
        app = FastAPI()
        app.include_router(modulo.router, prefix="/api/v1/auth")
        assert TestClient(app).post("/api/v1/auth/dev-login").status_code in (404, 405)
