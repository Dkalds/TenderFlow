"""Alerta por defecto (D53), contra Postgres.

Guardar el ámbito de una organización sin reglas le crea una alerta diaria a nombre de
quien guarda. Qué reglas salen del ámbito está en ``tests/test_unit_alerta_por_defecto.py``.
"""

from __future__ import annotations

import importlib
from dataclasses import dataclass
from typing import Any

import pytest

from db.database import connect_read
from db.repositories.audit import AuditRepository
from db.repositories.organizations import OrganizationRepository
from services.organizations import update_settings
from services.watchlist_rules import WatchlistRule, create_rule, delete_rule, list_rules
from shared.dto import OrganizationSettings
from shared.identity import user_key_from_email
from tests.usuarios import crear_usuario


@dataclass(frozen=True)
class _Equipo:
    owner: int
    admin: int
    org: int

    def guardar(self, user_id: int, **ambito: Any) -> None:
        update_settings(user_id, self.org, OrganizationSettings(**ambito))

    def reglas(self) -> list[dict[str, Any]]:
        with connect_read() as c:
            cur = c.execute(
                "SELECT id, user_id, user_key, nombre, tecnologia, cpv, ccaa, frequency, active, "
                "email, visibility FROM watchlist_rules WHERE organization_id = %s ORDER BY id",
                (self.org,),
            )
            nombres = [d[0] for d in cur.description]
            return [dict(zip(nombres, fila, strict=True)) for fila in cur.fetchall()]


@pytest.fixture()
def equipo(tmp_db: Any) -> _Equipo:
    owner = crear_usuario("alerta-owner@example.test")
    admin = crear_usuario("alerta-admin@example.test")
    organizations = OrganizationRepository()
    org = int(organizations.create_organization("Equipo con alerta", owner)["id"])
    organizations.add_membership(org, admin, "admin")
    return _Equipo(owner, admin, org)


def test_guardar_las_tecnologias_crea_la_alerta_de_quien_guarda(equipo: _Equipo) -> None:
    equipo.guardar(equipo.admin, tecnologias=["SAP", "ORACLE"], cpvs=["72"], ccaas=["Madrid"])

    reglas = equipo.reglas()
    assert [r["tecnologia"] for r in reglas] == ["SAP", "ORACLE"]
    correo = "alerta-admin@example.test"
    for regla in reglas:
        assert regla["user_id"] == equipo.admin
        assert regla["user_key"] == user_key_from_email(correo, equipo.admin)
        assert regla["email"] == correo
        assert regla["visibility"] == "private"
        assert (regla["frequency"], regla["active"]) == ("daily", 1)
        assert (regla["cpv"], regla["ccaa"]) == ("72", "Madrid")


def test_queda_en_el_rastro_y_en_la_watchlist_solo_de_quien_guarda(equipo: _Equipo) -> None:
    equipo.guardar(equipo.admin, tecnologias=["SAP"])

    (regla,) = equipo.reglas()
    (creada,) = [
        e
        for e in AuditRepository().list_for_organization(equipo.org)
        if e["event_type"] == "watchlist_rule.created"
    ]
    assert creada["actor_user_id"] == equipo.admin
    assert f'"rule_id": {regla["id"]}' in creada["detail"]
    assert "alerta_por_defecto" in creada["detail"]

    # Lo que lista /mi-watchlist. El owner no la ve: es privada de quien la recibe.
    assert [r.tecnologia for r in list_rules(equipo.admin, equipo.org)] == ["SAP"]
    assert list_rules(equipo.owner, equipo.org) == []


def test_volver_a_guardar_no_duplica_y_borrarla_es_una_baja_definitiva(equipo: _Equipo) -> None:
    equipo.guardar(equipo.owner, tecnologias=["SAP"])
    equipo.guardar(equipo.owner, tecnologias=["SAP"])
    equipo.guardar(equipo.admin, tecnologias=["IBM"])
    (regla,) = equipo.reglas()
    assert regla["tecnologia"] == "SAP"

    assert delete_rule(equipo.owner, int(regla["id"]), equipo.org)
    equipo.guardar(equipo.owner, tecnologias=["SAP"])
    assert equipo.reglas() == []


def test_con_alguna_regla_en_la_organizacion_no_crea(equipo: _Equipo) -> None:
    create_rule(
        equipo.admin, WatchlistRule(nombre="La mía", keyword="erp"), organization_id=equipo.org
    )

    equipo.guardar(equipo.owner, tecnologias=["SAP"])

    assert [r["nombre"] for r in equipo.reglas()] == ["La mía"]


def test_sin_tecnologias_ni_cpvs_no_crea(equipo: _Equipo) -> None:
    equipo.guardar(equipo.owner, ccaas=["Madrid"])
    assert equipo.reglas() == []


def test_el_script_cuenta_sin_escribir_y_aplica_al_owner(equipo: _Equipo) -> None:
    # Una organización ya configurada: tecnologías guardadas, sin alerta.
    OrganizationRepository().update_settings(equipo.org, {"tecnologias": ["SAP"]})
    script = importlib.import_module("scripts.crear_alertas_por_defecto")

    cuenta = script.recorrer(aplicar=False)
    assert [p["organization_id"] for p in cuenta["pendientes"]] == [equipo.org]
    assert cuenta["reglas_creadas"] == 0
    assert equipo.reglas() == []

    assert script.recorrer(aplicar=True)["reglas_creadas"] == 1
    (regla,) = equipo.reglas()
    assert regla["user_id"] == equipo.owner
    assert regla["tecnologia"] == "SAP"

    # Idempotente: la segunda pasada ya no encuentra nada que hacer.
    otra = script.recorrer(aplicar=True)
    assert otra["pendientes"] == []
    assert otra["ya_tuvo_alerta"] >= 1
    assert len(equipo.reglas()) == 1
