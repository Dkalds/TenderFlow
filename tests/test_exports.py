"""Tests de services/exports (CSV/Excel/filename) y del enrutado de ``/exports``."""

from __future__ import annotations

import csv
import io
from datetime import datetime
from typing import Any

import openpyxl
import pandas as pd
import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from api.routes._exports_calendario import _generate_ics
from api.routes.exports import router
from services.exports import generate_csv, generate_excel, get_export_filename


def _records() -> list[dict]:
    return [
        {
            "id_externo": "L1",
            "titulo": "Servicio SAP cloud",
            "importe": 1_000_000.0,
            "fecha_publicacion": "2025-01-01",
            "ccaa": "Madrid",
        },
        {
            "id_externo": "L2",
            "titulo": "Mantenimiento; ERP",  # `;` en el dato → debe quedar quoted
            "importe": 200_000.0,
            "fecha_publicacion": "2025-02-01",
            "ccaa": "Cataluña",
        },
    ]


def _hoja(data: bytes, nombre: str = "Licitaciones") -> Any:
    return openpyxl.load_workbook(io.BytesIO(data))[nombre]


def test_generate_csv_bom_delimitador_y_acentos():
    data = generate_csv(_records())
    assert data.startswith(b"\xef\xbb\xbf")  # BOM UTF-8 para Excel
    text = data.decode("utf-8-sig")
    assert text.splitlines()[0].split(";")[0] == "id_externo"
    assert "L1" in text
    # El `;` dentro del dato queda escapado (quoted), no rompe columnas
    assert '"Mantenimiento; ERP"' in text
    assert "Cataluña" in text


@pytest.mark.parametrize(
    ("columns", "cabecera"),
    [(["titulo", "id_externo"], "titulo;id_externo"), (["titulo", "no_existe"], "titulo")],
    ids=["respeta-el-orden", "ignora-las-inexistentes"],
)
def test_generate_csv_columns(columns, cabecera):
    data = generate_csv(_records(), columns=columns)
    assert data.decode("utf-8-sig").splitlines()[0] == cabecera


def test_records_vacios_dan_un_fichero_valido():
    assert generate_csv([]).startswith(b"\xef\xbb\xbf")
    assert openpyxl.load_workbook(io.BytesIO(generate_excel([]))).active is not None


def test_generate_excel_workbook_valido():
    ws = _hoja(generate_excel(_records()))
    assert [ws.cell(row=fila, column=1).value for fila in (1, 2, 3)] == ["id_externo", "L1", "L2"]
    assert _hoja(generate_excel(_records(), sheet_name="Resultados"), "Resultados")


def test_generate_excel_strip_timezone():
    """openpyxl no soporta datetimes tz-aware; el export los normaliza a naive."""
    records = [{"id_externo": "L1", "fecha": pd.Timestamp("2025-01-01 10:00", tz="UTC")}]
    data = generate_excel(records, columns=["id_externo", "fecha"])
    valor = _hoja(data).cell(row=2, column=2).value
    assert isinstance(valor, datetime)
    assert valor.tzinfo is None


def test_spreadsheet_exports_neutralize_formula_cells():
    records = [{"id_externo": "L1", "titulo": '=HYPERLINK("https://evil.example")'}]
    columns = ["id_externo", "titulo"]

    assert "'=HYPERLINK" in generate_csv(records, columns=columns).decode("utf-8-sig")
    celda = _hoja(generate_excel(records, columns=columns)).cell(row=2, column=2)
    assert celda.value.startswith("'=")


def test_el_texto_de_una_hoja_llega_como_literal_y_sin_caracteres_de_control():
    """El salto de línea de Word (U+000B) queda en uno normal; el resto se quita.

    El CSV que arma la web pasa los mismos casos: ``web/src/lib/__tests__/export.test.ts``.
    """
    casos = {
        "\uff1d1+1": "'\uff1d1+1",
        "\uff0b1": "'\uff0b1",
        "\uff0d1": "'\uff0d1",
        "\uff20SUM(A1)": "'\uff20SUM(A1)",
        "\x02=1+1": "'=1+1",
        "\x0b=1+1": "'\n=1+1",
        "Soporte\x0bSAP\x02": "Soporte\nSAP",
    }
    records = [{"titulo": texto} for texto in casos]
    esperado = ["titulo", *casos.values()]

    hoja = _hoja(generate_excel(records, columns=["titulo"]))
    assert [celda.value for celda in hoja["A"]] == esperado
    texto = generate_csv(records, columns=["titulo"]).decode("utf-8-sig")
    assert [celda for [celda] in csv.reader(io.StringIO(texto), delimiter=";")] == esperado


def test_ics_solo_fija_una_hora_si_hay_instante_de_cierre():
    contenido = _generate_ics(
        [
            {"uid": "lote-1", "dtstart": "2026-07-26T14:00:00+02:00"},
            {"uid": "lote-2", "dtstart": "2026-07-26"},
            {"uid": "sin-fecha", "dtstart": "ilegible"},
        ]
    )
    assert "DTSTART:20260726T120000Z" in contenido
    assert "DTSTART;VALUE=DATE:20260726" in contenido
    assert "UID:sin-fecha" not in contenido


def test_ics_url_rejects_newline_property_injection():
    content = _generate_ics(
        [
            {
                "uid": "id-1",
                "dtstart": "2026-07-26",
                "summary": "Prueba",
                "url": "https://example.com/ok\r\nATTENDEE:mailto:attacker@example.com",
            }
        ]
    )
    assert "ATTENDEE:" not in content
    assert "URL:" not in content


def test_ics_sin_los_caracteres_de_control_que_prohibe_la_rfc_5545():
    contenido = _generate_ics(
        [{"uid": "id-1", "dtstart": "2026-07-26", "summary": "Soporte\x0bSAP\x02\x7f"}]
    )
    assert "SUMMARY:Soporte\\nSAP\r\n" in contenido


@pytest.mark.parametrize(
    ("formato", "opciones", "esperado"),
    [
        ("csv", {}, "licitaciones_{}.csv"),
        ("pdf", {}, "licitaciones_{}.pdf"),
        ("excel", {"prefix": "informe"}, "informe_{}.xlsx"),
    ],
)
def test_get_export_filename(formato, opciones, esperado):
    fecha = datetime.now().strftime("%Y%m%d")
    assert get_export_filename(formato, **opciones) == esperado.format(fecha)


@pytest.mark.parametrize(
    ("path", "handler"),
    [
        ("download", "download_export"),
        ("calendario.ics", "calendario_ics"),
        ("calendario/enlace", "calendario_enlace"),
        # No hay camino paramétrico bajo /exports. Si alguien registra uno, que
        # compruebe antes que no ensombrece a las tres rutas de arriba.
        ("1c9f5f2e-0000-4000-8000-000000000000", None),
    ],
)
def test_rutas_estaticas_de_exports_no_las_ensombrece_ningun_comodin(path, handler):
    """Starlette resuelve por orden de registro: un ``/{job_id}`` antes que
    ``/download`` mandaba toda descarga a otro handler, que respondía 401.

    Se comprueba el handler, que se lee de ``scope["route"]`` y no de
    ``app.routes`` (opaca desde fastapi 0.137); el ``finally`` lo conserva aunque
    el handler falle por falta de credenciales.
    """
    app = FastAPI()
    app.include_router(router, prefix="/api/v1")
    captured: dict[str, Any] = {}

    async def probe(scope, receive, send):
        try:
            await app(scope, receive, send)
        finally:
            captured["route"] = scope.get("route")

    TestClient(probe, raise_server_exceptions=False).get(f"/api/v1/exports/{path}")

    endpoint = getattr(captured["route"], "endpoint", None)
    assert getattr(endpoint, "__name__", None) == handler
