"""IP del cliente tras Vercel y Render: opción B del RFC 2026-10-24.

Con el secreto que Vercel añade al reenviar ``/api/*`` (``web/vercel.json``) y que
manda el prefetch SSR, la API toma la IP del visitante de ``x-real-ip``. Sin él, o
con uno que no casa, el fallo de configuración degrada al peer, no bloquea.
"""

from __future__ import annotations

import hmac
import json
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from pydantic import SecretStr
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route
from starlette.testclient import TestClient

import api.middleware as mw
from api._middleware_ratelimit import ORIGEN_MAX_CALLS, PUBLIC_MAX_CALLS, _rate_bucket
from api.middleware import CABECERA_SECRETO_ORIGEN, ObservabilityMiddleware, _trusted_client_ip
from config.settings import Settings

SECRETO = "a" * 64
SECRETO_ANTERIOR = "b" * 64
VISITANTE = "81.33.120.45"
OTRO_VISITANTE = "88.12.7.200"
NODO_RENDER = "10.192.214.29"
FALSA = "6.6.6.6"


def _settings_con_secretos(actual: str = SECRETO, anterior: str = "") -> SimpleNamespace:
    return SimpleNamespace(
        FORWARDED_ALLOW_IPS="127.0.0.1",
        API_ORIGIN_SECRET=SecretStr(actual),
        API_ORIGIN_SECRET_PREVIOUS=SecretStr(anterior),
    )


def _con_settings(settings_doble: object) -> Any:
    return patch.dict("sys.modules", {"config": MagicMock(settings=settings_doble)})


def _peticion(cabeceras: dict[str, str]) -> Request:
    return Request(
        {
            "type": "http",
            "method": "GET",
            "path": "/api/v1/auth/me",
            "headers": [(k.lower().encode(), v.encode()) for k, v in cabeceras.items()],
            "client": (NODO_RENDER, 47742),
        }
    )


def _ip(cabeceras: dict[str, str], settings_doble: object) -> str:
    with _con_settings(settings_doble):
        return _trusted_client_ip(_peticion(cabeceras))


@pytest.mark.parametrize(
    ("secreto", "real_ip", "xff", "esperada"),
    [
        (SECRETO, VISITANTE, f"{OTRO_VISITANTE}, 3.120.10.20, {NODO_RENDER}", VISITANTE),
        (SECRETO, OTRO_VISITANTE, None, OTRO_VISITANTE),
        (SECRETO, None, f"{VISITANTE}, 172.71.150.7, {NODO_RENDER}", VISITANTE),
        (SECRETO, "no-es-una-ip", "tampoco", NODO_RENDER),
        ("c" * 64, FALSA, None, NODO_RENDER),
        (SECRETO[:-1], FALSA, None, NODO_RENDER),
        (None, FALSA, FALSA, NODO_RENDER),
        (SECRETO_ANTERIOR, VISITANTE, None, NODO_RENDER),
    ],
    ids=[
        "x-real-ip",
        "otro-visitante",
        "sin-x-real-ip-primer-salto",
        "sin-ip-utilizable",
        "secreto-invalido",
        "prefijo-del-secreto",
        "sin-secreto",
        "rotacion-terminada",
    ],
)
def test_la_ip_declarada_solo_vale_con_el_secreto(
    secreto: str | None, real_ip: str | None, xff: str | None, esperada: str
) -> None:
    declaradas = {CABECERA_SECRETO_ORIGEN: secreto, "X-Real-IP": real_ip, "X-Forwarded-For": xff}
    cabeceras = {k: v for k, v in declaradas.items() if v is not None}
    assert _ip(cabeceras, _settings_con_secretos()) == esperada


@pytest.mark.parametrize(
    ("settings_doble", "valor"),
    [
        # El literal que manda el transform de Vercel si la variable no existe allí.
        (_settings_con_secretos(actual=""), "$API_ORIGIN_SECRET"),
        (_settings_con_secretos(actual=""), ""),
        # Los dobles de settings de otros tests no declaran los secretos.
        (SimpleNamespace(FORWARDED_ALLOW_IPS="127.0.0.1"), SECRETO),
    ],
    ids=["literal-de-vercel", "cabecera-vacia", "settings-sin-campos"],
)
def test_sin_secreto_configurado_no_hay_verificacion(settings_doble: object, valor: str) -> None:
    cabeceras = {CABECERA_SECRETO_ORIGEN: valor, "X-Real-IP": FALSA}
    assert _ip(cabeceras, settings_doble) == NODO_RENDER


@pytest.mark.parametrize("secreto", [SECRETO, SECRETO_ANTERIOR], ids=["vigente", "anterior"])
def test_en_rotacion_valen_los_dos_y_se_comparan_siempre_ambos(secreto: str) -> None:
    """Sin cortar al primer acierto: cuánto tarda no dice cuál casó."""
    settings_doble = _settings_con_secretos(anterior=SECRETO_ANTERIOR)
    cabeceras = {CABECERA_SECRETO_ORIGEN: secreto, "X-Real-IP": VISITANTE}
    with patch("api.middleware.hmac.compare_digest", wraps=hmac.compare_digest) as cmp:
        assert _ip(cabeceras, settings_doble) == VISITANTE
    assert cmp.call_count == 2


@pytest.mark.parametrize(
    ("cabeceras", "cubo", "tope"),
    [
        ({CABECERA_SECRETO_ORIGEN: SECRETO}, "origen", ORIGEN_MAX_CALLS),
        ({CABECERA_SECRETO_ORIGEN: SECRETO, "X-Real-IP": "no-es-una-ip"}, "origen", None),
        # La salida de Vercel sigue siendo un cliente más, con su tope.
        (
            {CABECERA_SECRETO_ORIGEN: SECRETO, "X-Forwarded-For": f"{VISITANTE}, {NODO_RENDER}"},
            f"publico:ip:{VISITANTE}",
            PUBLIC_MAX_CALLS,
        ),
        ({}, f"publico:ip:{NODO_RENDER}", PUBLIC_MAX_CALLS),
        ({CABECERA_SECRETO_ORIGEN: "c" * 64}, f"publico:ip:{NODO_RENDER}", PUBLIC_MAX_CALLS),
    ],
    ids=["sin-ip", "ip-no-valida", "salida-de-vercel", "sin-secreto", "secreto-invalido"],
)
def test_la_web_acreditada_sin_visitante_no_comparte_cubo_con_el_nodo(
    cabeceras: dict[str, str], cubo: str, tope: int | None
) -> None:
    with _con_settings(_settings_con_secretos()):
        clave, aplicado = _rate_bucket("/api/v1/publico/hubs", mw._client_key(_peticion(cabeceras)))
    assert clave == cubo
    assert aplicado == (tope or ORIGEN_MAX_CALLS)


def test_el_cupo_de_la_web_pasa_de_lo_que_suman_los_nodos_del_proxy() -> None:
    """Seis nodos medidos: con menos, la web tendría menos cuota que sin acreditarse."""
    assert ORIGEN_MAX_CALLS > 6 * PUBLIC_MAX_CALLS


def test_el_access_log_lleva_la_ip_verificada_y_no_el_secreto() -> None:
    async def handler(request: Request) -> Response:
        return JSONResponse({"ok": True})

    app = Starlette(routes=[Route("/api/v1/auth/me", handler)])
    app.add_middleware(ObservabilityMiddleware)
    cabeceras = {
        CABECERA_SECRETO_ORIGEN: SECRETO,
        "X-Real-IP": VISITANTE,
        "X-Forwarded-For": f"{FALSA}, 7.7.7.7",
    }
    with (
        _con_settings(_settings_con_secretos()),
        patch("api.middleware.log") as log_middleware,
    ):
        respuesta = TestClient(app).get("/api/v1/auth/me", headers=cabeceras)
    assert respuesta.status_code == 200

    assert SECRETO not in repr(log_middleware.mock_calls)
    (acceso,) = [
        c.kwargs for c in log_middleware.info.call_args_list if c.args == ("http_request",)
    ]
    assert acceso["client_ip"] == VISITANTE


def test_sentry_no_envia_la_cabecera_del_secreto() -> None:
    from observability.sentry import _strip_pii

    evento: Any = {"request": {"headers": {CABECERA_SECRETO_ORIGEN: SECRETO, "Host": "x"}}}
    assert SECRETO not in repr(_strip_pii(evento, {}))


@pytest.mark.parametrize("campo", ["API_ORIGIN_SECRET", "API_ORIGIN_SECRET_PREVIOUS"])
def test_secreto_corto_no_arranca(campo: str) -> None:
    with pytest.raises(ValueError, match=campo):
        Settings(ENV="dev", DATABASE_URL="", **{campo: "corto"})


def test_settings_acepta_vacio_y_largo_y_no_lo_imprime() -> None:
    s = Settings(ENV="dev", DATABASE_URL="", API_ORIGIN_SECRET=SECRETO)
    assert s.API_ORIGIN_SECRET.get_secret_value() == SECRETO
    assert s.API_ORIGIN_SECRET_PREVIOUS.get_secret_value() == ""
    assert SECRETO not in repr(s)
    assert SECRETO not in str(s.API_ORIGIN_SECRET)


def test_la_sesion_guarda_la_ip_del_visitante() -> None:
    from api.routes.auth import comun as auth_routes

    peticion = _peticion({CABECERA_SECRETO_ORIGEN: SECRETO, "X-Real-IP": VISITANTE})
    with (
        _con_settings(_settings_con_secretos()),
        patch.object(auth_routes, "create_session", return_value="tok") as crear,
        # `shared.signing` cachea sus claves: con la caché fría las leería de este
        # doble de `config` y fallaría según qué test hubiera firmado antes.
        patch.object(auth_routes, "_csrf_for_session", return_value="csrf"),
    ):
        auth_routes._set_session_cookie(Response(), 7, peticion)
    assert crear.call_args.kwargs["ip"] == VISITANTE


class TestFrontendMandaLaMismaCabecera:
    """Vercel y el SSR tienen que usar el nombre que verifica la API."""

    _WEB = Path(__file__).resolve().parent.parent / "web"

    def test_vercel_json_pone_el_secreto_en_api(self) -> None:
        config = json.loads((self._WEB / "vercel.json").read_text(encoding="utf-8"))
        rutas = [r for r in config.get("routes", []) if str(r.get("src", "")).startswith("^/api/")]
        assert len(rutas) == 1, "web/vercel.json necesita una ruta de /api/* con el transform"
        (ruta,) = rutas
        # Sin `continue` la ruta se quedaría con /api/* y el rewrite de
        # next.config.ts no llegaría a reenviarlo.
        assert ruta.get("continue") is True
        assert "dest" not in ruta
        # Primero se borra lo que mande el visitante; luego se pone el secreto.
        cabecera = {"type": "request.headers", "target": {"key": CABECERA_SECRETO_ORIGEN}}
        assert ruta["transforms"][:2] == [
            {**cabecera, "op": "delete"},
            {**cabecera, "op": "set", "args": "$API_ORIGIN_SECRET", "env": ["API_ORIGIN_SECRET"]},
        ]

    def test_el_servidor_de_next_manda_la_misma_cabecera(self) -> None:
        fuente = (self._WEB / "src" / "lib" / "cabeceras-origen.ts").read_text(encoding="utf-8")
        assert f'"{CABECERA_SECRETO_ORIGEN}"' in fuente
        assert "process.env.API_ORIGIN_SECRET" in fuente
        assert "NEXT_PUBLIC_API_ORIGIN_SECRET" not in fuente

    def test_todo_fetch_directo_del_servidor_de_next_se_acredita(self) -> None:
        """Y no sigue redirecciones: el secreto solo va a la API."""
        # Donde se define, y el cliente tipado, que lo usa el navegador.
        ajenos = {"runtime-config.ts", "api-client.ts"}
        directos = {
            fichero.relative_to(self._WEB).as_posix(): fuente
            for fichero in (self._WEB / "src").rglob("*.ts*")
            if "__tests__" not in fichero.parts
            and fichero.name not in ajenos
            and "origenApi()" in (fuente := fichero.read_text(encoding="utf-8"))
        }
        assert "src/lib/server-prefetch.ts" in directos
        sin_acreditar = [
            nombre
            for nombre, fuente in directos.items()
            if "cabecerasDeOrigen(" not in fuente or 'redirect: "error"' not in fuente
        ]
        assert sin_acreditar == []
