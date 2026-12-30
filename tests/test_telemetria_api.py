"""``POST /api/v1/telemetria/eventos`` por HTTP: autenticación y contrato.

La lógica (catálogo, filtrado, techo) está en ``tests/test_unit_eventos_producto.py``.
"""

from __future__ import annotations

import pytest


@pytest.mark.parametrize(
    ("con_clave", "evento", "status"),
    [(False, "espacio_abierto", 401), (True, "espacio_abierto", 204), (True, "inventado", 422)],
)
def test_exige_clave_y_un_evento_del_catalogo(client, auth, con_clave, evento, status):
    respuesta = client.post(
        "/api/v1/telemetria/eventos",
        json={"evento": evento, "propiedades": {"espacio": "radar"}},
        headers=auth if con_clave else {},
    )
    assert respuesta.status_code == status
    if status == 204:
        assert respuesta.content == b""
