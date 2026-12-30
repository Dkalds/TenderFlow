"""Fichas del pliego sintéticas para los tests de ``services.go_no_go``."""

from __future__ import annotations

from typing import Any

from shared.tender_facts import TenderFactSheet, TenderFactSheetRecord


def hecho(descripcion: str, **campos: Any) -> dict[str, Any]:
    """Un requisito extraído del pliego, con su cita."""
    cita = {"documento_id": 1, "page_number": 3, "quote": descripcion}
    return {"description": descripcion, "confidence": 0.9, "evidence": [cita], **campos}


def ficha(facts: dict[str, Any]) -> TenderFactSheetRecord:
    return TenderFactSheetRecord(
        licitacion_id="EXP-1",
        status="extracted",
        extraction_version="v3",
        facts=TenderFactSheet.model_validate(facts),
        updated_at="2026-09-01T00:00:00+00:00",
    )


def familia(checklist: Any, nombre: str) -> Any:
    return next(f for f in checklist.familias if f.familia == nombre)
