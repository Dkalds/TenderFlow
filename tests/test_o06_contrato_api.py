"""O0.6 del plan 2026-09 v2: la superficie no promete lo que el backend no hace.

El esquema OpenAPI se construye en proceso: el test falla cuando el código
cambia, no cuando alguien olvida regenerar ``api/openapi.json``.
"""

from __future__ import annotations

from typing import Any

import pytest

from api.app import app
from api.rutas import plantilla_openapi, rutas_planas
from scripts.check_openapi_contract import _is_opaque, find_opaque


@pytest.fixture(scope="module")
def spec() -> dict[str, Any]:
    resultado: dict[str, Any] = app.openapi()
    return resultado


_OBJETO = {"type": "object"}
_REF = {"$ref": "#/components/schemas/X"}


@pytest.mark.parametrize(
    ("esquema", "esperado"),
    [
        # `list[dict[str, Any]]` es el hueco que tenía el ratchet: el primer
        # nivel es un array y openapi-typescript emitía `unknown[]`.
        pytest.param({"type": "array", "items": _OBJETO}, True, id="list[dict]"),
        pytest.param({"type": "array", "items": _REF}, False, id="list[Modelo]"),
        pytest.param({"type": "array"}, True, id="list[Any]"),
        pytest.param(_OBJETO, True, id="dict"),
        pytest.param(_REF, False, id="Modelo"),
        pytest.param(
            {"type": "object", "properties": {"a": {"type": "string"}}},
            False,
            id="objeto con properties",
        ),
        pytest.param({"type": "array", "items": {"type": "string"}}, False, id="list[str]"),
        pytest.param(
            {"type": "array", "items": {"type": "array", "items": _OBJETO}},
            True,
            id="list[list[dict]]",
        ),
        pytest.param(
            {"anyOf": [{"type": "array", "items": _OBJETO}, {"type": "null"}]},
            True,
            id="list[dict] | None",
        ),
        pytest.param(
            {"anyOf": [{"type": "array", "items": _REF}, {"type": "null"}]},
            False,
            id="list[Modelo] | None",
        ),
        pytest.param({"anyOf": [_OBJETO, _REF]}, False, id="union con una rama tipada"),
        pytest.param({}, True, id="esquema vacio"),
    ],
)
def test_is_opaque_recorre_arrays_y_uniones(esquema: dict[str, Any], esperado: bool) -> None:
    assert _is_opaque(esquema) is esperado


def test_ninguna_operacion_publicada_es_opaca(spec: dict[str, Any]) -> None:
    assert find_opaque(spec) == []


@pytest.mark.parametrize(
    "ruta", ["/api/v1/me/keys", "/api/v1/models/{name}/versions", "/api/v1/webhooks"]
)
def test_las_tres_operaciones_del_hecho_8_devuelven_dtos(spec: dict[str, Any], ruta: str) -> None:
    """Una lista de modelos, sola o dentro de un sobre.

    El ratchet no basta: un ``list[str]`` también lo pasaría.
    """
    respuesta = spec["paths"][ruta]["get"]["responses"]["200"]
    candidatos = [respuesta["content"]["application/json"]["schema"]]
    if "$ref" in candidatos[0]:
        sobre = candidatos[0]["$ref"].rsplit("/", 1)[-1]
        candidatos = list(spec["components"]["schemas"][sobre]["properties"].values())

    assert any(c.get("type") == "array" and "$ref" in c.get("items", {}) for c in candidatos)


@pytest.mark.parametrize(
    "ruta",
    [
        "/api/v1/analytics/compare-periods",
        "/api/v1/analytics/resumen/sankey",
        "/api/v1/analytics/resumen/top",
        "/api/v1/licitaciones",
    ],
)
def test_las_cuatro_operaciones_estan_deprecadas(spec: dict[str, Any], ruta: str) -> None:
    """La marca es lo único que avisa a un integrador que no lee el repositorio.

    Fechas en docs/rfc/2026-09-06-rfc-retirada-endpoints-analitica.md.
    """
    assert spec["paths"][ruta]["get"].get("deprecated") is True


def test_el_listado_por_cursor_no_esta_deprecado(spec: dict[str, Any]) -> None:
    """El sustituto tiene que seguir vivo: si no, la deprecación no ofrece salida."""
    assert spec["paths"]["/api/v1/licitaciones/cursor"]["get"].get("deprecated") is not True


def _dependencias(dependant: Any) -> set[str]:
    """Nombres de todos los callables de dependencia de una ruta, transitivos."""
    nombres: set[str] = set()
    for sub in dependant.dependencies:
        nombres |= {getattr(sub.call, "__name__", ""), *_dependencias(sub)}
    return nombres


def _dependencias_por_operacion() -> dict[tuple[str, str], set[str]]:
    return {
        (metodo, plantilla_openapi(ruta.plantilla)): _dependencias(ruta.dependant)
        for ruta in rutas_planas(app.routes)
        if ruta.dependant is not None
        for metodo in ruta.metodos
    }


def test_licitaciones_no_exige_api_key_en_ninguna_ruta() -> None:
    """Colgar una de ``require_api_key`` la deja inaccesible desde el navegador."""
    operaciones = {
        operacion: nombres
        for operacion, nombres in _dependencias_por_operacion().items()
        if operacion[1].startswith("/api/v1/licitaciones")
    }
    # Las cuatro que la web no podía usar.
    assert {
        ("GET", "/api/v1/licitaciones/cursor"),
        ("GET", "/api/v1/licitaciones/{id_externo}/explain"),
        ("GET", "/api/v1/licitaciones/{id_externo}/tech-scores"),
        ("POST", "/api/v1/licitaciones/bulk-get"),
    } <= operaciones.keys()
    assert [op for op, nombres in operaciones.items() if "require_api_key" in nombres] == []


@pytest.mark.parametrize(
    "operacion",
    [
        ("POST", "/api/v1/models/{name}/activate/{version}"),
        ("GET", "/api/v1/security/audit/verify"),
    ],
)
def test_las_dos_rutas_de_admin_aceptan_sesion(operacion: tuple[str, str]) -> None:
    """Exigían ``require_scope("admin")``, que solo entiende de API keys.

    ``require_admin`` acepta sesión o key sin relajar nada para las keys.
    """
    nombres = _dependencias_por_operacion()[operacion]
    assert "require_admin" in nombres
    assert not any(nombre.startswith("require_scope") for nombre in nombres)
