"""Caché de los agregados globales de ``/competitive/*`` (sin BD).

Renovaciones, bajas, cuota y HHI agregan ``adjudicaciones`` enteras y se
recalculaban en cada petición. Ahora se cachean como la analítica global de
``/analytics/*``. El cableado se fija aquí de dos formas que se complementan:

- **Declaración**: qué rutas llevan ``@cache_response``, con qué TTL, sin
  ``user_scoped`` y por debajo de ``@router.get`` —en el otro orden FastAPI
  registraría la función sin caché—. Se lee del AST del módulo, así que no
  depende de cómo implemente ``shared/cache.py`` el decorador por dentro.
- **Comportamiento**: con los servicios sustituidos por contadores, dos
  usuarios comparten un único cálculo, y cambiar **cualquier** parámetro de la
  consulta da otra entrada. Si un parámetro no entrara en la clave, dos
  consultas distintas compartirían respuesta.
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

#: Su riesgo de cambio lo escribe el scoring de ML, que no emite la señal.
_CON_DATOS_AJENOS_A_LA_INGESTA = {"get_renovaciones", "get_renovaciones_resumen"}


@pytest.fixture(autouse=True)
def _cache_vacia(monkeypatch: pytest.MonkeyPatch):
    """La caché de respuestas es de proceso: sin vaciarla, un test vería la de otro.

    La señal de ingesta entra en la clave y su fichero lo comparten los procesos
    de ``pytest -n``: fija, porque otro test que publica una ingesta la movería.
    """
    monkeypatch.setattr("api.cache_http.get_signal_timestamp", lambda: 0.0)
    reset_cache("analytics")
    yield
    reset_cache("analytics")


# ---------------------------------------------------------------------------
# Declaración
# ---------------------------------------------------------------------------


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
    funcion = nodo.func
    return (isinstance(funcion, ast.Name) and funcion.id == nombre) or (
        isinstance(funcion, ast.Attribute) and funcion.attr == nombre
    )


def _config_de_cache(nodo: ast.AsyncFunctionDef | ast.FunctionDef) -> dict[str, Any] | None:
    for decorador in nodo.decorator_list:
        if _es_llamada_a(decorador, "cache_response"):
            assert isinstance(decorador, ast.Call)
            assert not decorador.args, "la configuración va por nombre, como en /analytics/*"
            return {kw.arg: ast.literal_eval(kw.value) for kw in decorador.keywords}
    return None


def test_los_agregados_globales_llevan_cache_compartida_bajo_el_router():
    funciones = _funciones(competitive)
    for nombre, path in _RUTAS_CACHEADAS.items():
        decoradores = funciones[nombre].decorator_list
        assert len(decoradores) == 2, nombre
        router, cache = decoradores
        # `@router.get` fuera y `@cache_response` dentro: FastAPI registra lo
        # que devuelve el decorador más externo.
        assert _es_llamada_a(router, "get"), nombre
        assert isinstance(router, ast.Call)
        assert ast.literal_eval(router.args[0]) == path
        assert _es_llamada_a(cache, "cache_response"), nombre
        # Sin `namespace`: el de la analítica global, el mismo que invalidan
        # y dimensionan los demás endpoints agregados.
        assert _config_de_cache(funciones[nombre]) == (
            {"ttl": 300, "user_scoped": False}
            if nombre in _CON_DATOS_AJENOS_A_LA_INGESTA
            else {"ttl": 3600, "user_scoped": False, "hasta_ingesta": True}
        ), nombre


def test_el_ttl_es_el_de_la_analitica_global_hermana():
    """Misma caducidad que ``/analytics/competitors``: dos vistas del mismo mercado."""
    competidores = _config_de_cache(_funciones(analytics_routes)["competitors"])
    assert competidores is not None
    assert competidores["user_scoped"] is False
    for nombre in set(_RUTAS_CACHEADAS) - _CON_DATOS_AJENOS_A_LA_INGESTA:
        config = _config_de_cache(_funciones(competitive)[nombre])
        assert config is not None
        assert config["ttl"] == competidores["ttl"], nombre
        assert config["hasta_ingesta"] is competidores["hasta_ingesta"] is True, nombre


def test_lo_que_depende_de_la_hora_o_del_usuario_no_espera_a_la_ingesta():
    """Con la entrada viva una hora, «para hoy» o el score de otro perfil saldrían viejos."""
    funciones = {
        **_funciones(analytics_routes),
        **_funciones(_analytics_resumen),
        **_funciones(_analytics_forecast),
    }
    for nombre in (
        "overview",
        "resumen_hoy",
        "calendario_vencimientos",
        "scoring",
        "source_freshness",
        "forecast_retendering",
    ):
        config = _config_de_cache(funciones[nombre])
        assert config is not None, nombre
        assert "hasta_ingesta" not in config, nombre
    con_senal = [
        n for n, f in funciones.items() if (_config_de_cache(f) or {}).get("hasta_ingesta")
    ]
    assert con_senal
    for nombre in con_senal:
        config = _config_de_cache(funciones[nombre])
        assert config is not None
        assert config["user_scoped"] is False, nombre


def test_lo_que_depende_del_usuario_no_se_comparte():
    """Watchlist, batallas o socios con una clave sin identidad se mezclarían."""
    cacheadas = {
        nombre
        for nombre, nodo in _funciones(competitive).items()
        if _config_de_cache(nodo) is not None
    }
    assert cacheadas == {*_RUTAS_CACHEADAS, "get_watchlist_movimientos"}
    movimientos = _config_de_cache(_funciones(competitive)["get_watchlist_movimientos"])
    # Sin `user_scoped`: vale el de por defecto, con la identidad en la clave.
    assert movimientos == {"ttl": 300, "hasta_ingesta": True}


# ---------------------------------------------------------------------------
# Comportamiento
# ---------------------------------------------------------------------------

_CTX_A = {"user_key": "usuario-a", "organization_id": 1, "user_id": 1}
_CTX_B = {"user_key": "usuario-b", "organization_id": 2, "user_id": 2}

#: Por ruta: parámetros de base y, para cada uno, otro valor válido.
_PARAMETROS: dict[str, tuple[dict[str, Any], dict[str, Any]]] = {
    "get_renovaciones": (
        {
            "months": 6,
            "empresa_id": None,
            "segmento": Segmento(),
            "order_by": "fecha",
            "limit": 200,
            "offset": 0,
        },
        {
            "months": 12,
            "empresa_id": 7,
            "segmento": Segmento(tecnologias=("SAP",)),
            "order_by": "score",
            "limit": 50,
            "offset": 10,
        },
    ),
    "get_renovaciones_resumen": (
        {"months": 12, "segmento": Segmento()},
        {"months": 6, "segmento": Segmento(tecnologias=("SAP",))},
    ),
    "get_bajas": (
        {
            "group_by": "empresa",
            "min_contratos": 3,
            "cpv": None,
            "ccaa": None,
            "fecha_desde": None,
            "fecha_hasta": None,
            "importe_min": None,
            "limit": 100,
            "solo_base_declarada": False,
        },
        {
            "group_by": "organo",
            "min_contratos": 4,
            "cpv": "72",
            "ccaa": "Madrid",
            "fecha_desde": date(2025, 1, 1),
            "fecha_hasta": date(2025, 12, 31),
            "importe_min": 1_000.0,
            "limit": 50,
            "solo_base_declarada": True,
        },
    ),
    "get_baja_referencia": (
        {"organo": None, "cpv": None, "solo_base_declarada": False},
        {"organo": "Ayuntamiento X", "cpv": "72", "solo_base_declarada": True},
    ),
    "get_cuota": (
        {"cpv": None, "ccaa": None, "desde": None, "limit": 50},
        {"cpv": "72", "ccaa": "Madrid", "desde": "2025-01-01", "limit": 10},
    ),
    "get_hhi": (
        {"segment_by": "cpv", "min_contratos": 5},
        {"segment_by": "ccaa", "min_contratos": 6},
    ),
    "get_perfil": (
        {
            "empresa_id": 7,
            "empresa_ids": None,
            "fecha_desde": None,
            "fecha_hasta": None,
            "cpv": None,
            "ccaa": None,
            "tecnologia": None,
            "importe_min": None,
        },
        {
            "empresa_id": 8,
            "empresa_ids": "9",
            "fecha_desde": date(2025, 1, 1),
            "fecha_hasta": date(2025, 12, 31),
            "cpv": "72",
            "ccaa": "Madrid",
            "tecnologia": "SAP",
            "importe_min": 1_000.0,
        },
    ),
}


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


@pytest.fixture
def servicios(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Sustituye los servicios de las rutas por dobles que anotan cada llamada."""
    llamadas: list[str] = []
    # La señal de ingesta va en la clave, y su fichero lo escriben otros workers.
    monkeypatch.setattr("api.cache_http.get_signal_timestamp", lambda: 0.0)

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
                {
                    "months_ahead": months,
                    "totales": {
                        "contratos_venciendo": 0,
                        "importe_en_juego": 0,
                        "importe_alto_riesgo": 0,
                        "calientes": 0,
                        "riesgo_alto": 0.35,
                    },
                }
            )
        ),
        "bajas_agregadas": lambda **_k: (
            [
                {
                    "grupo_id": 1,
                    "grupo": "Empresa SL",
                    "contratos": 3,
                    "baja_media_pct": 12.5,
                    "baja_min_pct": 2.0,
                    "baja_max_pct": 30.25,
                    "importe_total": 150_000.0,
                    "ofertas_medias": 4.3,
                }
            ],
            "mixta",
        ),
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
    """Llama a la ruta decorada (caché incluida), en un solo event loop."""
    ruta = getattr(competitive, nombre)

    async def _todas() -> list[Any]:
        return [await ruta(**params, _ctx=ctx) for params, ctx in peticiones]

    return anyio.run(_todas)


def _normalizado(nombre: str, respuesta: Any) -> Any:
    """Un acierto de caché llega como ``dict``; se valida contra el modelo de la ruta."""
    modelo = inspect.signature(getattr(competitive, nombre).__wrapped__).return_annotation
    tipo = getattr(competitive, modelo) if isinstance(modelo, str) else modelo
    if isinstance(respuesta, BaseModel):
        return respuesta
    return tipo.model_validate(respuesta)


def test_la_tabla_cubre_todos_los_parametros_de_cada_ruta():
    """Un parámetro nuevo obliga a decidir aquí si entra en la clave."""
    for nombre, (base, otro) in _PARAMETROS.items():
        firma = inspect.signature(getattr(competitive, nombre).__wrapped__)
        consulta = {p for p in firma.parameters if not p.startswith("_")}
        assert set(base) == consulta == set(otro), nombre


@pytest.mark.parametrize("nombre", list(_RUTAS_CACHEADAS))
def test_dos_usuarios_comparten_un_solo_calculo(nombre: str, servicios: list[str]):
    base, _ = _PARAMETROS[nombre]
    primera = _pedir(nombre, (base, _CTX_A))[0]
    por_calculo = len(servicios)
    assert por_calculo > 0
    segunda, tercera = _pedir(nombre, (base, _CTX_B), (base, _CTX_A))
    assert len(servicios) == por_calculo, "otro usuario, mismos filtros: no debe recalcular"
    assert _normalizado(nombre, segunda) == _normalizado(nombre, primera)
    assert _normalizado(nombre, tercera) == _normalizado(nombre, primera)


@pytest.mark.parametrize("nombre", list(_RUTAS_CACHEADAS))
def test_cada_parametro_entra_en_la_clave(nombre: str, servicios: list[str]):
    base, otro = _PARAMETROS[nombre]
    _pedir(nombre, (base, _CTX_A))
    por_calculo = len(servicios)
    for parametro, valor in otro.items():
        antes = len(servicios)
        _pedir(nombre, ({**base, parametro: valor}, _CTX_B))
        assert len(servicios) == antes + por_calculo, f"{nombre}: `{parametro}` no está en la clave"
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
    base, _ = _PARAMETROS["get_renovaciones"]
    for campo, valor in valores.items():
        antes = len(servicios)
        _pedir(
            "get_renovaciones",
            ({**base, "segmento": replace(Segmento(), **{campo: valor})}, _CTX_A),
        )
        assert len(servicios) == antes + 1, f"`{campo}` no está en la clave"


# ---------------------------------------------------------------------------
# Movimientos de las vigiladas: por cuenta, y al día con lo que se vigila
# ---------------------------------------------------------------------------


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


def test_cada_cuenta_tiene_sus_movimientos(movimientos: list[tuple[int, int]]):
    async def _pedir_todos() -> None:
        for ctx in (_CTX_A, _CTX_B, _CTX_A):
            await competitive.get_watchlist_movimientos(dias=30, ctx=ctx)

    anyio.run(_pedir_todos)
    assert movimientos == [(1, 1), (2, 2)]


@pytest.mark.parametrize("accion", ["vigilar", "dejar", "vigilar_follows", "dejar_follows"])
def test_cambiar_lo_vigilado_recalcula_a_toda_la_organizacion(
    accion: str, movimientos: list[tuple[int, int]]
):
    companero = {**_CTX_A, "user_id": 3, "user_key": "usuario-c"}

    async def _secuencia() -> None:
        async def leer_todos() -> None:
            for ctx in (_CTX_A, companero, _CTX_B):
                await competitive.get_watchlist_movimientos(dias=30, ctx=ctx)

        await leer_todos()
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
        await leer_todos()

    anyio.run(_secuencia)
    # La otra organización conserva su entrada.
    assert movimientos == [(1, 1), (3, 1), (2, 2), (1, 1), (3, 1)]
