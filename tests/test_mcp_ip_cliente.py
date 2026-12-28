"""Lo que el MCP pone en un ``ContextVar`` por petición: la IP del cliente y la cookie de login."""

from __future__ import annotations

import pytest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from mcp_server.auth.proveedor import ip_cliente, ligadura_navegador
from mcp_server.servidor import _CookieDeLogin, _ip_del_cliente, _IpDelCliente

_XFF, _CF = b"x-forwarded-for", b"cf-connecting-ip"


@pytest.mark.parametrize(
    ("par", "cabeceras", "esperada"),
    [
        # Render añade la IP del cliente al final; el par TCP es un nodo interno.
        ("10.19.4.7", [(_XFF, b"93.184.216.34")], "93.184.216.34"),
        # Lo que escribe quien llama va a la izquierda: gana el salto de la plataforma.
        ("10.19.4.7", [(_XFF, b"1.2.3.4, 93.184.216.34")], "93.184.216.34"),
        ("10.19.4.7", [(_XFF, b"1.2.3.4"), (_XFF, b"93.184.216.34")], "93.184.216.34"),
        # Un salto interno al final (otro proxy de la plataforma) se salta.
        ("10.19.4.7", [(_XFF, b"93.184.216.34, 10.0.0.2")], "93.184.216.34"),
        # Sin cabecera, el par TCP si es público.
        ("93.184.216.34", [], "93.184.216.34"),
        # Basura en la cabecera no rompe nada.
        ("10.1.1.1", [(_XFF, b"no-es-una-ip, 93.184.216.34, ")], "93.184.216.34"),
        # IPv6: por /64.
        ("10.1.1.1", [(_XFF, b"2a00:1450:4001:81b:1:2:3:4")], "2a00:1450:4001:81b::/64"),
        ("10.1.1.1", [(_XFF, b"2a00:1450:4001:81b:ffff::1")], "2a00:1450:4001:81b::/64"),
        # Desarrollo local: nada público, no hay límite por IP.
        ("127.0.0.1", [], None),
        ("testclient", [], None),
        (None, [], None),
        ("10.1.1.1", [(_XFF, b"192.168.0.4, 169.254.1.1")], None),
        # La cadena real tras Render: el último salto global es el borde de
        # Cloudflare (172.71.x); quien llama es lo que dice CF-Connecting-IP.
        (
            "10.19.4.7",
            [(_XFF, b"93.184.216.34, 172.71.1.2"), (_CF, b"93.184.216.34")],
            "93.184.216.34",
        ),
        (
            "10.19.4.7",
            [(_XFF, b"x, 172.71.1.2"), (_CF, b"2a00:1450:4001:81b::9")],
            "2a00:1450:4001:81b::/64",
        ),
        # Basura en CF-Connecting-IP: se vuelve a la cadena.
        ("10.19.4.7", [(_XFF, b"93.184.216.34"), (_CF, b"no-es-ip")], "93.184.216.34"),
        # Con un par público no hay proxy delante: la cabecera la escribiría el cliente.
        ("93.184.216.34", [(_XFF, b""), (_CF, b"1.2.3.4")], "93.184.216.34"),
    ],
)
def test_ip_del_cliente(
    par: str | None, cabeceras: list[tuple[bytes, bytes]], esperada: str | None
) -> None:
    cliente = None if par is None else (par, 12345)
    assert _ip_del_cliente({"type": "http", "headers": cabeceras, "client": cliente}) == esperada


def test_el_middleware_deja_la_ip_visible_en_el_handler_y_la_restablece() -> None:
    vistas: list[str | None] = []

    async def handler(_: Request) -> JSONResponse:
        vistas.append(ip_cliente.get())
        return JSONResponse({})

    app = Starlette(routes=[Route("/", handler)])
    app.add_middleware(_IpDelCliente)
    cliente = TestClient(app)
    cliente.get("/", headers={"X-Forwarded-For": "93.184.216.34"})
    cliente.get("/")  # el par de TestClient no es una IP: sin límite por IP
    assert vistas == ["93.184.216.34", None]
    assert ip_cliente.get() is None


def _app_con_cookie_de_login(
    segura: bool, valor: str | None
) -> tuple[TestClient, list[dict[str, str] | None]]:
    """``valor`` es lo que el proveedor deja en el cajón al redirigir a Google."""
    cajones: list[dict[str, str] | None] = []

    async def authorize(_: Request) -> RedirectResponse:
        cajon = ligadura_navegador.get()
        cajones.append(cajon)
        if cajon is not None and valor is not None:
            cajon["valor"] = valor
        return RedirectResponse("https://google.test/auth", status_code=302)

    async def otra(_: Request) -> JSONResponse:
        cajones.append(ligadura_navegador.get())
        return JSONResponse({})

    app = Starlette(routes=[Route("/authorize", authorize), Route("/otra", otra)])
    app.add_middleware(_CookieDeLogin, segura=segura)
    return TestClient(app, follow_redirects=False), cajones


@pytest.mark.parametrize("segura", [True, False], ids=["produccion", "desarrollo"])
def test_authorize_manda_la_cookie_de_ligadura_con_la_redireccion(segura: bool) -> None:
    cliente, cajones = _app_con_cookie_de_login(segura, valor="abc123")
    r = cliente.get("/authorize")
    assert r.status_code == 302
    assert r.headers["location"] == "https://google.test/auth"
    cookie = r.headers["set-cookie"]
    assert cookie.startswith("mcp_login=abc123;")
    # Solo viaja al callback de Google, no a JS y no entre sitios salvo en navegación.
    for atributo in ("Path=/oauth/google/callback", "HttpOnly", "SameSite=Lax", "Max-Age=600"):
        assert atributo in cookie
    assert ("Secure" in cookie) is segura
    assert cajones and ligadura_navegador.get() is None


def test_sin_valor_del_proveedor_o_en_otra_ruta_no_hay_cookie() -> None:
    """Un ``/authorize`` rechazado (cliente desconocido...) no llega a fijar valor alguno."""
    cliente, cajones = _app_con_cookie_de_login(segura=True, valor=None)
    assert "set-cookie" not in cliente.get("/authorize").headers
    assert "set-cookie" not in cliente.get("/otra").headers
    assert cajones[-1] is None  # fuera de /authorize no se abre cajón
