"""Lo que una API key no puede hacer sola.

Sin Postgres: la autenticación se sustituye con `dependency_overrides` y los
servicios con `monkeypatch`, así que se ejercita lo que aporta cada ruta.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import BackgroundTasks, HTTPException
from fastapi.testclient import TestClient

import api.auth as auth_mod
import api.routes.organizations as rutas
from api.app import app
from api.routes._exports_comun import _exigir_lectura_del_tablero
from api.routes.dual_auth import require_any_auth
from services.organizations import OrganizationPermissionError
from tests.usuarios import autenticado_como, principal_de_sesion

_TRASPASO = ("POST", "/api/v1/organizations/1/transfer-ownership", {"nuevo_owner_user_id": 9})


def _alta(rol: str) -> tuple[str, str, dict[str, Any]]:
    cuerpo = {"user_id": 9, "role": rol, "status": "active"}
    return ("PUT", "/api/v1/organizations/1/members/9", cuerpo)


def _sesion(antiguedad: timedelta) -> dict[str, Any]:
    return principal_de_sesion(
        5,
        scopes=["*"],
        authenticated_at=(datetime.now(UTC) - antiguedad).isoformat(),
        mfa_required=False,
    )


def _api_key(*scopes: str) -> dict[str, Any]:
    return {
        "user_id": 5,
        "api_key_id": 3,
        "is_admin": False,
        "auth_method": "api_key",
        "scopes": frozenset(scopes),
    }


#: Ni el comodín `*` sustituye a una sesión reciente.
_CLAVE_DE_TODO = _api_key("*", "organizations:manage", "pursuits:write")


def _pedir(principal: dict[str, Any], metodo: str, ruta: str, cuerpo: Any = None) -> Any:
    with autenticado_como(principal):
        return TestClient(app).request(metodo, ruta, json=cuerpo)


@pytest.fixture
def llamadas(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Sustituye los servicios y la auditoría; devuelve lo que se llegó a llamar."""
    hechas: list[str] = []

    def _upsert(*_args: Any, **_kwargs: object) -> Any:
        hechas.append("alta")
        raise OrganizationPermissionError("llegó al servicio")

    async def _sin_auditoria(*_a: object, **_k: object) -> None:
        return None

    monkeypatch.setattr(rutas, "transferir_propiedad", lambda **_: hechas.append("traspaso"))
    monkeypatch.setattr(rutas, "upsert_membership", _upsert)
    monkeypatch.setattr(rutas, "_auditar_organizacion", _sin_auditoria)
    return hechas


@pytest.mark.parametrize(
    "peticion",
    [
        pytest.param(_TRASPASO, id="traspaso"),
        # Un owner añadido no se puede degradar: sería una toma irrevocable.
        pytest.param(_alta("owner"), id="alta-de-owner"),
    ],
)
@pytest.mark.parametrize("credencial", ["api-key", "sesion-vieja"])
def test_la_propiedad_exige_sesion_reciente(
    llamadas: list[str], credencial: str, peticion: tuple[str, str, Any]
) -> None:
    principal = _CLAVE_DE_TODO if credencial == "api-key" else _sesion(timedelta(days=2))

    assert _pedir(principal, *peticion).status_code == 403
    assert llamadas == []


def test_una_sesion_reciente_si_traspasa(llamadas: list[str]) -> None:
    assert _pedir(_sesion(timedelta()), *_TRASPASO).status_code == 200
    assert llamadas == ["traspaso"]


def test_una_sesion_reciente_llega_al_servicio_al_asignar_un_owner(llamadas: list[str]) -> None:
    respuesta = _pedir(_sesion(timedelta()), *_alta("owner"))

    assert respuesta.status_code == 403
    assert respuesta.json()["detail"] == "llegó al servicio"
    assert llamadas == ["alta"]


def test_gestionar_miembros_que_no_son_owner_no_pide_sesion_reciente(llamadas: list[str]) -> None:
    assert _pedir(_CLAVE_DE_TODO, *_alta("admin")).json()["detail"] == "llegó al servicio"
    assert llamadas == ["alta"]


@pytest.mark.parametrize("ruta", ["crm", "download?recurso=pursuits&format=csv"])
def test_exports_read_no_basta_para_llevarse_el_tablero(ruta: str) -> None:
    respuesta = _pedir(_api_key("exports:read"), "GET", f"/api/v1/exports/{ruta}")

    assert respuesta.status_code == 403
    assert "pursuits:read" in respuesta.json()["detail"]


def test_leer_el_tablero_pide_pursuits_read_solo_a_la_api_key() -> None:
    _exigir_lectura_del_tablero(_api_key("exports:read", "pursuits:read"))
    _exigir_lectura_del_tablero(_api_key("*"))
    _exigir_lectura_del_tablero(principal_de_sesion(5))  # una sesión no lleva scopes

    with pytest.raises(HTTPException) as exc:
        _exigir_lectura_del_tablero(_api_key("exports:read", "data:read"))
    assert exc.value.status_code == 403


@pytest.mark.parametrize(
    ("scope", "dueno_admin", "es_admin"),
    [
        # Sin el scope `admin` la clave no administra, aunque su dueño sí pueda.
        pytest.param("feedback:write", True, False, id="scope-estrecho-de-un-admin"),
        pytest.param("admin", True, True, id="scope-admin-de-un-admin"),
        pytest.param("*", False, False, id="comodin-de-quien-no-es-admin"),
    ],
)
def test_la_ctx_de_una_api_key_lleva_el_rol_vigente_de_su_dueno(
    monkeypatch: pytest.MonkeyPatch, scope: str, dueno_admin: bool, es_admin: bool
) -> None:
    async def _validar(*_a: object, **_k: object) -> auth_mod.AuthContext:
        return auth_mod.AuthContext(
            key_hash="h",
            key_id=3,
            scopes=frozenset({scope}),
            user_id=7,
            owner={"email": "dueno@example.test", "display_name": "D", "is_admin": dueno_admin},
        )

    monkeypatch.setattr(auth_mod, "validate_api_key_credential", _validar)
    peticion: Any = SimpleNamespace(method="POST", url=SimpleNamespace(path="/api/v1/feedback"))
    ctx = asyncio.run(
        require_any_auth(
            request=peticion,
            api_key_raw="k",
            session=None,
            x_csrf_token=None,
            background_tasks=BackgroundTasks(),
        )
    )

    assert ctx["owner_is_admin"] is dueno_admin
    assert ctx["is_admin"] is es_admin
