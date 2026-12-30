"""``scripts/reetiquetar_sap.py``: añade ``SAP`` a lo guardado con la regla vieja."""

from __future__ import annotations

from typing import Any

import pytest

from db.connection import connect_read
from db.repositories.base import rows_to_dicts
from db.upsert import Licitacion, upsert_licitaciones
from scripts.reetiquetar_sap import main

_ERP_SAP = "placsp:40397210074981:2026/ES/0048"
_TED = "ted:790150-2026"

#: id (con la fuente delante), título, descripción, cpv, tecnología y raw_keywords.
_GUARDADAS = [
    (_ERP_SAP, "Mantenimiento de las Licencias del ERP SAP", None, "72267100", "ERP", "erp"),
    # TED lee la descripción...
    (_TED, "SOPORTE DE RRHH", "Sistema basado en SAP", "72000000", "RRHH_NOMINA", None),
    # ...y PLACSP no.
    ("placsp:1:DESC", "Mantenimiento del ERP", "Sobre SAP", "72000000", "ERP", "erp"),
    # Código de material: el CPV no es de informática.
    ("placsp:1:PINO", "Fibra de pino Cod SAP 1730", None, "03400000", "ADMIN_ELECTRONICA", "x"),
    # «sap» dentro de otra palabra.
    ("placsp:1:SAPIENS", "Mantenimiento del ERP Sapiens", None, "72000000", "ERP", "erp"),
    # Sin etiquetas: así se guardan los premios de empresas vigiladas.
    ("placsp_watched_company_awards:1:X", "Productos SAP", None, "48000000", None, None),
]


@pytest.fixture()
def antes(tmp_db: Any) -> dict[str, dict[str, Any]]:
    upsert_licitaciones(
        [
            Licitacion(
                id_externo=id_externo,
                fuente=id_externo.split(":")[0],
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
            for id_externo, titulo, descripcion, cpv, tecnologia, raw in _GUARDADAS
        ]
    )
    return _filas()


def _filas() -> dict[str, dict[str, Any]]:
    with connect_read() as c:
        filas = rows_to_dicts(c.execute("SELECT * FROM licitaciones"))  # *: ninguna otra cambia
    return {f["id_externo"]: f for f in filas}


def test_sin_aplicar_lista_y_no_escribe(antes: Any, capsys: pytest.CaptureFixture[str]):
    assert main([]) == 0

    assert _filas() == antes
    salida = capsys.readouterr().out
    assert f"{_ERP_SAP} | ERP -> ERP,SAP" in salida
    assert "a reetiquetar: 2." in salida


def test_aplicar_solo_anade_sap_donde_toca_y_no_mueve_otra_columna(
    antes: Any, capsys: pytest.CaptureFixture[str]
):
    assert main(["--aplicar"]) == 0

    despues = _filas()
    # Las etiquetas de TED salen de su descripción: no tenía ``raw_keywords`` que conservar.
    nuevas = {
        _ERP_SAP: {"tecnologia": "ERP,SAP", "raw_keywords": "erp,sap"},
        _TED: {
            "tecnologia": "RRHH_NOMINA,SAP",
            "raw_keywords": despues[_TED]["raw_keywords"],
        },
    }
    assert despues == {k: fila | nuevas.get(k, {}) for k, fila in antes.items()}
    assert "Reetiquetadas: 2." in capsys.readouterr().out

    assert main(["--aplicar"]) == 0
    assert _filas() == despues
    assert "Reetiquetadas: 0." in capsys.readouterr().out
