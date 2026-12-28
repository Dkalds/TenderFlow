"""Frontera services↔db de ``services/licitaciones.py`` (ratchet TID251, F5).

El módulo abría conexión por su cuenta en dos sitios —el retrieval híbrido de
``/ask`` y la carga full-table para índices— y era por eso una entrada del
ratchet. Ambas consultas viven ahora en ``db/`` (el retrieval de ``/ask`` es
desde 2026-11 la búsqueda del Investigador) y estos tests fijan que el
servicio no vuelve a abrir conexión.
"""

from __future__ import annotations

import ast
import pathlib

import services.licitaciones as svc

_SERVICE_SRC = pathlib.Path(svc.__file__)


class TestNoAbreConexion:
    """El invariante del ratchet, verificado sobre el AST del propio módulo."""

    def test_no_importa_connect_ni_connect_read(self):
        tree = ast.parse(_SERVICE_SRC.read_text(encoding="utf-8"))
        importados: set[str] = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.ImportFrom) and (node.module or "").startswith("db."):
                importados.update(alias.name for alias in node.names)

        assert "connect" not in importados
        assert "connect_read" not in importados
