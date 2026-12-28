"""Aislamiento, compartición y compatibilidad legacy del scope organizativo."""

from __future__ import annotations

import pytest

from db.repositories.organizations import OrganizationRepository
from db.repositories.watchlist import WatchlistRepository
from db.saved_filters import list_saved_filters, save_filter
from services.organizations import (
    OrganizationAccessError,
    alcance_resuelto,
    claim_legacy_scope,
    list_members,
)
from shared.identity import user_key_from_email
from shared.tenant_context import current_organization, tenant_scope
from tests.escenarios import sembrar_licitacion
from tests.recorridos import exigir, insertar
from tests.usuarios import (
    autenticado_como,
    crear_organizacion,
    crear_usuario,
    crear_usuario_con_organizacion,
    principal_de_sesion,
)

_ITEMS = "/api/v1/watchlist/items"


def _equipo(owner_id: int) -> int:
    return int(OrganizationRepository().create_organization("Equipo", owner_id)["id"])


def test_organization_visibility_shares_only_explicit_items(tmp_db):
    owner, member, outsider = (
        crear_usuario(f"{nombre}@example.test") for nombre in ("owner", "member", "outsider")
    )
    equipo = _equipo(owner)
    OrganizationRepository().add_membership(equipo, member, "member")
    repo = WatchlistRepository()
    for id_externo, visibilidad in (("COMPARTIDA", "organization"), ("PRIVADA", "private")):
        sembrar_licitacion(id_externo, id_externo)
        repo.add_item(owner, id_externo, equipo, visibilidad)

    def ve(user_id: int) -> set[str]:
        return {item["id_externo"] for item in repo.list_items(user_id, equipo)}

    assert ve(member) == {"COMPARTIDA"}
    assert ve(owner) == {"COMPARTIDA", "PRIVADA"}
    with pytest.raises(OrganizationAccessError):
        list_members(outsider, equipo)


def test_legacy_rows_are_claimed_by_personal_organization(tmp_db):
    """Una fila sin organización (anterior a v64) se adjudica a la personal de su dueño.

    El producto ya no puede escribirla, así que se siembra por SQL; hasta el
    claim, la consulta con ámbito no la ve.
    """
    user_id, personal = crear_usuario_con_organizacion("legacy@example.test")
    insertar(
        "saved_filters",
        user_key=user_key_from_email("legacy@example.test", user_id),
        name="Filtro",
        filters_json='{"q":"sap"}',
        created_at="2026-01-01T00:00:00+00:00",
        organization_id=None,
    )
    organizations = OrganizationRepository()
    assert list_saved_filters(personal, user_id=user_id) == []
    assert organizations.scope_coverage()["sin_organizacion"] == 1

    claim_legacy_scope(user_id)

    (fila,) = list_saved_filters(personal, user_id=user_id)
    assert (fila["organization_id"], fila["visibility"]) == (personal, "private")
    assert organizations.scope_coverage()["sin_organizacion"] == 0


def test_claim_legacy_scope_no_toca_filas_ya_compartidas(tmp_db):
    """Si las alcanzara, se llevaría una vista del equipo al espacio privado de
    quien pasara por ahí."""
    user_id, personal = crear_usuario_con_organizacion("legacy@example.test")
    equipo = _equipo(user_id)
    save_filter("Vista del equipo", '{"q":"erp"}', equipo, "organization", user_id=user_id)

    claim_legacy_scope(user_id)

    (fila,) = list_saved_filters(equipo, user_id=user_id)
    assert fila["name"] == "Vista del equipo"
    assert list_saved_filters(personal, user_id=user_id) == []


# ── La ruta: omitir ``organization_id`` nunca es una consulta sin filtro ─────


def test_omitting_organization_id_scopes_to_personal_not_merged_across_orgs(client):
    """Lo que uno mismo guardó en un equipo no aparece en su vista personal."""
    owner = crear_usuario("owner@example.test")
    compartido = {
        "id_externo": "COMPARTIDA",
        "organization_id": _equipo(owner),
        "visibility": "organization",
    }
    with autenticado_como(principal_de_sesion(owner)):
        exigir(client.post(_ITEMS, json=compartido), 201)
        exigir(client.post(_ITEMS, json={"id_externo": "PERSONAL"}), 201)
        items = exigir(client.get(_ITEMS))["items"]
    assert [item["id_externo"] for item in items] == ["PERSONAL"]


def test_organization_id_without_membership_is_rejected(client):
    ajena = crear_organizacion("Ajena")
    with autenticado_como(principal_de_sesion(crear_usuario("intruso@example.test"))):
        exigir(client.get(_ITEMS, params={"organization_id": ajena}), 403)


def test_viewer_role_cannot_write(client):
    viewer = crear_usuario("viewer@example.test")
    equipo = crear_organizacion("Con viewer")
    OrganizationRepository().add_membership(equipo, viewer, "viewer")
    with autenticado_como(principal_de_sesion(viewer)):
        exigir(client.post(_ITEMS, json={"id_externo": "X", "organization_id": equipo}), 403)


# ── El ámbito de tenencia se abre y se cierra (ADR-034) ─────────────────────


@pytest.mark.parametrize("de_equipo", [True, False])
def test_alcance_resuelto_acota_el_bloque_y_lo_suelta_al_salir(tmp_db, de_equipo):
    """Omitir ``organization_id`` no es «sin ámbito»: es el personal. Y el ámbito
    tiene que soltarse: en código síncrono quedaría clavado en el hilo."""
    user_id, personal = crear_usuario_con_organizacion("alcance@example.test")
    equipo = _equipo(user_id) if de_equipo else None

    with tenant_scope(None):
        with alcance_resuelto(user_id, equipo) as (resuelta, _rol):
            assert current_organization() == resuelta == (equipo or personal)
        assert current_organization() is None

        with pytest.raises(RuntimeError), alcance_resuelto(user_id, equipo):
            raise RuntimeError("algo falló a mitad")
        assert current_organization() is None


def test_una_resolucion_rechazada_no_abre_ambito(tmp_db):
    """Primero se valida y después se acota: si no, la petición quedaría acotada a
    una organización ajena mientras sube el 403."""
    intruso, ajena = crear_usuario("intruso@example.test"), crear_organizacion("Ajena")

    with tenant_scope(None):
        with pytest.raises(OrganizationAccessError), alcance_resuelto(intruso, ajena):
            pass  # pragma: no cover — la resolución lanza antes de entrar
        assert current_organization() is None
