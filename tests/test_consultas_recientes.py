"""Consultas recientes del Investigador, guardadas por usuario (v176)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from tests.escenarios import abrir_sesion

pytestmark = pytest.mark.usefixtures("kdf_barato")


def _apuntar(sesion: Any, consulta: str) -> list[str]:
    respuesta = sesion.post("/me/consultas-recientes", json={"consulta": consulta})
    assert respuesta.status_code == 200, respuesta.text
    consultas: list[str] = respuesta.json()["consultas"]
    return consultas


def test_la_lista_es_de_cada_persona_y_la_ultima_va_primero(
    client: TestClient, api_db: Path
) -> None:
    ana = abrir_sesion("historial-ana@example.com", client)
    luis = abrir_sesion("historial-luis@example.com")

    _apuntar(ana, "mantenimiento SAP en Andalucía")
    _apuntar(ana, "baja temeraria")
    _apuntar(luis, "licencias Oracle")

    assert ana.get("/me/consultas-recientes").json() == {
        "consultas": ["baja temeraria", "mantenimiento SAP en Andalucía"]
    }
    assert luis.get("/me/consultas-recientes").json() == {"consultas": ["licencias Oracle"]}


def test_repetir_una_consulta_la_sube_sin_duplicarla(client: TestClient, api_db: Path) -> None:
    ana = abrir_sesion("historial-repite@example.com", client)
    _apuntar(ana, "baja temeraria")
    _apuntar(ana, "licencias SAP")

    # Los espacios de más no cuentan como otra consulta.
    assert _apuntar(ana, "  baja   temeraria ") == ["baja temeraria", "licencias SAP"]


def test_se_recuerdan_las_diez_ultimas(client: TestClient, api_db: Path) -> None:
    from db.repositories.consultas_recientes import MAX_CONSULTAS

    ana = abrir_sesion("historial-tope@example.com", client)
    for i in range(MAX_CONSULTAS + 3):
        consultas = _apuntar(ana, f"consulta {i}")

    assert len(consultas) == MAX_CONSULTAS
    assert consultas[0] == f"consulta {MAX_CONSULTAS + 2}"
    assert "consulta 0" not in consultas


@pytest.mark.parametrize("consulta", ["", "   ", "x" * 501], ids=["vacia", "espacios", "enorme"])
def test_una_consulta_vacia_o_enorme_se_rechaza(
    client: TestClient, api_db: Path, consulta: str
) -> None:
    ana = abrir_sesion("historial-invalida@example.com", client)

    assert ana.post("/me/consultas-recientes", json={"consulta": consulta}).status_code == 422
    assert ana.get("/me/consultas-recientes").json() == {"consultas": []}


def test_sin_sesion_no_hay_historial(client: TestClient, api_db: Path) -> None:
    assert client.get("/api/v1/me/consultas-recientes").status_code == 401


def test_el_export_y_el_borrado_rgpd_la_cubren(client: TestClient, api_db: Path) -> None:
    from services.gdpr import anonymize_user_data, export_account_data

    ana = abrir_sesion("historial-rgpd@example.com", client)
    _apuntar(ana, "baja temeraria")

    exportado = export_account_data(ana.user_id)
    assert exportado["consultas_recientes"] == [{"consulta": "baja temeraria"}]

    anonymize_user_data("clave-cualquiera", user_id=ana.user_id)
    assert ana.get("/me/consultas-recientes").json() == {"consultas": []}
