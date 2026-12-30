"""Listado de candidatos para el golden de la ficha (``scripts/capturar_ficha_golden.py --listar``).

Tiene que enseñar variedad —todas las fuentes, fichas ricas, pobres, fallidas y expedientes
sin ficha—: elegir solo entre lo que salió bien mediría el mejor caso.
"""

from __future__ import annotations

from collections import Counter

import pytest

from db.database import DocumentoReferencia
from db.repositories.documentos import DocumentosRepository
from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
from tests.escenarios import sembrar_licitacion

pytestmark = pytest.mark.usefixtures("tmp_db")


def _con_pagina(licitacion_id: str, fuente: str = "placsp") -> None:
    sembrar_licitacion(licitacion_id, "Contrato con pliego", fuente=fuente)
    repo = DocumentosRepository()
    uri = f"https://example.test/{licitacion_id}.pdf"
    repo.upsert_meta(licitacion_id, [DocumentoReferencia(tipo="legal", uri=uri)])
    doc = repo.list_pendientes()[0]
    repo.mark_extracted(doc["id"], texto="Pliego", sha256=licitacion_id, pages=["Pliego"])


def _ficha(licitacion_id: str, *, hechos: int, status: str = "extracted", lotes: int = 0) -> None:
    lots = [
        {"lot_number": str(n), "description": f"Lote {n}", "confidence": 0.9} for n in range(lotes)
    ]
    TenderFactSheetsRepository().upsert(
        licitacion_id=licitacion_id,
        status=status,
        extraction_version="tender-facts-v6",
        model="modelo-x",
        facts=None if status == "failed" else {"lots": lots, "price_formula": []},
        field_count=hechos,
        evidence_count=0,
    )


def test_lista_solo_licitaciones_con_paginas_y_cuenta_lotes():
    _con_pagina("CAND-A")
    _con_pagina("CAND-B")
    sembrar_licitacion("CAND-C", "Sin pliego")
    _ficha("CAND-A", hechos=2, lotes=2)

    filas = {f["licitacion_id"]: f for f in TenderFactSheetsRepository().list_candidatas_golden()}

    assert set(filas) == {"CAND-A", "CAND-B"}
    con_ficha = filas["CAND-A"]
    assert (con_ficha["lotes"], con_ficha["formulas"]) == (2, 0)
    assert (con_ficha["documentos"], con_ficha["paginas"], con_ficha["paginas_ocr"]) == (1, 1, 0)
    assert (con_ficha["fuente"], con_ficha["status"], con_ficha["field_count"]) == (
        "placsp",
        "extracted",
        2,
    )
    sin_ficha = filas["CAND-B"]
    assert (sin_ficha["status"], sin_ficha["lotes"], sin_ficha["formulas"]) == (None, 0, 0)


def test_cada_expediente_cae_en_su_grupo():
    for licitacion_id in ("G-RICA", "G-POBRE", "G-FALLIDA", "G-SIN"):
        _con_pagina(licitacion_id)
    _ficha("G-RICA", hechos=12)
    _ficha("G-POBRE", hechos=1)
    _ficha("G-FALLIDA", hechos=0, status="failed")

    filas = {f["licitacion_id"]: f for f in TenderFactSheetsRepository().list_candidatas_golden()}

    assert {i: f["grupo"] for i, f in filas.items()} == {
        "G-RICA": "rica",
        "G-POBRE": "pobre",
        "G-FALLIDA": "fallida",
        "G-SIN": "sin_ficha",
    }
    # Una ficha fallida no tiene datos y no rompe el listado.
    fallida = filas["G-FALLIDA"]
    assert (fallida["status"], fallida["lotes"], fallida["formulas"]) == ("failed", 0, 0)


def test_el_tope_es_por_fuente_y_grupo_y_dice_cuantas_hay_en_total():
    """Con un tope global ordenado por fuente, la primera llenaba la lista."""
    for n in range(3):
        _con_pagina(f"PLACSP-SIN-{n}")
    for hechos in (10, 30, 20):
        _con_pagina(f"PLACSP-RICA-{hechos}")
        _ficha(f"PLACSP-RICA-{hechos}", hechos=hechos)
    _con_pagina("PSCP-SIN", "pscp")
    repo = TenderFactSheetsRepository()

    filas = repo.list_candidatas_golden(por_grupo=2)

    assert Counter((f["fuente"], f["grupo"], f["total_grupo"]) for f in filas) == {
        ("placsp", "sin_ficha", 3): 2,
        ("placsp", "rica", 3): 2,
        ("pscp", "sin_ficha", 1): 1,
    }
    # Las ricas salen de más a menos hechos.
    ricas = [f["licitacion_id"] for f in filas if f["grupo"] == "rica"]
    assert ricas == ["PLACSP-RICA-30", "PLACSP-RICA-20"]
    # Y se puede pedir una sola fuente.
    pscp = repo.list_candidatas_golden(fuente="pscp")
    assert [f["licitacion_id"] for f in pscp] == ["PSCP-SIN"]
