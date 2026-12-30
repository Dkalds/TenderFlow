"""La paleta ⌘K encuentra empresas del maestro (``BusquedaRepository``).

``services.busqueda_global`` se traga el fallo de cada tipo y sus tests usan un
repositorio falso: una consulta que no casa con el esquema solo se ve aquí.
"""

from __future__ import annotations

from types import ModuleType

import pytest

from db.repositories.busqueda import BusquedaRepository

NIF = "B12345678"  # pragma: allowlist secret  NIF de prueba, no un secreto


@pytest.fixture()
def maestro(db: ModuleType) -> int:
    with db.connect() as c:
        return int(
            c.execute(
                "INSERT INTO empresas (nombre_canonico, nif_canonico) "
                "VALUES ('Cámara Sistemas SL', %s) RETURNING empresa_id",
                (NIF,),
            ).fetchone()[0]
        )


def test_busca_por_nombre_plegando_tildes(maestro: int) -> None:
    filas = BusquedaRepository().empresas("camara", 5)

    assert filas == [{"id": maestro, "titulo": "Cámara Sistemas SL", "subtitulo": NIF}]


def test_identifica_por_nif(maestro: int) -> None:
    assert BusquedaRepository().empresa_por_nif(f" {NIF.lower()} ") == {
        "id": maestro,
        "nombre_canonico": "Cámara Sistemas SL",
        "nif": NIF,
    }
    assert BusquedaRepository().empresa_por_nif("B00000000") is None
