"""``/organizations/{id}/settings`` por HTTP: quién lee, quién escribe y qué responde.

La lógica del servicio, con dobles, está en ``test_unit_organization_settings_service.py``.
"""

from __future__ import annotations

from typing import Any

import pytest

from db.database import connect_read
from db.repositories.organizations import OrganizationRepository
from services.organizations import get_settings
from shared.audit_events import ORG_SETTINGS_UPDATED
from tests.recorridos import exigir
from tests.usuarios import autenticado_como, crear_usuario, principal_de_sesion


class Equipo:
    """Una organización con ajustes y las peticiones de cada persona."""

    def __init__(self, client: Any) -> None:
        self._client = client
        self.personas = {
            rol: crear_usuario(f"{rol}@example.test")
            for rol in ("owner", "admin", "member", "outsider")
        }
        repo = OrganizationRepository()
        self.org = int(repo.create_organization("Equipo", self.personas["owner"])["id"])
        for rol in ("admin", "member"):
            repo.add_membership(self.org, self.personas[rol], rol)
        self.url = f"/api/v1/organizations/{self.org}/settings"

    def leer(self, quien: str = "owner", codigo: int = 200) -> Any:
        with autenticado_como(principal_de_sesion(self.personas[quien])):
            return exigir(self._client.get(self.url), codigo)

    def guardar(self, quien: str = "owner", codigo: int = 200, **ajustes: Any) -> Any:
        with autenticado_como(principal_de_sesion(self.personas[quien])):
            return exigir(self._client.put(self.url, json=ajustes), codigo)

    @property
    def familia(self) -> str:
        """Una familia que existe en el diccionario."""
        return get_settings(self.personas["owner"], self.org).tecnologias_disponibles[0]


@pytest.fixture()
def equipo(client) -> Equipo:
    return Equipo(client)


def test_un_miembro_lee_la_configuracion(equipo) -> None:
    cuerpo = equipo.leer("member")
    assert cuerpo["organization_id"] == equipo.org
    assert cuerpo["tecnologias"] == []
    assert cuerpo["tecnologias_disponibles"]


def test_quien_no_es_miembro_no_la_lee(equipo) -> None:
    equipo.leer("outsider", 403)


@pytest.mark.parametrize("quien", ["member", "outsider"])
def test_solo_owner_o_admin_la_cambian(equipo, quien) -> None:
    equipo.guardar(quien, 403, tecnologias=[equipo.familia])
    assert equipo.leer()["tecnologias"] == []


def test_una_familia_que_no_existe_es_422_y_no_se_guarda(equipo) -> None:
    assert "NO-EXISTE" in equipo.guardar(codigo=422, tecnologias=["NO-EXISTE"])["detail"]
    assert equipo.leer()["tecnologias"] == []


def test_un_campo_que_el_contrato_no_conoce_es_422(equipo) -> None:
    """Una clave mal escrita no puede devolver 200 sin haber guardado nada."""
    equipo.guardar(codigo=422, tecnologia=["SAP"])


def test_dos_administradores_no_se_borran_los_ajustes(equipo) -> None:
    """Cada uno manda lo suyo; lo que no viene en el cuerpo se queda como estaba."""
    familia = equipo.familia
    equipo.guardar(tecnologias=[familia], probabilidades_etapa={"preparing": 70})
    respuesta = equipo.guardar("admin", objetivo_anual_eur=450_000)

    # La respuesta ya es la configuración entera, no solo lo enviado.
    for leida in (respuesta, equipo.leer()):
        assert leida["tecnologias"] == [familia]
        assert leida["probabilidades_etapa"] == {"preparing": 70}
        assert leida["objetivo_anual_eur"] == 450_000


def test_vaciar_una_clave_es_mandarla_vacia(equipo) -> None:
    equipo.guardar(tecnologias=[equipo.familia], cpvs=["72"], objetivo_anual_eur=1000)
    equipo.guardar(tecnologias=[], objetivo_anual_eur=None)

    leida = equipo.leer()
    assert (leida["tecnologias"], leida["objetivo_anual_eur"]) == ([], None)
    assert leida["cpvs"] == ["72"]


def test_un_extremo_del_rango_se_compara_con_el_otro_guardado(equipo) -> None:
    """Un rango al revés guardado haría ilegible la configuración entera."""
    equipo.guardar(importe_max=100_000, cpvs=["72"])
    assert "importe_max" in equipo.guardar(codigo=422, importe_min=500_000)["detail"]

    leida = equipo.leer()
    assert (leida["importe_min"], leida["importe_max"], leida["cpvs"]) == (None, 100_000, ["72"])


def test_el_owner_la_cambia_y_queda_en_la_auditoria(equipo) -> None:
    familia = equipo.familia
    assert equipo.guardar(tecnologias=[familia], cpvs=["72"])["tecnologias"] == [familia]
    leida = equipo.leer("member")
    assert (leida["tecnologias"], leida["cpvs"]) == ([familia], ["72"])

    with connect_read() as c:
        detalles = c.execute(
            "SELECT detail FROM audit_log WHERE detail LIKE %s",
            (f"event={ORG_SETTINGS_UPDATED} |%",),
        ).fetchall()
    ((detalle,),) = detalles
    assert f"resource=org:{equipo.org}" in detalle
