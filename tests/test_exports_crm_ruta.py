"""``GET /exports/crm``: el tablero de oportunidades en CSV para el CRM.

El fichero —cabeceras, BOM, etapa traducida, saneado de fórmulas—, que la
organización se resuelve en el servicio con los filtros del tablero, y que la ruta
audita la descarga como ``format=crm``.
"""

from __future__ import annotations

import asyncio
import csv
import io
from typing import Any
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient

import api.routes._exports_tablero as exports_mod
import services.exports_crm as svc
from api.app import app
from api.routes.dual_auth import require_any_auth
from services.exports_crm import CABECERAS_CSV, csv_crm
from services.organizations import OrganizationAccessError
from tests.dobles_tenencia import alcance_doble


def _fila(**campos: Any) -> dict[str, Any]:
    return {
        "licitacion_id": "ES-1",
        "tender_title": "Soporte SAP S/4HANA",
        "organo_contratacion": "Ayuntamiento de Móstoles",
        "tender_importe": 120000.0,
        "status": "preparing",
        "tender_deadline": "2026-10-15T14:00:00",
        "responsable": "Ana",
        "tender_url": "https://contrataciondelestado.es/1",
        **campos,
    }


def _leer(contenido: bytes) -> list[dict[str, str]]:
    assert contenido.startswith(b"\xef\xbb\xbf"), "sin BOM Excel rompe los acentos"
    lector = csv.DictReader(io.StringIO(contenido.decode("utf-8-sig")))
    filas = list(lector)
    assert tuple(lector.fieldnames or ()) == CABECERAS_CSV
    return filas


def test_el_csv_lleva_las_cabeceras_del_mapeo_y_una_fila_por_oportunidad() -> None:
    primera, segunda = _leer(csv_crm([_fila(), _fila(licitacion_id="ES-2", status="won")]))
    esperado = {
        "external_id": "ES-1",
        "account_name": "Ayuntamiento de Móstoles",
        "stage": "Proposal",
        "close_date": "2026-10-15",
        "amount": "120000.0",
        "currency": "EUR",
    }
    assert {campo: primera[campo] for campo in esperado} == esperado
    assert segunda["stage"] == "Closed Won"


def test_sin_importe_la_celda_va_vacia_no_a_cero() -> None:
    assert _leer(csv_crm([_fila(tender_importe=None)]))[0]["amount"] == ""


def test_un_titulo_que_empieza_por_igual_no_es_una_formula() -> None:
    (fila,) = _leer(csv_crm([_fila(tender_title='=HYPERLINK("x")')]))
    assert not fila["opportunity_name"].startswith("=")


def test_sin_oportunidades_el_fichero_trae_solo_la_cabecera() -> None:
    assert _leer(csv_crm([])) == []


def test_el_servicio_resuelve_la_organizacion_y_pasa_los_filtros(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    llamadas: dict[str, Any] = {}

    def _resolver(user_id: int, organization_id: int | None, **_: object) -> tuple[int, str]:
        llamadas["alcance"] = (user_id, organization_id)
        return 7, "member"

    def _export_rows(self: Any, organization_id: int, **kwargs: Any) -> list[dict[str, Any]]:
        llamadas["export_rows"] = (organization_id, kwargs)
        return [_fila()]

    monkeypatch.setattr("services.organizations.alcance_resuelto", alcance_doble(_resolver))
    monkeypatch.setattr("db.repositories.pursuits.PursuitRepository.export_rows", _export_rows)
    filtros = {"status": "submitted", "responsible_user_id": 5, "limit": 50}

    contenido, n = svc.render_crm_export(3, organization_id=7, **filtros)

    assert n == 1
    assert llamadas == {"alcance": (3, 7), "export_rows": (7, filtros)}
    assert _leer(contenido)[0]["external_id"] == "ES-1"


def test_la_ruta_devuelve_el_csv_y_audita_formato_crm() -> None:
    with (
        patch(
            "services.exports_crm.render_crm_export", return_value=(csv_crm([_fila()]), 1)
        ) as render,
        patch.object(exports_mod, "log_event") as auditado,
        patch("api.tenancy.resolve_organization", return_value=(7, "member")),
    ):
        respuesta = asyncio.run(
            exports_mod.download_crm(
                organization_id=7,
                pursuit_status=None,
                responsible_user_id=None,
                limit=100,
                user={"user_id": 3},
            )
        )

    assert render.call_args.kwargs["organization_id"] == 7
    assert respuesta.media_type.startswith("text/csv")
    assert "oportunidades_crm_" in respuesta.headers["content-disposition"]
    assert _leer(respuesta.body)[0]["external_id"] == "ES-1"
    assert auditado.call_args.kwargs["detail"]["format"] == "crm"
    assert auditado.call_args.kwargs["resource"] == "org:7"


def test_sin_membresia_es_un_403(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(app.dependency_overrides, require_any_auth, lambda: {"user_id": 3})
    sin_acceso = OrganizationAccessError("No perteneces a esa organización.")
    with (
        patch("api.tenancy.resolve_organization", side_effect=sin_acceso),
        patch("services.exports_crm.render_crm_export") as render,
    ):
        respuesta = TestClient(app).get("/api/v1/exports/crm", params={"organization_id": 99})
    assert respuesta.status_code == 403
    render.assert_not_called()
