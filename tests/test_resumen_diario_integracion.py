"""El resumen diario con su pliego, de la base al correo (B3 del plan 2026-10).

CU-04 — lo que la regla casa llega por correo con fecha límite, importe base,
solvencia del pliego y veredicto del checklist. Recorre el camino real de
``send_pending_digests``: ``load_pending_digests`` con las columnas del importe
y la organización de la regla, la carga en lote de fichas y solvencia oficial
(``TenderFactSheetsRepository.get_many``,
``CondicionesOficialesRepository.solvencia_de``) y el checklist contra la
capacidad guardada. Solo el transporte del correo es un doble.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest

from db.database import connect
from db.repositories.condiciones_oficiales import CondicionesOficialesRepository
from db.repositories.organization_capabilities import OrganizationCapabilitiesRepository
from db.repositories.organizations import OrganizationRepository
from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
from services.watchlist_rules import WatchlistRule, create_rule

_CITA = [{"documento_id": 11, "page_number": 13, "quote": "Volumen anual igual o superior."}]


def _lic(id_externo: str, **campos: Any) -> None:
    fila: dict[str, Any] = {
        "id_externo": id_externo,
        "titulo": f"Soporte {id_externo}",
        "fuente": "placsp",
        "estado": "PUB",
        "organo_contratacion": "Consejería de Hacienda",
        "fecha_publicacion": "2026-10-25",
        "fecha_limite": "2026-11-20T14:00:00+00:00",
        "fecha_extraccion": "2026-10-25T08:00:00+00:00",
    }
    fila.update(campos)
    columnas = ", ".join(fila)
    marcadores = ", ".join(["%s"] * len(fila))
    with connect() as c:
        c.execute(
            f"INSERT INTO licitaciones ({columnas}) VALUES ({marcadores})",  # noqa: S608 -- columnas fijadas por el test
            tuple(fila.values()),
        )


@pytest.fixture()
def correo(tmp_db: tuple[ModuleType, Path]) -> dict[str, Any]:
    """Una organización con capacidad, una regla con correo y dos coincidencias."""
    from db.users import create_user

    owner = create_user(
        email="resumen@example.test",
        password_hash="test-hash",  # pragma: allowlist secret
        display_name="resumen",
    )
    org = int(OrganizationRepository().create_organization("Equipo resumen", owner)["id"])
    OrganizationCapabilitiesRepository().replace(
        org,
        certificaciones=[],
        facturacion=[{"ejercicio": 2025, "importe_eur": 5_000_000}],
        referencias=[],
        perfiles_equipo=[],
    )
    clave = "clave-resumen"
    regla = create_rule(owner, WatchlistRule(nombre="SAP", tecnologia="SAP"), organization_id=org)

    # Con ficha y base declarada; sin ficha y base desconocida.
    _lic(
        "RES-1",
        importe=250_000.0,
        importe_tipo="sin_iva",
        importe_base_sin_iva=250_000.0,
        tecnologia="SAP",
    )
    _lic("RES-2", importe=90_000.0, importe_tipo="desconocido", tecnologia="SAP")
    TenderFactSheetsRepository().upsert(
        licitacion_id="RES-1",
        status="extracted",
        extraction_version="v3",
        model="test",
        facts={
            "economic_solvency": [
                {
                    "description": "Volumen anual de negocios superior a 300.000 euros.",
                    "amount_eur": 300_000,
                    "confidence": 0.9,
                    "evidence": _CITA,
                }
            ]
        },
        field_count=1,
        evidence_count=1,
    )
    with connect() as c:
        for lic in ("RES-1", "RES-2"):
            c.execute(
                "INSERT INTO pending_digests "
                "(user_key, user_id, recipient_email, entry_id, licitacion_id, frequency, "
                " matched_at) VALUES (%s, %s, 'resumen@example.test', %s, %s, 'daily', "
                " '2026-10-26')",
                (clave, owner, regla, lic),
            )
    return {"org": org, "regla": regla}


def test_el_correo_lleva_base_solvencia_y_checklist(correo: dict[str, Any]) -> None:
    from scheduler.watchlist_alerts import send_pending_digests

    with (
        patch("services.app_urls.frontend_base_url", return_value="https://app.example"),
        patch("scheduler.watchlist_alerts.enviar_email_transaccional", return_value=True) as envio,
    ):
        assert send_pending_digests("daily") == 1

    texto = envio.call_args.kwargs["texto"]
    html = envio.call_args.kwargs["html"]
    assert "250.000 € sin IVA" in texto
    assert "fecha límite 2026-11-20" in texto
    assert "Solvencia económica: Volumen anual de negocios superior a 300.000 euros. (cumple)" in (
        texto
    )
    assert "Checklist frente a la capacidad de tu organización: cumple" in texto
    # La segunda, sin ficha: base desconocida y ni una línea de pliego.
    assert "base desconocida" in texto
    assert "90.000 €" not in texto
    assert texto.count("Solvencia que pide el pliego:") == 1
    assert "Ficha: https://app.example/detalle?lic=RES-1" in texto
    assert html.count("Abrir la ficha") == 2


def _doc(lic: str, *, tipo: str = "legal", status: str = "pending") -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO documentos (licitacion_id, tipo, uri, status) VALUES (%s, %s, %s, %s)",
            (lic, tipo, f"https://pliegos.example/{lic}/{tipo}.pdf", status),
        )


def _en_el_resumen(lic: str, *, entry_id: int, plazo: str = "2027-03-01") -> None:
    _lic(lic, fecha_limite=plazo)
    with connect() as c:
        c.execute(
            "INSERT INTO pending_digests (user_key, recipient_email, entry_id, licitacion_id, "
            "frequency, matched_at) VALUES ('clave-resumen', 'resumen@example.test', %s, %s, "
            "'daily', '2026-10-26')",
            (entry_id, lic),
        )


def test_la_ficha_que_falta_se_hace_antes_de_que_salga_el_correo(correo: dict[str, Any]) -> None:
    """La licitación casa y se envía en la misma pasada: el envío espera a la ficha."""
    from scheduler import pipeline_pasos_impl
    from services import jobs

    _doc("RES-2")

    def consumidor(_: float) -> None:
        job = jobs.claim("test")
        assert job is not None and job.tipo == jobs.TIPO_FICHA_PLIEGO
        assert job.payload["licitacion_id"] == "RES-2"
        TenderFactSheetsRepository().upsert(
            licitacion_id="RES-2",
            status="extracted",
            extraction_version="v3",
            model="test",
            facts={
                "technical_solvency": [
                    {
                        "description": "Dos servicios SAP similares.",
                        "confidence": 0.9,
                        "evidence": _CITA,
                    }
                ]
            },
            field_count=1,
            evidence_count=1,
        )
        jobs.ack(job.id, worker_id="test")

    with (
        patch("scheduler.pipeline_pasos_impl._es_ventana_de_entrega", return_value=True),
        patch("services.digest_pliego.time.sleep", side_effect=consumidor) as espera,
        patch("scheduler.watchlist_alerts.enviar_email_transaccional", return_value=True) as envio,
    ):
        resultado = pipeline_pasos_impl._run_digests()

    assert resultado["daily"] == "ok"
    espera.assert_called_once()
    assert "Solvencia técnica: Dos servicios SAP similares." in envio.call_args.kwargs["texto"]


def test_solo_se_pide_la_ficha_que_se_puede_hacer(correo: dict[str, Any]) -> None:
    from services import jobs
    from services.digest_pliego import pedir_fichas_que_faltan

    regla = correo["regla"]
    # RES-1 ya tiene ficha, RES-2 no tiene documentos.
    _doc("RES-1")
    _en_el_resumen("SOLO-ACTA", entry_id=regla)
    _doc("SOLO-ACTA", tipo="acta")
    _en_el_resumen("AVISO", entry_id=-101)
    _doc("AVISO")
    _en_el_resumen("REPUBLICADA", entry_id=regla)
    _doc("REPUBLICADA")
    _en_el_resumen("FALLIDA", entry_id=regla)
    _doc("FALLIDA")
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
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones_duplicados "
            "(licitacion_id, canonical_id, confianza, status, clave_match) "
            "VALUES ('REPUBLICADA', 'RES-1', 1.0, 'confirmed', 'test')"
        )
    assert pedir_fichas_que_faltan() == []

    _en_el_resumen("LEIDA", entry_id=regla)
    _doc("LEIDA", status="extracted")
    (pedida,) = pedir_fichas_que_faltan()
    # La pasada siguiente la encuentra en marcha y no la pide otra vez.
    assert pedir_fichas_que_faltan() == [pedida]
    job = jobs.obtener(pedida)
    assert job is not None
    assert (job.payload["licitacion_id"], job.organization_id) == ("LEIDA", None)

    # La que ya pidió alguien al abrir la oportunidad se espera, no se paga dos veces.
    _doc("RES-2")
    suya = jobs.enqueue(
        jobs.TIPO_FICHA_PLIEGO,
        {"licitacion_id": "RES-2", "model": "m"},
        organization_id=correo["org"],
    )
    assert sorted(pedir_fichas_que_faltan()) == sorted([pedida, suya])


def test_una_regla_que_casa_muchas_no_llena_la_cola(correo: dict[str, Any]) -> None:
    from services import jobs
    from services.digest_pliego import MAX_FICHAS_POR_PASADA, pedir_fichas_que_faltan

    manana = (datetime.now(UTC) + timedelta(days=1)).isoformat()
    for i in range(MAX_FICHAS_POR_PASADA + 2):
        lic = f"MUCHAS-{i:02d}"
        ultima = i == MAX_FICHAS_POR_PASADA + 1
        _en_el_resumen(lic, entry_id=correo["regla"], plazo=manana if ultima else "2099-01-01")
        _doc(lic)

    pedidas = [jobs.obtener(job_id) for job_id in pedir_fichas_que_faltan()]

    assert len(pedidas) == MAX_FICHAS_POR_PASADA
    primera, segunda = pedidas[0], pedidas[1]
    assert primera is not None and segunda is not None
    # Lo que cierra antes va primero, y espaciadas: quien pulse «Extraer ficha» no
    # espera a toda la tanda.
    assert primera.payload["licitacion_id"] == f"MUCHAS-{MAX_FICHAS_POR_PASADA + 1}"
    assert segunda.run_after - primera.run_after == timedelta(seconds=90)


@pytest.mark.parametrize("falla", ["pedir", "esperar", "nadie_la_hace"])
def test_sin_la_ficha_el_correo_sale_igual(correo: dict[str, Any], falla: str) -> None:
    from scheduler import pipeline_pasos_impl

    _doc("RES-2")
    roto = RuntimeError("cola caída")
    with (
        patch("scheduler.pipeline_pasos_impl._es_ventana_de_entrega", return_value=True),
        patch("services.digest_pliego.ESPERA_MAXIMA_SEGUNDOS", 0),
        patch("services.digest_pliego.enqueue", side_effect=roto if falla == "pedir" else [1]),
        patch(
            "services.digest_pliego.obtener",
            side_effect=roto if falla == "esperar" else None,
            return_value=SimpleNamespace(estado="pending"),
        ),
        patch("scheduler.watchlist_alerts.enviar_email_transaccional", return_value=True) as envio,
    ):
        assert pipeline_pasos_impl._run_digests()["daily"] == "ok"
    envio.assert_called_once()


def test_un_fallo_cargando_el_pliego_no_para_el_correo(correo: dict[str, Any]) -> None:
    from scheduler.watchlist_alerts import send_pending_digests

    with (
        patch.object(TenderFactSheetsRepository, "get_many", side_effect=RuntimeError("caída")),
        patch("scheduler.watchlist_alerts.enviar_email_transaccional", return_value=True) as envio,
    ):
        assert send_pending_digests("daily") == 1
    texto = envio.call_args.kwargs["texto"]
    assert "250.000 € sin IVA" in texto
    assert "Solvencia que pide el pliego:" not in texto


def test_lectura_en_lote_de_fichas_y_solvencia(correo: dict[str, Any]) -> None:
    fichas = TenderFactSheetsRepository().get_many(["RES-1", "RES-2", "NO-EXISTE"])
    assert set(fichas) == {"RES-1"}
    assert fichas["RES-1"]["facts"]["economic_solvency"][0]["amount_eur"] == 300_000

    with connect() as c:
        c.execute(
            "INSERT INTO licitacion_solvencia "
            "(licitacion_id, lote_numero, orden, clase, tipo_codigo, descripcion, "
            " umbral_importe, moneda, fecha_extraccion) "
            "VALUES ('RES-2', NULL, 1, 'tecnica', '2', 'Relación de servicios', NULL, NULL, "
            " '2026-10-25')"
        )
    solvencia = CondicionesOficialesRepository().solvencia_de(["RES-1", "RES-2"])
    assert list(solvencia) == ["RES-2"]
    (fila,) = solvencia["RES-2"]
    assert (fila["clase"], fila["descripcion"]) == ("tecnica", "Relación de servicios")
    assert CondicionesOficialesRepository().solvencia_de([]) == {}
