"""``/analytics/resumen/desde-mi-ultima-visita`` — la frontera de F5.4.

``test_novedades_desde_ultima_visita.py`` fija el servicio. Lo que solo se ve
desde la ruta es que la última visita sale del principal, nunca de la query, y
que la organización se resuelve contra la membresía del usuario.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from db.database import connect_read
from db.notifications import MARCA_VISITA, get_unread_ids
from db.repositories.organizations import OrganizationRepository
from services.pursuits import create_pursuit
from shared.dto import PursuitCreate
from shared.identity import user_key_from_email
from tests.claves import clave_de_prueba
from tests.escenarios import sembrar_licitacion
from tests.recorridos import exigir, insertar
from tests.usuarios import crear_usuario

_URL = "/api/v1/analytics/resumen/desde-mi-ultima-visita"


def _iso(**delta: float) -> str:
    return (datetime.now(UTC) - timedelta(**delta)).isoformat()


def _usuario(nombre: str) -> tuple[int, str, dict[str, str]]:
    """``(user_id, user_key, cabeceras)`` de un usuario con API key propia."""
    email = f"{nombre}@example.test"
    user_id = crear_usuario(email)
    clave = clave_de_prueba(f"novedades-{user_id}", scopes="*", user_id=user_id)
    return user_id, user_key_from_email(email, user_id), {"X-API-Key": clave}


def _seguir(id_externo: str, *user_keys: str) -> None:
    sembrar_licitacion(id_externo, id_externo)
    for user_key in user_keys:
        insertar(
            "watchlist_items", user_key=user_key, id_externo=id_externo, created_at="2026-09-01"
        )


def _cambio(id_externo: str, **hace: float) -> None:
    insertar(
        "licitaciones_history",
        id_externo=id_externo,
        captured_at=_iso(**hace),
        snapshot_json='{"estado": "PUB"}',
        changed_fields="url",
    )


def _visto(user_key: str, **hace: float) -> str:
    """Una lectura de la campana: es lo que la ruta toma como última visita."""
    cuando = _iso(**hace)
    insertar("notification_reads", user_key=user_key, notification_id=cuando, read_at=cuando)
    return cuando


def _equipo(owner_id: int) -> int:
    return int(OrganizationRepository().create_organization(f"Equipo {owner_id}", owner_id)["id"])


def _oportunidad(user_id: int, organization_id: int, licitacion_id: str) -> None:
    sembrar_licitacion(licitacion_id, licitacion_id)
    create_pursuit(
        user_id, PursuitCreate(licitacion_id=licitacion_id, organization_id=organization_id)
    )


def _diff(client: Any, cabeceras: dict[str, str], **params: Any) -> tuple[str, list[str]]:
    """``(desde, expedientes)`` de la banda."""
    cuerpo = exigir(client.get(_URL, params=params, headers=cabeceras))
    return cuerpo["desde"], [i["licitacion_id"] for i in cuerpo["items"]]


def test_sin_credenciales_no_hay_diff(client):
    assert client.get(_URL).status_code == 401


def test_la_ultima_visita_es_la_de_quien_pregunta(client):
    """Ana ya vio el cambio y Bea no, aunque compartan equipo y expediente.

    Cada una tiene además una lectura anterior: con una sola, ``MIN(read_at)``
    daría lo mismo que ``MAX``. Pedir la banda del equipo no mueve el corte: la
    organización decide qué ledger se lee, no de quién es la visita.
    """
    ana_id, uk_ana, h_ana = _usuario("ana")
    bea_id, uk_bea, h_bea = _usuario("bea")
    equipo = _equipo(ana_id)
    OrganizationRepository().add_membership(equipo, bea_id, "member")
    _seguir("COMPARTIDA", uk_ana, uk_bea)
    _cambio("COMPARTIDA", days=3)
    _visto(uk_ana, days=6)
    visita_ana = _visto(uk_ana, days=1)
    _visto(uk_bea, days=8)
    visita_bea = _visto(uk_bea, days=5)

    assert _diff(client, h_ana) == (visita_ana, [])
    assert _diff(client, h_bea) == (visita_bea, ["COMPARTIDA"])
    assert _diff(client, h_ana, organization_id=equipo)[0] == visita_ana
    assert _diff(client, h_bea, organization_id=equipo)[0] == visita_bea


def test_marcar_todo_como_visto_mueve_mi_ultima_visita(client):
    """La marca es una fila reservada por usuario, que se actualiza en vez de crecer."""
    ana_id, uk_ana, h_ana = _usuario("ana")
    anterior = _visto(uk_ana, days=1)

    for _ in range(2):
        marca = exigir(client.post(f"{_URL}/visto", headers=h_ana))["visto_en"]
        assert _diff(client, h_ana)[0] == marca > anterior

    with connect_read() as c:
        filas = c.execute(
            "SELECT user_id, read_at FROM notification_reads WHERE notification_id = %s",
            (MARCA_VISITA,),
        ).fetchall()
    assert [tuple(f) for f in filas] == [(ana_id, marca)]
    # Ningún ``id_externo`` empieza así: la marca no pasa por expediente leído.
    assert MARCA_VISITA.startswith("__")
    assert get_unread_ids(["LIC-9"], user_id=ana_id) == ["LIC-9"]


def test_lo_que_sigue_otro_usuario_no_entra_en_mi_diff(client):
    _, _, h_ana = _usuario("ana")
    _, uk_bea, _ = _usuario("bea")
    _seguir("DE-BEA", uk_bea)
    _cambio("DE-BEA", hours=2)

    assert _diff(client, h_ana)[1] == []


def test_la_banda_del_equipo_exige_pertenecer_a_el(client):
    """Ana tiene organización personal y equipo propio: el 403 tiene que venir de
    no ser miembro de **ésa**, no de no ser miembro de ninguna."""
    ana_id, _, h_ana = _usuario("ana")
    bea_id, _, _ = _usuario("bea")
    OrganizationRepository().ensure_personal_organization(ana_id)
    org_ana, org_bea = _equipo(ana_id), _equipo(bea_id)
    _oportunidad(bea_id, org_bea, "PIPELINE-BEA")

    exigir(client.get(_URL, params={"organization_id": org_bea}, headers=h_ana), 403)
    exigir(client.get(_URL, params={"organization_id": org_ana}, headers=h_ana))


def test_la_banda_del_equipo_llega_solo_si_se_pide_y_solo_la_propia(client):
    """Sin ``organization_id`` es «solo lo mío», no «mi organización por defecto»:
    por eso Ana tiene movimiento también en su organización personal."""
    ana_id, _, h_ana = _usuario("ana")
    bea_id, _, _ = _usuario("bea")
    personal_ana = int(OrganizationRepository().ensure_personal_organization(ana_id)["id"])
    org_ana, org_bea = _equipo(ana_id), _equipo(bea_id)
    _oportunidad(ana_id, personal_ana, "EQ-PERSONAL")
    _oportunidad(ana_id, org_ana, "EQ-ANA")
    _oportunidad(bea_id, org_bea, "EQ-BEA")

    assert _diff(client, h_ana)[1] == []
    del_equipo = exigir(client.get(_URL, params={"organization_id": org_ana}, headers=h_ana))
    (item,) = del_equipo["items"]
    assert (item["subtipo"], item["licitacion_id"]) == ("pursuit", "EQ-ANA")


def test_el_limite_de_la_query_llega_al_servicio(client):
    _, uk_ana, h_ana = _usuario("ana")
    for horas in (1, 2, 3):
        _seguir(f"LIMITE-{horas}H", uk_ana)
        _cambio(f"LIMITE-{horas}H", hours=horas)

    assert _diff(client, h_ana, limit=2)[1] == ["LIMITE-1H", "LIMITE-2H"]


@pytest.mark.parametrize("limite", [0, 101])
def test_un_limite_fuera_de_rango_es_422(client, auth, limite):
    exigir(client.get(_URL, params={"limit": limite}, headers=auth), 422)


def test_el_diff_no_se_sirve_de_cache(client):
    _, uk_ana, h_ana = _usuario("ana")
    _seguir("CACHE", uk_ana)

    assert _diff(client, h_ana)[1] == []
    _cambio("CACHE", minutes=1)
    assert _diff(client, h_ana)[1] == ["CACHE"]
