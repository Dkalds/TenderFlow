"""CU-50 — conectar el asistente propio a la organización, preguntarle y desconectarlo.

Las dos aplicaciones de verdad sobre la misma base: la persona trabaja en la consola
(API) y su asistente entra por el MCP, con OAuth completo. Ver ``tests/asistente.py``.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from tests.asistente import URL_MCP, Asistente, servidor_mcp
from tests.concesiones import conceder
from tests.escenarios import abrir_sesion, sembrar_licitacion

pytestmark = pytest.mark.usefixtures("kdf_barato")

SEIS = {
    "mi_agenda",
    "mis_oportunidades",
    "vencimientos_cartera",
    "buscar_licitaciones",
    "buscar_en_pliegos",
    "ficha_licitacion",
}


def _en_dias(dias: int) -> str:
    return (datetime.now(UTC) + timedelta(days=dias)).isoformat()


def test_cu50_conectar_preguntar_y_desconectar(
    client, api_db, monkeypatch: pytest.MonkeyPatch
) -> None:
    sembrar_licitacion("EXP-CU50", "Soporte del ERP municipal", fecha_limite=_en_dias(5))
    sembrar_licitacion(
        "EXP-CU50-GANADA",
        "Mantenimiento de SAP",
        fecha_inicio=_en_dias(-300)[:10],
        fecha_fin=_en_dias(90)[:10],
    )
    persona = abrir_sesion("cu50-persona@example.com", client)
    conceder("email", persona.email)
    equipo = persona.post("/organizations", json={"name": "Preventa SAP"})
    assert equipo.status_code == 201, equipo.text
    oid = int(equipo.json()["id"])
    en_equipo = {"organization_id": oid}
    abierta = persona.post("/pursuits", json={"licitacion_id": "EXP-CU50", **en_equipo}).json()
    persona.patch(
        f"/pursuits/{abierta['id']}",
        params=en_equipo,
        json={"offer_price_eur": 98_765, "responsible_user_id": persona.user_id},
    )
    ganada = persona.post("/pursuits", json={"licitacion_id": "EXP-CU50-GANADA", **en_equipo})
    for cambio in (
        {"decision": "go", "decision_reason": "margen del 31 por ciento"},
        {"status": "preparing"},
        {"status": "submitted"},
        {"status": "won", "awarded_amount_eur": 150_000},
    ):
        movida = persona.patch(f"/pursuits/{ganada.json()['id']}", params=en_equipo, json=cambio)
        assert movida.status_code == 200, movida.text

    # Sin el ajuste, Ajustes no promete nada.
    assert persona.get("/me/mcp-clients").json()["connect"] is None

    with servidor_mcp(monkeypatch) as http:
        como = persona.get("/me/mcp-clients").json()["connect"]
        assert como == {"url": f"{URL_MCP}/equipo/mcp", "blocked_reason": None}

        claude = Asistente(http)
        claude.conectar(persona.email, oid)
        # Antes de aprobar, la pantalla dijo qué organización, qué sale y hacia dónde.
        assert "Preventa SAP" in claude.pantalla and "claude.ai" in claude.pantalla
        assert claude.herramientas() == SEIS

        # «¿Qué me vence esta semana?»
        semana = claude.preguntar("mi_agenda", dias=7)
        assert semana["contenido_no_confiable"] is True
        (plazo,) = [f for f in semana["resultados"] if f["id_externo"] == "EXP-CU50"]
        assert plazo["que_vence"] == "plazo" and plazo["es_mia"] is True

        # «Resúmeme esta licitación.»
        ficha = claude.preguntar("ficha_licitacion", id_externo="EXP-CU50")
        assert ficha["contenido_no_confiable"] is True
        assert "Soporte del ERP municipal" in str(ficha)

        # «¿Qué contratos se nos acaban?»
        (contrato,) = claude.preguntar("vencimientos_cartera", meses=6)["resultados"]
        assert contrato["id_externo"] == "EXP-CU50-GANADA"

        todo = str(claude.preguntar("mis_oportunidades")) + str(semana)
        assert "EXP-CU50" in todo
        # Ni el precio de la oferta, ni el motivo de la decisión, ni correos.
        for reservado in ("98765", "margen del 31", persona.email):
            assert reservado not in todo

        # En Ajustes se ve la conexión, con su organización y su fecha…
        (conexion,) = persona.get("/me/mcp-clients").json()["items"]
        assert conexion["client_name"] == "Claude"
        assert conexion["organization_name"] == "Preventa SAP"
        assert conexion["connected_at"]

        # …y desconectar corta en la llamada siguiente.
        assert persona.delete(f"/me/mcp-clients/{conexion['id']}").status_code == 204
        assert claude.rpc("tools/list", {}).status_code == 401
        assert persona.get("/me/mcp-clients").json()["items"] == []

    # Conectar y desconectar quedan en el rastro del equipo, no solo en el suyo.
    rastro = persona.get(f"/organizations/{oid}/audit").text
    assert "org.mcp_client_connected" in rastro and "org.mcp_client_disconnected" in rastro
