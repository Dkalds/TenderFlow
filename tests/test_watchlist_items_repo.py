"""``db/repositories/watchlist.py`` contra Postgres: favoritos, export y borrado RGPD.

El aislamiento tiene dos dimensiones: dos usuarios de la misma organización, y dos
organizaciones distintas.
"""

from __future__ import annotations

from typing import NamedTuple

import pytest

from db.repositories.watchlist import WatchlistRepository
from tests.escenarios import sembrar_licitacion
from tests.usuarios import crear_organizacion, crear_usuario

repo = WatchlistRepository()


class _Escenario(NamedTuple):
    ana: int
    berta: int
    org: int
    otra_org: int

    def ve(self, user_id: int, org: int) -> list[str]:
        return [item["id_externo"] for item in repo.list_items(user_id, org)]


@pytest.fixture()
def e(tmp_db) -> _Escenario:
    """Dos personas, dos organizaciones y los expedientes ``L1`` y ``L2``."""
    for lic_id in ("L1", "L2"):
        sembrar_licitacion(lic_id, f"Expediente {lic_id}", importe=100_000.0)
    return _Escenario(
        crear_usuario("ana@example.test"),
        crear_usuario("berta@example.test"),
        crear_organizacion("equipo-uno"),
        crear_organizacion("equipo-dos"),
    )


def test_marcar_dos_veces_es_un_solo_favorito(e):
    primero = repo.add_item(e.ana, "L1", e.org)
    assert (primero["id_externo"], primero["organization_id"]) == ("L1", e.org)
    assert repo.add_item(e.ana, "L1", e.org)["id"] == primero["id"]

    (item,) = repo.list_items(e.ana, e.org)
    esperado = {
        "id_externo": "L1",
        "titulo": "Expediente L1",
        "importe": 100_000.0,
        "estado": "ABIERTO",
        "fecha_publicacion": "2026-09-01",
    }
    assert esperado.items() <= item.items()


def test_lo_privado_es_de_cada_persona_dentro_de_la_misma_organizacion(e):
    repo.add_item(e.ana, "L1", e.org)
    repo.add_item(e.berta, "L2", e.org)

    assert (e.ve(e.ana, e.org), e.ve(e.berta, e.org)) == (["L1"], ["L2"])
    assert repo.remove_item(e.berta, "L1", e.org) is False
    assert e.ve(e.ana, e.org) == ["L1"]
    assert repo.remove_item(e.ana, "L1", e.org) is True
    assert repo.remove_item(e.ana, "L1", e.org) is False
    assert e.ve(e.ana, e.org) == []


def test_ni_lo_compartido_sale_de_su_organizacion(e):
    """La organización manda sobre la visibilidad, y al borrar, sobre la propiedad."""
    repo.add_item(e.ana, "L1", e.org, "organization")
    repo.add_item(e.ana, "L2", e.otra_org, "organization")

    assert (e.ve(e.ana, e.org), e.ve(e.ana, e.otra_org)) == (["L1"], ["L2"])
    assert e.ve(e.berta, e.otra_org) == ["L2"]
    assert repo.remove_item(e.ana, "L1", e.otra_org) is False
    assert e.ve(e.ana, e.org) == ["L1"]


def test_el_export_y_el_borrado_rgpd_cruzan_organizaciones(e):
    """Responden por la persona (arts. 15, 17 y 20), no por lo que ve un equipo."""
    repo.add_item(e.ana, "L1", e.org)
    repo.add_item(e.ana, "L2", e.otra_org)

    assert {fila["id_externo"] for fila in repo.export_items(e.ana)} == {"L1", "L2"}
    assert repo.export_items(e.berta) == []

    repo.anonymize_items(e.ana)

    assert e.ve(e.ana, e.org) == e.ve(e.ana, e.otra_org) == []
    assert repo.export_items(e.ana) == []


def test_query_licitaciones_batch_da_a_cada_entrada_su_ventana(tmp_db):
    """Dos entradas con el mismo prefijo y distinta ventana no comparten candidatas."""
    for lic_id, publicada in (("VIEJA", "2026-01-10"), ("NUEVA", "2026-02-10")):
        sembrar_licitacion(lic_id, "Licencias", cpv="48000000", fecha_publicacion=publicada)
    recien_creada = {"id": 1, "cpv_prefix": "48", "last_notified_at": None}
    ya_avisada = {"id": 2, "cpv_prefix": "48", "last_notified_at": "2026-02-01"}

    candidatas = repo.query_licitaciones_batch([recien_creada, ya_avisada], "2026-01-01")

    assert {lic["id_externo"] for lic in candidatas[1]} == {"VIEJA", "NUEVA"}
    assert {lic["id_externo"] for lic in candidatas[2]} == {"NUEVA"}
