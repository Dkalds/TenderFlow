"""Fichas del pliego sintéticas para los tests de ``services.go_no_go``."""

from __future__ import annotations

from typing import Any

from services.rag.ficha_vigente import ficha_vigente
from shared.tender_facts import TenderFactSheetRecord


def hecho(descripcion: str, *, cita: str | None = None, **campos: Any) -> dict[str, Any]:
    """Un requisito extraído del pliego, con su cita: la descripción, si no se da otra."""
    evidencia = {"documento_id": 1, "page_number": 3, "quote": cita or descripcion}
    return {"description": descripcion, "confidence": 0.9, "evidence": [evidencia], **campos}


def ficha(facts: dict[str, Any]) -> TenderFactSheetRecord:
    """La ficha guardada con esos hechos, tal como la recibe el checklist al abrirse."""
    abierta = ficha_vigente(
        {
            "licitacion_id": "EXP-1",
            "status": "extracted",
            "extraction_version": "v3",
            "facts": facts,
            "updated_at": "2026-09-01T00:00:00+00:00",
        }
    )
    assert abierta is not None
    return abierta


def familia(checklist: Any, nombre: str) -> Any:
    return next(f for f in checklist.familias if f.familia == nombre)
