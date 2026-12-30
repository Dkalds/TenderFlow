"""El resumen diario con su pliego, de la base al correo (B3 del plan 2026-10).

CU-04 — lo que la regla casa llega por correo con fecha límite, importe base,
solvencia del pliego y veredicto del checklist. Recorre el camino real de
``send_pending_digests``; solo el transporte del correo es un doble.
"""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import MagicMock, patch

import pytest

from db.repositories.condiciones_oficiales import CondicionesOficialesRepository
from db.repositories.organization_capabilities import OrganizationCapabilitiesRepository
from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
from scheduler.watchlist_alerts import send_pending_digests
from services.watchlist_rules import WatchlistRule, create_rule
from tests.escenarios import sembrar_licitacion
from tests.recorridos import hecho, insertar, sembrar_ficha
from tests.usuarios import crear_usuario_con_organizacion

_CORREO = "resumen@example.test"


@pytest.fixture()
def pendiente(tmp_db) -> None:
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
        sembrar_licitacion(
            lic,
            f"Soporte {lic}",
            estado="PUB",
            tecnologia="SAP",
            fecha_publicacion="2026-10-25",
            fecha_limite="2026-11-20T14:00:00+00:00",
            **importe,
        )
        insertar(
            "pending_digests",
            user_key="clave-resumen",
            user_id=owner,
            recipient_email=_CORREO,
            entry_id=regla,
            licitacion_id=lic,
            frequency="daily",
            matched_at="2026-10-26",
        )
    volumen = "Volumen anual de negocios superior a 300.000 euros."
    sembrar_ficha("RES-1", economic_solvency=[hecho(11, volumen, 13, amount_eur=300_000)])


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
    assert envio.call_args.kwargs["html"].count("Abrir la ficha") == 2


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
