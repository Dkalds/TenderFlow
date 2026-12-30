"""Las rutas nunca resuelven la organización por su cuenta (AGENTS.md §3.4 y §3.10).

``resolve_organization`` ya cae a la organización personal cuando recibe
``None``. El fallo de tenencia estaba en las rutas que solo la llamaban ``if
organization_id is not None``: omitir el parámetro dejaba pasar ``None`` hasta
una consulta sin filtro. Por eso toda ruta pasa por ``api/tenancy.py``, que la
llama siempre. Los servicios sí pueden leer con ``organization_id=None`` a
propósito (exportación RGPD, scoring): aquí no se miran. Su ámbito lo cubre
``tests/test_rls_tenant_scope_integration.py``.
"""

from __future__ import annotations

import ast
from pathlib import Path

_RAIZ = Path(__file__).resolve().parents[1]


def _nodos(ruta: Path) -> list[ast.AST]:
    return list(ast.walk(ast.parse(ruta.read_text(encoding="utf-8"), filename=str(ruta))))


def _importa_resolve_organization(nodo: ast.AST) -> bool:
    return (
        isinstance(nodo, ast.ImportFrom)
        and nodo.module == "services.organizations"
        and any(alias.name == "resolve_organization" for alias in nodo.names)
    )


def test_routes_never_import_resolve_organization_directly() -> None:
    infractoras = [
        ruta.relative_to(_RAIZ).as_posix()
        for ruta in sorted((_RAIZ / "api" / "routes").rglob("*.py"))
        if any(map(_importa_resolve_organization, _nodos(ruta)))
    ]
    assert not infractoras, (
        "Importan resolve_organization en vez de pasar por api/tenancy.py "
        f"(require_organization/resolve_organization_ctx): {infractoras}"
    )


def _cita_fuera_de_un_if(nodo: ast.AST, nombre: str) -> bool:
    """Basta el ``Name``: se invoca por referencia, ``run_db(resolve_organization, …)``."""
    return any(
        (isinstance(hijo, ast.Name) and hijo.id == nombre) or _cita_fuera_de_un_if(hijo, nombre)
        for hijo in ast.iter_child_nodes(nodo)
        if not isinstance(hijo, ast.If)
    )


def test_tenancy_dependency_resolves_unconditionally() -> None:
    """De ``resolve_organization_ctx`` beben las dos vías, la query y el cuerpo."""
    funciones = {
        nodo.name: nodo
        for nodo in _nodos(_RAIZ / "api" / "tenancy.py")
        if isinstance(nodo, ast.AsyncFunctionDef)
    }
    for funcion, llamada in (
        ("resolver_organizacion", "resolve_organization"),
        ("resolve_organization_ctx", "resolver_organizacion"),
    ):
        assert _cita_fuera_de_un_if(funciones[funcion], llamada), (
            f"{funcion} ya no llama a {llamada} fuera de un `if`: una petición sin "
            "organization_id puede saltarse la frontera de organización."
        )
