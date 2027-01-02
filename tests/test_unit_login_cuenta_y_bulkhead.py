"""Freno por cuenta del login, bulkhead del KDF, cupos SSE y de búsqueda, y alta abierta.

Sin BD ni argon2.
"""

from __future__ import annotations

import asyncio
import threading
import time
from collections.abc import Awaitable, Callable
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import httpx2 as httpx
import pytest
from fastapi import BackgroundTasks, HTTPException, Response
from fastapi.testclient import TestClient
from psycopg.errors import QueryCanceled
from pydantic import ValidationError
from starlette.requests import Request

import api.concurrency as concurrencia
from api import cupo_busqueda
from api.app import app
from api.routes import stream
from api.routes.auth import contrasena, registro, totp
from api.routes.auth import login as auth
from api.routes.dual_auth import require_any_auth
from config import settings
from db import connection
from services.analytics.vencimientos import VencimientosKpis, VencimientosResult
from services.investigador import preguntas
from services.watchlist_rules import WatchlistRule
from shared.concurrency import KDF_TOKENS, kdf_limiter, reset_limiters
from shared.dto import Criba, RespuestaInvestigador
from tests.test_unit_security_review_config import _prod_settings

_CORREO = "ana@example.com"
_CONTRASENA = "no-es-la-buena-1234"  # pragma: allowlist secret


@pytest.fixture(autouse=True)
def _limiters_nuevos() -> Any:
    """El bulkhead es un singleton de proceso, atado al event loop que lo usó."""
    reset_limiters()
    yield
    reset_limiters()


def _peticion(ip: str = "203.0.113.7") -> Request:
    return Request({"type": "http", "headers": [], "client": (ip, 4321)})


# ── Pausa por cuenta ─────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("fallos", "desde_el_ultimo", "esperada"),
    [
        (0, 3600.0, 0.0),
        (19, 0.0, 0.0),
        (20, 0.0, 15.0),  # en el umbral: 15 s entre intentos
        (20, 15.0, 0.0),
        (21, 0.0, 30.0),  # se duplica con cada fallo…
        (22, 10.0, 50.0),
        (23, 0.0, 120.0),  # …hasta dos minutos
        (500, 0.0, 120.0),  # sin desbordar con miles de fallos
        (10_000, 200.0, 0.0),
    ],
)
def test_la_pausa_por_cuenta_crece_y_tiene_techo(
    fallos: int, desde_el_ultimo: float, esperada: float
) -> None:
    assert auth._pausa_por_cuenta(fallos, desde_el_ultimo) == pytest.approx(esperada)


def test_la_clave_de_cuenta_solo_depende_del_correo() -> None:
    clave = auth._login_account_key(_CORREO)

    assert clave == auth._login_account_key("  ANA@Example.com ")
    assert clave != auth._login_account_key("otra@example.com")
    assert "ana" not in clave, "las claves acaban en rate_limits: ahí no va la dirección"


@pytest.mark.parametrize(
    ("una", "otra", "misma_clave"),
    [
        ("2001:db8:1:2::1", "2001:db8:1:2:abcd:ef01:2345:6789", True),
        ("2001:db8:1:2::1", "2001:db8:1:3::1", False),
        ("203.0.113.7", "203.0.113.8", False),
    ],
)
def test_el_lockout_agrupa_una_ipv6_por_su_64(una: str, otra: str, misma_clave: bool) -> None:
    claves = {auth._login_client_key(_peticion(ip), _CORREO) for ip in (una, otra)}
    assert (len(claves) == 1) is misma_clave


# ── El handler de login ──────────────────────────────────────────────────────

_CUENTA = (auth._login_account_key(_CORREO), auth._LOGIN_CUENTA_BUCKET)


class _Contadores:
    """Espía de ``db.rate_limits``: apunta el orden de todo lo que toca el login."""

    def __init__(
        self,
        *,
        bloqueos: list[tuple[bool, float]] | None = None,
        cuenta: tuple[int, float] = (0, 3600.0),
    ) -> None:
        self.eventos: list[tuple[Any, ...]] = []
        self._bloqueos = list(bloqueos or [])
        self._cuenta = cuenta

    def is_locked(self, key: str, max_attempts: int = 5, **kw: object) -> tuple[bool, float]:
        self.eventos.append(("lock", key, max_attempts))
        return self._bloqueos.pop(0) if self._bloqueos else (False, 0.0)

    def record(self, key: str, **kw: Any) -> int:
        self.eventos.append(("record", key, kw.get("bucket", "login_fail")))
        return 1

    def clear(self, key: str, **kw: Any) -> None:
        self.eventos.append(("clear", key, kw.get("bucket", "login_fail")))

    def fallos(self, key: str, *, bucket: str, window_seconds: float) -> tuple[int, float]:
        self.eventos.append(("fallos", key, bucket))
        return self._cuenta

    def nombres(self) -> list[str]:
        return [e[0] for e in self.eventos]


def _login(
    contadores: _Contadores,
    usuario: dict[str, Any] | None,
    *,
    verifica: bool = False,
    denegado: str | None = None,
    antes: Callable[[], Awaitable[None]] | None = None,
) -> tuple[Any, MagicMock]:
    """Ejecuta ``login``; devuelve el resultado o la excepción, y el espía de auditoría.

    ``antes`` corre en el mismo event loop, justo antes de la petición.
    """

    def _verifica(candidata: str, pw_hash: str) -> bool:
        contadores.eventos.append(("verify",))
        return verifica

    def _ficticia(candidata: str) -> bool:
        contadores.eventos.append(("dummy",))
        return False

    log_event = MagicMock()
    with (
        patch.object(auth, "get_user_by_email", return_value=usuario),
        patch.object(auth, "ips_de_sesiones", return_value=set()),
        patch.object(auth, "log_event", log_event),
        patch.object(auth, "verify_password", _verifica),
        patch.object(auth, "verify_password_against_dummy", _ficticia),
        patch.object(auth, "_motivo_login_denegado", return_value=denegado),
        patch.object(auth, "_set_session_cookie"),
        patch.object(auth, "log_access"),
        patch.object(auth, "is_admin", return_value=False),
        patch("db.totp.is_totp_required", return_value=False),
        patch("db.rate_limits.is_login_locked_out", contadores.is_locked),
        patch("db.rate_limits.record_failed_login", contadores.record),
        patch("db.rate_limits.clear_login_attempts", contadores.clear),
        patch("db.rate_limits.fallos_recientes", contadores.fallos),
    ):

        async def main() -> Any:
            if antes is not None:
                await antes()
            try:
                resultado: Any = await auth.login(
                    auth.LoginRequest(email=_CORREO, password=_CONTRASENA),
                    Response(),
                    _peticion(),
                )
            except HTTPException as exc:
                resultado = exc
            # La auditoría del fallo sale con la respuesta ya enviada.
            log_event.llamadas_al_responder = log_event.call_count
            if auth._auditorias_en_vuelo:
                await asyncio.gather(*auth._auditorias_en_vuelo)
            return resultado

        resultado = asyncio.run(main())
    return resultado, log_event


_USUARIO = {"id": 7, "email": _CORREO, "password_hash": "$argon2id$v=19$m=65536,t=3,p=4$x$y"}


def test_el_intento_se_apunta_antes_de_verificar_la_contrasena() -> None:
    contadores = _Contadores()

    resultado, _ = _login(contadores, _USUARIO, verifica=False)

    assert resultado.status_code == 401
    nombres = contadores.nombres()
    assert nombres.index("record") < nombres.index("verify"), nombres
    # Control previo (tope 5) y control tras apuntar (tope 5 + 1: deja pasar los mismos cinco).
    controles = [e[2] for e in contadores.eventos if e[0] == "lock"]
    assert controles == [5, 6]


def test_en_paralelo_la_peticion_que_ve_el_tope_tras_apuntar_no_llega_a_argon2() -> None:
    contadores = _Contadores(bloqueos=[(False, 0.0), (True, 41.2)])

    resultado, _ = _login(contadores, _USUARIO, verifica=True)

    assert resultado.status_code == 429
    assert resultado.headers["Retry-After"] == "42"
    assert "verify" not in contadores.nombres(), "una contraseña correcta tampoco entra bloqueada"


def test_una_cuenta_con_muchos_fallos_exige_pausa_y_no_gasta_argon2() -> None:
    contadores = _Contadores(cuenta=(25, 10.0))

    resultado, _ = _login(contadores, _USUARIO, verifica=True)

    assert resultado.status_code == 429
    assert resultado.headers["Retry-After"] == "110"
    assert {"record", "verify", "dummy"}.isdisjoint(contadores.nombres())


def test_bajo_el_umbral_la_cuenta_no_tiene_pausa() -> None:
    resultado, _ = _login(_Contadores(cuenta=(19, 0.5)), _USUARIO, verifica=False)

    assert resultado.status_code == 401


def test_un_correo_sin_cuenta_cuenta_como_fallo_de_cuenta_y_no_audita() -> None:
    contadores = _Contadores()

    resultado, log_event = _login(contadores, None)

    assert resultado.status_code == 401
    assert resultado.detail == "Invalid credentials"
    assert "dummy" in contadores.nombres(), "sigue gastando el KDF para no delatar el correo"
    log_event.assert_not_called()  # la auditoría serializa tras un lock global
    assert ("record", *_CUENTA) in contadores.eventos


def test_una_contrasena_mala_de_una_cuenta_real_se_audita_sin_retrasar_la_respuesta() -> None:
    """Auditar en línea la haría tardar más que la de un correo sin cuenta, que no audita:
    el tiempo delataría qué correos tienen cuenta."""
    contadores = _Contadores()

    resultado, log_event = _login(contadores, _USUARIO, verifica=False)

    assert resultado.status_code == 401
    assert log_event.llamadas_al_responder == 0, "la respuesta esperó a la auditoría"
    log_event.assert_called_once()
    assert log_event.call_args.kwargs["user_id"] == 7
    assert log_event.call_args.kwargs["detail"] == {"reason": "bad_password"}
    assert ("record", *_CUENTA) in contadores.eventos


@pytest.mark.parametrize("denegado", [None, "email_not_verified"])
def test_una_contrasena_buena_borra_el_contador_de_ip_y_el_de_cuenta(denegado: str | None) -> None:
    """También sin acceso: la contraseña era la correcta, no es fuerza bruta."""
    contadores = _Contadores()

    resultado, _ = _login(contadores, _USUARIO, verifica=True, denegado=denegado)

    if denegado:
        assert resultado.status_code == 403
    else:
        assert resultado.user_id == 7
    assert ("clear", *_CUENTA) in contadores.eventos
    assert [e for e in contadores.eventos if e[0] == "clear" and e[2] == "login_fail"]


@pytest.mark.parametrize("modelo", [auth.LoginRequest, registro.RegisterRequest])
def test_las_contrasenas_de_login_y_alta_tienen_tope(modelo: Any) -> None:
    modelo(email=_CORREO, password="a" * 512)
    with pytest.raises(ValidationError):
        modelo(email=_CORREO, password="a" * 513)


# ── run_kdf ──────────────────────────────────────────────────────────────────


@pytest.fixture()
def kdf_ocupado(monkeypatch: pytest.MonkeyPatch) -> Callable[[], Awaitable[None]]:
    """Corrutina que ocupa los tres huecos; va dentro del event loop que los va a pedir."""
    monkeypatch.setattr(concurrencia, "_KDF_ESPERA_S", 0.05)

    async def ocupar() -> None:
        for i in range(KDF_TOKENS):
            await kdf_limiter().acquire_on_behalf_of(f"ocupante-{i}")

    return ocupar


def test_con_el_kdf_saturado_el_login_responde_503_sin_verificar(
    kdf_ocupado: Callable[[], Awaitable[None]],
) -> None:
    """Si el login vuelve a ``run_db``, los 24 hilos del pool general vuelven a poder
    ejecutar argon2 a la vez (64 MiB cada uno)."""
    contadores = _Contadores()

    resultado, _ = _login(contadores, _USUARIO, verifica=True, antes=kdf_ocupado)

    assert isinstance(resultado, HTTPException), resultado
    assert resultado.status_code == 503
    assert "verify" not in contadores.nombres()


def test_con_el_kdf_saturado_confirmar_la_contrasena_responde_503_sin_mirar_el_enlace(
    kdf_ocupado: Callable[[], Awaitable[None]],
) -> None:
    """La misma puerta que el login: el reset también acaba en un argon2."""

    async def main() -> None:
        await kdf_ocupado()
        await contrasena.confirm_password_reset(
            contrasena.PasswordResetConfirm(
                token="t" * 43,
                password="RecuperaElAcceso2026",  # pragma: allowlist secret # gitleaks:allow
            ),
            _peticion(),
            BackgroundTasks(),
        )

    with (
        patch.object(contrasena, "_password_reset_rate_allowed", AsyncMock(return_value=True)),
        patch("db.password_reset.reset_token_vigente", return_value=False) as vigente,
        pytest.raises(HTTPException) as exc,
    ):
        asyncio.run(main())

    assert exc.value.status_code == 503
    vigente.assert_not_called()


def test_run_kdf_ejecuta_la_funcion_una_vez_y_devuelve_el_hueco() -> None:
    funcion = MagicMock(side_effect=[42, ValueError("argon2 roto")])

    async def main() -> None:
        assert await concurrencia.run_kdf(funcion, 21) == 42
        assert kdf_limiter().borrowed_tokens == 0
        funcion.assert_called_once_with(21)

        with pytest.raises(ValueError, match="argon2 roto"):
            await concurrencia.run_kdf(funcion)
        assert kdf_limiter().borrowed_tokens == 0, "el hueco se devuelve aunque falle"

    asyncio.run(main())


def test_run_kdf_no_pasa_del_cupo_de_hilos() -> None:
    activos = 0
    maximo = 0
    cerrojo = threading.Lock()

    def _kdf() -> None:
        nonlocal activos, maximo
        with cerrojo:
            activos += 1
            maximo = max(maximo, activos)
        time.sleep(0.05)
        with cerrojo:
            activos -= 1

    async def main() -> None:
        await asyncio.gather(*(concurrencia.run_kdf(_kdf) for _ in range(12)))

    asyncio.run(main())

    assert 2 <= maximo <= KDF_TOKENS, maximo


def test_run_kdf_saturado_responde_503_con_retry_after_sin_ejecutar_nada(
    kdf_ocupado: Callable[[], Awaitable[None]],
) -> None:
    llamadas: list[int] = []

    async def main() -> HTTPException:
        await kdf_ocupado()
        with pytest.raises(HTTPException) as exc:
            await concurrencia.run_kdf(lambda: llamadas.append(1))
        return exc.value

    rechazo = asyncio.run(main())

    assert rechazo.status_code == 503
    assert rechazo.headers is not None and rechazo.headers["Retry-After"] == "5"
    assert llamadas == []


_SESION: Any = {"user_id": 7, "session_token": "t", "mfa_required": False}
_ALTA = registro.RegisterRequest(email=_CORREO, password="-".join(("Alta", "Nueva", "2026")))
_DEL_MOVIL = totp.TotpCodeRequest(code="123456")
_DE_RECUPERACION = totp.TotpCodeRequest(code="0123456789abcdef")


@pytest.mark.parametrize(
    ("llamada", "estado"),
    [
        pytest.param(
            lambda: contrasena.change_password(
                contrasena.PasswordChangeRequest(
                    current_password=_CONTRASENA, new_password=_ALTA.password
                ),
                BackgroundTasks(),
                _SESION,
            ),
            503,
            id="cambiar-la-contrasena",
        ),
        pytest.param(
            lambda: registro.register(_ALTA, Response(), _peticion(), BackgroundTasks()),
            503,
            id="alta-abierta",
        ),
        pytest.param(
            lambda: totp.confirm_totp(_DEL_MOVIL, Response(), _SESION), 503, id="activar-el-segundo"
        ),
        pytest.param(
            lambda: totp.regenerate_recovery_codes(_DEL_MOVIL, Response(), _SESION),
            503,
            id="codigos-nuevos",
        ),
        pytest.param(
            lambda: totp.verify_totp_login(_DE_RECUPERACION, _SESION), 503, id="entrar-recuperacion"
        ),
        pytest.param(
            lambda: totp.remove_totp(_DE_RECUPERACION, _SESION), 503, id="quitar-recuperacion"
        ),
        # El código del autenticador no se compara con argon2: no espera hueco.
        pytest.param(lambda: totp.verify_totp_login(_DEL_MOVIL, _SESION), 429, id="entrar-movil"),
        pytest.param(lambda: totp.remove_totp(_DEL_MOVIL, _SESION), 429, id="quitar-movil"),
    ],
)
def test_con_el_kdf_saturado_lo_que_calcula_un_argon2_responde_503(
    kdf_ocupado: Callable[[], Awaitable[None]],
    llamada: Callable[[], Awaitable[Any]],
    estado: int,
) -> None:
    """Contraseñas y códigos de recuperación comparten los huecos del login."""

    async def main() -> None:
        await kdf_ocupado()
        await llamada()

    with (
        patch.object(registro, "_registro_abierto", return_value=True),
        patch.object(registro, "get_user_by_email", return_value=_USUARIO),
        # Si la ruta no espera hueco, contesta que hay demasiados intentos.
        patch("db.rate_limits.record_failed_login"),
        patch("db.rate_limits.is_login_locked_out", return_value=(True, 10.0)),
        patch("db.rate_limits.is_mfa_locked_out", return_value=(True, 10.0)),
        pytest.raises(HTTPException) as exc,
    ):
        asyncio.run(main())

    assert exc.value.status_code == estado


@pytest.fixture()
def altas(monkeypatch: pytest.MonkeyPatch) -> Any:
    """El alta de producción sin BD ni correo, con un argon2 que espera a que se abra la puerta."""
    espia = SimpleNamespace(en_curso=0, maximo=0, guardadas=[], puerta=threading.Event())
    cerrojo = threading.Lock()

    def _hash(_: object, password: str) -> str:
        with cerrojo:
            espia.en_curso += 1
            espia.maximo = max(espia.maximo, espia.en_curso)
        espia.puerta.wait()
        with cerrojo:
            espia.en_curso -= 1
        return f"hash de {password}"

    def _guardar(**datos: Any) -> tuple[str, int]:
        espia.guardadas.append((datos["password_hash"], kdf_limiter().borrowed_tokens))
        return "created", 7

    async def _pedir() -> None:
        tareas = BackgroundTasks()
        respuesta = await registro.register(_ALTA, Response(), _peticion(), tareas)
        assert isinstance(respuesta, Response) and respuesta.status_code == 202
        await tareas()

    espia.pedir = _pedir
    monkeypatch.setattr("argon2.PasswordHasher.hash", _hash)
    monkeypatch.setattr(registro, "_registro_abierto", lambda: False)
    monkeypatch.setattr(registro, "_password_reset_rate_allowed", AsyncMock(return_value=True))
    monkeypatch.setattr(registro, "_oauth_access_allowed", AsyncMock(return_value=True))
    monkeypatch.setattr("services.email_verification.register_unverified", _guardar)
    monkeypatch.setattr("services.email_verification.log_event", MagicMock())
    monkeypatch.setattr("services.email_verification.send_verification_email", MagicMock())
    return espia


def test_doce_altas_a_la_vez_respetan_el_cupo_y_no_dejan_a_un_login_esperando(altas: Any) -> None:
    async def main() -> None:
        en_segundo_plano = [asyncio.create_task(altas.pedir()) for _ in range(12)]
        while not altas.en_curso:
            await asyncio.sleep(0.01)
        try:
            await concurrencia.run_kdf(lambda: None)  # un login, con las doce en la cola
        finally:
            altas.puerta.set()
        await asyncio.gather(*en_segundo_plano)

    with patch.object(concurrencia, "_KDF_ESPERA_S", 0.5):
        asyncio.run(main())

    assert altas.maximo <= KDF_TOKENS
    assert len(altas.guardadas) == 12


def test_un_alta_espera_su_hueco_sin_plazo_y_lo_devuelve_antes_de_guardar(
    altas: Any, kdf_ocupado: Callable[[], Awaitable[None]]
) -> None:
    """Su respuesta ya salió: un 503 no llegaría a nadie y la persona se quedaría sin correo."""
    altas.puerta.set()

    async def main() -> None:
        await kdf_ocupado()
        alta = asyncio.create_task(altas.pedir())
        await asyncio.sleep(3 * concurrencia._KDF_ESPERA_S)
        assert altas.maximo == 0, "hashea sin esperar hueco"
        for i in range(KDF_TOKENS):
            kdf_limiter().release_on_behalf_of(f"ocupante-{i}")
        await alta

    asyncio.run(main())

    assert altas.guardadas == [(f"hash de {_ALTA.password}", 0)]


# ── Streams SSE ──────────────────────────────────────────────────────────────


@pytest.fixture()
def sin_cupos(monkeypatch: pytest.MonkeyPatch) -> Any:
    stream._cupos.clear()
    yield
    stream._cupos.clear()


async def _abrir_stream(usuario: int) -> Any:
    async def _rapido(request: Any, last_event_id: float, batch: int) -> Any:
        yield "event: close\ndata: {}\n\n"

    # El parche solo tiene que durar lo que tarda el handler en armar la respuesta.
    with patch.object(stream, "_event_generator", _rapido):
        return await stream.licitaciones_stream(
            Request({"type": "http", "headers": [], "query_string": b""}),
            ctx={"user_id": usuario},
        )


def test_el_tercer_stream_de_una_cuenta_da_429_y_cerrar_uno_libera_el_hueco(
    sin_cupos: Any,
) -> None:
    async def main() -> None:
        primero = await _abrir_stream(1)
        await _abrir_stream(1)
        with pytest.raises(HTTPException) as exc:
            await _abrir_stream(1)
        assert exc.value.status_code == 429
        assert exc.value.headers is not None and "Retry-After" in exc.value.headers
        await _abrir_stream(2)  # otra cuenta no se ve afectada

        async for _ in primero.body_iterator:  # el stream termina…
            pass
        await _abrir_stream(1)  # …y su hueco vuelve a estar libre

    asyncio.run(main())


def test_hay_un_tope_global_de_streams(sin_cupos: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(stream, "_MAX_STREAMS_GLOBAL", 3)

    async def main() -> None:
        for usuario in (1, 2, 3):
            await _abrir_stream(usuario)
        with pytest.raises(HTTPException) as exc:
            await _abrir_stream(4)
        assert exc.value.status_code == 429

    asyncio.run(main())


def test_el_hueco_se_devuelve_si_el_cliente_se_va_a_mitad(sin_cupos: Any) -> None:
    async def main() -> None:
        respuesta = await _abrir_stream(1)
        assert len(stream._cupos) == 1
        await respuesta.body_iterator.__anext__()
        await respuesta.body_iterator.aclose()  # desconexión: Starlette cierra el generador
        assert stream._cupos == []

    asyncio.run(main())


def test_un_hueco_que_nunca_arranco_caduca_solo(sin_cupos: Any) -> None:
    """Si el generador no llega a iniciarse su ``finally`` no corre: el cupo vence."""
    stream._cupos.append(("1", time.monotonic() - 1))
    stream._cupos.append(("1", time.monotonic() - 1))

    assert stream._tomar_cupo("1") is not None
    assert len(stream._cupos) == 1


# ── Cupo de búsquedas por texto ──────────────────────────────────────────────

#: Método, ruta y la función que consulta la base en cada una.
_BUSQUEDAS = [
    ("GET", "/api/v1/licitaciones/cursor", "api.routes.licitaciones.listado._lic_repo.list_cursor"),
    ("GET", "/api/v1/licitaciones", "api.routes.licitaciones.listado._lic_repo.list_paginated"),
    (
        "GET",
        "/api/v1/licitaciones/ids",
        "api.routes.licitaciones.listado._lic_repo.ids_del_listado",
    ),
    ("POST", "/api/v1/licitaciones/search", "services.licitaciones.search_advanced"),
    ("GET", "/api/v1/exports/download", "services.licitaciones.fetch_for_pdf"),
    ("GET", "/api/v1/search/global", "api.routes.search.buscar_global"),
    (
        "GET",
        "/api/v1/analytics/resumen/novedades",
        "api.routes._analytics_resumen.get_resumen_novedades_desde",
    ),
    ("GET", "/api/v1/analytics/overview", "api.routes.analytics.get_overview"),
    ("GET", "/api/v1/analytics/trends", "api.routes.analytics.get_trends"),
    (
        "GET",
        "/api/v1/analytics/calendario/vencimientos",
        "api.routes.analytics.get_vencimientos",
    ),
    ("GET", "/api/v1/analytics/organos", "api.routes.analytics.get_organos"),
    (
        "GET",
        "/api/v1/analytics/resumen/hoy",
        "api.routes._analytics_resumen.get_resumen_hoy",
    ),
    (
        "GET",
        "/api/v1/analytics/resumen/timeline",
        "api.routes._analytics_resumen.get_timeline_scatter",
    ),
    ("GET", "/api/v1/organos", "api.routes.organos.listar_organos"),
    ("GET", "/api/v1/organos/reparto", "api.routes.organos.reparto_organos"),
    ("GET", "/api/v1/cuentas/buscar-organos", "api.routes.cuentas.buscar_organos"),
    ("GET", "/api/v1/competitive/renovaciones", "api.routes.competitive.listado_renovaciones"),
    (
        "GET",
        "/api/v1/competitive/renovaciones/resumen",
        "api.routes.competitive.cartera_en_juego",
    ),
    (
        "GET",
        "/api/v1/competitive/empresas/{empresa_id}/adjudicaciones",
        "api.routes.competitive.listar_adjudicaciones_empresa",
    ),
    ("POST", "/api/v1/watchlist/rules/preview", "api.routes.watchlist_rules.count_matches"),
    ("POST", "/api/v1/search/semantic", "api.routes.search.busqueda.buscar_por_texto"),
]

#: Los nombres con que una ruta de búsqueda recibe su texto.
_CAMPOS_DE_TEXTO = {"q", "frase", "ficha"}
_PREGUNTAR = "/api/v1/investigador/preguntar"
_CRIBA = "/api/v1/investigador/criba"
_ASK = "/api/v1/ask"

#: Rutas con uno de esos campos que no llevan cupo, y por qué.
_SIN_CUPO = {
    "/api/v1/empresas": "busca en el maestro de empresas, no en las licitaciones",
    "/api/v1/pursuits": "busca solo entre las oportunidades de la organización",
    "/api/v1/admin/revision/duplicados": "es de administración y busca en la cola de duplicados",
}

#: La ventana que exige el calendario; las demás rutas no la miran.
_VENTANA = {"desde": "2026-01-01", "hasta": "2026-01-31"}


def test_toda_ruta_con_texto_libre_lleva_cupo_o_dice_por_que_no() -> None:
    """Una ruta nueva con texto, en la dirección o en el cuerpo, entra en ``_BUSQUEDAS``,
    que es donde se prueba su cupo. Las tres que reciben una ficha llevan el suyo aparte."""
    contrato = app.openapi()

    def _campos(operacion: dict[str, Any]) -> set[str]:
        cuerpo = operacion.get("requestBody", {}).get("content", {}).get("application/json", {})
        modelo = str(cuerpo.get("schema", {}).get("$ref", "")).rpartition("/")[2]
        return {p["name"] for p in operacion.get("parameters", [])} | set(
            contrato["components"]["schemas"].get(modelo, {}).get("properties", {})
        )

    con_texto = {
        ruta
        for ruta, metodos in contrato["paths"].items()
        for operacion in metodos.values()
        if _CAMPOS_DE_TEXTO & _campos(operacion)
    }
    con_cupo = {_PREGUNTAR, _CRIBA, _ASK, *(ruta for _, ruta, _ in _BUSQUEDAS)}
    assert con_texto - con_cupo == set(_SIN_CUPO)


@pytest.fixture()
def sesiones(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cada petición es de la cuenta que diga su cabecera ``x-cuenta``."""

    def _principal(request: Request) -> dict[str, Any]:
        return {"user_id": int(request.headers.get("x-cuenta", "1"))}

    async def _con_organizacion(ctx: dict[str, Any], _: int | None) -> dict[str, Any]:
        return {**ctx, "organization_id": 7}

    monkeypatch.setitem(app.dependency_overrides, require_any_auth, _principal)
    monkeypatch.setattr("api.routes.watchlist_rules.resolve_organization_ctx", _con_organizacion)
    monkeypatch.setattr(
        "api.tenancy.resolve_organization_ctx", lambda ctx, org, **_: _con_organizacion(ctx, org)
    )
    monkeypatch.setattr("api.routes._analytics_resumen.get_last_seen_ts", lambda **_: None)
    monkeypatch.setattr("api.cache_http.get_signal_timestamp", lambda: "sin-ingesta")


async def _buscar(metodo: str, ruta: str, q: str, cuenta: int = 1) -> httpx.Response:
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app), base_url="http://testserver"
    ) as cliente:
        cabeceras = {"x-cuenta": str(cuenta)}
        ruta = ruta.format(empresa_id=1)
        if metodo == "POST":  # Una regla llama ``keyword`` a su texto.
            return await cliente.post(ruta, json={"q": q, "keyword": q}, headers=cabeceras)
        return await cliente.get(ruta, params={"q": q, **_VENTANA}, headers=cabeceras)


class _Lentas:
    """``list_cursor`` de pega: las búsquedas de ``lenta`` esperan a ``soltar``."""

    def __init__(self) -> None:
        self.soltar = threading.Event()
        self.vistas: list[str] = []

    def __call__(self, filtros: Any, **_: object) -> list[Any]:
        self.vistas.append(filtros.q)
        if filtros.q == "lenta":
            self.soltar.wait(5)
        return []

    async def ocupar(self, n: int) -> list[asyncio.Task[httpx.Response]]:
        tareas = [asyncio.create_task(_buscar(*_BUSQUEDAS[0][:2], "lenta")) for _ in range(n)]
        while len(self.vistas) < n:
            await asyncio.sleep(0.01)
        return tareas


@pytest.fixture()
def lentas(sesiones: None, monkeypatch: pytest.MonkeyPatch) -> Any:
    espia = _Lentas()
    monkeypatch.setattr(_BUSQUEDAS[0][2], espia)
    yield espia
    espia.soltar.set()


def test_una_cuenta_con_su_cupo_de_busquedas_lleno_no_frena_a_las_demas(
    lentas: _Lentas, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cupo_busqueda, "ESPERA_S", 0.05)

    async def main() -> None:
        en_curso = await lentas.ocupar(cupo_busqueda.MAX_POR_CUENTA)
        for metodo, ruta, _ in _BUSQUEDAS:
            rechazo = await _buscar(metodo, ruta, "otra")
            assert rechazo.status_code == 429, ruta
            assert "Retry-After" in rechazo.headers
        assert "otra" not in lentas.vistas

        ruta_listado = _BUSQUEDAS[0][:2]
        assert (await _buscar(*ruta_listado, "otra", cuenta=2)).status_code == 200
        assert (await _buscar(*ruta_listado, "")).status_code == 200, "sin texto no hay cupo"

        lentas.soltar.set()
        assert {r.status_code for r in await asyncio.gather(*en_curso)} == {200}
        assert (await _buscar(*ruta_listado, "otra")).status_code == 200

    asyncio.run(main())


_DETALLE = "/api/v1/watchlist/rules/{}/matches"


@pytest.fixture()
def techos_del_detalle(sesiones: None, monkeypatch: pytest.MonkeyPatch) -> dict[str, int | None]:
    """El techo con el que se consulta cada regla guardada, por su texto."""
    techos: dict[str, int | None] = {}
    reglas = [WatchlistRule(id=n, keyword=k) for n, k in enumerate(["servicios", "ia", None], 1)]

    def _detalle(regla: WatchlistRule, _: int) -> tuple[list[Any], int]:
        techos[str(regla.keyword)] = connection._techo_sentencia.get()
        return [], 0

    monkeypatch.setattr("api.routes.watchlist_rules.list_rules", lambda *_: reglas)
    monkeypatch.setattr("api.routes.watchlist_rules.detalle_con_total", _detalle)
    return techos


def test_el_detalle_de_una_regla_con_texto_gasta_un_hueco_de_busqueda(
    techos_del_detalle: dict[str, int | None], lentas: _Lentas, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cupo_busqueda, "ESPERA_S", 0.05)

    async def main() -> None:
        en_curso = await lentas.ocupar(cupo_busqueda.MAX_POR_CUENTA)
        assert (await _buscar("GET", _DETALLE.format(1), "")).status_code == 429
        assert (await _buscar("GET", _DETALLE.format(3), "")).status_code == 200, "sin texto"
        lentas.soltar.set()
        await asyncio.gather(*en_curso)

    asyncio.run(main())
    assert set(techos_del_detalle) == {"None"}


def test_el_detalle_de_una_regla_lleva_el_techo_de_su_texto_o_el_de_la_analitica(
    techos_del_detalle: dict[str, int | None], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "API_ANALYTICS_STATEMENT_TIMEOUT_MS", 15_000)
    for n in (1, 2, 3):
        assert asyncio.run(_buscar("GET", _DETALLE.format(n), "")).status_code == 200

    assert techos_del_detalle == {"servicios": 15_000, "ia": 10_000, "None": 15_000}


def test_comparar_con_una_regla_guardada_cuenta_tambien_el_texto_de_esa_regla(
    techos_del_detalle: dict[str, int | None], lentas: _Lentas, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La propuesta ya no lleva texto; la guardada, que también se consulta, sí."""
    monkeypatch.setattr(cupo_busqueda, "ESPERA_S", 0.05)
    techos: list[int | None] = []
    monkeypatch.setattr("api.routes.watchlist_rules.count_matches", lambda _: 0)
    monkeypatch.setattr("api.routes.watchlist_rules.serie_semanal", lambda _: [])
    monkeypatch.setattr(
        "api.routes.watchlist_rules.revisar_omitidas",
        lambda *_: techos.append(connection._techo_sentencia.get()),
    )

    async def comparar(guardada: int) -> int:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://testserver"
        ) as cliente:
            ruta = f"/api/v1/watchlist/rules/preview?comparar_regla_id={guardada}"
            # En su propia tarea, como en el servidor: el techo muere con ella.
            peticion = asyncio.create_task(cliente.post(ruta, json={"cpv_prefix": "72"}))
            return (await peticion).status_code

    async def main() -> None:
        assert [await comparar(n) for n in (1, 2, 3)] == [200, 200, 200]
        en_curso = await lentas.ocupar(cupo_busqueda.MAX_POR_CUENTA)
        assert [await comparar(n) for n in (1, 3)] == [429, 200]
        lentas.soltar.set()
        await asyncio.gather(*en_curso)

    asyncio.run(main())
    assert techos[:3] == [None, 10_000, None]


@pytest.mark.parametrize(
    ("ruta", "consulta", "respuesta", "cuerpo"),
    [
        (
            _PREGUNTAR,
            "preguntas.responder",
            RespuestaInvestigador(salida="sin_datos"),
            lambda ficha: {"ficha": ficha},
        ),
        (_CRIBA, "preguntas.dibujar", Criba(), lambda ficha: {"ficha": ficha}),
        (_CRIBA, "preguntas.dibujar", Criba(), lambda ficha: {"pasos": [{}, ficha]}),
        (
            _ASK,
            "contexto_ficha.contexto_de_ficha",
            ([], ""),
            lambda ficha: {"question": "¿Cuántos hay?", "ficha": ficha},
        ),
    ],
    ids=["la respuesta", "su dibujo", "los recuentos del dibujo", "el asistente"],
)
def test_una_pregunta_del_investigador_gasta_hueco_por_el_texto_de_su_ficha(
    ruta: str,
    consulta: str,
    respuesta: RespuestaInvestigador | Criba | tuple[list[Any], str],
    cuerpo: Callable[[dict[str, Any]], dict[str, Any]],
    lentas: _Lentas,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(cupo_busqueda, "ESPERA_S", 0.05)
    monkeypatch.setattr(settings, "API_ANALYTICS_STATEMENT_TIMEOUT_MS", 15_000)
    monkeypatch.setattr(preguntas, "preguntas_activas", lambda _: True)
    monkeypatch.setattr("services.investigador.busqueda.semantica_activa", lambda _: False)
    monkeypatch.setattr("api.routes.ask._fuentes_organizacion", lambda *_: [])
    monkeypatch.setattr("llm.client.stream_llm_response", lambda **_: iter(["Una."]))
    techos: list[int | None] = []

    def _consultar(*_: object, **__: object) -> object:
        techos.append(connection._techo_sentencia.get())
        return respuesta

    monkeypatch.setattr(f"services.investigador.{consulta}", _consultar)

    async def preguntar(**ficha: Any) -> int:
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app), base_url="http://testserver"
        ) as cliente:
            peticion = asyncio.create_task(cliente.post(ruta, json=cuerpo(ficha)))
            return (await peticion).status_code

    async def main() -> None:
        # Varios textos son alternativas: manda el que no puede usar el índice.
        for ficha in ({"texto": ["servicios"]}, {"texto": ["servicios", "ia"]}, {"baja_min": 20}):
            assert await preguntar(**ficha) == 200
        en_curso = await lentas.ocupar(cupo_busqueda.MAX_POR_CUENTA)
        assert await preguntar(texto=["servicios"]) == 429
        assert await preguntar(organos=["INTA"]) == 429
        assert await preguntar(baja_min=20) == 200, "sin texto"
        lentas.soltar.set()
        await asyncio.gather(*en_curso)

    asyncio.run(main())
    assert techos == [15_000, 10_000, 15_000, 15_000]


def test_una_frase_lleva_el_techo_del_texto_que_acaba_buscando(
    sesiones: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    """De «IA en Madrid» se busca «ia»; la comunidad va en su propio filtro."""
    techos: list[int | None] = []

    def _detalle(*_: object) -> tuple[list[Any], int]:
        techos.append(connection._techo_sentencia.get())
        return [], 0

    monkeypatch.setattr("api.routes.watchlist_rules.detalle_con_total", _detalle)
    monkeypatch.setattr("api.routes.watchlist_rules.serie_semanal", lambda _: [])
    with TestClient(app) as cliente:
        for frase in ("IA en Madrid", "SAP en Madrid"):
            respuesta = cliente.post("/api/v1/watchlist/rules/preview", json={"frase": frase})
            assert respuesta.status_code == 200, respuesta.text

    assert techos == [10_000, None]


def test_quien_teclea_deprisa_espera_su_hueco_en_vez_de_recibir_un_429(lentas: _Lentas) -> None:
    async def main() -> None:
        en_curso = await lentas.ocupar(cupo_busqueda.MAX_POR_CUENTA)
        ultima = asyncio.create_task(_buscar(*_BUSQUEDAS[0][:2], "servicios"))
        await asyncio.sleep(0.1)
        assert "servicios" not in lentas.vistas
        lentas.soltar.set()
        assert (await ultima).status_code == 200
        await asyncio.gather(*en_curso)

    asyncio.run(main())


def test_una_respuesta_ya_calculada_se_sirve_con_el_cupo_lleno(
    lentas: _Lentas, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cupo_busqueda, "ESPERA_S", 0.05)
    monkeypatch.setattr(
        "api.routes.analytics.get_vencimientos",
        lambda _: VencimientosResult(**_VENTANA, kpis=VencimientosKpis(hoy="2026-01-01")),
    )
    calendario = ("GET", "/api/v1/analytics/calendario/vencimientos")

    async def main() -> None:
        assert (await _buscar(*calendario, "ya calculada")).status_code == 200
        en_curso = await lentas.ocupar(cupo_busqueda.MAX_POR_CUENTA)
        assert (await _buscar(*calendario, "ya calculada")).status_code == 200
        assert (await _buscar(*calendario, "sin calcular")).status_code == 429
        lentas.soltar.set()
        await asyncio.gather(*en_curso)

    asyncio.run(main())


def test_las_busquedas_en_espera_de_una_cuenta_tienen_tope(
    lentas: _Lentas, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(cupo_busqueda, "MAX_EN_ESPERA", 2, raising=False)
    listado = _BUSQUEDAS[0][:2]

    async def main() -> None:
        en_curso = await lentas.ocupar(cupo_busqueda.MAX_POR_CUENTA)
        esperan = [asyncio.create_task(_buscar(*listado, "servicios")) for _ in range(2)]
        await asyncio.sleep(0.1)
        async with asyncio.timeout(2):
            assert (await _buscar(*listado, "servicios")).status_code == 429
        assert (await _buscar(*listado, "servicios", cuenta=2)).status_code == 200
        lentas.soltar.set()
        assert {r.status_code for r in await asyncio.gather(*en_curso, *esperan)} == {200}
        assert (await _buscar(*listado, "servicios")).status_code == 200

    asyncio.run(main())


def test_un_texto_corto_no_sube_el_techo_mas_estricto_de_la_analitica(
    sesiones: None, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "API_ANALYTICS_STATEMENT_TIMEOUT_MS", 8_000)
    techos: list[int | None] = []

    def _cancelada(*_: object, **__: object) -> None:
        techos.append(connection._techo_sentencia.get())
        raise QueryCanceled

    monkeypatch.setattr("api.routes._analytics_resumen.get_resumen_novedades_desde", _cancelada)
    asyncio.run(_buscar("GET", "/api/v1/analytics/resumen/novedades", "ia"))

    assert techos == [8_000]


def test_una_busqueda_cancelada_mientras_espera_no_llega_a_consultar() -> None:
    async def _se_fue() -> dict[str, str]:
        return {"type": "http.disconnect"}

    async def main() -> None:
        peticion = Request({"type": "http", "headers": []}, _se_fue)
        with pytest.raises(HTTPException):
            async with cupo_busqueda.cupo_de_busqueda(peticion, {"user_id": 1}, "servicios"):
                pytest.fail("nadie espera la respuesta")
        assert not cupo_busqueda._cupos, "el hueco se devuelve"

    asyncio.run(main())


@pytest.mark.parametrize(("metodo", "ruta", "consulta"), _BUSQUEDAS)
@pytest.mark.parametrize(("q", "techo"), [("ia", 10_000), ("...", 10_000), ("sap", None)])
def test_un_texto_sin_tres_letras_seguidas_lleva_un_techo_corto(
    sesiones: None,
    monkeypatch: pytest.MonkeyPatch,
    metodo: str,
    ruta: str,
    consulta: str,
    q: str,
    techo: int | None,
) -> None:
    techos: list[int | None] = []

    def _cancelada(*_: object, **__: object) -> None:
        techos.append(connection._techo_sentencia.get())
        raise QueryCanceled

    monkeypatch.setattr(consulta, _cancelada)

    respuesta = asyncio.run(_buscar(metodo, ruta, q))

    assert techos == [techo]
    assert respuesta.status_code == 503
    assert respuesta.json()["type"].endswith("query-timeout")


# ── ALLOW_SELF_REGISTRATION ──────────────────────────────────────────────────


@pytest.mark.parametrize("env", ["prod", "staging"])
def test_el_alta_abierta_impide_arrancar_en_prod_y_staging(env: str) -> None:
    with pytest.raises(Exception, match="ALLOW_SELF_REGISTRATION"):
        _prod_settings(ENV=env, ALLOW_SELF_REGISTRATION=True)


def test_el_alta_abierta_sigue_valiendo_en_dev_y_apagada_en_prod() -> None:
    assert _prod_settings(ENV="dev", ALLOW_SELF_REGISTRATION=True).ALLOW_SELF_REGISTRATION
    assert not _prod_settings(ENV="prod").ALLOW_SELF_REGISTRATION


def test_el_alta_abierta_no_acepta_las_invitaciones_de_la_direccion() -> None:
    """Sin probar el buzón, quien registra primero la dirección heredaba sus invitaciones."""
    with (
        patch.object(registro.settings, "ALLOW_SELF_REGISTRATION", True),
        patch.object(registro, "get_user_by_email", return_value=None),
        patch.object(registro, "create_user", return_value=7),
        patch.object(registro, "_activar_invitaciones") as activar,
        patch.object(registro, "_set_session_cookie"),
        patch.object(registro, "log_access"),
    ):
        respuesta = TestClient(app).post(
            "/api/v1/auth/register",
            json={
                "email": "alta@example.com",
                "password": "AltaAbierta2026Segura",  # pragma: allowlist secret # gitleaks:allow
            },
        )

    assert respuesta.status_code == 201, respuesta.text
    activar.assert_not_called()
