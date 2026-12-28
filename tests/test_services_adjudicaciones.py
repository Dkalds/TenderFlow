"""Varias adjudicaciones de un expediente, leídas con ``AdjudicacionRepository``."""

from __future__ import annotations

from db.repositories.adjudicaciones import AdjudicacionRepository
from db.upsert import Adjudicacion, replace_adjudicaciones
from tests.escenarios import sembrar_licitacion


def test_reingerir_los_lotes_de_un_expediente_no_los_duplica(tmp_db):
    sembrar_licitacion("ADJ-MULTI-001", "Licitación con múltiples lotes")
    lotes = [
        Adjudicacion(
            licitacion_id="ADJ-MULTI-001",
            nombre=f"Empresa Lote {lote}",
            nif=f"B{str(lote) * 8}",
            importe_adjudicado=400_000.0 + lote,
        )
        for lote in (1, 2)
    ]

    for _ in range(2):
        replace_adjudicaciones("ADJ-MULTI-001", lotes)
        filas, total = AdjudicacionRepository().list_paginated(licitacion_id="ADJ-MULTI-001")
        assert (len(filas), total) == (2, 2)
