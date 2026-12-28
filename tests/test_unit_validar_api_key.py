"""Quién entra con una API key: ``api/auth.py`` sin base de datos.

Cada caso es una forma de que una credencial no debería abrir la API —o de
que una buena no debería quedarse fuera— y la respuesta que recibe quien la usa.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from typing import Any

import pytest
from fastapi import BackgroundTasks, HTTPException

import api.auth as auth
from services.auth import ApiKeyRecord

_CLAVE = "clave-de-prueba"
_PASADO = "2000-01-01T00:00:00+00:00"
_FUTURO = "2999-01-01T00:00:00+00:00"
_DUENO = {"id": 7, "role": "member"}


@pytest.fixture
def clave(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Deja una clave en el «repositorio» con los atributos que pida el test."""
    from config import settings

    monkeypatch.setattr(settings, "ENV", "prod")

    def preparar(
        *,
        user_id: int | None = 7,
        expires_at: str | None = _FUTURO,
        scopes: str = "data:read",
        hash_guardado: str | None = None,
        dueno: dict[str, Any] | None = _DUENO,
    ) -> None:
        registro = ApiKeyRecord(key_id=3, user_id=user_id, expires_at=expires_at, scopes=scopes)
        guardado = auth.hash_api_key(_CLAVE) if hash_guardado is None else hash_guardado
        monkeypatch.setattr(auth.auth_service, "lookup_active_key", lambda _h: registro)
        monkeypatch.setattr(auth.auth_service, "get_stored_hash", lambda _id: guardado)
        monkeypatch.setattr(auth, "get_user_by_id", lambda _id: dueno)
        # Sin esto, la petición HTTP de abajo programa el UPDATE de `last_used`
        # contra la base que haya en el entorno.
        monkeypatch.setattr(auth.auth_service, "update_last_used", lambda _id: None)
        monkeypatch.setattr(auth, "_last_used_escrito", {})

    return preparar


def _estado(method: str | None = "GET", path: str | None = "/api/v1/licitaciones") -> int:
    try:
        auth._validar_credencial(_CLAVE, method, path)
    except HTTPException as exc:
        return exc.status_code
    return 200


def test_una_clave_valida_entra_con_su_dueno_y_sus_scopes(clave: Callable[..., None]) -> None:
    clave(scopes=" data:read , ,exports:read")

    ctx = auth._validar_credencial(_CLAVE, "GET", "/api/v1/licitaciones")

    assert (ctx.key_id, ctx.user_id, ctx.owner) == (3, 7, _DUENO)
    assert ctx.scopes == frozenset({"data:read", "exports:read"})
    assert ctx.key_hash == auth.hash_api_key(_CLAVE)


def test_una_clave_desconocida_es_401(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(auth.auth_service, "lookup_active_key", lambda _h: None)

    assert _estado() == 401


@pytest.mark.parametrize(("entorno", "esperado"), [("prod", 401), ("staging", 401), ("dev", 200)])
def test_una_clave_sin_dueno_solo_entra_en_desarrollo(
    clave: Callable[..., None], monkeypatch: pytest.MonkeyPatch, entorno: str, esperado: int
) -> None:
    """Sin dueño no se revoca al dar de baja a nadie: en producción no abre nada."""
    from config import settings

    clave(user_id=None, dueno=None)
    monkeypatch.setattr(settings, "ENV", entorno)

    assert _estado() == esperado


@pytest.mark.parametrize("guardado", ["", "0" * 64])
def test_un_hash_guardado_que_no_cuadra_es_401(clave: Callable[..., None], guardado: str) -> None:
    clave(hash_guardado=guardado)

    assert _estado() == 401


def test_sin_hash_guardado_es_401(
    clave: Callable[..., None], monkeypatch: pytest.MonkeyPatch
) -> None:
    clave()
    monkeypatch.setattr(auth.auth_service, "get_stored_hash", lambda _id: None)

    assert _estado() == 401


@pytest.mark.parametrize(("expires_at", "esperado"), [(_PASADO, 401), (_FUTURO, 200), (None, 200)])
def test_una_clave_caducada_es_401(
    clave: Callable[..., None], expires_at: str | None, esperado: int
) -> None:
    clave(expires_at=expires_at)

    assert _estado() == esperado


def test_la_clave_de_un_usuario_dado_de_baja_es_401(clave: Callable[..., None]) -> None:
    """``get_user_by_id`` no devuelve a los desactivados: su clave muere con él."""
    clave(dueno=None)

    assert _estado() == 401


@pytest.mark.parametrize(
    ("scopes", "method", "path", "esperado"),
    [
        ("data:read", "POST", "/api/v1/licitaciones/E-1/ficha-pliego/extract-async", 403),
        ("licitaciones:write", "POST", "/api/v1/licitaciones/E-1/ficha-pliego/extract-async", 200),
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


def test_require_api_key_sin_cabecera_es_401() -> None:
    with pytest.raises(HTTPException) as exc:
        asyncio.run(auth.require_api_key(api_key_raw=None))

    assert exc.value.status_code == 401


def test_require_api_key_aplica_el_scope_de_la_peticion(clave: Callable[..., None]) -> None:
    from starlette.requests import Request

    clave(scopes="data:read")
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
    dependencia = auth.require_scope(scope)

    try:
        asyncio.run(dependencia(ctx=ctx))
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
    monkeypatch.setattr(auth, "_last_used_escrito", {})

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
    from fastapi import Depends, FastAPI
    from fastapi.testclient import TestClient

    clave(scopes="data:read")
    app = FastAPI()

    @app.get("/api/v1/licitaciones")
    async def listar(ctx: auth.AuthContext = Depends(auth.require_api_key)) -> dict[str, int]:
        return {"key_id": ctx.key_id}

    cliente = TestClient(app)
    sin_clave = cliente.get("/api/v1/licitaciones")

    assert (sin_clave.status_code, sin_clave.headers["www-authenticate"]) == (401, "ApiKey")
    con_clave = cliente.get("/api/v1/licitaciones", headers={"X-API-Key": _CLAVE})
    assert con_clave.json() == {"key_id": 3}


def test_el_contexto_no_se_puede_tocar_ni_enseña_la_fila_del_dueno() -> None:
    """La fila del dueño lleva su email: no sale en un log que pinte el contexto."""
    import dataclasses

    ctx = auth.AuthContext("hash", 3, frozenset({"data:read"}), user_id=7, owner={"email": "a@b.c"})

    with pytest.raises(dataclasses.FrozenInstanceError):
        ctx.key_id = 4  # type: ignore[misc]  # es justo lo que tiene que fallar
    assert "a@b.c" not in repr(ctx)
    assert auth.AuthContext("hash", 3, frozenset()).user_id is None


@pytest.mark.parametrize(("dias", "valida"), [(0, False), (1, True), (365, True), (366, False)])
def test_una_clave_caduca_entre_uno_y_trescientos_sesenta_y_cinco_dias(
    monkeypatch: pytest.MonkeyPatch, dias: int, valida: bool
) -> None:
    insertadas: list[dict[str, Any]] = []
    monkeypatch.setattr(auth.auth_service, "insert_api_key", lambda **kw: insertadas.append(kw))

    try:
        token = auth.create_api_key("integrador", user_id=7, expires_days=dias)
    except ValueError:
        token = None

    assert (token is not None) is valida
    if token is not None:
        # 32 bytes de entropía en base64url; el prefijo identifica sin exponerla.
        assert len(token) == 43
        assert insertadas[0]["prefix"] == token[:8]
        assert insertadas[0]["key_hash"] == auth.hash_api_key(token)
        # `scripts/rotate_api_keys.py` imprime el hash con el alias `_hash_key`.
        assert auth._hash_key(token) == insertadas[0]["key_hash"]
