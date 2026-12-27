"""Escenario de los contratos que vencen en el segmento de una regla (CU-43).

Recorrido completo por la API con sesión real. Ver ``tests/escenarios.py`` y
``docs/casos-de-uso.md``.

Lo que no hace una persona lo lanza el escenario a mano, en el orden del cierre:
los productores del outbox, el despachador y el envío del digest.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any
from urllib.parse import parse_qsl, urlparse

import pytest

from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion

pytestmark = pytest.mark.usefixtures("kdf_barato")

#: Parámetro de la pantalla → parámetro de la API, como lo traduce
#: ``web/src/app/(dashboard)/mercado/_hooks/use-renovaciones.ts``.
_A_LA_API = {"meses": "months", "importe_min": "min_importe", "importe_max": "max_importe"}


def _adjudicado(id_externo: str, titulo: str, *, dias: int, importe: float, **campos: Any) -> None:
    from db.database import connect

    sembrar_licitacion(
        id_externo,
        titulo,
        estado="ADJ",
        analysis_universe="technology_observed",
        fecha_fin=(date.today() + timedelta(days=dias)).isoformat(),
        fecha_limite=None,
        **campos,
    )
    with connect() as c:
        c.execute(
            "INSERT INTO adjudicaciones (licitacion_id, nombre, importe_adjudicado, "
            " fecha_extraccion) VALUES (%s, 'Incumbente SA', %s, '2026-09-01')",
            (id_externo, importe),
        )


def _pasa_una_semana() -> None:
    from db.database import connect

    hace_una_semana = (date.today() - timedelta(days=8)).isoformat()
    with connect() as c:
        c.execute(
            "UPDATE domain_events SET created_at = %s WHERE event_type = 'renovacion.en_segmento'",
            (hace_una_semana,),
        )
        c.execute(
            "UPDATE ingestion_cursors SET last_seen_updated = %s "
            "WHERE source = 'outbox_renovaciones_segmento'",
            (hace_una_semana,),
        )


def _avisos(sesion: Sesion) -> list[dict[str, Any]]:
    respuesta = sesion.get(
        "/notifications/alerts", params={"organization_id": sesion.organization_id}
    )
    assert respuesta.status_code == 200, respuesta.text
    return [a for a in respuesta.json()["items"] if a["type"].startswith("renovacion_segmento")]


@pytest.fixture()
def correos(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    enviados: list[dict[str, Any]] = []

    def _enviar(**kwargs: Any) -> bool:
        enviados.append(kwargs)
        return True

    monkeypatch.setattr("observability.alerts.enviar_email_transaccional", _enviar)
    monkeypatch.setattr("scheduler.watchlist_alerts.enviar_email_transaccional", _enviar)
    monkeypatch.setattr("services.app_urls.frontend_base_url", lambda: "https://consola.test")
    return enviados


def test_cu43_me_entero_de_lo_que_vence_en_mi_segmento_y_de_quien_lo_tiene(client, api_db, correos):
    """CU-43 — de la regla al aviso, del aviso al listado y del listado al silencio."""
    from scheduler.jobs.event_dispatch import dispatch_pending
    from scheduler.watchlist_alerts import send_pending_digests
    from services.avisos_outbox import emitir_avisos

    _adjudicado("REN-SAP-1", "Soporte SAP", dias=150, importe=120_000, tecnologia="SAP")
    _adjudicado("REN-SAP-2", "Evolutivo SAP", dias=300, importe=80_000, tecnologia="SAP")
    _adjudicado("REN-SAP-MINI", "Licencia SAP", dias=150, importe=3_000, tecnologia="SAP")
    _adjudicado("REN-OTRO", "Portal web", dias=150, importe=90_000, tecnologia="Drupal")
    ana = abrir_sesion("renueva-ana@example.com", client, nombre="Ana")
    bea = abrir_sesion("renueva-bea@example.com", nombre="Bea")

    regla = ana.post(
        "/watchlist/rules",
        json={
            "nombre": "SAP mediano",
            "tecnologia": "SAP",
            "min_importe": 50_000,
            "organization_id": ana.organization_id,
        },
    )
    assert regla.status_code == 201, regla.text
    # La de Bea no describe un mercado: el plazo no dice nada de un adjudicado.
    vacia = bea.post(
        "/watchlist/rules",
        json={"plazo_min_dias": 15, "organization_id": bea.organization_id},
    )
    assert vacia.status_code == 201, vacia.text

    assert emitir_avisos().segmentos == 1
    dispatch_pending()

    # La campana: un aviso con el recuento, quién lo tiene y hasta cuándo.
    (aviso,) = _avisos(ana)
    assert aviso["title"] == (
        "2 contratos de tu segmento acaban en los próximos 12 meses: SAP mediano"
    )
    assert "Lo tiene Incumbente SA (120.000 € sin IVA)" in aviso["body"]
    assert aviso["rule_id"] == regla.json()["id"]
    assert aviso["licitacion_id"] is None
    assert _avisos(bea) == []

    # El enlace enseña esos contratos y ninguno más.
    destino = urlparse(aviso["destino"])
    assert destino.path == "/mercado"
    consulta = dict(parse_qsl(destino.query))
    assert consulta.pop("vista") == "renovaciones"
    listado = ana.get(
        "/competitive/renovaciones",
        params={_A_LA_API.get(clave, clave): valor for clave, valor in consulta.items()},
    )
    assert listado.status_code == 200, listado.text
    assert {f["licitacion_id"] for f in listado.json()["items"]} == {"REN-SAP-1", "REN-SAP-2"}

    # El correo diario trae el mismo aviso, con sus contratos.
    assert send_pending_digests("daily") == 1
    (correo,) = correos
    assert correo["to_addr"] == ana.email
    assert correo["subject"] == "TenderFlow · 2 contratos de tu segmento que vencen"
    assert "Vencen en «SAP mediano» (2)" in correo["texto"]
    assert "Lo tiene Incumbente SA (80.000 € sin IVA)" in correo["texto"]
    assert f"https://consola.test{aviso['destino']}" in correo["texto"]
    assert "fecha límite" not in correo["texto"]

    # Otra pasada no repite nada.
    assert emitir_avisos().segmentos == 0
    dispatch_pending()
    assert len(_avisos(ana)) == 1

    # Se apaga en Ajustes, como los demás: lo que venza después ya no llega.
    tipos = {t["tipo"]: t for t in ana.get("/me/notification-preferences").json()["tipos"]}
    canales = tipos["renovacion.en_segmento"]["canales"]
    assert {c["canal"]: c["defecto"] for c in canales} == {"in_app": "immediate", "email": "daily"}
    apagado = ana.put(
        "/me/notification-preferences",
        json=[
            {"tipo": "renovacion.en_segmento", "canal": c["canal"], "frecuencia": "off"}
            for c in canales
        ],
    )
    assert apagado.status_code == 200, apagado.text
    _adjudicado("REN-SAP-3", "Otro SAP", dias=80, importe=70_000, tecnologia="SAP")
    _pasa_una_semana()
    assert emitir_avisos().segmentos == 1
    dispatch_pending()
    assert send_pending_digests("daily") == 0
    assert len(_avisos(ana)) == 1
