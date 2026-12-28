"""``CspViolationRepository.store``, el destino de ``POST /security/csp-report``.

Persiste si puede y **nunca** propaga una excepción: un fallo al guardar el
reporte no debe ser un 500 para el navegador que lo envió.
"""

from __future__ import annotations

from unittest.mock import patch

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


def test_store_no_propaga_el_fallo():
    caida = RuntimeError("db caída")
    with patch("db.repositories.csp_violations.connect", side_effect=caida) as conectar:
        CspViolationRepository().store(**_VIOLACION)
    conectar.assert_called_once_with()
