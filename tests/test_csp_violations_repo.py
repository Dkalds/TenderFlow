"""``CspViolationRepository.store``, el destino de ``POST /security/csp-report``.

Persiste si puede y **nunca** propaga una excepción: un fallo al guardar el
reporte no debe ser un 500 para el navegador que lo envió.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest

from db.repositories.csp_violations import CspViolationRepository

_VIOLACION = {
    "blocked_uri": "https://evil.example/x.js",
    "violated_directive": "script-src",
    "document_uri": "https://app.example/dashboard",
    "source_file": "https://app.example/main.js",
}


def test_store_persiste_y_acumula(db):
    otra = {**_VIOLACION, "blocked_uri": "https://evil.example/y.js"}
    CspViolationRepository().store(**_VIOLACION)
    CspViolationRepository().store(**otra)

    with db.connect_read() as c:
        filas = c.execute(
            "SELECT blocked_uri, violated_directive, document_uri, source_file "
            "FROM csp_violations ORDER BY id"
        ).fetchall()
    assert [tuple(f) for f in filas] == [tuple(_VIOLACION.values()), tuple(otra.values())]


@pytest.mark.parametrize(
    ("funcion", "fallo"),
    [
        ("get_table_columns", {"return_value": set()}),  # la tabla no existe
        ("connect", {"side_effect": RuntimeError("db caída")}),
    ],
)
def test_store_no_propaga_el_fallo(tmp_db, funcion: str, fallo: dict[str, Any]):
    with patch(f"db.repositories.csp_violations.{funcion}", **fallo):
        CspViolationRepository().store(**_VIOLACION)
