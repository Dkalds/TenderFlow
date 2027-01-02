"""Guardarraíl: una tabla citada en SQL tiene que existir en las migraciones.

Seis sentencias escribían `organization_members` por `organization_memberships`: el traspaso
de propiedad daba 500 y un recuento devolvía -1 en silencio. Ni mypy ni ruff leen dentro de
una cadena SQL, y los tests de esas rutas mockeaban el repositorio.

No parsea SQL, mira nombres: los que **crean** las migraciones contra los que **citan** los
literales de `db/` y `services/` tras `FROM`, `JOIN`, `UPDATE` e `INSERT INTO`. Un falso
positivo se resuelve con una entrada en `_NO_SON_TABLAS`.
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parents[1]
_MIGRACIONES = _REPO_ROOT / "db" / "alembic" / "versions"
_FUENTES = (_REPO_ROOT / "db", _REPO_ROOT / "services")

#: Nombres tras FROM/JOIN que no son tablas del esquema. Si crece mucho, el
#: extractor está mal, no el esquema.
_NO_SON_TABLAS = frozenset(
    # CTEs y subconsultas con alias, que se definen en la propia sentencia o, como
    # `enlaces` (`db/repositories/marcos.py`), en un fragmento que otro módulo importa.
    {"base", "d", "datos", "enlaces", "filas", "s", "sub", "t", "x"}
    # Funciones de conjunto de Postgres, no relaciones.
    | {"generate_series", "jsonb_array_elements", "jsonb_array_elements_text", "jsonb_each"}
    | {"jsonb_populate_record", "jsonb_to_recordset", "unnest"}
    # La crea Alembic, no una migración, y el catálogo del sistema.
    | {"alembic_version", "information_schema"}
)

_CREATE_SQL = re.compile(
    r"CREATE\s+(?:OR\s+REPLACE\s+)?(?:MATERIALIZED\s+)?(?:TABLE|VIEW)\s+"
    r"(?:IF\s+NOT\s+EXISTS\s+)?[\"']?(\w+)",
    re.I,
)
_RENAME_SQL = re.compile(r"RENAME\s+TO\s+[\"']?(\w+)", re.I)

#: Se excluye `FROM (`, una subconsulta. **Sin `re.I` a propósito**: aquí las palabras
#: clave van en mayúsculas, y exigirlas separa el SQL de la prosa que habla de SQL.
_CITA_SQL = re.compile(r"\b(?:FROM|JOIN|UPDATE|INSERT\s+INTO)\s+(?!\()[\"']?([a-z_][a-z0-9_]*)")

#: Parece SQL de verdad, no una frase que menciona SQL.
_ES_SQL = re.compile(r"\b(?:SELECT|INSERT\s+INTO|UPDATE|DELETE\s+FROM)\b")

#: Nombres definidos en la propia sentencia: `WITH [RECURSIVE] x AS (`, `, y(src, dst) AS (`,
#: `AS [NOT] MATERIALIZED (`. El `§` es la frontera entre literales: un CTE encadenado suele
#: empezar su propio fragmento, con la coma en el anterior.
_CTE = re.compile(
    r"(?:\bWITH\s+(?:RECURSIVE\s+)?|,|§)\s*([a-z_][a-z0-9_]*)\s*(?:\([^)]*\))?"
    r"\s+AS\s*(?:(?:NOT\s+)?MATERIALIZED\s*)?\(",
    re.I,
)

#: Alias de una subconsulta: `FROM ( … ) p`, `JOIN ( … ) t2 ON`.
_ALIAS_SUBCONSULTA = re.compile(
    r"\)\s+([a-z_][a-z0-9_]*)\b(?=\s*(?:ON|WHERE|GROUP|ORDER|,|$))", re.I
)

#: Alias de tabla: `FROM licitaciones l`.
_ALIAS = re.compile(r"\b(?:FROM|JOIN)\s+(?:[a-z_][a-z0-9_]*)\s+([a-z][a-z0-9_]*)\b")


def _cadenas_de(fichero: Path) -> list[str]:
    """Literales de cadena del módulo, que es donde vive el SQL, sin docstrings.

    Los docstrings hablan de SQL en castellano: «el UPDATE va a…» daba una tabla `va`.
    """
    arbol = ast.parse(fichero.read_text(encoding="utf-8"), filename=str(fichero))
    docs = {
        id(nodo.body[0].value)
        for nodo in ast.walk(arbol)
        if isinstance(nodo, ast.Module | ast.ClassDef | ast.FunctionDef | ast.AsyncFunctionDef)
        and nodo.body
        and isinstance(nodo.body[0], ast.Expr)
    }
    return [
        n.value
        for n in ast.walk(arbol)
        if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docs
    ]


def tablas_creadas() -> set[str]:
    """Todo lo que las migraciones crean o renombran."""
    nombres: set[str] = set()
    for fichero in sorted(_MIGRACIONES.glob("*.py")):
        texto = fichero.read_text(encoding="utf-8")
        nombres.update(
            str(nodo.args[0].value).lower()
            for nodo in ast.walk(ast.parse(texto, filename=str(fichero)))
            if isinstance(nodo, ast.Call)
            and getattr(nodo.func, "attr", "") in {"create_table", "rename_table"}
            and nodo.args
            and isinstance(nodo.args[0], ast.Constant)
        )
        nombres.update(n.lower() for n in _CREATE_SQL.findall(texto) + _RENAME_SQL.findall(texto))
    return nombres


def tablas_citadas() -> dict[str, set[str]]:
    """`{tabla: {ficheros que la citan}}` en el SQL de `db/` y `services/`."""
    citas: dict[str, set[str]] = {}
    for fichero in (f for raiz in _FUENTES for f in sorted(raiz.rglob("*.py"))):
        if "alembic" in fichero.parts:
            continue
        # El SQL se arma concatenando literales, así que el CTE y su cita pueden caer en
        # fragmentos distintos: se mira el módulo entero. El separador no puede formar parte
        # de un identificador, o `"… FROM "` y `"c.algo"` darían una tabla `c`.
        texto = " § ".join(_cadenas_de(fichero))
        if not _ES_SQL.search(texto):
            continue
        locales = {
            nombre.lower()
            for patron in (_CTE, _ALIAS, _ALIAS_SUBCONSULTA)
            for nombre in patron.findall(texto)
        }
        for nombre in set(_CITA_SQL.findall(texto)) - locales:
            citas.setdefault(nombre, set()).add(fichero.relative_to(_REPO_ROOT).as_posix())
    return citas


def test_las_migraciones_crean_las_tablas_conocidas() -> None:
    """Si el extractor deja de ver las migraciones, el test de abajo no prueba nada."""
    assert {"licitaciones", "organizations", "organization_memberships"} <= tablas_creadas()


def test_ninguna_consulta_cita_una_tabla_inexistente() -> None:
    creadas = tablas_creadas()
    huerfanas = {
        nombre: sorted(ficheros)
        for nombre, ficheros in sorted(tablas_citadas().items())
        # `pg_*` es el catálogo del sistema: no lo crea ninguna migración.
        if nombre not in creadas | _NO_SON_TABLAS and not nombre.startswith("pg_")
    }
    assert not huerfanas, f"SQL que cita una tabla que ninguna migración crea: {huerfanas}"
