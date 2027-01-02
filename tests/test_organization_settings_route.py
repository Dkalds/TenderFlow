"""``/organizations/{id}/settings`` por HTTP: quién lee, quién escribe y qué responde.

La lógica del servicio, con dobles, está en ``test_unit_organization_settings_service.py``.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from db.database import connect_read
from db.repositories.organizations import OrganizationRepository
from services.organizations import get_settings, objetivo_del_anio
from shared.audit_events import ORG_SETTINGS_UPDATED
from shared.dates import hoy_peninsular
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


def test_el_objetivo_de_un_anio_no_pisa_el_del_anterior(equipo, monkeypatch) -> None:
    """Dirección dice si el año pasado se cumplió: hace falta el objetivo que tenía entonces."""

    def en(anio: int, objetivo: float | None) -> None:
        monkeypatch.setattr("services.organizations.hoy_peninsular", lambda: date(anio, 1, 2))
        equipo.guardar(objetivo_anual_eur=objetivo)

    def de(anio: int) -> float | None:
        return objetivo_del_anio(OrganizationRepository().get_settings(equipo.org), anio)

    # Guardado antes de llevar la cuenta por año: vale para cualquiera.
    OrganizationRepository().update_settings(equipo.org, {"objetivo_anual_eur": 2_500_000})
    assert (de(2026), de(2027)) == (2_500_000, 2_500_000)

    en(2027, 3_000_000)
    en(2027, 3_200_000)  # corregir el de este año no toca el pasado
    assert (de(2026), de(2027)) == (2_500_000, 3_200_000)
    # Nadie ha puesto el de 2028: sigue el último. Y quitarlo no borra lo anterior.
    assert de(2028) == 3_200_000
    en(2028, None)
    assert (de(2027), de(2028)) == (3_200_000, None)
    # Y no se cuela en lo que lee el equipo.
    assert "objetivos_por_anio" not in equipo.leer()


def test_sin_objetivo_antes_no_se_inventa_el_del_anio_pasado(equipo) -> None:
    equipo.guardar(objetivo_anual_eur=1_000_000)
    guardado = OrganizationRepository().get_settings(equipo.org)
    este = hoy_peninsular().year
    assert objetivo_del_anio(guardado, este) == 1_000_000
    assert objetivo_del_anio(guardado, este - 1) is None


@pytest.mark.parametrize("anterior", [None, 2_500_000.0])
def test_corregir_el_objetivo_del_anio_pasado_no_toca_ningun_otro(equipo, anterior) -> None:
    """Ni el vigente, aunque nadie lo haya vuelto a poner este año, ni los de antes."""
    este = hoy_peninsular().year

    def objetivos() -> list[float | None]:
        guardado = OrganizationRepository().get_settings(equipo.org)
        return [objetivo_del_anio(guardado, anio) for anio in (este - 2, este - 1, este)]

    if anterior:
        OrganizationRepository().update_settings(equipo.org, {"objetivo_anual_eur": anterior})
    for corregido in (900_000, 1_200_000, None):
        # La respuesta es la configuración vigente.
        vigente = equipo.guardar(objetivo_anual_eur=corregido, objetivo_anio=este - 1)
        assert vigente["objetivo_anual_eur"] == anterior
        assert objetivos() == [anterior, corregido, anterior]

    for fuera in (este - 2, este + 1):
        rechazo = equipo.guardar(codigo=422, objetivo_anual_eur=1, objetivo_anio=fuera)
        assert "del pasado" in rechazo["detail"]
    assert objetivos() == [anterior, None, anterior]

    with connect_read() as c:
        rastro = f"event={ORG_SETTINGS_UPDATED} |%{este - 1}%"
        (cuantas,) = c.execute(
            "SELECT count(*) FROM audit_log WHERE detail LIKE %s", (rastro,)
        ).fetchone()
    assert cuantas == 3  # una por corrección, con su año


def test_dos_personas_cambiando_dos_anios_no_se_pisan(equipo, monkeypatch) -> None:
    """Otra guarda el de este año justo antes de que se escriba el del pasado."""
    este = hoy_peninsular().year
    equipo.guardar(objetivo_anual_eur=1_000_000)
    escribir = OrganizationRepository.update_settings

    def con_otra_por_medio(repo, org, patch, **kwargs) -> Any:
        otra = {"objetivo_anual_eur": 3e6, "objetivos_por_anio": {str(este): 3e6}}
        escribir(repo, org, otra)
        return escribir(repo, org, patch, **kwargs)

    monkeypatch.setattr(OrganizationRepository, "update_settings", con_otra_por_medio)
    vigente = equipo.guardar(objetivo_anual_eur=900_000, objetivo_anio=este - 1)
    assert vigente["objetivo_anual_eur"] == 3e6
    guardado = OrganizationRepository().get_settings(equipo.org)
    assert [objetivo_del_anio(guardado, a) for a in (este - 1, este)] == [900_000, 3e6]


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
