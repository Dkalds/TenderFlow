"""El resumen diario con su pliego, de la base al correo (B3 del plan 2026-10).

CU-04 — lo que la regla casa llega por correo con fecha límite, importe base,
solvencia del pliego y veredicto del checklist. Recorre el camino real de
``send_pending_digests``; solo el transporte del correo es un doble.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from db.repositories.condiciones_oficiales import CondicionesOficialesRepository
from db.repositories.organization_capabilities import OrganizationCapabilitiesRepository
from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
from scheduler import pipeline_pasos_impl
from scheduler.watchlist_alerts import send_pending_digests
from services import jobs
from services.digest_pliego import MAX_FICHAS_POR_PASADA, pedir_fichas_que_faltan
from services.watchlist_rules import WatchlistRule, create_rule
from tests.dedupe_comun import marcar
from tests.escenarios import sembrar_licitacion
from tests.recorridos import hecho, insertar, sembrar_documento, sembrar_ficha
from tests.usuarios import crear_usuario_con_organizacion

_CORREO = "resumen@example.test"


def _en_el_resumen(
    lic: str, *, regla: int, plazo: str = "2027-03-01", user_id: int | None = None, **campos: Any
) -> None:
    sembrar_licitacion(
        lic,
        f"Soporte {lic}",
        estado="PUB",
        fecha_publicacion="2026-10-25",
        fecha_limite=plazo,
        **campos,
    )
    insertar(
        "pending_digests",
        user_key="clave-resumen",
        user_id=user_id,
        recipient_email=_CORREO,
        entry_id=regla,
        licitacion_id=lic,
        frequency="daily",
        matched_at="2026-10-26",
    )


@pytest.fixture()
def pendiente(tmp_db) -> tuple[int, int]:
    """Una organización con capacidad, una regla con correo y dos coincidencias."""
    owner, org = crear_usuario_con_organizacion(_CORREO)
    OrganizationCapabilitiesRepository().replace(
        org,
        certificaciones=[],
        facturacion=[{"ejercicio": 2025, "importe_eur": 5_000_000}],
        referencias=[],
        perfiles_equipo=[],
    )
    regla = create_rule(owner, WatchlistRule(nombre="SAP", tecnologia="SAP"), organization_id=org)

    # Con ficha y base declarada; sin ficha y base desconocida.
    importes = {
        "RES-1": {
            "importe": 250_000.0,
            "importe_tipo": "sin_iva",
            "importe_base_sin_iva": 250_000.0,
        },
        "RES-2": {"importe": 90_000.0, "importe_tipo": "desconocido"},
    }
    for lic, importe in importes.items():
        _en_el_resumen(
            lic,
            regla=regla,
            plazo="2026-11-20T14:00:00+00:00",
            user_id=owner,
            tecnologia="SAP",
            **importe,
        )
    volumen = "Volumen anual de negocios superior a 300.000 euros."
    sembrar_ficha("RES-1", economic_solvency=[hecho(11, volumen, 13, amount_eur=300_000)])
    return org, regla


@pytest.fixture()
def envio() -> Iterator[MagicMock]:
    with patch("scheduler.watchlist_alerts.enviar_email_transaccional", return_value=True) as doble:
        yield doble


def test_el_correo_lleva_base_solvencia_y_checklist(pendiente, envio) -> None:
    with patch("services.app_urls.frontend_base_url", return_value="https://app.example"):
        assert send_pending_digests("daily") == 1

    texto = envio.call_args.kwargs["texto"]
    assert "250.000 € sin IVA" in texto
    assert "fecha límite 2026-11-20" in texto
    assert (
        "Solvencia económica: Volumen anual de negocios superior a 300.000 euros. (cumple)" in texto
    )
    assert "Checklist frente a la capacidad de tu organización: cumple" in texto
    # La segunda, sin ficha: base desconocida y ni una línea de pliego.
    assert "base desconocida" in texto
    assert "90.000 €" not in texto
    assert texto.count("Solvencia que pide el pliego:") == 1
    assert "Ficha: https://app.example/detalle?lic=RES-1" in texto
    assert envio.call_args.kwargs["html"].count(">Ver ficha</a>") == 2


@pytest.fixture()
def _hora_de_entrega() -> Iterator[None]:
    with patch("scheduler.pipeline_pasos_impl._es_ventana_de_entrega", return_value=True):
        yield


@pytest.mark.usefixtures("pendiente", "_hora_de_entrega")
def test_la_ficha_que_falta_se_hace_antes_de_que_salga_el_correo(envio) -> None:
    """La licitación casa y se envía en la misma pasada: el envío espera a la ficha."""
    sembrar_documento("RES-2", status="pending")

    def consumidor(_: float) -> None:
        job = jobs.claim("test")
        assert job is not None and job.tipo == jobs.TIPO_FICHA_PLIEGO
        assert job.payload["licitacion_id"] == "RES-2"
        sembrar_ficha("RES-2", technical_solvency=[hecho(11, "Dos servicios SAP similares.")])
        jobs.ack(job.id, worker_id="test")

    with patch("services.digest_pliego.time.sleep", side_effect=consumidor) as espera:
        assert pipeline_pasos_impl._run_digests()["daily"] == "ok"

    espera.assert_called_once()
    assert "Solvencia técnica: Dos servicios SAP similares." in envio.call_args.kwargs["texto"]


def test_solo_se_pide_la_ficha_que_se_puede_hacer(pendiente) -> None:
    org, regla = pendiente
    # RES-1 ya tiene ficha, RES-2 no tiene documentos.
    sembrar_documento("RES-1", status="pending")
    for lic, tipo, entrada in (
        ("SOLO-ACTA", "acta", regla),
        ("AVISO", "legal", -101),
        ("REPUBLICADA", "legal", regla),
        ("FALLIDA", "legal", regla),
    ):
        _en_el_resumen(lic, regla=entrada)
        sembrar_documento(lic, tipo=tipo, status="pending")
    TenderFactSheetsRepository().upsert(
        licitacion_id="FALLIDA",
        status="failed",
        extraction_version="v3",
        model="test",
        facts=None,
        field_count=0,
        evidence_count=0,
        error_detail="JSON roto",
    )
    marcar("REPUBLICADA", "RES-1")
    assert pedir_fichas_que_faltan() == []

    _en_el_resumen("LEIDA", regla=regla)
    sembrar_documento("LEIDA", status="extracted")
    (pedida,) = pedir_fichas_que_faltan()
    # La pasada siguiente la encuentra en marcha y no la pide otra vez.
    assert pedir_fichas_que_faltan() == [pedida]
    job = jobs.obtener(pedida)
    assert job is not None
    assert (job.payload["licitacion_id"], job.organization_id) == ("LEIDA", None)

    # La que ya pidió alguien al abrir la oportunidad se espera, no se paga dos veces.
    sembrar_documento("RES-2", status="pending")
    suya = jobs.enqueue(
        jobs.TIPO_FICHA_PLIEGO, {"licitacion_id": "RES-2", "model": "m"}, organization_id=org
    )
    assert sorted(pedir_fichas_que_faltan()) == sorted([pedida, suya])


def test_una_regla_que_casa_muchas_no_llena_la_cola(pendiente) -> None:
    _, regla = pendiente
    manana = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    ultima = MAX_FICHAS_POR_PASADA + 1
    for i in range(ultima + 1):
        _en_el_resumen(
            f"MUCHAS-{i:02d}", regla=regla, plazo=manana if i == ultima else "2099-01-01"
        )
        sembrar_documento(f"MUCHAS-{i:02d}", status="pending")

    pedidas = [jobs.obtener(job_id) for job_id in pedir_fichas_que_faltan()]

    assert len(pedidas) == MAX_FICHAS_POR_PASADA
    primera, segunda = pedidas[0], pedidas[1]
    assert primera is not None and segunda is not None
    # Lo que cierra antes va primero, y espaciadas: quien pulse «Extraer ficha» no
    # espera a toda la tanda.
    assert primera.payload["licitacion_id"] == f"MUCHAS-{ultima}"
    assert segunda.run_after - primera.run_after == timedelta(seconds=90)


def test_cada_organizacion_tiene_su_turno_en_las_fichas_del_resumen(pendiente) -> None:
    """Lo que cierra antes manda dentro de cada una, no entre ellas."""
    _, regla = pendiente
    otra, org_otra = crear_usuario_con_organizacion("otra@example.test")
    regla_otra = create_rule(otra, WatchlistRule(keyword="soporte"), organization_id=org_otra)
    manana = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    for i in range(MAX_FICHAS_POR_PASADA + 1):
        _en_el_resumen(f"MUCHAS-{i:02d}", regla=regla, plazo=manana)
        sembrar_documento(f"MUCHAS-{i:02d}", status="pending")
    _en_el_resumen("LA-OTRA", regla=regla_otra, plazo="2099-01-01", user_id=otra)
    sembrar_documento("LA-OTRA", status="pending")

    pedidas = [jobs.obtener(job_id) for job_id in pedir_fichas_que_faltan()]

    assert len(pedidas) == MAX_FICHAS_POR_PASADA
    assert [p.payload["licitacion_id"] for p in pedidas if p][:2] == ["MUCHAS-00", "LA-OTRA"]


@pytest.mark.usefixtures("pendiente", "_hora_de_entrega")
@pytest.mark.parametrize("falla", ["pedir", "esperar", "nadie_la_hace"])
def test_sin_la_ficha_el_correo_sale_igual(envio, falla: str) -> None:
    sembrar_documento("RES-2", status="pending")
    roto = RuntimeError("cola caída")
    with (
        patch("services.digest_pliego.ESPERA_MAXIMA_SEGUNDOS", 0),
        patch("services.digest_pliego.enqueue", side_effect=roto if falla == "pedir" else [1]),
        patch(
            "services.digest_pliego.obtener",
            side_effect=roto if falla == "esperar" else None,
            return_value=SimpleNamespace(estado="pending"),
        ),
    ):
        assert pipeline_pasos_impl._run_digests()["daily"] == "ok"
    envio.assert_called_once()


def test_un_fallo_cargando_el_pliego_no_para_el_correo(pendiente, envio) -> None:
    with patch.object(TenderFactSheetsRepository, "get_many", side_effect=RuntimeError("caída")):
        assert send_pending_digests("daily") == 1

    texto = envio.call_args.kwargs["texto"]
    assert "250.000 € sin IVA" in texto
    assert "Solvencia que pide el pliego:" not in texto


def test_lectura_en_lote_de_fichas_y_solvencia(pendiente) -> None:
    fichas = TenderFactSheetsRepository().get_many(["RES-1", "RES-2", "NO-EXISTE"])
    assert set(fichas) == {"RES-1"}
    assert fichas["RES-1"]["facts"]["economic_solvency"][0]["amount_eur"] == 300_000

    insertar(
        "licitacion_solvencia",
        licitacion_id="RES-2",
        orden=1,
        clase="tecnica",
        tipo_codigo="2",
        descripcion="Relación de servicios",
        fecha_extraccion="2026-10-25",
    )
    solvencia = CondicionesOficialesRepository().solvencia_de(["RES-1", "RES-2"])
    assert list(solvencia) == ["RES-2"]
    (fila,) = solvencia["RES-2"]
    assert (fila["clase"], fila["descripcion"]) == ("tecnica", "Relación de servicios")
    assert CondicionesOficialesRepository().solvencia_de([]) == {}
