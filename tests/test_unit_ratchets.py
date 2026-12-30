"""Ratchets del repo: capas, ``print()``, ``Any`` y la whitelist de TID251.

El test que corre cada gate sobre el árbol de hoy es lo que hace que CI lo
ejecute: no tienen paso propio en el workflow.
"""

from __future__ import annotations

import ast
import io
import re
import tomllib
from collections import Counter
from pathlib import Path
from types import ModuleType

import pytest

from observability.acciones_github import anotar
from scripts import check_any_count, check_layers, check_prints

_ROOT = Path(__file__).resolve().parents[1]
_PYPROJECT = tomllib.loads((_ROOT / "pyproject.toml").read_text(encoding="utf-8"))


@pytest.mark.parametrize(
    "gate", [check_layers, check_prints, check_any_count], ids=lambda g: g.__name__
)
def test_el_arbol_de_hoy_pasa_el_gate(gate: ModuleType, capsys) -> None:
    assert gate.main([]) == 0, capsys.readouterr().err
    # Capas ya no congela nada: un import invertido nuevo cae aquí.
    assert not check_layers.CONGELADAS


_INVERTIDO = "db/inventado.py -> api.routes.inventada"


@pytest.mark.parametrize(
    ("gate", "buscador", "entrada"),
    [
        pytest.param(check_layers, "violaciones", _INVERTIDO, id="capas"),
        pytest.param(check_prints, "encontrar", "scraper/connectors/inventado.py:12", id="prints"),
    ],
)
def test_falla_ante_una_violacion_nueva(gate, buscador, entrada, monkeypatch, capsys) -> None:
    monkeypatch.setattr(gate, buscador, lambda: [entrada])

    assert gate.main([]) == 1
    error = capsys.readouterr().err
    assert entrada in error
    if gate is check_layers:
        # El mensaje enseña el orden: es lo que lee quien lo rompió.
        assert " < ".join(check_layers.CAPAS) in error


def test_falla_si_la_lista_de_capas_conserva_un_fosil(monkeypatch, capsys) -> None:
    """Una lista que no encoge miente sobre el tamaño de la deuda."""
    monkeypatch.setattr(check_layers, "CONGELADAS", frozenset({_INVERTIDO}))
    monkeypatch.setattr(check_layers, "violaciones", list)

    assert check_layers.main([]) == 1
    assert _INVERTIDO in capsys.readouterr().err


# ── Capas ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("origen", "destino", "esperado"),
    [
        # Hacia abajo y dentro del propio paquete: permitido.
        ("api", "services", False),
        ("services", "db", False),
        ("scraper", "services", False),
        ("db", "db", False),
        # Hacia arriba: violación.
        ("db", "services", True),
        ("shared", "db", True),
        ("services", "scraper", True),
        ("scheduler", "api", True),
        ("config", "shared", True),
        # Prohibida aunque el orden la permita.
        ("api", "scraper", True),
        # Lo que no es un paquete del proyecto no entra en el orden.
        ("api", "fastapi", False),
        ("scripts", "api", False),
    ],
)
def test_el_orden_de_capas(origen: str, destino: str, esperado: bool) -> None:
    assert check_layers.es_violacion(origen, destino) is esperado


def test_un_import_dentro_de_una_funcion_cuenta() -> None:
    """Es la forma en que se esconde un ciclo."""
    fuente = (
        "from typing import TYPE_CHECKING\n"
        "from . import hermano\n"
        "if TYPE_CHECKING:\n"
        "    from api.app import app\n"
        "def f():\n"
        "    from services.webhook_retry import decidir\n"
        "    import scheduler.worker\n"
    )
    # Un import relativo no sale del paquete: no es una arista entre capas.
    assert check_layers._modulos_importados(fuente) == {
        "typing",
        "api.app",
        "services.webhook_retry",
        "scheduler.worker",
    }


def test_no_cuenta_migraciones_ni_tests_ni_scripts() -> None:
    """Las migraciones son históricas; tests y scripts son puntos de entrada."""
    rutas = check_layers._ficheros()

    assert not [r for r in rutas if r.startswith(("db/alembic/versions/", "tests/", "scripts/"))]
    assert any(r.startswith("api/") for r in rutas)


def test_count_imprime_solo_el_numero(capsys) -> None:
    assert check_layers.main(["--count"]) == 0
    assert capsys.readouterr().out.strip().isdigit()


# ── print() ──────────────────────────────────────────────────────────────────

_FUENTE_PRINTS = """
import sys

def main():
    print("cuenta: main() es importable")

def ayudante():
    return print

if __name__ == "__main__":
    print("no cuenta: cuerpo del programa")
    def interna():
        print("no cuenta: definida dentro del bloque")
else:
    print("cuenta: el else es código de importación")

if "__main__" == __name__:
    print("no cuenta: el orden invertido también es el bloque")

sys.stdout.write("esto no es print(): lo vigila la revisión, no el gate")
"""


def test_la_frontera_es_el_bloque_main_y_no_la_funcion_main() -> None:
    lineas = _FUENTE_PRINTS.splitlines()
    encontrados = check_prints.prints_de(_FUENTE_PRINTS, "x.py")
    assert [lineas[int(e.split(":")[1]) - 1].strip() for e in encontrados] == [
        'print("cuenta: main() es importable")',
        'print("cuenta: el else es código de importación")',
    ]


def test_las_anotaciones_de_actions_salen_por_su_modulo() -> None:
    salida = io.StringIO()
    anotar("error", "post-ingestion step failed", "dlq_retry", salida=salida)
    anotar("warning", "a: b, c", "línea 1\nlínea 2 al 100%", salida=salida)

    assert salida.getvalue().splitlines() == [
        "::error title=post-ingestion step failed::dlq_retry",
        "::warning title=a%3A b%2C c::línea 1%0Alínea 2 al 100%25",
    ]


# ── Any ──────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("desvio", "codigo", "salida", "mensaje"),
    [
        (1, 1, "err", "por encima del límite"),
        (-5, 0, "out", f"actualizá LIMITE a {check_any_count.LIMITE - 5}"),
    ],
    ids=["supera_el_limite", "baja_y_pide_bajar_el_limite"],
)
def test_el_limite_de_any(desvio, codigo, salida, mensaje, monkeypatch, capsys) -> None:
    conteo = Counter({"db/x.py": check_any_count.LIMITE + desvio})
    monkeypatch.setattr(check_any_count, "conteo_por_fichero", lambda: conteo)

    assert check_any_count.main([]) == codigo
    assert mensaje in getattr(capsys.readouterr(), salida)


_FUENTE_ANY = '''
"""Docstring que menciona Any: no cuenta."""
import typing
from typing import Any  # el import no es un uso

def f(x: Any) -> dict[str, Any]:  # dos usos; el comentario con Any no cuenta
    y: typing.Any = x  # uno, por atributo
    return {"Any": y}  # la cadena no cuenta
'''


def test_cuenta_usos_de_any_y_no_menciones() -> None:
    assert check_any_count.usos_de_any(_FUENTE_ANY) == 3


def test_cada_gate_vigila_sus_paquetes() -> None:
    assert set(check_any_count.PAQUETES) == set(check_layers.CAPAS)
    assert set(check_prints.PAQUETES) == {"scraper", "services", "scheduler"}


# ── TID251: todo el SQL vive en db/ (ADR-022) ────────────────────────────────


def test_la_whitelist_de_tid251_sigue_vacia() -> None:
    """Solo ``db/`` y la suite abren conexiones: mové el SQL a ``db/``, no amplíes la excepción."""
    ignorados = _PYPROJECT["tool"]["ruff"]["lint"]["per-file-ignores"]
    assert [r for r, reglas in ignorados.items() if "TID251" in reglas] == ["db/**", "tests/*"]


# SQL de verdad, no verbos HTTP: `exports.py` nombra ``DELETE /exports/{id}`` en su docstring.
_SQL = re.compile(
    r"\bSELECT\b[\s\S]*?\bFROM\b"
    r"|\bINSERT\s+INTO\b"
    r"|\bUPDATE\s+\w+\s+SET\b"
    r"|\bDELETE\s+FROM\b",
    re.IGNORECASE,
)


@pytest.mark.parametrize(
    "ruta",
    [
        "empresas",
        "eventos",
        "exports",
        "_exports_calendario",
        "_exports_comun",
        "_exports_tablero",
        "watchlist_rules",
    ],
)
def test_las_rutas_liberadas_no_llevan_sql_ni_abren_conexiones(ruta: str) -> None:
    """TID251 veta la conexión, no la query: el literal podría volver y viajar a un helper."""
    nodos = list(ast.walk(ast.parse((_ROOT / f"api/routes/{ruta}.py").read_text("utf-8"))))
    literales = [n.value for n in nodos if isinstance(n, ast.Constant) and isinstance(n.value, str)]
    assert [literal for literal in literales if _SQL.search(literal)] == []

    importados = {
        alias.name
        for n in nodos
        if isinstance(n, ast.ImportFrom)
        and (n.module or "").startswith(("db.connection", "db.database"))
        for alias in n.names
    }
    assert not importados & {"connect", "connect_read"}


# ── PEP 561 ──────────────────────────────────────────────────────────────────


def test_shared_se_publica_con_su_marcador_py_typed() -> None:
    assert (_ROOT / "shared" / "py.typed").is_file()
    assert "py.typed" in _PYPROJECT["tool"]["setuptools"]["package-data"]["shared"]
