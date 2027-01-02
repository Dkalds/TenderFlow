"""Caché de los agregados globales de ``/competitive/*`` (sin BD).

- **Declaración**: qué rutas llevan ``@cache_response`` y con qué configuración,
  leído del AST para no depender de cómo la implemente ``shared/cache.py``.
- **Comportamiento**: con los servicios sustituidos por contadores, dos usuarios
  comparten un único cálculo y cambiar cualquier parámetro da otra entrada.
"""

from __future__ import annotations

import ast
import inspect
from collections.abc import Callable
from dataclasses import fields, replace
from datetime import date
from pathlib import Path
from typing import Any

import anyio
import pytest
from fastapi import Response
from pydantic import BaseModel

from api.routes import _analytics_forecast, _analytics_resumen, competitive, follows
from api.routes import analytics as analytics_routes
from services.segmento_renovaciones import Segmento
from shared.cache import reset_cache
from shared.metric_scope import MetricScope

#: Ruta cacheada → path con el que se registra.
_RUTAS_CACHEADAS = {
    "get_renovaciones": "/renovaciones",
    "get_renovaciones_resumen": "/renovaciones/resumen",
    "get_bajas": "/bajas",
    "get_baja_referencia": "/bajas/referencia",
    "get_cuota": "/cuota",
    "get_hhi": "/hhi",
    "get_perfil": "/empresas/{empresa_id}/perfil",
}

_HASTA_INGESTA = {"ttl": 3600, "user_scoped": False, "hasta_ingesta": True}


@pytest.fixture(autouse=True)
def _cache_vacia(monkeypatch: pytest.MonkeyPatch):
    """Vacía la caché de proceso y fija la señal de ingesta.

    La señal entra en la clave y su fichero lo comparten los procesos de
    ``pytest -n``: otro test que publica una ingesta la movería.
    """
    monkeypatch.setattr("api.cache_http.get_signal_timestamp", lambda: 0.0)
    reset_cache("analytics")
    yield
    reset_cache("analytics")


# ── Declaración ──────────────────────────────────────────────────────────────


def _funciones(modulo: Any) -> dict[str, ast.AsyncFunctionDef | ast.FunctionDef]:
    arbol = ast.parse(Path(modulo.__file__).read_text(encoding="utf-8"))
    return {
        nodo.name: nodo
        for nodo in arbol.body
        if isinstance(nodo, ast.FunctionDef | ast.AsyncFunctionDef)
    }


def _es_llamada_a(nodo: ast.expr, nombre: str) -> bool:
    if not isinstance(nodo, ast.Call):
        return False
    return nombre in (getattr(nodo.func, "id", None), getattr(nodo.func, "attr", None))


def _config_de_cache(nodo: ast.AsyncFunctionDef | ast.FunctionDef) -> dict[str, Any] | None:
    for decorador in nodo.decorator_list:
        if _es_llamada_a(decorador, "cache_response"):
            assert isinstance(decorador, ast.Call)
            assert not decorador.args, "la configuración va por nombre, como en /analytics/*"
            return {kw.arg: ast.literal_eval(kw.value) for kw in decorador.keywords}
    return None


@pytest.mark.parametrize("nombre", _RUTAS_CACHEADAS)
def test_los_agregados_globales_llevan_cache_compartida_bajo_el_router(nombre: str):
    funcion = _funciones(competitive)[nombre]
    # `@router.get` fuera y `@cache_response` dentro: FastAPI registra lo que
    # devuelve el decorador más externo.
    router, cache = funcion.decorator_list
    assert _es_llamada_a(router, "get")
    assert isinstance(router, ast.Call)
    assert ast.literal_eval(router.args[0]) == _RUTAS_CACHEADAS[nombre]
    assert _es_llamada_a(cache, "cache_response")
    # El riesgo de cambio de las renovaciones lo escribe el scoring de ML, que
    # no emite la señal de ingesta.
    assert _config_de_cache(funcion) == (
        {"ttl": 300, "user_scoped": False}
        if nombre.startswith("get_renovaciones")
        else _HASTA_INGESTA
    )


def test_el_ttl_es_el_de_la_analitica_global_hermana():
    """Misma caducidad que ``/analytics/competitors``: dos vistas del mismo mercado."""
    competidores = _config_de_cache(_funciones(analytics_routes)["competitors"])
    assert competidores == {**_HASTA_INGESTA, "cpu_bound": True}


def test_lo_que_depende_de_la_hora_o_del_usuario_no_espera_a_la_ingesta():
    """Con la entrada viva una hora, «para hoy» o el score de otro perfil saldrían viejos."""
    configs = {
        n: _config_de_cache(f)
        for modulo in (analytics_routes, _analytics_resumen, _analytics_forecast)
        for n, f in _funciones(modulo).items()
    }
    for nombre in (
        "overview",
        "resumen_hoy",
        "calendario_vencimientos",
        "scoring",
        "source_freshness",
        "forecast_retendering",
    ):
        config = configs[nombre]
        assert config is not None, nombre
        assert "hasta_ingesta" not in config, nombre
    con_senal = {n: c for n, c in configs.items() if c and c.get("hasta_ingesta")}
    assert con_senal
    assert [n for n, c in con_senal.items() if c["user_scoped"] is not False] == []


def test_lo_que_depende_del_usuario_no_se_comparte():
    """Watchlist, batallas o socios con una clave sin identidad se mezclarían."""
    configs = {n: _config_de_cache(f) for n, f in _funciones(competitive).items()}
    cacheadas = {n for n, config in configs.items() if config is not None}
    assert cacheadas == {*_RUTAS_CACHEADAS, "get_watchlist_movimientos"}
    # Sin `user_scoped`: vale el de por defecto, con la identidad en la clave.
    assert configs["get_watchlist_movimientos"] == {"ttl": 300, "hasta_ingesta": True}


# ── Comportamiento ───────────────────────────────────────────────────────────

_CTX_A = {"user_key": "usuario-a", "organization_id": 1, "user_id": 1}
_CTX_B = {"user_key": "usuario-b", "organization_id": 2, "user_id": 2}

#: Por ruta y parámetro: el valor de base y otro válido.
_PARAMETROS: dict[str, dict[str, tuple[Any, Any]]] = {
    "get_renovaciones": {
        "months": (6, 12),
        "empresa_id": (None, 7),
        "empresa_ids": (None, "7,8"),
        "segmento": (Segmento(), Segmento(tecnologias=("SAP",))),
        "en_prorroga": (False, True),
        "order_by": ("fecha", "score"),
        "limit": (200, 50),
        "offset": (0, 10),
    },
    "get_renovaciones_resumen": {
        "months": (12, 6),
        "segmento": (Segmento(), Segmento(tecnologias=("SAP",))),
    },
    "get_bajas": {
        "group_by": ("empresa", "organo"),
        "min_contratos": (3, 4),
        "cpv": (None, "72"),
        "ccaa": (None, "Madrid"),
        "fecha_desde": (None, date(2025, 1, 1)),
        "fecha_hasta": (None, date(2025, 12, 31)),
        "importe_min": (None, 1_000.0),
        "limit": (100, 50),
        "solo_base_declarada": (False, True),
    },
    "get_baja_referencia": {
        "organo": (None, "Ayuntamiento X"),
        "cpv": (None, "72"),
        "solo_base_declarada": (False, True),
    },
    "get_cuota": {
        "cpv": (None, "72"),
        "ccaa": (None, "Madrid"),
        "desde": (None, "2025-01-01"),
        "limit": (50, 10),
    },
    "get_hhi": {"segment_by": ("cpv", "ccaa"), "min_contratos": (5, 6)},
    "get_perfil": {
        "empresa_id": (7, 8),
        "empresa_ids": (None, "9"),
        "fecha_desde": (None, date(2025, 1, 1)),
        "fecha_hasta": (None, date(2025, 12, 31)),
        "cpv": (None, "72"),
        "ccaa": (None, "Madrid"),
        "tecnologia": (None, "SAP"),
        "importe_min": (None, 1_000.0),
    },
}


def _base(nombre: str) -> dict[str, Any]:
    return {parametro: valores[0] for parametro, valores in _PARAMETROS[nombre].items()}


def _scope(**_kwargs: object) -> MetricScope:
    return MetricScope(
        label="Cuota",
        universe="technology_observed",
        denominator_records=0,
        denominator_amount_eur=0.0,
        filters={},
        sources=[],
        filter_versions=[],
        model_versions=[],
        computed_at="2026-09-24T00:00:00+00:00",
        caveat="-",
    )


def _dossier(empresa_id: int) -> dict[str, object]:
    return {
        "_exists": True,
        "empresa": {"empresa_id": empresa_id, "nombre": "Empresa SL"},
        "scope": {},
        "actividad_historica": {},
        "totales": {},
        "posicion_mercado": {},
        "comparacion": {
            "desde": "2025-01-01",
            "hasta": "2025-12-31",
            "anterior_desde": "2024-01-01",
            "anterior_hasta": "2024-12-31",
        },
        "concentracion_clientes": {},
    }


_TOTALES = {
    "contratos_venciendo": 0,
    "importe_en_juego": 0,
    "importe_alto_riesgo": 0,
    "calientes": 0,
    "riesgo_alto": 0.35,
}
_BAJA = {
    "grupo_id": 1,
    "grupo": "Empresa SL",
    "contratos": 3,
    "baja_media_pct": 12.5,
    "baja_min_pct": 2.0,
    "baja_max_pct": 30.25,
    "importe_total": 150_000.0,
    "ofertas_medias": 4.3,
}


@pytest.fixture
def servicios(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Sustituye los servicios de las rutas por dobles que anotan cada llamada."""
    llamadas: list[str] = []

    def contador(nombre: str, resultado: Callable[..., Any]) -> Callable[..., Any]:
        def _doble(*args: Any, **kwargs: Any) -> Any:
            llamadas.append(nombre)
            return resultado(*args, **kwargs)

        return _doble

    dobles: dict[str, Callable[..., Any]] = {
        "listado_renovaciones": lambda filtros: competitive.RenovacionesResult(
            months_ahead=filtros.months
        ),
        "cartera_en_juego": lambda *, months, **_k: (
            competitive.RenovacionesResumenResult.model_validate(
                {"months_ahead": months, "totales": _TOTALES}
            )
        ),
        "bajas_agregadas": lambda **_k: ([_BAJA], "mixta"),
        "baja_de_referencia": lambda **k: {
            "organo": k["organo"],
            "cpv_prefix": k["cpv_prefix"],
            "base": "mixta",
        },
        "cuota_mercado": lambda **_k: [],
        "hhi_por_segmento": lambda **_k: ([], _scope()),
        "metric_scope": _scope,
        "perfil_empresa": lambda empresa_id, **_k: _dossier(empresa_id),
    }
    for nombre, resultado in dobles.items():
        monkeypatch.setattr(competitive, nombre, contador(nombre, resultado))
    return llamadas


def _pedir(nombre: str, *peticiones: tuple[dict[str, Any], dict[str, Any]]) -> list[Any]:
    """Llama a la ruta decorada (caché incluida), en un solo event loop.

    Un acierto de caché llega como ``dict``: se valida contra el modelo de la ruta.
    """
    ruta = getattr(competitive, nombre)
    modelo = inspect.signature(ruta.__wrapped__).return_annotation
    tipo = getattr(competitive, modelo) if isinstance(modelo, str) else modelo

    async def _todas() -> list[Any]:
        return [await ruta(**params, _ctx=ctx) for params, ctx in peticiones]

    return [r if isinstance(r, BaseModel) else tipo.model_validate(r) for r in anyio.run(_todas)]


@pytest.mark.parametrize("nombre", _PARAMETROS)
def test_la_tabla_cubre_todos_los_parametros_de_cada_ruta(nombre: str):
    """Un parámetro nuevo obliga a decidir aquí si entra en la clave."""
    firma = inspect.signature(getattr(competitive, nombre).__wrapped__)
    assert set(_PARAMETROS[nombre]) == {p for p in firma.parameters if not p.startswith("_")}


@pytest.mark.parametrize("nombre", _RUTAS_CACHEADAS)
def test_dos_usuarios_comparten_un_solo_calculo(nombre: str, servicios: list[str]):
    base = _base(nombre)
    (primera,) = _pedir(nombre, (base, _CTX_A))
    por_calculo = len(servicios)
    assert por_calculo > 0
    siguientes = _pedir(nombre, (base, _CTX_B), (base, _CTX_A))
    assert len(servicios) == por_calculo, "otro usuario, mismos filtros: no debe recalcular"
    assert siguientes == [primera, primera]


@pytest.mark.parametrize("nombre", _RUTAS_CACHEADAS)
def test_cada_parametro_entra_en_la_clave(nombre: str, servicios: list[str]):
    base = _base(nombre)
    _pedir(nombre, (base, _CTX_A))
    por_calculo = len(servicios)
    for parametro, (_, otro) in _PARAMETROS[nombre].items():
        antes = len(servicios)
        _pedir(nombre, ({**base, parametro: otro}, _CTX_B))
        assert len(servicios) == antes + por_calculo, f"`{parametro}` no está en la clave"
    # Y la consulta de base sigue servida desde la caché.
    antes = len(servicios)
    _pedir(nombre, (base, _CTX_B))
    assert len(servicios) == antes


def test_cada_criterio_del_segmento_entra_en_la_clave(servicios: list[str]):
    """El segmento es un solo parámetro de la ruta: se prueba campo a campo."""
    valores: dict[str, Any] = {
        "q": "sap",
        "cpv": "72",
        "organo": "Ayuntamiento X",
        "tipo_contrato": "2",
        "ccaas": ("Madrid",),
        "tecnologias": ("SAP",),
        "provincias": ("Ávila",),
        "procedimientos": ("1",),
        "min_importe": 1_000.0,
        "max_importe": 1_000.0,
    }
    assert set(valores) == {campo.name for campo in fields(Segmento)}
    base = _base("get_renovaciones")
    for campo, valor in valores.items():
        antes = len(servicios)
        segmento = replace(Segmento(), **{campo: valor})
        _pedir("get_renovaciones", ({**base, "segmento": segmento}, _CTX_A))
        assert len(servicios) == antes + 1, f"`{campo}` no está en la clave"


# ── Movimientos de las vigiladas: por cuenta, y al día con lo que se vigila ──


@pytest.fixture
def movimientos(monkeypatch: pytest.MonkeyPatch) -> list[tuple[int, int]]:
    """Dobles de la lectura y de las dos escrituras; anota quién recalcula."""
    calculos: list[tuple[int, int]] = []

    def _leer(user_id: int, organization_id: int, **_kw: object) -> dict[str, list[object]]:
        calculos.append((user_id, organization_id))
        return {"resumen": [], "adjudicaciones": []}

    async def _resolver(ctx: dict[str, Any], *_a: object, **_kw: object) -> dict[str, Any]:
        return ctx

    monkeypatch.setattr(competitive, "movimientos_vigiladas", _leer)
    monkeypatch.setattr(competitive, "resolve_organization_ctx", _resolver)
    monkeypatch.setattr(competitive, "add_entry", lambda _entry: 1)
    monkeypatch.setattr(competitive, "remove_entry", lambda *_a: True)
    monkeypatch.setattr(competitive, "cached_response", lambda *_a: None)
    monkeypatch.setattr(competitive, "store_response", lambda *_a: None)
    monkeypatch.setattr(follows, "resolve_organization_ctx", _resolver)
    fila = {"id": 1, "user_key": "a", "kind": "seguir", "visibility": "private"}
    fila |= {"target_type": "empresa", "target_id": "7"}
    monkeypatch.setattr(follows.repo, "registrar", lambda **_kw: fila)
    monkeypatch.setattr(follows.repo, "olvidar", lambda **_kw: True)
    return calculos


async def _leer_movimientos(*cuentas: dict[str, Any]) -> None:
    for ctx in cuentas:
        await competitive.get_watchlist_movimientos(dias=30, ctx=ctx)


def test_cada_cuenta_tiene_sus_movimientos(movimientos: list[tuple[int, int]]):
    anyio.run(_leer_movimientos, _CTX_A, _CTX_B, _CTX_A)
    assert movimientos == [(1, 1), (2, 2)]


@pytest.mark.parametrize("accion", ["vigilar", "dejar", "vigilar_follows", "dejar_follows"])
def test_cambiar_lo_vigilado_recalcula_a_toda_la_organizacion(
    accion: str, movimientos: list[tuple[int, int]]
):
    companero = {**_CTX_A, "user_id": 3, "user_key": "usuario-c"}

    async def _secuencia() -> None:
        await _leer_movimientos(_CTX_A, companero, _CTX_B)
        if accion == "vigilar":
            cuerpo = competitive.WatchlistEmpresaRequest(empresa_id=7)
            await competitive.post_watchlist(cuerpo, idempotency_key=None, ctx=_CTX_A)
        elif accion == "vigilar_follows":
            seguir = follows.FollowBody(target_type="empresa", target_id="7")
            await follows.post_follow(seguir, Response(), ctx=_CTX_A)
        elif accion == "dejar_follows":
            await follows.delete_follow("empresa", "7", kind="seguir", ctx=_CTX_A)
        else:
            await competitive.delete_watchlist(7, ctx=_CTX_A)
        await _leer_movimientos(_CTX_A, companero, _CTX_B)

    anyio.run(_secuencia)
    # La otra organización conserva su entrada.
    assert movimientos == [(1, 1), (3, 1), (2, 2), (1, 1), (3, 1)]
