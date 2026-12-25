"""``scripts/reetiquetar_sap.py``: añade ``SAP`` a lo guardado con la regla vieja."""

from __future__ import annotations

from typing import Any

import pytest

from db.connection import connect_read
from db.repositories.base import rows_to_dicts
from db.upsert import Licitacion, upsert_licitaciones
from scripts.reetiquetar_sap import main

# (id, fuente, título, descripción, cpv, tecnologia guardada, raw_keywords, tecnologia esperada)
_FILAS = [
    (
        "placsp:40397210074981:2026/ES/0048",
        "placsp",
        "Servicios de Mantenimiento de las Licencias del ERP SAP",
        None,
        "72267100",
        "ERP",
        "erp",
        "ERP,SAP",
    ),
    # Código de material: el CPV no es de informática.
    (
        "placsp:40054010008141:2026/60162668",
        "placsp",
        "Suministro de fibra de pino Cod SAP 17301001. Expediente electrónico 2026/60162668.",
        None,
        "03400000",
        "ADMIN_ELECTRONICA",
        "expediente electrónico",
        "ADMIN_ELECTRONICA",
    ),
    # TED lee la descripción...
    (
        "ted:790150-2026",
        "ted",
        "SOPORTE Y MANTENIMIENTO DEL SISTEMA DE GESTIÓN DE RRHH",
        "Mantenimiento del sistema de recursos humanos, basado en tecnología SAP",
        "72000000",
        "RRHH_NOMINA",
        None,
        "RRHH_NOMINA,SAP",
    ),
    # ...y PLACSP no.
    (
        "placsp:1:SOLO-DESCRIPCION",
        "placsp",
        "Mantenimiento del ERP",
        "Basado en tecnología SAP",
        "72000000",
        "ERP",
        "erp",
        "ERP",
    ),
    # «sap» dentro de otra palabra.
    (
        "placsp:1:SAPIENS",
        "placsp",
        "Mantenimiento del ERP Sapiens",
        None,
        "72000000",
        "ERP",
        "erp",
        "ERP",
    ),
    # Sin etiquetas: así se guardan los premios de empresas vigiladas.
    (
        "placsp_watched_company_awards:1:X",
        "placsp_watched_company_awards",
        "Suministro de productos SAP",
        None,
        "48000000",
        None,
        None,
        None,
    ),
]


@pytest.fixture()
def guardadas(tmp_db: Any) -> None:
    upsert_licitaciones(
        [
            Licitacion(
                id_externo=id_externo,
                fuente=fuente,
                titulo=titulo,
                descripcion=descripcion,
                cpv=cpv,
                tecnologia=tecnologia,
                raw_keywords=raw,
                fecha_publicacion="2026-12-01",
                fecha_limite="2027-01-07T14:00:00",
                importe=120000.55,
                ml_proba=0.73,
                analysis_universe="technology_observed",
                inclusion_reason="keyword",
                procedimiento="1",
                fecha_extraccion="2026-12-02T08:00:00+00:00",
                primera_extraccion="2026-12-01T08:00:00+00:00",
            )
            for id_externo, fuente, titulo, descripcion, cpv, tecnologia, raw, _ in _FILAS
        ]
    )


def _filas() -> dict[str, dict[str, Any]]:
    with connect_read() as c:
        filas = rows_to_dicts(c.execute("SELECT * FROM licitaciones"))  # *: ninguna otra cambia
    return {f["id_externo"]: f for f in filas}


def test_sin_aplicar_lista_y_no_escribe(guardadas: None, capsys: pytest.CaptureFixture[str]):
    antes = _filas()

    assert main([]) == 0

    assert _filas() == antes
    salida = capsys.readouterr().out
    assert "placsp:40397210074981:2026/ES/0048 | ERP -> ERP,SAP" in salida
    assert "a reetiquetar: 2." in salida


def test_aplicar_solo_anade_sap_donde_toca_y_no_mueve_otra_columna(
    guardadas: None, capsys: pytest.CaptureFixture[str]
):
    antes = _filas()

    assert main(["--aplicar"]) == 0

    despues = _filas()
    assert {k: f["tecnologia"] for k, f in despues.items()} == {f[0]: f[7] for f in _FILAS}
    assert despues["placsp:40397210074981:2026/ES/0048"]["raw_keywords"] == "erp,sap"
    assert "Reetiquetadas: 2." in capsys.readouterr().out
    etiquetas = {"tecnologia", "raw_keywords"}
    for id_externo, fila in despues.items():
        assert {k: v for k, v in fila.items() if k not in etiquetas} == {
            k: v for k, v in antes[id_externo].items() if k not in etiquetas
        }

    assert main(["--aplicar"]) == 0
    assert _filas() == despues
    assert "Reetiquetadas: 0." in capsys.readouterr().out
