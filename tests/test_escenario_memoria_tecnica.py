"""Escenario de la memoria técnica en Word (CU-39).

El modelo y la lectura del pliego se sustituyen; la generación, la caché del
guion y la descarga son las de verdad.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from scraper._document_extractors import _extract_docx_paginas
from services.rag.guion_oferta import GUION_CACHE_NAMESPACE
from services.rag.memoria_docx import CONTENT_TYPE_DOCX
from shared.tender_facts import TenderFactSheet
from tests.escenarios import abrir_sesion, sembrar_licitacion
from tests.recorridos import exigir

pytestmark = pytest.mark.usefixtures("kdf_barato")

_PAGINA = {
    "documento_id": 7,
    "page_number": 3,
    "tipo": "technical",
    "filename": "ppt.pdf",
    "texto": "Memoria técnica: detallar el plan de trabajo del proyecto.",
}
_CITA = {"documento_id": 7, "page_number": 3, "quote": "plan de trabajo"}
_PUNTO = {"texto": "Describir el plan.", "evidencia": [_CITA]}
_GUION = {"criterios": [{"numero": 1, "puntos": [_PUNTO]}]}
_CRITERIO = {
    "name": "Plan de trabajo",
    "description": "Plan de trabajo",
    "weight_pct": 40,
    "confidence": 0.9,
    "evidence": [_CITA],
}


def test_cu39_del_guion_a_la_plantilla_de_word(client, api_db):
    """CU-39 — sin guion lo dice, con guion baja la plantilla sin llamar al modelo."""
    from shared.cache import get_cache

    get_cache(GUION_CACHE_NAMESPACE).clear()
    sembrar_licitacion("EXP-MEM", "Soporte del ERP provincial")
    sesion = abrir_sesion("memoria@test.com", client)
    ruta = "/licitaciones/EXP-MEM"
    ficha = SimpleNamespace(facts=TenderFactSheet.model_validate({"award_criteria": [_CRITERIO]}))
    repo = "db.repositories.documentos.DocumentosRepository"
    modelo = "llm.client.stream_llm_response"
    with (
        patch("services.rag.fact_sheet.get_fact_sheet", return_value=ficha),
        patch(f"{repo}.list_pages_by_licitacion", return_value=[_PAGINA]),
        patch(f"{repo}.list_by_licitacion", return_value=[{"id": 7, "filename": "ppt.pdf"}]),
    ):
        exigir(sesion.get(f"{ruta}/memoria.docx"), 404)

        with patch(modelo, side_effect=lambda *_a, **_k: (t for t in [json.dumps(_GUION)])):
            exigir(sesion.post(f"{ruta}/guion"))

        with patch(modelo, side_effect=AssertionError("LLM")):
            memoria = sesion.get(f"{ruta}/memoria.docx")

    assert memoria.status_code == 200, memoria.text
    assert memoria.headers["content-type"] == CONTENT_TYPE_DOCX
    assert 'filename="memoria-tecnica-EXP-MEM.docx"' in memoria.headers["content-disposition"]
    texto = "\n".join(_extract_docx_paginas(memoria.content))
    assert "Soporte del ERP provincial" in texto
    assert "1. Plan de trabajo" in texto
    assert "Vale 40 puntos." in texto
    assert "Describir el plan. [ppt.pdf p. 3]" in texto
