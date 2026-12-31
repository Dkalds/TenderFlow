"""La paleta ⌘K encuentra empresas y expedientes (``BusquedaRepository``).

``services.busqueda_global`` se traga el fallo de cada tipo y sus tests usan un
repositorio falso: una consulta que no casa con el esquema solo se ve aquí.
"""

from __future__ import annotations

from types import ModuleType

import pytest

from db.repositories.busqueda import BusquedaRepository
from tests.escenarios import sembrar_licitacion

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


def test_los_expedientes_abiertos_van_antes_solo_a_igual_relevancia(db: ModuleType) -> None:
    """``LIC-9`` está cerrada, pero es la que se ha tecleado: sigue la primera."""
    limite = "2099-01-15T10:00:00+00:00"
    sembrar_licitacion("LIC-1", "Soporte del LIC-9", estado="ADJ")
    sembrar_licitacion("LIC-2", "Mantenimiento del LIC-9", estado="PUB", fecha_limite=limite)
    sembrar_licitacion("LIC-9", "Contrato cerrado", estado="RES")

    filas = BusquedaRepository().expedientes("LIC-9", 5)

    assert [f["id"] for f in filas] == ["LIC-9", "LIC-2", "LIC-1"]
    assert (filas[1]["estado"], filas[1]["fecha_limite"], filas[1]["importe"]) == (
        "PUB",
        limite,
        250_000.0,
    )
