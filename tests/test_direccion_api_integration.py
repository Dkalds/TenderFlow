"""Dirección por HTTP y contra Postgres: la ventana, la carga del equipo y el feed.

Las funciones puras, en ``test_direccion_tarjetas.py``.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from dataclasses import dataclass
from typing import Any

import pytest
from fastapi.testclient import TestClient

from db.database import connect, connect_read
from db.repositories.organization_nifs import OrganizationNifRepository
from db.repositories.organizations import OrganizationRepository
from shared.dates import hoy_peninsular
from tests.usuarios import autenticado_como, crear_usuario, principal_de_sesion


@dataclass(frozen=True)
class Equipo:
    """Una organización con una ganada (2026), una perdida (2024) y una en preparación."""

    client: TestClient
    owner: int
    member: int
    org: int

    def get(self, ruta: str = "direccion", **params: str) -> Any:
        return self.client.get(
            f"/api/v1/pursuits/{ruta}", params={"organization_id": self.org, **params}
        )

    def cuadro(self, **params: str) -> dict[str, Any]:
        respuesta = self.get(**params)
        assert respuesta.status_code == 200, respuesta.text
        return respuesta.json()

    def poner_nif(self) -> None:
        OrganizationNifRepository().replace_all(
            self.org, nifs=[{"nif": "B12345674", "principal": True}]
        )


def _evento(c: Any, actor: int, creado: str, cambios: dict[str, Any]) -> None:
    c.execute(
        "INSERT INTO pursuit_events (pursuit_id, organization_id, event_type, "
        " actor_user_id, payload_json, created_at) "
        "SELECT id, organization_id, 'pursuit.updated', %s, %s, %s "
        "FROM pursuits WHERE licitacion_id = 'DIR-2'",
        (actor, json.dumps({"changes": cambios}), creado),
    )


@pytest.fixture
def equipo(client: TestClient) -> Iterator[Equipo]:
    owner, member = (
        crear_usuario("dir-owner@example.test"),
        crear_usuario("dir-member@example.test"),
    )
    repo = OrganizationRepository()
    org = int(repo.create_organization("Equipo Dirección", owner)["id"])
    repo.add_membership(org, member, "member")
    with connect() as c:
        for i, (status, outcome, closed_at) in enumerate(
            [
                ("won", "won", "2026-03-01T10:00:00+00:00"),
                ("lost", "lost", "2024-03-01T10:00:00+00:00"),
                ("preparing", "pending", None),
            ]
        ):
            c.execute(
                "INSERT INTO licitaciones (id_externo, titulo, fecha_limite, fecha_extraccion) "
                "VALUES (%s, %s, '2026-10-15', '2026-01-01T00:00:00+00:00')",
                (f"DIR-{i}", f"Expediente {i}"),
            )
            alta = "2024-01-01T00:00:00+00:00"
            c.execute(
                "INSERT INTO pursuits (licitacion_id, organization_id, responsible_user_id, "
                " status, outcome, identified_at, closed_at, created_at, updated_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (f"DIR-{i}", org, owner, status, outcome, alta, closed_at, alta, alta),
            )
        _evento(
            c,
            owner,
            "2026-10-01T09:00:00+00:00",
            {
                "status": {"from": "qualifying", "to": "preparing"},
                "outcome_reason": {"from": None, "to": "nota libre"},
            },
        )
    with autenticado_como(principal_de_sesion(owner)):
        yield Equipo(client, owner, member, org)


def test_la_carga_responde_y_no_la_tapa_la_ruta_por_id(equipo: Equipo) -> None:
    resp = equipo.get("direccion/carga")
    assert resp.status_code == 200, resp.text
    cuerpo = resp.json()
    assert cuerpo["total_abiertas"] == 1
    # El member sale aunque no tenga nada: estar libre es parte de la respuesta.
    assert {r["user_id"]: r["abiertas"] for r in cuerpo["responsables"]} == {
        equipo.member: 0,
        equipo.owner: 1,
    }


def test_un_member_no_ve_la_carga(equipo: Equipo) -> None:
    with autenticado_como(principal_de_sesion(equipo.member)):
        assert equipo.get("direccion/carga").status_code == 403


def test_la_ventana_del_cuadro_es_de_cierres(equipo: Equipo) -> None:
    historico = equipo.cuadro()
    assert historico["cierres"] == 2
    assert historico["anterior_desde"] is None

    # Identificadas las dos en 2024; sólo una se cerró dentro de la ventana.
    # Con final: abierta, pasa de 366 días el 2027-01-02 y ya no se compara con un año antes.
    ventana = equipo.cuadro(period_from="2026-01-01T00:00:00Z", period_to="2026-12-31T00:00:00Z")
    assert ventana["cierres"] == 1
    assert ventana["cierres_historico"] == 2
    assert ventana["anterior_desde"].startswith("2025-01-01")


@pytest.mark.parametrize(
    ("desde", "hasta", "codigo"),
    [
        pytest.param("2026-06-01T00:00:00Z", "2026-01-01T00:00:00Z", 422, id="invertida"),
        # Comparadas tal cual darían un 500.
        pytest.param("2026-01-01T00:00:00", "2026-06-01T00:00:00Z", 200, id="una-sin-zona"),
        # El año 1 no tiene año anterior con el que comparar.
        pytest.param("0001-01-01T00:00:00Z", "2026-06-01T00:00:00Z", 200, id="anio-1"),
    ],
)
def test_ventanas_extremas(equipo: Equipo, desde: str, hasta: str, codigo: int) -> None:
    respuesta = equipo.get(period_from=desde, period_to=hasta)
    assert respuesta.status_code == codigo, respuesta.text


def test_el_feed_dice_que_cambio(equipo: Equipo) -> None:
    resp = equipo.get("actividad")
    assert resp.status_code == 200, resp.text
    # El texto libre (`outcome_reason`) no se publica; el cambio de etapa sí.
    assert resp.json()["items"][0]["cambios"] == [
        {"campo": "status", "desde": "qualifying", "hasta": "preparing"}
    ]


def test_retiradas_organo_y_objetivo_salen_de_la_base(equipo: Equipo) -> None:
    """El órgano del maestro, la etapa desde la que se retiró y el objetivo guardado."""
    with connect() as c:
        c.execute(
            "INSERT INTO organos (organo_id, nombre_canonico, nombre_normalizado, "
            "created_at, updated_at) VALUES (9, 'Ayuntamiento de Málaga', "
            "'ayuntamiento de malaga', '2026-01-01', '2026-01-01')"
        )
        c.execute(
            "UPDATE licitaciones SET organo_id = 9, organo_contratacion = 'AYTO. MALAGA' "
            "WHERE id_externo LIKE 'DIR-%'"
        )
        c.execute(
            "UPDATE pursuits SET status = 'withdrawn', outcome = 'cancelled', "
            "closed_at = '2026-10-02T09:00:00+00:00', outcome_reason_code = 'sin_capacidad' "
            "WHERE licitacion_id = 'DIR-2'"
        )
        _evento(
            c,
            equipo.owner,
            "2026-10-02T09:00:00+00:00",
            {"status": {"from": "preparing", "to": "withdrawn"}},
        )
    guardado = equipo.client.put(
        f"/api/v1/organizations/{equipo.org}/settings", json={"objetivo_anual_eur": 2_000_000}
    )
    assert guardado.status_code == 200, guardado.text

    cuadro = equipo.cuadro()
    organo = next(c for c in cuadro["cortes"] if c["clave"] == "organo")
    assert [f["clave"] for f in organo["filas_sin_base"]] == ["Ayuntamiento de Málaga"]
    assert cuadro["retiradas"] == 1
    assert {p["etapa"]: p["n"] for p in cuadro["probabilidades_etapa"]} == {
        "identified": 3,
        "qualifying": 3,
        "go_no_go": 3,
        "preparing": 3,
        "submitted": 2,
    }
    assert cuadro["objetivo"]["objetivo_eur"] == 2_000_000


def test_el_anio_pasado_se_ve_con_el_objetivo_de_entonces(equipo: Equipo) -> None:
    pasado = hoy_peninsular().year - 1
    with connect() as c:
        c.execute(
            "UPDATE pursuits SET status = 'won', outcome = 'won', awarded_amount_eur = 120000, "
            "closed_at = %s WHERE licitacion_id = 'DIR-2'",
            (f"{pasado}-05-04T09:00:00+00:00",),
        )
        c.execute(
            "UPDATE organizations SET settings_json = %s WHERE id = %s",
            ('{"objetivo_anual_eur": 100000}', equipo.org),
        )
    equipo.client.put(
        f"/api/v1/organizations/{equipo.org}/settings", json={"objetivo_anual_eur": 2_000_000}
    )

    cuadro = equipo.cuadro()
    assert cuadro["objetivo"]["objetivo_eur"] == 2_000_000
    objetivo = cuadro["anio_anterior"]["objetivo"]
    assert (objetivo["anio"], objetivo["objetivo_eur"]) == (pasado, 100_000)
    assert objetivo["ganado_eur"] >= 120_000
    assert cuadro["anio_anterior"]["cumbre"]["hoy"] == f"{pasado}-12-31"


def test_sin_cierres_suficientes_ensena_lo_que_publican_las_adjudicaciones(equipo: Equipo) -> None:
    # Sin NIF no hay nada que buscar, y la pantalla lo pide.
    sin_nif = equipo.cuadro()["historial_publico"]
    assert (sin_nif["nifs"], sin_nif["contratos"]) == (0, 0)

    equipo.poner_nif()
    # El cuadro cuenta los años en hora peninsular.
    hace_un_anio = f"{hoy_peninsular().year - 1}-06-01"
    with connect() as c:
        c.execute("UPDATE licitaciones SET organo_contratacion = 'Ayuntamiento de Málaga'")
        for i, importe in enumerate((100_000, 50_000)):
            c.execute(
                "INSERT INTO adjudicaciones (licitacion_id, nombre, nif, fecha_adjudicacion, "
                " importe_adjudicado, fecha_extraccion) "
                "VALUES (%s, 'Acme', 'B-12345674', %s, %s, %s)",
                (f"DIR-{i}", hace_un_anio, importe, hace_un_anio),
            )
    publicado = equipo.cuadro()["historial_publico"]
    assert (publicado["nifs"], publicado["contratos"], publicado["importe_eur"]) == (1, 2, 150_000)
    assert publicado["muestra"][0] == {
        "licitacion_id": "DIR-0",
        "organo": "Ayuntamiento de Málaga",
        "fecha": hace_un_anio,
        "importe_eur": 100_000,
    }

    # Un contrato de este año cuenta en el historial, pero no en el año pasado.
    este_anio = hoy_peninsular().isoformat()
    with connect() as c:
        c.execute(
            "INSERT INTO adjudicaciones (licitacion_id, nombre, nif, fecha_adjudicacion, "
            " importe_adjudicado, fecha_extraccion) "
            "VALUES ('DIR-2', 'Acme', 'B12345674', %s, 1, %s)",
            (este_anio, este_anio),
        )
    con_el_de_hoy = equipo.cuadro()["historial_publico"]
    pasado = con_el_de_hoy["anio_anterior"]
    assert con_el_de_hoy["contratos"] == 3
    assert (pasado["anio"], pasado["contratos"], pasado["importe_eur"]) == (
        int(hace_un_anio[:4]),
        2,
        150_000,
    )
    assert [o["importe_eur"] for o in pasado["objetivos"]] == [150_000, 188_000, 300_000]


def test_el_cuadro_lee_todo_con_una_sola_conexion(
    equipo: Equipo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Cada lectura suelta con ámbito cuesta tres viajes a la base: van agrupadas."""
    import db.connection as conn_mod
    from services.direccion import cuadro_de_direccion

    equipo.poner_nif()
    pedidas: list[bool] = []
    get_conn = conn_mod._get_conn

    def contar(*args: Any, **kwargs: Any) -> Any:
        pedidas.append(bool(kwargs.get("read_only")))
        return get_conn(*args, **kwargs)

    monkeypatch.setattr(conn_mod, "_get_conn", contar)
    cuadro = cuadro_de_direccion(equipo.owner, equipo.org)

    # Con dos cierres se lee también el historial publicado: es el caso caro.
    assert cuadro.historial_publico is not None
    assert cuadro.historial_publico.nifs == 1
    # La membresía, que va antes de abrir el ámbito, y el grupo.
    assert pedidas == [True, True]


def test_si_falla_la_configuracion_las_lecturas_siguientes_salen_igual(
    equipo: Equipo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El fallo es de SQL, a mitad de la transacción que comparten las lecturas."""

    def falla(*_: object) -> None:
        with connect_read() as c:
            c.execute("SELECT 1 / 0")

    equipo.poner_nif()
    monkeypatch.setattr(OrganizationRepository, "get_settings", falla)
    cuadro = equipo.cuadro()

    assert cuadro["cierres_historico"] == 2
    assert cuadro["historial_publico"]["nifs"] == 1


def test_si_falla_el_historial_publico_el_cuadro_sale_igual(
    equipo: Equipo, monkeypatch: pytest.MonkeyPatch
) -> None:
    def falla(*_: object) -> None:
        raise RuntimeError("timeout")

    monkeypatch.setattr("services.direccion._leer_historial_publico", falla)
    assert equipo.cuadro()["historial_publico"] is None


def test_el_radar_no_aprende_de_una_desierta(equipo: Equipo) -> None:
    from db.repositories.pursuits import PursuitRepository

    with connect() as c:
        c.execute("UPDATE pursuits SET desglose_al_abrir = '{}'")
    assert len(PursuitRepository().closed_scored_rows(equipo.org)) == 2
    with connect() as c:
        c.execute(
            "UPDATE pursuits SET outcome_reason_code = 'desierto_o_anulado' "
            "WHERE licitacion_id = 'DIR-1'"
        )
    assert len(PursuitRepository().closed_scored_rows(equipo.org)) == 1
