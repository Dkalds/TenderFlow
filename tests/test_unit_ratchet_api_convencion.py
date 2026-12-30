"""Ratchets de la API: su convención (``scripts/check_api_convencion.py``) y su
superficie (``scripts/check_api_surface.py``).

Una ruta nueva pagina con ``Pagina[T]`` (limit/offset), sus errores salen como
``ProblemDetail`` y llega con su motivo; lo heredado está congelado y solo encoge.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from scripts import check_api_convencion as convencion
from scripts import check_api_surface as superficie

_ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.parametrize(
    ("script", "mensaje"),
    [
        ("check_api_convencion.py", "Convención de la API OK"),
        ("check_api_surface.py", "Ratchet de superficie OK"),
    ],
)
def test_la_api_de_hoy_pasa_el_gate(script: str, mensaje: str) -> None:
    """El check corrido de verdad contra la app: es lo que CI ejecuta.

    En un proceso aparte, porque las rutas dependen de ``ENV`` y ``APP_PROFILE``
    y la app de este ya se importó con los de la suite.
    """
    proceso = subprocess.run(
        [sys.executable, str(_ROOT / "scripts" / script)],
        cwd=_ROOT,
        env={**os.environ, "ENV": "dev", "APP_PROFILE": "api", "PYTHONUTF8": "1"},
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        check=False,
        timeout=300,
    )

    assert proceso.returncode == 0, proceso.stderr[-4000:]
    assert mensaje in proceso.stdout


# ── Convención ───────────────────────────────────────────────────────────────


def _ref(nombre: str) -> dict[str, str]:
    return {"$ref": f"#/components/schemas/{nombre}"}


def _op(respuesta: str, *params: str, errores: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "parameters": [{"name": p, "in": "query"} for p in params],
        "responses": {
            "200": {"content": {"application/json": {"schema": _ref(respuesta)}}},
            **(errores or {}),
        },
    }


_COMPONENTES = {
    "PaginatedResponse_X_": {"properties": {"items": {}, "total": {}, "limit": {}, "offset": {}}},
    "CursorPaginatedResponse_X_": {"properties": {"items": {}, "next_cursor": {}}},
    "SobrePropio": {"properties": {"items": {}, "total": {}, "offset": {}}},
    "ListaCompleta": {"properties": {"items": {}, "total": {}}},
    "Ficha": {"properties": {"id": {}}},
}


def _schema(op: dict[str, Any], ruta: str = "/a") -> dict[str, Any]:
    return {"paths": {ruta: {"get": op}}, "components": {"schemas": _COMPONENTES}}


@pytest.mark.parametrize(
    "op",
    [
        pytest.param(_op("PaginatedResponse_X_", "limit", "offset"), id="limit_offset"),
        pytest.param(_op("Ficha"), id="una_ficha_no_pagina"),
        # ``items`` + ``total`` sin ventana es una lista entera, no una página.
        pytest.param(_op("ListaCompleta", "limit"), id="una_lista_completa_no_pagina"),
    ],
)
def test_paginacion_que_cumple(op: dict[str, Any]) -> None:
    assert convencion.violaciones_paginacion(_schema(op)) == {}


@pytest.mark.parametrize(
    ("op", "motivo"),
    [
        pytest.param(_op("CursorPaginatedResponse_X_", "cursor", "limit"), "cursor", id="cursor"),
        pytest.param(_op("SobrePropio", "limit", "offset"), "SobrePropio", id="sobre_propio"),
        pytest.param(_op("PaginatedResponse_X_", "page", "limit"), "page", id="page"),
    ],
)
def test_paginacion_que_se_sale(op: dict[str, Any], motivo: str) -> None:
    fuera = convencion.violaciones_paginacion(_schema(op))

    assert list(fuera) == ["GET /a"]
    assert motivo in fuera["GET /a"]


def test_los_errores_salen_como_problem_json() -> None:
    problema = {"content": {"application/problem+json": {"schema": _ref("ProblemDetail")}}}
    otro = {"content": {"application/json": {"schema": _ref("MiError")}}}
    schema = _schema(_op("Ficha", errores={"404": problema, "409": otro, "default": problema}))

    assert list(convencion.violaciones_error_esquema(schema)) == ["GET /a 409"]


def test_una_respuesta_de_error_a_mano_es_una_salida(tmp_path: Path) -> None:
    rutas = tmp_path / "api" / "routes"
    rutas.mkdir(parents=True)
    (tmp_path / "api" / "errors.py").write_text(
        "def f():\n    return JSONResponse(status_code=500, content={})\n", encoding="utf-8"
    )
    (rutas / "cosas.py").write_text(
        "from fastapi import status\n"
        "def creada():\n    return JSONResponse(status_code=status.HTTP_202_ACCEPTED, content={})\n"
        "def mala():\n    return JSONResponse(status_code=status.HTTP_409_CONFLICT, content={})\n"
        "def opaca(c):\n    return Response(status_code=c)\n",
        encoding="utf-8",
    )

    # api/errors.py es el manejador único: es el sitio donde sí se construyen.
    assert sorted(convencion.violaciones_error_codigo(tmp_path)) == [
        "api/routes/cosas.py::mala",
        "api/routes/cosas.py::opaca",
    ]


@pytest.fixture()
def schema(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Una API de una sola ruta, heredada y congelada."""
    simulado = _schema(_op("SobrePropio", "offset"), ruta="/vieja")
    monkeypatch.setattr(convencion, "cargar_schema", lambda: simulado)
    monkeypatch.setattr(convencion, "violaciones_error_codigo", dict)
    monkeypatch.setattr(convencion, "PAGINACION_CONGELADA", {"GET /vieja": "heredada"})
    monkeypatch.setattr(convencion, "ERROR_ESQUEMA_CONGELADO", {})
    monkeypatch.setattr(convencion, "ERROR_CODIGO_CONGELADO", {})
    return simulado


def test_una_salida_congelada_pasa(schema, capsys) -> None:
    assert convencion.main([]) == 0
    assert "1 salidas heredadas" in capsys.readouterr().out


def test_una_salida_nueva_falla_y_explica_la_convencion(schema, capsys) -> None:
    schema["paths"]["/nueva"] = {"get": _op("CursorPaginatedResponse_X_", "cursor")}

    assert convencion.main([]) == 1
    error = capsys.readouterr().err
    assert "GET /nueva" in error
    assert "docs/api-design.md" in error


def test_una_congelada_que_ya_cumple_obliga_a_borrar_su_entrada(schema, capsys) -> None:
    schema["paths"]["/vieja"] = {"get": _op("PaginatedResponse_X_", "limit", "offset")}

    assert convencion.main([]) == 1
    assert "GET /vieja ya cumple" in capsys.readouterr().err


def test_las_congeladas_reales_llevan_motivo() -> None:
    motivos = [
        *convencion.PAGINACION_CONGELADA.values(),
        *convencion.ERROR_ESQUEMA_CONGELADO.values(),
        *convencion.ERROR_CODIGO_CONGELADO.values(),
    ]
    assert [m for m in motivos if len(m.strip()) < 40] == []


# ── Superficie ───────────────────────────────────────────────────────────────


def test_la_linea_base_esta_ordenada_y_sin_repetidos() -> None:
    """Ordenada, dos ramas que borran líneas distintas fusionan sin conflicto."""
    lineas = [
        s
        for linea in superficie._BASE.read_text(encoding="utf-8").splitlines()
        if (s := linea.strip()) and not s.startswith("#")
    ]

    assert lineas == sorted(set(lineas))
    assert all(linea.split(" ", 1)[1].startswith("/") for linea in lineas)


_MOTIVO = "GET /a devuelve el recurso entero y aquí hace falta solo su resumen."
_BASE = ["GET /a", "POST /a"]
_CON_NUEVA = [*_BASE, "GET /nueva"]


@pytest.mark.parametrize(
    ("operaciones", "nuevas", "codigo", "dice"),
    [
        pytest.param(_BASE, {}, 0, ["2 operaciones"], id="exactamente_la_base"),
        pytest.param(
            _CON_NUEVA, {"GET /nueva": _MOTIVO}, 0, ["1 añadidas con motivo"], id="con_motivo"
        ),
        # Quien lo rompe tiene que leer la regla, no solo el nombre del gate.
        pytest.param(_CON_NUEVA, {}, 1, ["GET /nueva", "AGENTS.md §0"], id="nueva_sin_motivo"),
        pytest.param(
            _CON_NUEVA, {"GET /nueva": "hace falta"}, 1, ["GET /nueva"], id="motivo_de_compromiso"
        ),
        # Retirar un endpoint obliga a borrar su línea: así encoge la base.
        pytest.param(["GET /a"], {}, 1, ["POST /a"], id="la_base_conserva_una_retirada"),
        pytest.param(
            _BASE, {"GET /ya-no": _MOTIVO}, 1, ["GET /ya-no"], id="nuevas_conserva_una_retirada"
        ),
        pytest.param(
            _BASE, {"GET /a": _MOTIVO}, 1, ["ya están en la línea base"], id="heredada_con_motivo"
        ),
    ],
)
def test_ratchet_de_superficie(
    operaciones: list[str],
    nuevas: dict[str, str],
    codigo: int,
    dice: list[str],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(superficie, "operaciones", lambda: operaciones)
    monkeypatch.setattr(superficie, "leer_base", lambda: set(_BASE))
    monkeypatch.setattr(superficie, "NUEVAS", nuevas)

    assert superficie.main([]) == codigo
    salida = capsys.readouterr()
    assert [d for d in dice if d not in (salida.err if codigo else salida.out)] == []
