"""``db/saved_filters.py`` contra Postgres: guardar, ver y borrar, por organización y dueño.

La identidad dual (vistas sin ``user_id``) se prueba también en
``tests/test_identidad_user_id_integration.py``.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from types import SimpleNamespace
from typing import Any

import pytest

from db.database import connect
from db.repositories.organizations import OrganizationRepository
from db.saved_filters import delete_saved_filter, list_saved_filters, save_filter
from shared.identity import user_key_from_email
from tests.usuarios import crear_usuario


@pytest.fixture()
def equipo(api_db: Any) -> tuple[int, int, int]:
    """``(organización, dueña, compañero)``, con una vista compartida y una privada de ella."""
    duena = crear_usuario("duena@example.test")
    companero = crear_usuario("companero@example.test")
    org = int(OrganizationRepository().create_organization("Equipo", duena)["id"])
    save_filter("compartida", '{"q":"sap"}', org, "organization", user_id=duena)
    save_filter("privada", '{"q":"erp"}', org, user_id=duena)
    return org, duena, companero


def _ids(org: int, user_id: int) -> dict[str, int]:
    return {v["name"]: v["id"] for v in list_saved_filters(org, user_id=user_id)}


def test_la_vista_se_guarda_con_su_organizacion_y_solo_el_equipo_ve_lo_compartido(
    equipo: tuple[int, int, int],
) -> None:
    org, duena, companero = equipo
    otra = int(OrganizationRepository().create_organization("Otro equipo", duena)["id"])

    vistas = {v["name"]: v for v in list_saved_filters(org, user_id=duena)}
    assert set(vistas) == {"compartida", "privada"}
    privada = {"filters_json": '{"q":"erp"}', "organization_id": org, "visibility": "private"}
    assert privada.items() <= vistas["privada"].items()
    assert set(_ids(org, companero)) == {"compartida"}
    # Ni a su dueña le salen las vistas de otra organización.
    assert _ids(otra, duena) == {}

    with connect() as c:
        filas = c.execute("SELECT DISTINCT user_id, user_key FROM saved_filters").fetchall()
    assert [tuple(f) for f in filas] == [(duena, None)]


def test_si_otra_peticion_la_creo_antes_el_insert_la_sobrescribe(
    equipo: tuple[int, int, int], monkeypatch: pytest.MonkeyPatch
) -> None:
    """La carrera: el ``UPDATE`` no vio la vista y el ``INSERT`` se la encuentra."""
    org, duena, _ = equipo

    @contextmanager
    def connect_en_carrera() -> Iterator[Any]:
        with connect() as c:

            def execute(sql: str, params: tuple[Any, ...]) -> Any:
                if sql.startswith("UPDATE saved_filters"):
                    return SimpleNamespace(rowcount=0)
                return c.execute(sql, params)

            yield SimpleNamespace(execute=execute)

    monkeypatch.setattr("db.saved_filters.connect", connect_en_carrera)
    save_filter("privada", '{"q":"nuevo"}', org, "organization", user_id=duena)
    monkeypatch.undo()

    (vista,) = [v for v in list_saved_filters(org, user_id=duena) if v["name"] == "privada"]
    assert (vista["filters_json"], vista["visibility"]) == ('{"q":"nuevo"}', "organization")


def test_solo_su_duena_borra_una_vista_compartida(equipo: tuple[int, int, int]) -> None:
    """Compartir no es ceder el borrado, y un ``False`` se dice: la ruta lo traduce en 404."""
    org, duena, companero = equipo
    otra = int(OrganizationRepository().create_organization("Otro equipo", duena)["id"])
    compartida = _ids(org, duena)["compartida"]

    assert delete_saved_filter(compartida, organization_id=org, user_id=companero) is False
    # La organización sigue siendo condición además de la dueña.
    assert delete_saved_filter(compartida, organization_id=otra, user_id=duena) is False
    assert set(_ids(org, duena)) == {"compartida", "privada"}

    assert delete_saved_filter(compartida, organization_id=org, user_id=duena) is True
    assert set(_ids(org, duena)) == {"privada"}


def test_una_vista_sin_id_la_ve_y_la_borra_quien_tiene_su_clave(
    equipo: tuple[int, int, int],
) -> None:
    org, duena, companero = equipo
    save_filter("con otro id", "{}", org, user_id=companero)
    clave = user_key_from_email("duena@example.test", duena)
    with connect() as c:
        c.execute(
            "UPDATE saved_filters SET user_id = NULL, user_key = %s WHERE name = 'privada'",
            (clave,),
        )
        # La misma clave en una fila con ``user_id``: manda el id.
        c.execute("UPDATE saved_filters SET user_key = %s WHERE name = 'con otro id'", (clave,))
    vistas = _ids(org, duena)
    assert set(vistas) == {"compartida", "privada"}
    ajena = _ids(org, companero)["con otro id"]

    assert delete_saved_filter(ajena, organization_id=org, user_id=duena) is False
    assert delete_saved_filter(vistas["privada"], organization_id=org, user_id=companero) is False
    assert delete_saved_filter(vistas["privada"], organization_id=org, user_id=duena) is True
