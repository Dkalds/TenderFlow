"""El productor de avisos de caducidad (``emitir_avisos_de_caducidad``), contra Postgres."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta

import pytest

from db.events import get_events_by_type
from db.notifications import listar_alertas
from db.repositories.organization_capabilities import OrganizationCapabilitiesRepository
from db.repositories.organizations import OrganizationRepository
from scheduler.jobs.event_dispatch import dispatch_pending
from services.documentacion_caducidad import emitir_avisos_de_caducidad
from tests.usuarios import crear_usuario, crear_usuario_con_organizacion

HOY = datetime.now(UTC).date()


def _en(dias: int) -> date:
    return HOY + timedelta(days=dias)


@pytest.fixture
def equipo(tmp_db) -> dict[str, int]:
    repo = OrganizationRepository()
    ids = {
        rol: crear_usuario(f"doc-{rol}@example.test")
        for rol in ("owner", "admin", "member", "ex_admin")
    }
    org = int(repo.create_organization("Integradora", ids["owner"])["id"])
    repo.add_membership(org, ids["admin"], "admin")
    repo.add_membership(org, ids["member"], "member")
    repo.add_membership(org, ids["ex_admin"], "admin", status="revoked")
    return {"org": org, **ids}


def _documento(nombre: str, dias: int | None, tipo: str | None = None) -> dict:
    documento = {"nombre": nombre, "vigente_hasta": None if dias is None else _en(dias)}
    return documento | ({"tipo": tipo} if tipo else {})


def _declarar(org: int, *documentos: dict) -> None:
    OrganizationCapabilitiesRepository().replace(
        org,
        certificaciones=list(documentos),
        facturacion=[],
        referencias=[],
        perfiles_equipo=[],
    )


def _payloads() -> list[dict]:
    return [e["payload"] for e in get_events_by_type("organizacion.documento_caduca")]


def test_avisa_a_quien_puede_renovar_una_vez_por_umbral(equipo):
    seguridad_social = _documento("Seguridad Social", -2, "corriente_seguridad_social")
    _declarar(
        equipo["org"],
        _documento("Certificado AEAT", 20, "corriente_aeat"),
        _documento("ISO 9001", 200),
        seguridad_social,
        _documento("ROLECE", None, "rolece"),
    )

    assert emitir_avisos_de_caducidad(HOY) == 2

    por_documento = {p["documento"]: p for p in _payloads()}
    assert set(por_documento) == {"Certificado AEAT", "Seguridad Social"}
    aeat = por_documento["Certificado AEAT"]
    assert (aeat["umbral"], aeat["dias_restantes"]) == (30, 20)
    assert (aeat["tipo"], aeat["categoria"]) == ("corriente_aeat", "administrativa")
    assert aeat["aviso_titulo"] == "Caduca en 20 días"
    assert {s["user_id"] for s in aeat["seguidores"]} == {equipo["owner"], equipo["admin"]}
    assert por_documento["Seguridad Social"]["umbral"] == 0
    assert por_documento["Seguridad Social"]["aviso_titulo"] == "Ha caducado"
    # «Ha caducado» sigue siendo verdad aunque llegue tarde: no tiene fecha tope.
    assert aeat["vence"] == _en(20).isoformat()
    assert por_documento["Seguridad Social"]["vence"] is None

    # Cada día corre otra vez; nada nuevo que decir.
    assert emitir_avisos_de_caducidad(HOY) == 0
    # Guardar el perfil otra vez (las filas cambian de id) tampoco repite.
    _declarar(
        equipo["org"],
        _documento("certificado  aeat", 20, "corriente_aeat"),
        seguridad_social,
    )
    assert emitir_avisos_de_caducidad(HOY) == 0

    # Trece días después, a siete de caducar: el umbral siguiente.
    assert emitir_avisos_de_caducidad(HOY + timedelta(days=13)) == 1
    assert _payloads()[-1]["umbral"] == 7


def test_renovar_con_otra_fecha_vuelve_a_avisar(equipo):
    emitidos = []
    for dias in (5, 365, 50):  # a punto de caducar, fuera del horizonte y otra vez dentro
        _declarar(equipo["org"], _documento("ENS", dias))
        emitidos.append(emitir_avisos_de_caducidad(HOY))

    assert emitidos == [1, 0, 1]
    assert [p["umbral"] for p in _payloads()] == [7, 60]


def test_la_organizacion_personal_no_avisa(tmp_db):
    """No concurre a nada y la pantalla no deja declararle perfil."""
    _uid, personal = crear_usuario_con_organizacion("doc-personal@example.test")
    _declarar(personal, _documento("ISO 27001", 3))

    assert emitir_avisos_de_caducidad(HOY) == 0


def test_el_despachador_lo_deja_en_la_campana_de_owner_y_admin(equipo):
    _declarar(equipo["org"], _documento("Clasificación V-2", 45, "clasificacion_empresarial"))
    assert emitir_avisos_de_caducidad(HOY) == 1
    dispatch_pending()

    bandejas = {
        rol: listar_alertas(equipo["org"], user_id=equipo[rol], limit=10, offset=0)["items"]
        for rol in ("owner", "admin", "member", "ex_admin")
    }
    assert {rol: len(avisos) for rol, avisos in bandejas.items()} == {
        "owner": 1,
        "admin": 1,
        "member": 0,
        "ex_admin": 0,
    }
    (aviso,) = bandejas["owner"]
    assert aviso["type"].startswith("documentacion_caduca:")
    assert aviso["title"] == "Caduca en 45 días: Clasificación V-2"
    assert _en(45).isoformat() in aviso["body"]
    assert aviso["licitacion_id"] is None
