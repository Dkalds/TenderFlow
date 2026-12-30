"""Escenario de la memoria técnica en Word (CU-39).

Recorrido por la API con sesión real. El modelo y la lectura del pliego se
sustituyen; la generación, la caché del guion y la descarga son las de verdad.
Ver ``tests/escenarios.py`` y ``docs/casos-de-uso.md``.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from types import SimpleNamespace
from unittest.mock import patch

import pytest

from scraper._document_extractors import _extract_docx_paginas
from services.rag.guion_oferta import GUION_CACHE_NAMESPACE
from services.rag.memoria_docx import CONTENT_TYPE_DOCX
from tests.escenarios import abrir_sesion, sembrar_licitacion

pytestmark = pytest.mark.usefixtures("kdf_barato")

_PAGINA = {
    "documento_id": 7,
    "page_number": 3,
    "tipo": "technical",
    "filename": "ppt.pdf",
    "texto": "Memoria técnica: detallar el plan de trabajo del proyecto.",
}


def _llm(*_a: object, **_k: object) -> Iterator[str]:
    yield json.dumps(
        {
            "criterios": [
                {
                    "criterio": "Plan de trabajo",
                    "peso_pct": 40,
                    "puntos": [
                        {
                            "texto": "Describir el plan.",
                            "evidencia": [
                                {"documento_id": 7, "page_number": 3, "quote": "plan de trabajo"}
                            ],
                        }
                    ],
                }
            ]
        }
    )


def test_cu39_del_guion_a_la_plantilla_de_word(client, api_db):
    """CU-39 — sin guion lo dice, con guion baja la plantilla sin llamar al modelo."""
    from shared.cache import get_cache

    get_cache(GUION_CACHE_NAMESPACE).clear()
    sembrar_licitacion("EXP-MEM", "Soporte del ERP provincial")
    sesion = abrir_sesion("memoria@test.com", client)
    ruta = "/licitaciones/EXP-MEM"
    ficha = SimpleNamespace(
        facts=SimpleNamespace(award_criteria=["x"], model_dump_json=lambda: '{"a":1}')
    )
    repo = "db.repositories.documentos.DocumentosRepository"
    with (
        patch("services.rag.fact_sheet.get_fact_sheet", return_value=ficha),
        patch(f"{repo}.list_pages_by_licitacion", return_value=[_PAGINA]),
        patch(f"{repo}.list_by_licitacion", return_value=[{"id": 7, "filename": "ppt.pdf"}]),
    ):
        sin_guion = sesion.get(f"{ruta}/memoria.docx")
        assert sin_guion.status_code == 404, sin_guion.text

        with patch("llm.client.stream_llm_response", side_effect=_llm):
            assert sesion.post(f"{ruta}/guion").status_code == 200

        with patch("llm.client.stream_llm_response", side_effect=AssertionError("LLM")):
            memoria = sesion.get(f"{ruta}/memoria.docx")

    assert memoria.status_code == 200, memoria.text
    assert memoria.headers["content-type"] == CONTENT_TYPE_DOCX
    assert 'filename="memoria-tecnica-EXP-MEM.docx"' in memoria.headers["content-disposition"]
    texto = "\n".join(_extract_docx_paginas(memoria.content))
    assert "Soporte del ERP provincial" in texto
    assert "1. Plan de trabajo" in texto
    assert "Describir el plan. [ppt.pdf p. 3]" in texto
