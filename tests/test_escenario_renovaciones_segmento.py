"""Escenario de los contratos que vencen en el segmento de una regla (CU-43).

Lo que no hace una persona lo lanza el escenario a mano, en el orden del cierre:
los productores del outbox, el despachador y el envío del digest.
"""

from __future__ import annotations

from datetime import date, timedelta
from typing import Any
from urllib.parse import parse_qsl, urlparse

import pytest

from db.database import connect
from db.empresas import create_empresa, link_adjudicaciones
from scheduler.kpi_precompute import run_kpi_precompute
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion
from tests.recorridos import abrir_oportunidad, exigir
from tests.relicitacion_comun import (
    CASOS,
    UNA_PRORROGA,
    sembrar_contratos_que_volvieron_a_salir,
)

pytestmark = pytest.mark.usefixtures("kdf_barato")

#: Parámetro de la pantalla → parámetro de la API, como lo traduce
#: ``web/src/app/(dashboard)/mi-pipeline/_hooks/use-renovaciones.ts``.
_A_LA_API = {"meses": "months", "importe_min": "min_importe", "importe_max": "max_importe"}


def _adjudicado(id_externo: str, titulo: str, *, dias: int, importe: float, **campos: Any) -> None:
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


def test_cu43_lo_que_anticipo_me_espera_en_la_agenda_y_no_cuenta_como_perdido(client, api_db):
    """CU-43 — de Renovaciones a la agenda y a la ficha, aunque la ingesta siga trabajando."""
    sembrar_contratos_que_volvieron_a_salir()
    run_kpi_precompute()
    _adjudicado(
        "REN-ANTICIPA", "Soporte SAP", dias=150, importe=1_000, tecnologia="SAP", **UNA_PRORROGA
    )
    with connect() as c:
        c.execute(
            "UPDATE adjudicaciones SET fecha_adjudicacion = '2024-05-01' "
            "WHERE licitacion_id = 'REN-ANTICIPA'"
        )
        empresa_id = create_empresa(c, nombre_canonico="Incumbente SA")
        (adjudicacion_id,) = c.execute(
            "SELECT id FROM adjudicaciones WHERE licitacion_id = 'REN-ANTICIPA'"
        ).fetchone()
    ana = abrir_sesion("anticipa-ana@example.com", client, nombre="Ana")
    pid = abrir_oportunidad(ana, "REN-ANTICIPA")["id"]

    # La cola de revisión puede tardar días en decir de qué empresa es.
    with connect() as c:
        link_adjudicaciones(c, [(empresa_id, adjudicacion_id)])

    [fila] = exigir(ana.get("/pursuits/agenda"))["items"]
    assert (fila["pursuit_id"], fila["due_kind"]) == (pid, "relicitacion")
    # Nada vencido: con una prórroga por delante, el concurso se espera tras el fin.
    assert (fila["banda"], fila["cuenta_en"]) == ("despues", ["sin_paso"])
    assert fila["relicitacion_desde"] > fila["fecha_fin_efectiva"]
    assert (fila["relicitacion_grupo"], fila["relicitacion_n"]) == ("una", CASOS)
    assert fila["adjudicatario"] == "Incumbente SA"

    adjudicacion = exigir(ana.get(f"/pursuits/{pid}"))["adjudicacion"]
    assert adjudicacion["renovacion_anticipada"] is True


def test_cu43_un_contrato_en_prorroga_tambien_se_anticipa(client, api_db):
    """CU-43 — ya acabó, pero su concurso está por salir: se ve, se ordena y se espera."""
    sembrar_contratos_que_volvieron_a_salir()
    run_kpi_precompute()
    hace_dos_anos_y_medio = (date.today() - timedelta(days=900)).isoformat()
    _adjudicado("REN-VENCE", "Soporte SAP", dias=20, importe=1_000, **UNA_PRORROGA)
    _adjudicado("REN-PRORROGA", "Hosting SAP", dias=-100, importe=1_000, **UNA_PRORROGA)
    _adjudicado("REN-ACABADO", "Portal web", dias=-100, importe=1_000)
    with connect() as c:
        c.execute("UPDATE adjudicaciones SET fecha_adjudicacion = %s", (hace_dos_anos_y_medio,))
    ana = abrir_sesion("prorroga-ana@example.com", client, nombre="Ana")

    def listar(**filtros: Any) -> list[dict[str, Any]]:
        # El ámbito por defecto de la pantalla deja fuera los sembrados para la tabla.
        params = {"months": 6, "q": "SAP", "order_by": "concurso", **filtros}
        return exigir(ana.get("/competitive/renovaciones", params=params))["items"]

    filas = listar(en_prorroga="true")
    assert [f["licitacion_id"] for f in filas] == ["REN-PRORROGA", "REN-VENCE"]
    assert filas[0]["dias_restantes"] == -100
    assert filas[0]["relicitacion_hasta"] > date.today().isoformat()
    assert [f["licitacion_id"] for f in listar()] == ["REN-VENCE"]

    pid = abrir_oportunidad(ana, "REN-PRORROGA")["id"]
    [fila] = exigir(ana.get("/pursuits/agenda"))["items"]
    # Nadie llegó tarde a esa licitación: no se pregunta cómo quedó.
    assert (fila["pursuit_id"], fila["due_kind"]) == (pid, "relicitacion")


def test_cu43_me_entero_de_lo_que_vence_en_mi_segmento_y_de_quien_lo_tiene(client, api_db, correos):
    """CU-43 — de la regla al aviso, del aviso al listado y del listado al silencio."""
    from scheduler.jobs.event_dispatch import dispatch_pending
    from scheduler.watchlist_alerts import send_pending_digests
    from services.avisos_outbox import emitir_avisos

    _adjudicado("REN-SAP-1", "Soporte SAP", dias=150, importe=120_000, tecnologia="SAP")
    _adjudicado("REN-SAP-2", "Evolutivo SAP", dias=300, importe=80_000, tecnologia="SAP")
    _adjudicado("REN-SAP-MINI", "Licencia SAP", dias=150, importe=3_000, tecnologia="SAP")
    _adjudicado("REN-OTRO", "Portal web", dias=150, importe=90_000, tecnologia="Drupal")
    # Ya acabó: está en la pantalla, y el aviso habla de los que van a acabar.
    _adjudicado(
        "REN-SAP-PRORROGA",
        "Hosting SAP",
        dias=-30,
        importe=99_000,
        tecnologia="SAP",
        **UNA_PRORROGA,
    )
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
    assert aviso["title"] == "2 contratos por vencer: SAP mediano"
    assert "Lo tiene Incumbente SA (120.000 € sin IVA)" in aviso["body"]
    assert aviso["rule_id"] == regla.json()["id"]
    assert aviso["licitacion_id"] is None
    assert _avisos(bea) == []

    # El enlace enseña esos contratos y ninguno más.
    destino = urlparse(aviso["destino"])
    assert destino.path == "/mi-pipeline"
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
    assert correo["subject"] == "Outvey · 2 contratos de tu segmento que vencen"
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
