"""Con la escritura doble puesta, leer de `follows` devuelve lo mismo.

Es la condición de ADR-031 §B para encender `FOLLOWS_LECTURA`, con datos de
prueba: las tres pantallas antiguas devuelven las mismas filas, con las mismas
claves (la ruta construye el DTO con ``Model(**fila)``), desde las dos tablas.
"""

from __future__ import annotations

from collections.abc import Callable
from types import ModuleType
from typing import Any

import pytest

from config import settings
from db import radar_dismissals
from db.repositories.watchlist import WatchlistRepository
from db.watchlist_empresas import WatchlistEmpresaEntry, add_entry, list_entries
from tests.analitica_comun import iso
from tests.escenarios import sembrar_licitacion
from tests.follows_comun import Seguidor, crear_empresa, crear_seguidor

_Leer = Callable[..., list[Any]]


@pytest.fixture()
def quien(db: ModuleType) -> Seguidor:
    return crear_seguidor("lectura@example.test")


def _comparable(filas: list[Any]) -> list[Any]:
    """Sin orden y sin el valor de ``created_at``: el mismo instante llega con dos
    grafías, porque el origen guarda texto y `follows` ``timestamptz``."""
    return sorted(
        (
            {k: None if k == "created_at" else v for k, v in f.items()}
            if isinstance(f, dict)
            else f
            for f in filas
        ),
        key=lambda f: str(f.get("id_externo")) if isinstance(f, dict) else str(f),
    )


@pytest.fixture()
def desde_las_dos(monkeypatch: pytest.MonkeyPatch) -> _Leer:
    """Lee con el flag apagado y encendido, exige lo mismo y devuelve lo nuevo."""

    def leer(lectura: _Leer, *args: Any, **kwargs: Any) -> list[Any]:
        monkeypatch.setattr(settings, "FOLLOWS_LECTURA", False, raising=False)
        vieja = lectura(*args, **kwargs)
        monkeypatch.setattr(settings, "FOLLOWS_LECTURA", True, raising=False)
        nueva = lectura(*args, **kwargs)
        assert _comparable(vieja) == _comparable(nueva)
        return nueva

    return leer


def test_favoritos_iguales_desde_las_dos_tablas(quien: Seguidor, desde_las_dos: _Leer) -> None:
    repo = WatchlistRepository()
    for id_externo in ("LIC-A", "LIC-B"):
        sembrar_licitacion(id_externo, f"Expediente {id_externo}")
        repo.add_item(quien.user_id, id_externo, quien.organization_id, "private")
    repo.set_nota(quien.user_id, "LIC-A", "revisar solvencia")
    # Un SDA consta adjudicado mientras se sigue entrando en él, y uno acabado, también.
    for id_externo, dias in (("SDA-VIVO", 900), ("SDA-ACABADO", -1)):
        sembrar_licitacion(
            id_externo,
            "SDA",
            estado="ADJ",
            fecha_limite=iso(-60),
            fecha_fin=iso(dias)[:10],
            sistema_contratacion="sda",
        )
        repo.add_item(quien.user_id, id_externo, quien.organization_id, "private")
    # Retirado de la base: el favorito sigue.
    repo.add_item(quien.user_id, "LIC-BORRADA", quien.organization_id, "private")

    filas = desde_las_dos(repo.list_items, quien.user_id, quien.organization_id)

    # La nota viaja: es la columna que `follows` no tiene.
    assert {f["id_externo"]: f["nota"] for f in filas}["LIC-A"] == "revisar solvencia"
    assert {f["id_externo"]: f["admite_empresas"] for f in filas} == {
        "LIC-A": False,
        "LIC-B": False,
        "SDA-VIVO": True,
        "SDA-ACABADO": False,
        "LIC-BORRADA": False,
    }


def test_empresas_iguales_desde_las_dos_tablas(quien: Seguidor, desde_las_dos: _Leer) -> None:
    add_entry(
        WatchlistEmpresaEntry(
            user_id=quien.user_id,
            empresa_id=crear_empresa("ACME LECTURA SL"),
            organization_id=quien.organization_id,
            email="alertas@example.test",
        )
    )

    (fila,) = desde_las_dos(list_entries, quien.user_id, quien.organization_id)

    assert isinstance(fila["created_at"], str)  # el DTO lo declara `str`


def test_descartes_iguales_y_la_caducidad_sale_de_follows(
    quien: Seguidor, desde_las_dos: _Leer
) -> None:
    descartes: dict[str, dict[str, Any]] = {
        "LIC-X": {"score": 70, "banda": "alta"},
        "LIC-Y": {"hasta": iso(1), "accion": "posponer"},
        "LIC-CADUCADO": {"hasta": iso(-1), "accion": "silenciar"},
    }
    for id_externo, campos in descartes.items():
        sembrar_licitacion(id_externo, f"Expediente {id_externo}")
        radar_dismissals.add(
            id_externo, organization_id=quien.organization_id, user_id=quien.user_id, **campos
        )

    ids = desde_las_dos(radar_dismissals.list_ids, user_id=quien.user_id)
    detalle = desde_las_dos(radar_dismissals.list_detalle, user_id=quien.user_id)

    assert sorted(ids) == ["LIC-X", "LIC-Y"]
    por_id = {d["id_externo"]: d for d in detalle}
    assert (por_id["LIC-X"]["score"], por_id["LIC-X"]["banda"]) == (70, "alta")
    assert por_id["LIC-Y"]["accion"] == "posponer"
    assert por_id["LIC-Y"]["hasta"] is not None
