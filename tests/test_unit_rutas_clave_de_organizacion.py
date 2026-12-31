"""Qué rutas alcanza una clave de organización, una a una (RFC 2026-12-26).

El veto a lo personal es una lista (`_RUTAS_PERSONALES`), así que una ruta nueva
bajo un scope permitido nace abierta. Aquí falla hasta que alguien la mira.
"""

from __future__ import annotations

from pathlib import Path
from typing import get_args

from api.scopes import (
    ScopeDeOrganizacion,
    abierta_a_clave_de_organizacion,
    required_scope_for_request,
)

_REVISADAS = Path(__file__).parent / "fixtures" / "rutas_clave_organizacion.txt"


def test_toda_ruta_alcanzable_esta_revisada() -> None:
    from api.app import app

    permitidos = set(get_args(ScopeDeOrganizacion))
    alcanzables = {
        path.removeprefix("/api/v1")
        for path, operaciones in app.openapi()["paths"].items()
        for metodo in operaciones
        if required_scope_for_request(metodo.upper(), path) in permitidos
        and abierta_a_clave_de_organizacion(metodo.upper(), path)
    }
    revisadas = set(_REVISADAS.read_text(encoding="utf-8").split())

    assert alcanzables == revisadas, (
        "Una clave de organización actúa con el user_id de su responsable. Si la ruta nueva lee "
        "o escribe algo de esa persona, añádela a `_RUTAS_PERSONALES` (api/scopes.py); si solo "
        f"da dato público o de su organización, a {_REVISADAS.name}. "
        f"Nuevas: {sorted(alcanzables - revisadas)}. Sobran: {sorted(revisadas - alcanzables)}."
    )
