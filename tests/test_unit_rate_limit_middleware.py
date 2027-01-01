"""``RateLimitMiddleware``: de qué cubo sale cada petición y con qué tope.

Una ``X-API-Key`` inventada no abre cubo propio ni esquiva los topes de la IP, y
los endpoints pesados llevan el suyo: con uno solo por cliente, cargar el
dashboard dejaba sin exportaciones a quien no había exportado nada.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterator

import pytest
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse, Response
from starlette.routing import Route
from starlette.testclient import TestClient

import api.middleware as mw
from api.auth import hash_api_key
from api.middleware import RateLimitMiddleware, _regla_pesada
from services.rate_limiting import ip_de_cuota

_VIVA = "clave-viva-de-un-cliente"  # pragma: allowlist secret
_SOLICITUDES = "/api/v1/publico/solicitudes-acceso"
_IP = "198.51.100.7"


class _Limitador:
    """Cuenta de verdad por clave: ``check`` permite hasta ``max_calls`` y niega el resto."""

    def __init__(self) -> None:
        self.cuentas: Counter[str] = Counter()
        self.consultas: list[tuple[str, int]] = []

    def check(self, key: str, *, max_calls: int = 120, window_seconds: float = 60.0) -> bool:
        self.consultas.append((key, max_calls))
        if self.cuentas[key] >= max_calls:
            return False
        self.cuentas[key] += 1
        return True


@pytest.fixture(autouse=True)
def limitador(monkeypatch: pytest.MonkeyPatch) -> Iterator[_Limitador]:
    doble = _Limitador()
    monkeypatch.setattr(mw, "get_rate_limiter", lambda: doble)
    monkeypatch.setattr(mw, "_hilos_cuota", None)
    mw.reset_tier_cache()
    yield doble
    mw.reset_tier_cache()


@pytest.fixture(autouse=True)
def lecturas(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """La BD de claves: solo existe ``_VIVA``, con un tope de 7. Devuelve lo que se le consulta."""
    vistas: list[str] = []

    def tier(key_hash: str) -> tuple[bool, int | None]:
        vistas.append(key_hash)
        return (True, 7) if key_hash == hash_api_key(_VIVA) else (False, None)

    monkeypatch.setattr("db.repositories.api_keys.tier_de_clave_por_hash", tier)
    return vistas


async def _ok(request: Request) -> Response:
    return JSONResponse({"ok": True})


_app = Starlette(routes=[Route("/{camino:path}", _ok, methods=["GET", "POST"])])
_app.add_middleware(RateLimitMiddleware)


def _pedir(ruta: str, *, ip: str = _IP, clave: str | None = None, metodo: str = "GET") -> int:
    cliente = TestClient(_app, client=(ip, 50000), follow_redirects=False)
    cabeceras = {"X-API-Key": clave} if clave else {}
    return cliente.request(metodo, ruta, headers=cabeceras).status_code


def _inventada(i: int) -> str:
    return f"inventada-{i}"


@pytest.mark.parametrize(
    ("ruta", "metodo", "clave", "tope", "corte", "cubo"),
    [
        pytest.param(
            "/api/v1/algo", "GET", _inventada, 120, 429, f"api:ip:{_IP}", id="tope_global"
        ),
        pytest.param(
            "/api/v1/algo",
            "GET",
            lambda i: None if i % 2 else _inventada(i),
            120,
            429,
            f"api:ip:{_IP}",
            id="inventada_como_no_traer_cabecera",
        ),
        pytest.param(
            "/api/v1/ask",
            "POST",
            _inventada,
            10,
            429,
            f"pesado:/api/v1/ask:api:ip:{_IP}",
            id="endpoint_pesado",
        ),
        # Pasado el tope, el corte del formulario redirige a la página de gracias.
        pytest.param(
            _SOLICITUDES, "POST", _inventada, 5, 303, f"solicitudes:ip:{_IP}", id="formulario"
        ),
        # Es anónimo: una clave viva tampoco le da el tope de su tier.
        pytest.param(
            _SOLICITUDES,
            "POST",
            lambda i: _VIVA,
            5,
            303,
            f"solicitudes:ip:{_IP}",
            id="formulario_con_clave_viva",
        ),
    ],
)
def test_las_claves_no_evaden_el_tope_de_la_ip(
    limitador: _Limitador,
    ruta: str,
    metodo: str,
    clave: Callable[[int], str | None],
    tope: int,
    corte: int,
    cubo: str,
) -> None:
    codigos = [_pedir(ruta, clave=clave(i), metodo=metodo) for i in range(tope + 3)]

    assert codigos == [200] * tope + [corte] * 3
    assert set(limitador.cuentas) == {cubo}


def test_una_clave_repetida_e_inexistente_solo_cuesta_una_lectura(lecturas: list[str]) -> None:
    for _ in range(20):
        _pedir("/api/v1/algo", clave="siempre-la-misma")

    assert len(lecturas) == 1


def test_una_clave_viva_tiene_su_cubo_y_el_tope_de_su_tier_desde_cualquier_ip(
    limitador: _Limitador,
) -> None:
    codigos = [_pedir("/api/v1/algo", ip=f"198.51.100.{i}", clave=_VIVA) for i in range(1, 11)]

    assert codigos == [200] * 7 + [429] * 3, "el tier de la clave fija el tope (7)"
    [cubo] = limitador.cuentas  # la IP no gasta la suya
    assert cubo.startswith("apikey:")
    assert _VIVA not in cubo, "el token no sale a la clave del limitador"


@pytest.mark.parametrize(
    ("ip", "cuota"),
    [
        ("2001:db8:1:2:aaaa:bbbb:cccc:dddd", "2001:db8:1:2::/64"),
        ("2001:db8:1:2::1", "2001:db8:1:2::/64"),
        ("2001:db8:1:3::1", "2001:db8:1:3::/64"),
        ("203.0.113.9", "203.0.113.9"),
        ("::ffff:203.0.113.9", "203.0.113.9"),
        ("unknown", "unknown"),
    ],
)
def test_ip_de_cuota_agrupa_ipv6_por_64_y_deja_el_resto(ip: str, cuota: str) -> None:
    assert ip_de_cuota(ip) == cuota


def test_direcciones_ipv6_de_un_mismo_64_comparten_cubo(limitador: _Limitador) -> None:
    codigos = [_pedir("/api/v1/algo", ip=f"2001:db8:1:2:{i:x}::{i:x}") for i in range(1, 123)]

    assert codigos == [200] * 120 + [429] * 2
    assert set(limitador.cuentas) == {"api:ip:2001:db8:1:2::/64"}


# ── Endpoints pesados ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("ruta", "tope"),
    [
        ("/api/v1/licitaciones", None),
        ("/api/v1/exports/download", 10),
        ("/api/v1/licitaciones/EXP-1/ficha-pliego/extract-async", 10),
        ("/api/v1/licitaciones/PA-S 2026/000058/ficha-pliego/extract-async", 10),
        ("/api/v1/licitaciones/123/guion", 10),
        ("/api/v1/licitaciones/123/ficha-pliego/estado", None),
        ("/api/v1/licitaciones/123/guion.pdf", None),
        ("/api/v1/publico/sitemap/entradas", 60),
        ("/api/v1/publico/licitaciones", None),
        ("/api/openapi.json", 10),
        ("/api/v1/organizations/7/alcance", 10),
        ("/api/v1/organizations/7/capabilities", None),
    ],
)
def test_que_rutas_son_pesadas(ruta: str, tope: int | None) -> None:
    regla = _regla_pesada(ruta)
    assert (regla and regla[1]) == tope


def test_cada_endpoint_pesado_lleva_su_cubo_y_el_trafico_normal_el_suyo(
    limitador: _Limitador,
) -> None:
    for ruta in (
        "/api/v1/licitaciones",
        "/api/v1/analytics/overview",
        "/api/v1/exports/download",
        "/api/v1/exports/download",
        "/api/v1/ask",
        "/api/v1/licitaciones/EXP-1/resumen",
        "/api/v1/licitaciones/PA-S 2026/000058/resumen",
    ):
        _pedir(ruta)

    *resto, una, otra = limitador.consultas
    exportacion = (f"pesado:/api/v1/exports/download:api:ip:{_IP}", 10)
    assert resto == [
        (f"api:ip:{_IP}", 120),
        (f"api:ip:{_IP}", 120),
        exportacion,
        exportacion,
        (f"pesado:/api/v1/ask:api:ip:{_IP}", 10),
    ]
    # La etiqueta sale del patrón, no de la petición: variar el id no estrena cubo.
    assert una == otra
    assert una[0].startswith("pesado:")
