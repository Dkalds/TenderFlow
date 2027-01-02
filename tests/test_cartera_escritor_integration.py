"""F4.3 — el escritor de la cartera contra Postgres.

Lo que ``tests/test_cartera_escritor.py`` fija con el repositorio doblado, aquí de
punta a punta: cerrar como ganada por la API deja el contrato en la cartera, una
prórroga mueve la fecha de fin, la renovación se crea una vez y los avisos no se repiten.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient

from db.database import connect
from db.repositories.cartera import CarteraRepository
from db.repositories.organizations import OrganizationRepository
from scheduler.pipeline_pasos_impl import _run_cartera_avisos
from services.cartera import EVENTO_CARTERA_VENCE, emitir_avisos_de_fin, sincronizar_cartera
from services.pursuits import create_pursuit
from shared.dates import hoy_peninsular
from shared.dto import PursuitCreate
from tests.escenarios import sembrar_licitacion
from tests.recorridos import insertar
from tests.relicitacion_comun import tabla_de_ejemplo
from tests.usuarios import autenticado_como, crear_usuario, principal_de_sesion

_GANADA = "LIC-ESCR-GANADA"
_RELICITACION = "LIC-ESCR-RELICITACION"
_AJENA = "LIC-ESCR-AJENA"


class _Equipo:
    """Una organización con su owner en sesión y el expediente que gana."""

    def __init__(self, client: TestClient) -> None:
        self.client = client
        self.owner, self.organizacion = self.entrar("owner-escritor@example.test")

    def entrar(self, email: str) -> tuple[int, int]:
        """Una cuenta nueva con su organización compartida pasa a ser la de la sesión."""
        user_id = crear_usuario(email)
        creada = OrganizationRepository().create_organization(f"Equipo {email}", user_id)
        self.user_id, self.activa = user_id, int(creada["id"])
        return self.user_id, self.activa

    def pedir(self, metodo: str, ruta: str, **kwargs: Any) -> httpx.Response:
        params = {"organization_id": self.activa}
        return self.client.request(metodo, f"/api/v1/pursuits/{ruta}", params=params, **kwargs)

    def presentar(self) -> int:
        """Oportunidad ya presentada: el paso previo a ganar."""
        creado, _ = create_pursuit(
            self.owner, PursuitCreate(licitacion_id=_GANADA, organization_id=self.organizacion)
        )
        with connect() as conn:
            conn.execute(
                "UPDATE pursuits SET status = 'submitted', decision = 'go', "
                "decision_reason = 'encaja', submitted_at = '2025-01-10T00:00:00+00:00' "
                "WHERE id = %s",
                (int(creado.id),),
            )
        return int(creado.id)

    def ganar(self, **licitacion: Any) -> dict[str, Any]:
        """Gana el expediente por la API y devuelve su fila de cartera."""
        sembrar_licitacion(_GANADA, f"Contrato {_GANADA}", **licitacion)
        self.pursuit_id = self.presentar()
        respuesta = self.pedir(
            "PATCH", str(self.pursuit_id), json={"status": "won", "awarded_amount_eur": 150000}
        )
        assert respuesta.status_code == 200, respuesta.text
        return self.fila()

    def fila(self) -> dict[str, Any]:
        filas = CarteraRepository().list_for_organization(self.organizacion)
        (fila,) = (f for f in filas if f["pursuit_id"] == self.pursuit_id)
        return dict(fila)


@pytest.fixture()
def equipo(client: TestClient, api_db: Path) -> Iterator[_Equipo]:
    equipo = _Equipo(client)
    with autenticado_como(lambda: principal_de_sesion(equipo.user_id)):
        yield equipo


def _fin(contrato: dict[str, Any]) -> tuple[Any, Any]:
    return contrato["fecha_fin_efectiva"], contrato["fecha_fin_origen"]


def test_cerrar_como_ganada_deja_el_contrato_en_la_cartera(equipo: _Equipo) -> None:
    fila = equipo.ganar(fecha_inicio="2025-03-01", duracion_valor=24.0, duracion_unidad="MON")

    assert _fin(fila) == ("2027-03-01", "duracion")
    assert fila["importe_adjudicado"] == 150000.0
    assert [c["pursuit_id"] for c in equipo.pedir("GET", "cartera").json()] == [equipo.pursuit_id]


@pytest.mark.parametrize(
    ("adjudicaciones", "importe"),
    [
        # Una UTE deja una fila por miembro con el importe entero.
        ([("A00000001", 80_000), ("A00000002", 80_000)], 80_000.0),
        # Dos adjudicaciones: sin importe anotado no se sabe cuál es la propia.
        ([("A00000001", 80_000), ("A00000002", 500_000)], None),
    ],
    ids=["ute", "dos-lotes"],
)
def test_sin_importe_anotado_la_cartera_no_suma_adjudicaciones_ajenas(
    equipo: _Equipo, adjudicaciones: list[tuple[str, int]], importe: float | None
) -> None:
    sembrar_licitacion(_GANADA, "Contrato")
    pursuit_id = equipo.presentar()
    with connect() as conn:
        conn.execute("UPDATE pursuits SET status = 'won' WHERE id = %s", (pursuit_id,))
        for nif, euros in adjudicaciones:
            conn.execute(
                "INSERT INTO adjudicaciones "
                "(licitacion_id, nif, nombre, importe_adjudicado, fecha_extraccion) "
                "VALUES (%s, %s, %s, %s, '2025-02-01')",
                (_GANADA, nif, f"Empresa {nif}", euros),
            )

    (fila,) = CarteraRepository().fuentes_ganadas(pursuit_id=pursuit_id)
    assert fila["importe_adjudicaciones"] == importe


def test_una_prorroga_registrada_mueve_la_fecha_de_fin(equipo: _Equipo) -> None:
    equipo.ganar(fecha_fin="2026-12-31")

    # Lo que deja `contract_events` al detectar la prórroga: la licitación con
    # la fecha nueva y el evento que la registra.
    with connect() as conn:
        conn.execute(
            "UPDATE licitaciones SET fecha_fin = '2027-12-31' WHERE id_externo = %s", (_GANADA,)
        )
        conn.execute(
            "INSERT INTO contrato_eventos (licitacion_id, tipo, fecha, campo, valor_antes, "
            "valor_despues) VALUES (%s, 'prorroga', '2026-06-01', 'fecha_fin', "
            "'2026-12-31', '2027-12-31')",
            (_GANADA,),
        )

    assert sincronizar_cartera(dry_run=False).actualizados == 1
    fila = equipo.fila()
    assert _fin(fila) == ("2027-12-31", "prorroga")
    assert fila["prorrogas_aplicadas"] == 1

    # Idempotente: la segunda pasada no escribe.
    assert sincronizar_cartera(dry_run=False).actualizados == 0


def test_preparar_renovacion_crea_una_sola_oportunidad(equipo: _Equipo) -> None:
    sembrar_licitacion(_RELICITACION, "Relicitación")
    cartera_id = equipo.ganar(fecha_fin="2026-12-31")["id"]
    ruta = f"cartera/{cartera_id}/renovacion"

    primera = equipo.pedir("POST", ruta, json={"licitacion_id": _RELICITACION})
    assert primera.status_code == 200, primera.text
    assert primera.json()["creada"] is True
    renovacion_id = primera.json()["renovacion_pursuit_id"]

    segunda = equipo.pedir("POST", ruta, json={"licitacion_id": _RELICITACION})
    assert segunda.json() == {
        "cartera_id": cartera_id,
        "renovacion_pursuit_id": renovacion_id,
        "creada": False,
    }

    detalle = equipo.pedir("GET", str(renovacion_id)).json()
    assert (detalle["status"], detalle["licitacion_id"]) == ("identified", _RELICITACION)
    comentarios = equipo.pedir("GET", f"{renovacion_id}/comments").json()
    assert any(_GANADA in c["body"] for c in comentarios["items"])


def test_preparar_renovacion_rechaza_el_expediente_vigente_y_lo_ajeno(equipo: _Equipo) -> None:
    sembrar_licitacion(_AJENA, "Ajena", fecha_fin="2026-12-31")
    ruta = f"cartera/{equipo.ganar(fecha_fin='2026-12-31')['id']}/renovacion"

    assert equipo.pedir("POST", ruta, json={"licitacion_id": _GANADA}).status_code == 422

    equipo.entrar("otro-escritor@example.test")
    assert equipo.pedir("POST", ruta, json={"licitacion_id": _AJENA}).status_code == 404


def test_los_avisos_no_se_repiten(equipo: _Equipo) -> None:
    from db.events import get_events

    fila = equipo.ganar(fecha_fin="2026-11-30")

    hoy = date(2026, 9, 19)
    assert emitir_avisos_de_fin(hoy) == 1
    assert emitir_avisos_de_fin(hoy) == 0
    (evento,) = get_events("contrato_cartera", fila["id"], event_type=EVENTO_CARTERA_VENCE)
    assert evento["payload"]["meses"] == 3
    assert evento["payload"]["destinatarios"] == [equipo.owner]


@pytest.mark.parametrize(
    "duracion",
    [
        {"duracion_valor": 9_000.0, "duracion_unidad": "ANN", "fecha_inicio": "2025-03-01"},
        {"duracion_valor": 48.0, "duracion_unidad": "MON", "fecha_inicio": "9999-01-01"},
    ],
    ids=["duracion-imposible", "inicio-en-el-borde"],
)
def test_una_duracion_imposible_no_deja_sin_avisos_a_las_demas_organizaciones(
    equipo: _Equipo, duracion: dict[str, Any]
) -> None:
    _, otra = equipo.entrar("otra-cartera@example.test")
    fin = (hoy_peninsular() + timedelta(days=25)).isoformat()
    for organizacion, licitacion, campos in (
        (equipo.organizacion, _GANADA, duracion),
        (otra, _AJENA, {"fecha_fin": fin}),
    ):
        sembrar_licitacion(licitacion, "Contrato", **campos)
        insertar(
            "pursuits",
            organization_id=organizacion,
            licitacion_id=licitacion,
            responsible_user_id=equipo.owner,
            status="won",
            created_at="2025-01-01",
            updated_at="2025-01-01",
            version=1,
        )

    assert _run_cartera_avisos() == "ok"

    with connect() as conn:
        avisadas = conn.execute(
            "SELECT organization_id FROM domain_events WHERE event_type = %s",
            (EVENTO_CARTERA_VENCE,),
        ).fetchall()
    assert [int(f[0]) for f in avisadas] == [otra]
    # El contrato sin fecha calculable entra igual, sin fecha de fin.
    [fila] = CarteraRepository().list_for_organization(equipo.organizacion)
    assert _fin(dict(fila)) == (None, None)


def test_un_fin_publicado_en_el_borde_del_calendario_no_rompe_la_cartera(equipo: _Equipo) -> None:
    assert _fin(equipo.ganar(fecha_fin="0001-01-01")) == ("0001-01-01", "publicada")

    respuesta = equipo.pedir("GET", "cartera")

    assert respuesta.status_code == 200, respuesta.text
    [contrato] = respuesta.json()
    assert contrato["relicitacion_desde"] is None


def test_la_fecha_puesta_a_mano_da_ventana_y_sobrevive_a_la_resincronizacion(
    equipo: _Equipo, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Si la fuente publica otra después, la resincronización diaria no la pisa."""
    monkeypatch.setattr("services.cartera.tabla_vigente", tabla_de_ejemplo)
    fila = equipo.ganar()  # ni fecha de fin ni duración: entra sin ventana
    assert fila["fecha_fin_efectiva"] is None

    respuesta = equipo.pedir("PATCH", f"cartera/{fila['id']}", json={"fecha_fin": "2027-06-30"})

    assert respuesta.status_code == 200, respuesta.text
    cuerpo = respuesta.json()
    assert _fin(cuerpo) == ("2027-06-30", "manual")
    # Sin duración publicada no se sabe qué prórroga le queda, y se dice.
    assert cuerpo["relicitacion_grupo"] == "sin_dato"
    assert (cuerpo["relicitacion_desde"], cuerpo["relicitacion_hasta"]) == (
        "2027-03-31",
        "2027-12-30",
    )
    # La respuesta es el contrato de la lista, con su licitación: no un eco.
    assert cuerpo["titulo"] == f"Contrato {_GANADA}"

    with connect() as conn:
        conn.execute(
            "UPDATE licitaciones SET fecha_fin = '2028-01-31' WHERE id_externo = %s", (_GANADA,)
        )
    resumen = sincronizar_cartera(dry_run=False)
    assert (resumen.manuales, resumen.actualizados) == (1, 0)
    assert _fin(equipo.fila()) == ("2027-06-30", "manual")


def test_la_fecha_de_fin_rechaza_lo_imposible_y_lo_ajeno(equipo: _Equipo) -> None:
    ruta = f"cartera/{equipo.ganar(fecha_inicio='2025-03-01')['id']}"

    antes_del_inicio = equipo.pedir("PATCH", ruta, json={"fecha_fin": "2025-02-28"})
    assert antes_del_inicio.status_code == 422
    assert "anterior al inicio" in antes_del_inicio.json()["detail"]

    equipo.entrar("otro-fecha-fin@example.test")
    assert equipo.pedir("PATCH", ruta, json={"fecha_fin": "2027-06-30"}).status_code == 404

    # Ninguno de los dos intentos escribió nada.
    assert _fin(equipo.fila()) == (None, None)
