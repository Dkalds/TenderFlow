"""Quién entra con una API key, y qué respuesta recibe quien no: ``api/auth.py`` sin BD."""

from __future__ import annotations

import asyncio
import dataclasses
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException
from fastapi.testclient import TestClient
from starlette.requests import Request

import api.auth as auth
from config import settings
from shared.tenant_context import organizacion_de_la_credencial

_CLAVE = "clave-de-prueba"
_PASADO = "2000-01-01T00:00:00+00:00"
_FUTURO = "2999-01-01T00:00:00+00:00"
_DUENO = {"id": 7, "email": "ana@empresa.es", "display_name": "Ana", "is_admin": False}
_RUTA = "/api/v1/licitaciones"
_EXTRAER = f"{_RUTA}/EXP-1/ficha-pliego/extract-async"
_UN_DIA = timedelta(days=1)


@pytest.fixture
def clave(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Deja una clave en el «repositorio» con los atributos que pida el test."""
    monkeypatch.setattr(settings, "ENV", "prod")

    def preparar(
        *,
        user_id: int | None = 7,
        expires_at: str | None = _FUTURO,
        scopes: str = "data:read",
        hash_guardado: str = auth.hash_api_key(_CLAVE),
        dueno: dict[str, Any] | None = _DUENO,
        organizacion: int | None = None,
        concedido: bool = True,
    ) -> None:
        fila = {
            "id": 3,
            "key_hash": hash_guardado,
            "expires_at": expires_at,
            "user_id": user_id,
            "scopes": scopes,
            "organization_id": organizacion,
            "owner": dueno,
            "concedido": concedido,
        }
        monkeypatch.setattr(auth._api_key_repo, "lookup_for_auth", lambda _h: fila)
        # Sin esto, una petición programa el UPDATE de `last_used` contra la BD del entorno.
        monkeypatch.setattr(auth.auth_service, "update_last_used", lambda _id: None)
        monkeypatch.setattr(auth, "_last_used_escrito", {})

    return preparar


def _estado(method: str | None = "GET", path: str | None = _RUTA) -> int:
    try:
        auth._validar_credencial(_CLAVE, method, path)
    except HTTPException as exc:
        return exc.status_code
    return 200


def test_una_clave_valida_entra_con_su_dueno_y_sus_scopes(clave: Callable[..., None]) -> None:
    clave(scopes=" data:read , ,exports:read")

    ctx = auth._validar_credencial(_CLAVE, "GET", _RUTA)

    assert (ctx.key_id, ctx.user_id, ctx.owner) == (3, 7, _DUENO)
    assert ctx.scopes == frozenset({"data:read", "exports:read"})
    assert ctx.key_hash == auth.hash_api_key(_CLAVE)


def test_una_clave_desconocida_es_401(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auth._api_key_repo, "lookup_for_auth", lambda _h: None)

    assert _estado() == 401


@pytest.mark.parametrize(("entorno", "esperado"), [("prod", 401), ("staging", 401), ("dev", 200)])
def test_una_clave_sin_dueno_solo_entra_en_desarrollo(
    clave: Callable[..., None], monkeypatch: pytest.MonkeyPatch, entorno: str, esperado: int
) -> None:
    """Sin dueño no se revoca al dar de baja a nadie: en producción no abre nada."""
    clave(user_id=None, dueno=None)
    monkeypatch.setattr(settings, "ENV", entorno)

    assert _estado() == esperado


@pytest.mark.parametrize(
    ("atributos", "esperado"),
    [
        pytest.param({"hash_guardado": ""}, 401, id="hash_vacio"),
        pytest.param({"hash_guardado": "0" * 64}, 401, id="hash_de_otra"),
        pytest.param({"expires_at": _PASADO}, 401, id="caducada"),
        pytest.param({"expires_at": _FUTURO}, 200, id="vigente"),
        pytest.param({"expires_at": None}, 200, id="sin_caducidad"),
    ],
)
def test_el_hash_y_la_caducidad(
    clave: Callable[..., None], atributos: dict[str, Any], esperado: int
) -> None:
    clave(**atributos)

    assert _estado() == esperado


def test_la_clave_de_un_usuario_dado_de_baja_es_401(clave: Callable[..., None]) -> None:
    """La consulta no trae a los desactivados: su clave muere con él."""
    clave(dueno=None)

    assert _estado() == 401


@pytest.mark.parametrize(
    ("scopes", "method", "path", "esperado"),
    [
        ("data:read", "POST", _EXTRAER, 403),
        ("licitaciones:write", "POST", _EXTRAER, 200),
        ("data:read", "GET", "/api/v1/pursuits", 403),
        ("data:read", None, None, 200),
    ],
)
def test_el_scope_lo_decide_la_ruta(
    clave: Callable[..., None], scopes: str, method: str | None, path: str | None, esperado: int
) -> None:
    """Sin método ni ruta (llamada interna) no hay scope que mirar."""
    clave(scopes=scopes)

    assert _estado(method, path) == esperado


@pytest.mark.parametrize(
    ("path", "personal", "de_organizacion"),
    [
        ("/api/v1/pursuits", 200, 200),
        # Reescribe el perfil de puntuación de una persona: el equipo no es ella.
        ("/api/v1/pursuits/weights-proposal", 200, 403),
        # El coste de la oferta no lo abre ninguna clave, solo una sesión.
        ("/api/v1/pursuits/1/costes", 403, 403),
    ],
)
def test_lo_que_no_abre_una_clave_aunque_tenga_el_scope(
    clave: Callable[..., None], path: str, personal: int, de_organizacion: int
) -> None:
    clave(scopes="pursuits:read")
    assert _estado("GET", path) == personal
    clave(scopes="pursuits:read", organizacion=9)
    assert _estado("GET", path) == de_organizacion


def test_sin_acceso_cae_la_clave_personal_y_no_la_de_organizacion(
    clave: Callable[..., None],
) -> None:
    """La de organización no es de nadie: sobrevive a su responsable (ADR-030 §D)."""
    clave(concedido=False)
    assert _estado() == 401
    clave(concedido=False, organizacion=9)
    assert _estado() == 200


def test_la_peticion_queda_atada_a_la_organizacion_de_su_clave(clave: Callable[..., None]) -> None:
    """Su responsable puede estar en varias, y la clave solo alcanza la suya."""

    async def limite() -> tuple[int | None, int | None]:
        ctx = await auth.validate_api_key_credential(_CLAVE)
        return ctx.organization_id, organizacion_de_la_credencial()

    clave(organizacion=9)
    assert asyncio.run(limite()) == (9, 9)
    clave()
    assert asyncio.run(limite()) == (None, None)


def test_require_api_key_aplica_el_scope_de_la_peticion(clave: Callable[..., None]) -> None:
    clave()
    peticion = Request(
        {"type": "http", "method": "DELETE", "path": "/api/v1/pursuits/1", "headers": []}
    )

    with pytest.raises(HTTPException) as exc:
        asyncio.run(auth.require_api_key(api_key_raw=_CLAVE, request=peticion))

    assert exc.value.status_code == 403


@pytest.mark.parametrize(("scope", "esperado"), [("exports:read", 200), ("admin", 403)])
def test_require_scope_exige_el_suyo(clave: Callable[..., None], scope: str, esperado: int) -> None:
    clave(scopes="exports:read")
    ctx = auth._validar_credencial(_CLAVE, None, None)

    try:
        asyncio.run(auth.require_scope(scope)(ctx=ctx))
        estado = 200
    except HTTPException as exc:
        estado = exc.status_code

    assert estado == esperado


def test_last_used_se_apunta_como_mucho_una_vez_por_minuto(
    clave: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    """Escribirlo en cada petición era un UPDATE con COMMIT por llamada de un feed."""
    clave()
    reloj = [1000.0]
    monkeypatch.setattr(auth.time, "monotonic", lambda: reloj[0])

    def tareas_tras_peticion() -> int:
        tareas = BackgroundTasks()
        asyncio.run(auth.validate_api_key_credential(_CLAVE, background_tasks=tareas))
        return len(tareas.tasks)

    assert tareas_tras_peticion() == 1
    reloj[0] += 59.0
    assert tareas_tras_peticion() == 0
    reloj[0] += 1.0
    assert tareas_tras_peticion() == 1


def test_por_http_la_clave_va_en_x_api_key_y_sin_ella_es_401_con_su_esquema(
    clave: Callable[..., None],
) -> None:
    """``WWW-Authenticate: ApiKey`` le dice al cliente cómo autenticarse (RFC 9110)."""
    clave()
    app = FastAPI()

    @app.get(_RUTA)
    async def listar(ctx: auth.AuthContext = Depends(auth.require_api_key)) -> dict[str, int]:
        return {"key_id": ctx.key_id}

    cliente = TestClient(app)
    sin_clave = cliente.get(_RUTA)

    assert (sin_clave.status_code, sin_clave.headers["www-authenticate"]) == (401, "ApiKey")
    con_clave = cliente.get(_RUTA, headers={"X-API-Key": _CLAVE})
    assert con_clave.json() == {"key_id": 3}


def test_el_contexto_no_se_puede_tocar_ni_enseña_la_fila_del_dueno() -> None:
    """La fila del dueño lleva su email: no sale en un log que pinte el contexto."""
    ctx = auth.AuthContext("hash", 3, frozenset({"data:read"}), user_id=7, owner={"email": "a@b.c"})

    with pytest.raises(dataclasses.FrozenInstanceError):
        ctx.key_id = 4  # type: ignore[misc]  # es justo lo que tiene que fallar
    assert "a@b.c" not in repr(ctx)
    assert auth.AuthContext("hash", 3, frozenset()).user_id is None


@pytest.fixture
def insertadas(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    filas: list[dict[str, Any]] = []
    monkeypatch.setattr(auth.auth_service, "insert_api_key", lambda **kw: filas.append(kw))
    return filas


@pytest.mark.parametrize("dias", [1, 365])
def test_una_clave_nueva_guarda_su_hash_y_su_prefijo(
    insertadas: list[dict[str, Any]], dias: int
) -> None:
    token = auth.create_api_key("integrador", user_id=7, expires_days=dias)

    # 32 bytes de entropía en base64url; el prefijo identifica sin exponerla.
    assert len(token) == 43
    (fila,) = insertadas
    assert fila["key_hash"] == auth.hash_api_key(token)
    assert fila["prefix"] == token[:8]


def test_una_clave_nueva_guarda_lo_pedido_y_si_no_el_minimo(
    insertadas: list[dict[str, Any]],
) -> None:
    def dias(fila: dict[str, Any]) -> int:
        return round((datetime.fromisoformat(fila["expires_at"]) - datetime.now(UTC)) / _UN_DIA)

    auth.create_api_key("integrador", user_id=7)
    auth.create_api_key(
        "crm", user_id=1, scopes="pursuits:read", expires_days=30, tier="alto", organization_id=9
    )
    minima, pedida = insertadas

    # Nadie pidió más: los scopes de por defecto y noventa días.
    assert (minima["scopes"], dias(minima)) == (settings.API_KEY_DEFAULT_SCOPES, 90)
    assert (minima["name"], minima["user_id"]) == ("integrador", 7)
    assert (minima["tier"], minima["organization_id"]) == (None, None)
    assert (pedida["scopes"], dias(pedida)) == ("pursuits:read", 30)
    assert (pedida["tier"], pedida["organization_id"]) == ("alto", 9)


def test_una_clave_sin_dueno_no_se_crea(insertadas: list[dict[str, Any]]) -> None:
    with pytest.raises(ValueError, match="dueño"):
        auth.create_api_key("integrador", user_id=0)
    assert insertadas == []


@pytest.mark.parametrize("dias", [0, 366])
def test_una_clave_caduca_entre_uno_y_trescientos_sesenta_y_cinco_dias(
    insertadas: list[dict[str, Any]], dias: int
) -> None:
    with pytest.raises(ValueError):
        auth.create_api_key("integrador", user_id=7, expires_days=dias)
    assert insertadas == []
