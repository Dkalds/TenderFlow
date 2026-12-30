"""Las dos rutas LLM de /licitaciones tienen los mismos frenos que /ask.

Sin ellos eran ``/ask`` por otro nombre: una llamada al proveedor por petición, al
tope general del middleware y, en ``extract-async``, con la clave de solo lectura que
lleva toda API key nueva. El mecanismo genérico de ``_regla_pesada`` lo cubre
``test_unit_security_review_middleware.py``.
"""

from __future__ import annotations

import pytest

from api.middleware import _regla_pesada
from tests.claves import clave_de_prueba

_LICITACION = "/api/v1/licitaciones/ABC-123"


@pytest.mark.parametrize("sufijo", ["ficha-pliego/extract-async", "resumen"])
# El middleware corre antes del routing y ve el path crudo, con las barras del id.
@pytest.mark.parametrize("id_externo", ["ABC-123", "PA-S 2026/000058"])
def test_rutas_llm_de_licitaciones_comparten_el_tope_de_ask(id_externo: str, sufijo: str) -> None:
    regla = _regla_pesada(f"/api/v1/licitaciones/{id_externo}/{sufijo}")
    assert regla is not None
    assert regla[1] == 10


@pytest.mark.parametrize(
    "path", [f"{_LICITACION}/ficha-pliego", _LICITACION, "/api/v1/licitaciones"]
)
def test_las_rutas_vecinas_baratas_no_heredan_el_tope(path: str) -> None:
    assert _regla_pesada(path) is None


@pytest.mark.parametrize(
    ("metodo", "ruta", "scopes", "rechazada"),
    [
        pytest.param(
            "POST", "ficha-pliego/extract-async", "data:read", True, id="lectura-no-extrae"
        ),
        pytest.param(
            "POST", "ficha-pliego/extract-async", "licitaciones:write", False, id="escritura-extrae"
        ),
        pytest.param("GET", "ficha-pliego", "data:read", False, id="lectura-lee-la-ficha"),
    ],
)
def test_extraer_la_ficha_exige_una_clave_de_escritura(
    api_db, client, metodo: str, ruta: str, scopes: str, rechazada: bool
) -> None:
    """Sin afirmar un 200: la licitación no existe. Basta con que no corte el scope."""
    clave = clave_de_prueba("ficha", scopes=scopes)
    respuesta = client.request(metodo, f"{_LICITACION}/{ruta}", headers={"X-API-Key": clave})
    assert (respuesta.status_code == 403) is rechazada
