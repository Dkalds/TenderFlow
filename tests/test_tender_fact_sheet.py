"""Ficha de pliego: contrato estricto, citas y persistencia."""

from __future__ import annotations

import json
from unittest.mock import patch

import pytest

from db.database import DocumentoReferencia, connect
from db.repositories.documentos import DocumentosRepository
from services.rag.fact_sheet import (
    EXTRACTION_VERSION,
    extract_fact_sheet,
    extract_fact_sheet_on_demand,
    get_fact_sheet,
)


def _seed_pages(licitacion_id: str = "FACT-1", *, texto: str | None = None) -> tuple[int, str]:
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fuente, fecha_extraccion) "
            "VALUES (%s, 'Contrato con pliego', 'placsp', CURRENT_TIMESTAMP)",
            (licitacion_id,),
        )
    repo = DocumentosRepository()
    repo.upsert_meta(
        licitacion_id,
        [DocumentoReferencia(tipo="legal", uri="https://example.test/pcap.pdf")],
    )
    doc = repo.list_pendientes()[0]
    page_text = texto or "El criterio precio tendrá una ponderación del 60 por ciento."
    repo.mark_extracted(
        doc["id"],
        texto=page_text,
        sha256="abc",
        pages=[page_text],
    )
    return int(doc["id"]), page_text


def _payload(documento_id: int, quote: str) -> str:
    return json.dumps(
        {
            "award_criteria": [
                {
                    "name": "Precio",
                    "description": "Criterio económico",
                    "weight_pct": 60,
                    "criterion_type": "price",
                    "confidence": 0.95,
                    "evidence": [
                        {
                            "documento_id": documento_id,
                            "page_number": 1,
                            "quote": quote,
                        }
                    ],
                }
            ],
            "technical_solvency": [],
            "economic_solvency": [],
            "guarantees": [],
            "penalties": [],
            "subcontracting": [],
            "team_requirements": [],
            "extensions": [],
            "critical_deadlines": [],
        }
    )


def test_extract_fact_sheet_validates_and_anchors_quote(tmp_db):
    _db_mod, _ = tmp_db
    doc_id, page_text = _seed_pages()
    quote = "criterio precio tendrá una ponderación del 60 por ciento"

    with patch(
        "services.rag.fact_sheet.stream_llm_response",
        return_value=iter([_payload(doc_id, quote)]),
    ):
        record = extract_fact_sheet("FACT-1", model="gpt-6-luna")

    assert record.status == "extracted"
    assert record.field_count == 1
    assert record.evidence_count == 1
    assert record.facts is not None
    evidence = record.facts.award_criteria[0].evidence[0]
    assert evidence.page_number == 1
    assert evidence.start_offset == page_text.casefold().find(quote.casefold())
    assert evidence.end_offset == evidence.start_offset + len(quote)


def test_la_ficha_guarda_el_modelo_de_relevo_que_la_extrajo(tmp_db):
    doc_id, _texto = _seed_pages("FACT-RELEVO")
    quote = "criterio precio tendrá una ponderación del 60 por ciento"

    with (
        patch("llm.disponibilidad.modelo_servido", return_value="gpt-4o"),
        patch(
            "services.rag.fact_sheet.stream_llm_response",
            return_value=iter([_payload(doc_id, quote)]),
        ),
    ):
        record = extract_fact_sheet("FACT-RELEVO", model="gpt-4o-mini")

    assert record.model == "gpt-4o"


def test_un_hecho_sin_cita_y_sin_segundo_lector_no_se_ensena(tmp_db):
    """No sale una ficha vacía, que diría que el pliego no pide nada: queda fallida."""
    _db_mod, _ = tmp_db
    doc_id, _page_text = _seed_pages("FACT-2")

    with (
        patch(
            "services.rag.fact_sheet.stream_llm_response",
            return_value=iter([_payload(doc_id, "Esta cita no aparece en el pliego")]),
        ),
        pytest.raises(ValueError, match="se pudo confirmar"),
    ):
        extract_fact_sheet("FACT-2", model="gpt-6-luna")

    record = get_fact_sheet("FACT-2")
    assert record is not None
    assert (record.status, record.facts, record.field_count) == ("failed", None, 0)


def test_document_pages_are_replaced_idempotently(tmp_db):
    _db_mod, _ = tmp_db
    doc_id, _page_text = _seed_pages("FACT-3")
    repo = DocumentosRepository()

    repo.mark_extracted(
        doc_id,
        texto="Primera\nSegunda",
        sha256="def",
        pages=["Primera", "Segunda"],
    )
    pages = repo.list_pages(doc_id)

    assert [(page["page_number"], page["start_offset"], page["end_offset"]) for page in pages] == [
        (1, 0, 7),
        (2, 8, 15),
    ]


# ── v2: technologies (plan "categorización alimentada por los pliegos") ────


def _payload_with_technology(documento_id: int, quote: str, *, name: str, confidence: float) -> str:
    return json.dumps(
        {
            "award_criteria": [],
            "technical_solvency": [],
            "economic_solvency": [],
            "guarantees": [],
            "penalties": [],
            "subcontracting": [],
            "team_requirements": [],
            "extensions": [],
            "critical_deadlines": [],
            "technologies": [
                {
                    "name": name,
                    "description": f"Menciona {name}",
                    "confidence": confidence,
                    "evidence": [{"documento_id": documento_id, "page_number": 1, "quote": quote}],
                }
            ],
        }
    )


def test_extract_fact_sheet_includes_technologies_with_valid_evidence(tmp_db):
    _db_mod, _ = tmp_db
    tech_text = "El proyecto consiste en la migración e implantación de SAP S/4HANA."
    doc_id, _ = _seed_pages("FACT-TECH-1", texto=tech_text)
    quote = "migración e implantación de SAP S/4HANA"

    with patch(
        "services.rag.fact_sheet.stream_llm_response",
        return_value=iter(
            [_payload_with_technology(doc_id, quote, name="SAP S/4HANA", confidence=0.9)]
        ),
    ):
        record = extract_fact_sheet("FACT-TECH-1", model="gpt-6-luna")

    assert record.status == "extracted"
    assert record.facts is not None
    assert len(record.facts.technologies) == 1
    mention = record.facts.technologies[0]
    assert mention.name == "SAP S/4HANA"
    assert mention.evidence[0].quote == quote


def test_pre_v2_persisted_row_without_technologies_key_still_validates(tmp_db):
    """``TenderFactSheet.technologies`` es un campo nuevo (v2) sobre un modelo
    ``extra='forbid'``; filas persistidas antes de este cambio tienen
    ``data_json`` sin esa clave en absoluto. Simula esa fila directamente
    (bypass del write path, que ya escribe siempre con la clave presente) y
    confirma que la lectura no rompe -- ``default_factory=list`` cubre una
    clave AUSENTE, no una clave con valor inesperado, y ``extra='forbid'``
    solo rechaza claves de más, no de menos."""
    _db_mod, _ = tmp_db
    from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
    from services.rag.fact_sheet import get_fact_sheet

    old_shape_data_json = json.dumps(
        {
            "award_criteria": [],
            "technical_solvency": [],
            "economic_solvency": [],
            "guarantees": [],
            "penalties": [],
            "subcontracting": [],
            "team_requirements": [],
            "extensions": [],
            "critical_deadlines": [],
            # sin "technologies": así se veía data_json antes de tender-facts-v2
        }
    )
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fuente, fecha_extraccion) "
            "VALUES ('OLD-SHAPE-1', 'Contrato viejo', 'placsp', CURRENT_TIMESTAMP)"
        )
        c.execute(
            "INSERT INTO tender_fact_sheets "
            "(licitacion_id, status, extraction_version, model, data_json, "
            "field_count, evidence_count, extracted_at, updated_at) "
            "VALUES (%s, 'extracted', 'tender-facts-v1', 'gpt-6-luna', %s, 0, 0, "
            "CURRENT_TIMESTAMP, CURRENT_TIMESTAMP)",
            ("OLD-SHAPE-1", old_shape_data_json),
        )

    # Vía repo directo (sin invocar al LLM) y vía get_fact_sheet (el camino real).
    raw = TenderFactSheetsRepository().get("OLD-SHAPE-1")
    assert raw is not None
    assert "technologies" not in raw["facts"]  # confirma que la fila es genuinamente vieja

    record = get_fact_sheet("OLD-SHAPE-1")
    assert record is not None
    assert record.facts is not None
    assert record.facts.technologies == []


def test_technology_mention_without_valid_evidence_is_dropped(tmp_db):
    _db_mod, _ = tmp_db
    doc_id, _ = _seed_pages("FACT-TECH-2")

    payload = json.loads(_payload(doc_id, "criterio precio tendrá una ponderación"))
    payload["technologies"] = json.loads(
        _payload_with_technology(
            doc_id, "esta cita no aparece en la página", name="Oracle", confidence=0.8
        )
    )["technologies"]
    with patch(
        "services.rag.fact_sheet.stream_llm_response", return_value=iter([json.dumps(payload)])
    ):
        record = extract_fact_sheet("FACT-TECH-2", model="gpt-6-luna")

    assert record.status == "extracted"
    assert record.facts is not None
    assert len(record.facts.award_criteria) == 1
    assert record.facts.technologies == []


# ── v3: lotes, certificaciones y niveles de servicio ───────────────────────


def _payload_v3(documento_id: int, quote: str) -> str:
    """Solo las familias nuevas: las claves ausentes deben caer a lista vacía."""
    evidence = [{"documento_id": documento_id, "page_number": 1, "quote": quote}]
    return json.dumps(
        {
            "lots": [
                {
                    "lot_number": "1",
                    "name": "Implantación SAP",
                    "description": "Lote 1: implantación del ERP",
                    "amount_eur": 1200000,
                    "confidence": 0.9,
                    "evidence": evidence,
                }
            ],
            "service_levels": [
                {
                    "name": "Disponibilidad del servicio",
                    "target": "99,9% mensual",
                    "description": "ANS de disponibilidad",
                    "confidence": 0.8,
                    "evidence": evidence,
                }
            ],
            "certifications": [
                {
                    "name": "ISO 27001",
                    "scope": "company",
                    "description": "Certificación de seguridad exigida",
                    "confidence": 0.85,
                    "evidence": evidence,
                }
            ],
        }
    )


def test_extract_fact_sheet_v3_families_with_valid_evidence(tmp_db):
    _db_mod, _ = tmp_db
    texto = (
        "El contrato se divide en lotes. Lote 1: implantación del ERP por "
        "1.200.000 euros, con disponibilidad del 99,9% mensual y certificado "
        "ISO 27001 en vigor."
    )
    doc_id, _ = _seed_pages("FACT-V3-1", texto=texto)
    quote = "Lote 1: implantación del ERP"

    with patch(
        "services.rag.fact_sheet.stream_llm_response",
        return_value=iter([_payload_v3(doc_id, quote)]),
    ):
        record = extract_fact_sheet("FACT-V3-1", model="gpt-6-luna")

    assert record.status == "extracted"
    assert record.extraction_version == EXTRACTION_VERSION
    assert record.facts is not None
    assert [lot.lot_number for lot in record.facts.lots] == ["1"]
    assert record.facts.lots[0].amount_eur == 1200000
    assert record.facts.service_levels[0].target == "99,9% mensual"
    assert record.facts.certifications[0].scope == "company"
    # Familias no devueltas por el LLM caen a lista vacía, no a error.
    assert record.facts.award_criteria == []


# ── v4: la pregunta cabe en el cliente y los hechos se validan uno a uno ──


def test_extraction_question_fits_llm_limit():
    """``stream_llm_response`` rechaza una ``question`` de más de
    ``MAX_INTERNAL_QUESTION_LEN`` caracteres ANTES de llamar al proveedor.

    Regresión de v3 (lotes/ANS/certificaciones): la pregunta creció hasta 2070
    caracteres y —cuando compartía el límite de usuario de 2000— la ficha falló
    SIEMPRE, botón «Extraer ficha» y cron nocturno por igual, con «La pregunta
    excede el máximo…», que la UI enseñaba tal cual. Ningún test lo vio porque
    todos mockean ``stream_llm_response``, que es justo la función que valida:
    este comprueba la constante contra el validador real, en el modo real
    (``extraction``, que usa el tope interno de plantilla).
    """
    from config import settings
    from llm.client import MAX_INTERNAL_QUESTION_LEN, _validate_request
    from services.rag.fact_sheet import _EXTRACTION_QUESTION

    assert len(_EXTRACTION_QUESTION) <= MAX_INTERNAL_QUESTION_LEN
    # El modelo con que la ficha se extrae de verdad, no un literal que caduca
    # con el siguiente EOL de NVIDIA.
    _validate_request(_EXTRACTION_QUESTION, [], settings.PLIEGO_FACTS_MODEL, mode="extraction")


def test_extraction_question_lists_required_fields_per_family():
    """Las llaves de cada familia nombran todos sus campos obligatorios.

    Con los Nemotron de NVIDIA (2026-09-24) las llaves se leen como el esquema
    completo: `description` iba solo en la frase general, ningún hecho lo traía
    y 14 de 17 caían por «Field required». ``confidence`` estuvo exento
    porque «los dos modelos probados lo incluían siempre»: Nemotron no, y el
    2026-09-28 era el motivo del 100% de los hechos descartados en producción.
    Ya no hay exenciones.
    """
    import re
    from typing import get_args

    from services.rag.fact_sheet import _EXTRACTION_QUESTION
    from shared.tender_facts import TenderFactSheet

    for familia, campo in TenderFactSheet.model_fields.items():
        (modelo,) = get_args(campo.annotation)
        llaves = re.search(rf"^{familia}: \{{([^}}]*)\}}", _EXTRACTION_QUESTION, re.M)
        assert llaves, f"la pregunta no declara la familia {familia}"
        pedidos = {c.strip() for c in llaves.group(1).split(",") if c.strip()}
        obligatorios = {n for n, f in modelo.model_fields.items() if f.is_required()}
        faltan = obligatorios - pedidos
        assert not faltan, f"{familia}: faltan {sorted(faltan)} en sus llaves"


class TestPartialPayloadSurvives:
    """El contrato es estricto a propósito, pero un LLM se desvía de él a
    menudo; antes de v4 una sola desviación entre trece familias dejaba la
    ficha en ``failed`` y al usuario con «Aún no hay una ficha verificable»."""

    QUOTE = "criterio precio tendrá una ponderación del 60 por ciento"

    def _evidence(self, documento_id: int) -> list[dict[str, object]]:
        return [{"documento_id": documento_id, "page_number": 1, "quote": self.QUOTE}]

    def test_invalid_items_are_dropped_and_the_valid_ones_survive(self, tmp_db):
        _db_mod, _ = tmp_db
        doc_id, _page_text = _seed_pages("FACT-PARTIAL")
        evidence = self._evidence(doc_id)
        payload = json.dumps(
            {
                "award_criteria": [
                    {
                        "name": "Precio",
                        "description": "Criterio económico",
                        "weight_pct": 60,
                        "criterion_type": "price",
                        "confidence": 0.95,
                        "evidence": evidence,
                    },
                    # criterion_type traducido: el Literal del modelo lo rechaza.
                    {
                        "name": "Calidad",
                        "description": "Criterio técnico",
                        "criterion_type": "calidad",
                        "confidence": 0.8,
                        "evidence": evidence,
                    },
                ],
                # Fecha en formato español, no ISO.
                "critical_deadlines": [
                    {
                        "name": "Fin de plazo",
                        "description": "Presentación de ofertas",
                        "date_value": "15/10/2026",
                        "confidence": 0.7,
                        "evidence": evidence,
                    }
                ],
                # Cita por encima del máximo de 600 caracteres de EvidenceRef.
                "guarantees": [
                    {
                        "description": "Garantía definitiva",
                        "confidence": 0.6,
                        "evidence": [
                            {"documento_id": doc_id, "page_number": 1, "quote": "x" * 900}
                        ],
                    }
                ],
                # Clave que el modelo no conoce: se ignora (y se loguea).
                "presupuesto_total": [{"description": "1.000.000 EUR"}],
            }
        )

        with patch(
            "services.rag.fact_sheet.stream_llm_response",
            return_value=iter([payload]),
        ):
            record = extract_fact_sheet("FACT-PARTIAL", model="gpt-6-luna")

        assert record.status == "extracted"
        assert record.facts is not None
        assert [c.name for c in record.facts.award_criteria] == ["Precio"]
        assert record.facts.critical_deadlines == []
        assert record.facts.guarantees == []
        assert record.field_count == 1
        assert record.evidence_count == 1

    def test_family_over_its_cap_is_trimmed_so_the_row_can_be_read_back(self, tmp_db):
        """``guarantees`` declara ``max_length=30``. Persistir 40 elementos
        escribe bien pero rompe la RELECTURA (``TenderFactSheetRecord`` valida
        el mismo modelo), así que el recorte tiene que pasar antes de guardar.
        """
        _db_mod, _ = tmp_db
        doc_id, _page_text = _seed_pages("FACT-CAP")
        evidence = self._evidence(doc_id)
        payload = json.dumps(
            {
                "guarantees": [
                    {
                        "description": f"Garantía {i}",
                        "amount_eur": 1000 + i,
                        "confidence": 0.5,
                        "evidence": evidence,
                    }
                    for i in range(40)
                ]
            }
        )

        with patch(
            "services.rag.fact_sheet.stream_llm_response",
            return_value=iter([payload]),
        ):
            record = extract_fact_sheet("FACT-CAP", model="gpt-6-luna")

        assert record.facts is not None
        assert len(record.facts.guarantees) == 30
        assert record.status == "extracted"

    def test_llm_payload_that_is_not_a_list_per_family_does_not_break(self, tmp_db):
        _db_mod, _ = tmp_db
        doc_id, _page_text = _seed_pages("FACT-SHAPE")
        payload = json.dumps(
            {
                "award_criteria": [
                    {
                        "name": "Precio",
                        "description": "Criterio económico",
                        "criterion_type": "price",
                        "confidence": 0.9,
                        "evidence": self._evidence(doc_id),
                    }
                ],
                "guarantees": {"description": "no es una lista"},
            }
        )

        with patch(
            "services.rag.fact_sheet.stream_llm_response",
            return_value=iter([payload]),
        ):
            record = extract_fact_sheet("FACT-SHAPE", model="gpt-6-luna")

        assert record.status == "extracted"
        assert record.facts is not None
        assert [c.name for c in record.facts.award_criteria] == ["Precio"]
        assert record.facts.guarantees == []


# ── Extracción bajo demanda (botón «Extraer ficha») ────────────────────────


def _seed_licitacion(
    licitacion_id: str, *, estado: str | None = None, tipos_anuncio: str | None = None
) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones "
            "(id_externo, titulo, fuente, fecha_extraccion, estado, tipos_anuncio) "
            "VALUES (%s, 'Contrato con pliego', 'placsp', CURRENT_TIMESTAMP, %s, %s)",
            (licitacion_id, estado, tipos_anuncio),
        )


class TestExtractFactSheetOnDemand:
    PAGE_TEXT = "El criterio precio tendrá una ponderación del 60 por ciento."
    QUOTE = "criterio precio tendrá una ponderación del 60 por ciento"

    def _fake_fetch(self, repo: DocumentosRepository):
        def fetch(documento):  # firma de scraper.document_fetcher.fetch_and_extract
            repo.mark_extracted(
                int(documento["id"]),
                texto=self.PAGE_TEXT,
                sha256="abc",
                pages=[self.PAGE_TEXT],
            )
            return "extracted"

        return fetch

    def test_fetches_pending_documents_then_extracts(self, tmp_db):
        _db_mod, _ = tmp_db
        _seed_licitacion("OND-1")
        repo = DocumentosRepository()
        repo.upsert_meta(
            "OND-1",
            [DocumentoReferencia(tipo="legal", uri="https://example.test/pcap.pdf")],
        )
        doc = repo.list_by_licitacion("OND-1")[0]

        with (
            patch(
                "scraper.document_fetcher.fetch_and_extract",
                side_effect=self._fake_fetch(repo),
            ) as fetch_mock,
            patch(
                "services.rag.fact_sheet.stream_llm_response",
                return_value=iter([_payload(int(doc["id"]), self.QUOTE)]),
            ),
        ):
            record = extract_fact_sheet_on_demand("OND-1", model="gpt-6-luna")

        assert fetch_mock.call_count == 1
        assert record.status == "extracted"
        assert record.field_count == 1

    def test_without_documents_raises_actionable_message(self, tmp_db):
        _db_mod, _ = tmp_db
        _seed_licitacion("OND-2")

        with pytest.raises(ValueError, match="no referencia ningún pliego"):
            extract_fact_sheet_on_demand("OND-2", model="gpt-6-luna")

    def test_without_pliegos_extra_skips_fetch_and_keeps_docs_pending(self, tmp_db):
        """Sin pypdfium2 el fetch no debe intentarse: marcaría el documento como
        ``error`` y esa fila dejaría de ser elegible para el cron nocturno."""
        _db_mod, _ = tmp_db
        _seed_licitacion("OND-3")
        repo = DocumentosRepository()
        repo.upsert_meta(
            "OND-3",
            [DocumentoReferencia(tipo="legal", uri="https://example.test/pcap.pdf")],
        )

        with (
            patch("services.rag.fact_sheet._pdf_extraction_available", return_value=False),
            pytest.raises(ValueError, match="cola de procesado"),
        ):
            extract_fact_sheet_on_demand("OND-3", model="gpt-6-luna")

        assert repo.list_by_licitacion("OND-3")[0]["status"] == "pending"

    def test_failed_downloads_produce_dead_link_message(self, tmp_db):
        _db_mod, _ = tmp_db
        _seed_licitacion("OND-4")
        repo = DocumentosRepository()
        repo.upsert_meta(
            "OND-4",
            [DocumentoReferencia(tipo="legal", uri="https://example.test/muerto.pdf")],
        )

        def failing_fetch(documento):
            repo.mark_error(int(documento["id"]), error_detail="descarga fallida: 500")
            return "error"

        with (
            patch("scraper.document_fetcher.fetch_and_extract", side_effect=failing_fetch),
            pytest.raises(ValueError, match="descargas fallaron"),
        ):
            extract_fact_sheet_on_demand("OND-4", model="gpt-6-luna")

    def test_error_docs_are_retried_only_when_nothing_extracted(self, tmp_db):
        _db_mod, _ = tmp_db
        _seed_licitacion("OND-5")
        repo = DocumentosRepository()
        repo.upsert_meta(
            "OND-5",
            [DocumentoReferencia(tipo="legal", uri="https://example.test/pcap.pdf")],
        )
        doc = repo.list_by_licitacion("OND-5")[0]
        repo.mark_error(int(doc["id"]), error_detail="token caducado")

        with (
            patch(
                "scraper.document_fetcher.fetch_and_extract",
                side_effect=self._fake_fetch(repo),
            ) as fetch_mock,
            patch(
                "services.rag.fact_sheet.stream_llm_response",
                return_value=iter([_payload(int(doc["id"]), self.QUOTE)]),
            ),
        ):
            record = extract_fact_sheet_on_demand("OND-5", model="gpt-6-luna")

        assert fetch_mock.call_count == 1  # el doc en error se reintentó
        assert record.status == "extracted"

    def test_pliego_sin_publicar_no_se_intenta_y_se_dice(self, tmp_db):
        """PLACSP anuncia el pliego antes de servirlo: 500 hasta el ``DOC_CD``.

        Intentarlo costaba cuatro reintentos por documento (76 s de espera en
        un expediente de cuatro), dejaba las filas en ``error`` y el mensaje
        hablaba de enlaces caducados cuando todavía no se habían publicado.
        """
        _db_mod, _ = tmp_db
        _seed_licitacion("OND-6", estado="PUB", tipos_anuncio="DOC_CN")
        repo = DocumentosRepository()
        repo.upsert_meta(
            "OND-6",
            [
                DocumentoReferencia(
                    tipo="legal",
                    uri=(
                        "https://contrataciondelestado.es/FileSystem/servlet/"
                        "GetDocumentByIdServlet?cifrado=C&DocumentIdParam=T"
                    ),
                )
            ],
        )

        with (
            patch("scraper.document_fetcher.fetch_and_extract") as fetch_mock,
            pytest.raises(ValueError, match="todavía no ha publicado"),
        ):
            extract_fact_sheet_on_demand("OND-6", model="gpt-6-luna")

        assert fetch_mock.call_count == 0
        assert repo.list_by_licitacion("OND-6")[0]["status"] == "pending"

    def test_un_error_previo_sin_publicar_tampoco_se_reintenta(self, tmp_db):
        """Los que ya fallaron antes de saber esto: reintentarlos en cada clic
        es esperar otra vez por el mismo 500."""
        _db_mod, _ = tmp_db
        _seed_licitacion("OND-7", estado="PUB", tipos_anuncio="DOC_CN")
        repo = DocumentosRepository()
        repo.upsert_meta(
            "OND-7",
            [
                DocumentoReferencia(
                    tipo="legal",
                    uri=(
                        "https://contrataciondelestado.es/FileSystem/servlet/"
                        "GetDocumentByIdServlet?cifrado=C&DocumentIdParam=T"
                    ),
                )
            ],
        )
        doc = repo.list_by_licitacion("OND-7")[0]
        repo.mark_error(int(doc["id"]), error_detail="descarga fallida: token caducado (500): 500")

        with (
            patch("scraper.document_fetcher.fetch_and_extract") as fetch_mock,
            pytest.raises(ValueError, match="todavía no ha publicado"),
        ):
            extract_fact_sheet_on_demand("OND-7", model="gpt-6-luna")

        assert fetch_mock.call_count == 0


def _abrir(*licitacion_ids: str) -> None:
    """Abierta con plazo: una ficha ``failed`` solo vuelve al lote si lo está."""
    with connect() as c:
        c.execute(
            "UPDATE licitaciones SET estado = 'PUB', "
            "fecha_limite = to_char(now() + interval '30 days', 'YYYY-MM-DD') "
            "WHERE id_externo = ANY(%s)",
            (list(licitacion_ids),),
        )


class TestListPendingLicitacionesSelector:
    """Selector de tests/documentos pendientes de ficha, arreglado en v2:
    antes solo miraba "sin fila", así que un bump de ``EXTRACTION_VERSION``
    no reprocesaba nada y ``status='failed'`` quedaba bloqueado para siempre.
    Desde 2026-11 una ``failed`` vuelve una vez por versión del extractor y
    solo si sigue abierta (``tests/test_ficha_cobertura_selector.py``).
    """

    def test_never_attempted_is_pending(self, tmp_db):
        _db_mod, _ = tmp_db
        from db.repositories.tender_fact_sheets import TenderFactSheetsRepository

        _seed_pages("SEL-1")
        assert TenderFactSheetsRepository().list_pending_licitaciones(
            extraction_version="tender-facts-v2"
        ) == ["SEL-1"]

    def test_stale_version_is_pending(self, tmp_db):
        _db_mod, _ = tmp_db
        from db.repositories.tender_fact_sheets import TenderFactSheetsRepository

        _seed_pages("SEL-2")
        repo = TenderFactSheetsRepository()
        repo.upsert(
            licitacion_id="SEL-2",
            status="extracted",
            extraction_version="tender-facts-v1",
            model="gpt-6-luna",
            facts={},
            field_count=0,
            evidence_count=0,
        )
        assert repo.list_pending_licitaciones(extraction_version="tender-facts-v2") == ["SEL-2"]

    def test_current_version_is_not_pending(self, tmp_db):
        _db_mod, _ = tmp_db
        from db.repositories.tender_fact_sheets import TenderFactSheetsRepository

        _seed_pages("SEL-3")
        repo = TenderFactSheetsRepository()
        repo.upsert(
            licitacion_id="SEL-3",
            status="extracted",
            extraction_version="tender-facts-v2",
            model="gpt-6-luna",
            facts={},
            field_count=0,
            evidence_count=0,
        )
        assert repo.list_pending_licitaciones(extraction_version="tender-facts-v2") == []

    def test_a_document_withdrawn_after_the_sheet_makes_it_pending_once(self, tmp_db):
        """v194: la ficha hecha con un pliego que la fuente retiró se rehace sin él,
        y la ficha rehecha ya no vuelve al lote."""
        _db_mod, _ = tmp_db
        from db.repositories.tender_fact_sheets import TenderFactSheetsRepository

        _seed_pages("SEL-RET")
        repo = TenderFactSheetsRepository()

        def ficha() -> None:
            repo.upsert(
                licitacion_id="SEL-RET",
                status="extracted",
                extraction_version="tender-facts-v2",
                model="gpt-6-luna",
                facts={},
                field_count=0,
                evidence_count=0,
            )

        ficha()
        # Queda otro documento vigente con páginas: la licitación sigue candidata.
        docs = DocumentosRepository()
        docs.upsert_meta(
            "SEL-RET",
            [DocumentoReferencia(tipo="technical", uri="https://example.test/ppt-v2.pdf")],
        )
        nuevo = docs.list_pendientes()[0]
        docs.mark_extracted(nuevo["id"], texto="PPT", sha256="def", pages=["PPT rectificado"])
        with connect() as c:
            c.execute(
                "UPDATE documentos SET retirado_at = now() + interval '1 minute' "
                "WHERE licitacion_id = 'SEL-RET' AND id <> %s",
                (nuevo["id"],),
            )
        assert repo.list_pending_licitaciones(extraction_version="tender-facts-v2") == ["SEL-RET"]

        with connect() as c:
            c.execute(
                "UPDATE documentos SET retirado_at = now() - interval '1 minute' "
                "WHERE retirado_at IS NOT NULL"
            )
        ficha()
        assert repo.list_pending_licitaciones(extraction_version="tender-facts-v2") == []

    @pytest.mark.parametrize("estado_bueno", ["extracted", "needs_review"])
    def test_failed_never_overwrites_a_good_sheet(self, tmp_db, estado_bueno):
        """Auditoría 2026-11 (llm-asistente-1): la ficha es dato compartido entre
        organizaciones y una regeneración fallida no puede dejarla en ``failed``
        con ``data_json`` NULL. Una ``failed`` previa sí se actualiza."""
        _db_mod, _ = tmp_db
        from db.repositories.tender_fact_sheets import TenderFactSheetsRepository

        _seed_pages("SEL-GOOD")
        repo = TenderFactSheetsRepository()
        repo.upsert(
            licitacion_id="SEL-GOOD",
            status=estado_bueno,
            extraction_version="tender-facts-v2",
            model="gpt-6-luna",
            facts={"lots": []},
            field_count=3,
            evidence_count=2,
        )

        repo.upsert(
            licitacion_id="SEL-GOOD",
            status="failed",
            extraction_version="tender-facts-v2",
            model="gpt-6-luna",
            facts=None,
            field_count=0,
            evidence_count=0,
            error_detail="presupuesto agotado",
        )

        ficha = repo.get("SEL-GOOD")
        assert ficha is not None
        assert ficha["status"] == estado_bueno
        assert ficha["facts"] == {"lots": []}
        assert ficha["error_detail"] is None

        # Una ficha que ya estaba rota sí se actualiza, y una buena nueva pisa a la rota.
        repo.upsert(
            licitacion_id="SEL-GOOD",
            status="extracted",
            extraction_version="tender-facts-v2",
            model="gpt-6-luna",
            facts={"lots": [1]},
            field_count=4,
            evidence_count=2,
        )
        assert repo.get("SEL-GOOD")["facts"] == {"lots": [1]}

    def test_failed_of_an_older_version_is_pending_while_open(self, tmp_db):
        _db_mod, _ = tmp_db
        from db.repositories.tender_fact_sheets import TenderFactSheetsRepository

        _seed_pages("SEL-4")
        _abrir("SEL-4")
        repo = TenderFactSheetsRepository()
        repo.upsert(
            licitacion_id="SEL-4",
            status="failed",
            extraction_version="tender-facts-v1",
            model="gpt-6-luna",
            facts=None,
            field_count=0,
            evidence_count=0,
            error_detail="boom",
        )
        assert repo.list_pending_licitaciones(extraction_version="tender-facts-v2") == ["SEL-4"]

    def test_priority_order_is_never_attempted_then_stale_then_failed(self, tmp_db):
        _db_mod, _ = tmp_db
        from db.repositories.tender_fact_sheets import TenderFactSheetsRepository

        _seed_pages("SEL-NEVER")
        _seed_pages("SEL-STALE")
        _seed_pages("SEL-FAILED")
        _abrir("SEL-NEVER", "SEL-STALE", "SEL-FAILED")
        repo = TenderFactSheetsRepository()
        repo.upsert(
            licitacion_id="SEL-STALE",
            status="extracted",
            extraction_version="tender-facts-v1",
            model="m",
            facts={},
            field_count=0,
            evidence_count=0,
        )
        repo.upsert(
            licitacion_id="SEL-FAILED",
            status="failed",
            extraction_version="tender-facts-v1",
            model="m",
            facts=None,
            field_count=0,
            evidence_count=0,
            error_detail="x",
        )

        pendientes = repo.list_pending_licitaciones(extraction_version="tender-facts-v2", limit=10)

        assert pendientes.index("SEL-NEVER") < pendientes.index("SEL-STALE")
        assert pendientes.index("SEL-STALE") < pendientes.index("SEL-FAILED")

    def test_failed_tier_is_pure_fifo_not_starved_by_tech_priority(self, tmp_db):
        """Regresión: tech_priority se aplicaba a las tres tiers vía un único
        ORDER BY compartido, así que un backlog de 'failed' tech-relevantes
        por encima del límite del batch dejaba bloqueadas para siempre
        justo las licitaciones SIN ninguna señal de tecnología todavía --
        las que este selector existe para descubrir vía el pliego. Con la
        licitación sin tecnología insertada PRIMERO (más antigua) pero con
        tech_priority peor, un ORDER BY que no aísle tech_priority al tier 0
        la dejaría siempre última, incumpliendo el 'updated_at ASC' puro que
        el propio docstring promete para status='failed'."""
        _db_mod, _ = tmp_db
        from db.repositories.tender_fact_sheets import TenderFactSheetsRepository

        _seed_pages("SEL-NO-TECH")  # sin tecnologia/ml_tecnologias: tech_priority=2
        _seed_pages("SEL-TECH", texto="otro pliego")
        with connect() as c:
            c.execute("UPDATE licitaciones SET tecnologia = 'SAP' WHERE id_externo = 'SEL-TECH'")
        _abrir("SEL-NO-TECH", "SEL-TECH")
        repo = TenderFactSheetsRepository()
        # SEL-NO-TECH falla PRIMERO (updated_at más antiguo) pese a tener la
        # peor tech_priority; SEL-TECH falla después.
        repo.upsert(
            licitacion_id="SEL-NO-TECH",
            status="failed",
            extraction_version="tender-facts-v1",
            model="m",
            facts=None,
            field_count=0,
            evidence_count=0,
            error_detail="boom",
        )
        repo.upsert(
            licitacion_id="SEL-TECH",
            status="failed",
            extraction_version="tender-facts-v1",
            model="m",
            facts=None,
            field_count=0,
            evidence_count=0,
            error_detail="boom",
        )

        pendientes = repo.list_pending_licitaciones(extraction_version="tender-facts-v2", limit=10)

        # Puro FIFO dentro de la tier 'failed': el que falló antes va antes,
        # sin importar tech_priority.
        assert pendientes.index("SEL-NO-TECH") < pendientes.index("SEL-TECH")


class TestIngestLlmTechnologies:
    def test_normalizes_to_tech_labels_persists_signal_and_merges(self, tmp_db):
        _db_mod, _ = tmp_db
        from db.repositories.tecnologia_pliego import TecnologiaPliegoRepository
        from services.tech_signal import ingest_llm_technologies

        tech_text = "El proyecto consiste en la migración e implantación de SAP S/4HANA."
        doc_id, _ = _seed_pages("FACT-ING-1", texto=tech_text)
        quote = "migración e implantación de SAP S/4HANA"

        with patch(
            "services.rag.fact_sheet.stream_llm_response",
            return_value=iter(
                [_payload_with_technology(doc_id, quote, name="SAP S/4HANA", confidence=0.85)]
            ),
        ):
            record = extract_fact_sheet("FACT-ING-1", model="gpt-6-luna")

        n = ingest_llm_technologies(record)

        assert n == 1
        rows = TecnologiaPliegoRepository().list_for_licitacion("FACT-ING-1")
        assert [(r["tecnologia"], r["method"]) for r in rows] == [("SAP", "llm")]

        with connect() as c:
            row = c.execute(
                "SELECT ml_tecnologias FROM licitaciones WHERE id_externo = %s", ("FACT-ING-1",)
            ).fetchone()
        assert row[0] == "SAP"

    def test_unmapped_name_is_skipped_without_raising(self, tmp_db):
        _db_mod, _ = tmp_db
        from services.tech_signal import ingest_llm_technologies

        tech_text = "El proyecto usa una plataforma propietaria llamada Zzyzx."
        doc_id, _ = _seed_pages("FACT-ING-2", texto=tech_text)
        quote = "plataforma propietaria llamada Zzyzx"

        with patch(
            "services.rag.fact_sheet.stream_llm_response",
            return_value=iter(
                [_payload_with_technology(doc_id, quote, name="Zzyzx", confidence=0.7)]
            ),
        ):
            record = extract_fact_sheet("FACT-ING-2", model="gpt-6-luna")

        assert ingest_llm_technologies(record) == 0

    def test_record_without_facts_is_a_noop(self):
        from services.tech_signal import ingest_llm_technologies
        from shared.tender_facts import TenderFactSheetRecord

        record = TenderFactSheetRecord(
            licitacion_id="X",
            status="pending",
            extraction_version="tender-facts-v2",
            model=None,
            facts=None,
            updated_at="2026-08-04T00:00:00+00:00",
        )
        assert ingest_llm_technologies(record) == 0


# ── facts_summary_text: la ficha verificada como contexto del resumen ──────


def test_facts_summary_text_renders_families_and_attributes():
    from services.rag.fact_sheet import facts_summary_text
    from shared.tender_facts import (
        EvidenceRef,
        LotFact,
        TenderFactSheet,
        WeightedCriterion,
    )

    ev = EvidenceRef(documento_id=1, page_number=2, quote="cita")
    facts = TenderFactSheet(
        lots=[
            LotFact(
                description="Lote de implantación",
                confidence=0.9,
                evidence=[ev],
                lot_number="1",
                name="Implantación",
                amount_eur=120000.0,
            )
        ],
        award_criteria=[
            WeightedCriterion(
                description="Oferta económica",
                confidence=0.8,
                evidence=[ev],
                name="Precio",
                weight_pct=60.0,
                criterion_type="price",
            )
        ],
    )

    text = facts_summary_text(facts)

    assert "Lotes:" in text
    assert "Criterios de adjudicación:" in text
    assert "Precio" in text
    assert "peso 60.0%" in text
    assert "120000.0 EUR" in text
    # Familias vacías no aparecen (no meter ruido en el contexto).
    assert "Garantías" not in text


def test_facts_summary_text_respects_max_chars():
    from services.rag.fact_sheet import facts_summary_text
    from shared.tender_facts import EvidenceRef, FactItem, TenderFactSheet

    ev = EvidenceRef(documento_id=1, page_number=1, quote="q")
    facts = TenderFactSheet(
        technical_solvency=[
            FactItem(description="requisito " * 50, confidence=0.5, evidence=[ev])
            for _ in range(20)
        ]
    )
    assert len(facts_summary_text(facts, max_chars=500)) <= 500


def test_facts_summary_text_empty_sheet_is_empty():
    from services.rag.fact_sheet import facts_summary_text
    from shared.tender_facts import TenderFactSheet

    assert facts_summary_text(TenderFactSheet()) == ""


# ── Extracción en background (extract-async) ───────────────────────────────


def test_background_extraction_never_raises_even_if_failed_upsert_fails():
    """Contrato de ``run_background_extraction``: nunca lanza.

    Regresión del hallazgo de Schemathesis: con una licitación inexistente el
    upsert del estado ``failed`` violaba la FK y la excepción reventaba el
    BackgroundTask. La ruta ya corta con 404; esto fija la defensa en
    profundidad para cualquier otro fallo de persistencia.
    """
    from unittest.mock import MagicMock

    from services.rag import fact_sheet as fs

    broken_repo = MagicMock()
    broken_repo.return_value.upsert.side_effect = RuntimeError("FK violada")
    with (
        patch.object(fs, "extract_fact_sheet_on_demand", side_effect=ValueError("sin páginas")),
        patch.object(fs, "TenderFactSheetsRepository", broken_repo),
    ):
        fs.run_background_extraction("EXP-BG-FK", model="gpt-6-luna")  # no lanza

    broken_repo.return_value.upsert.assert_called_once()


def test_background_extraction_swallows_unexpected_errors():
    """Un fallo inesperado del extractor tampoco revienta el BackgroundTask."""
    from services.rag import fact_sheet as fs

    with patch.object(
        fs, "extract_fact_sheet_on_demand", side_effect=RuntimeError("proveedor caído")
    ):
        assert fs.run_background_extraction("EXP-BG-ERR", model="gpt-6-luna") is True


def test_background_extraction_no_pisa_el_failed_de_una_ficha_invalida():
    """``extract_fact_sheet`` ya guardó el detalle. ``ValidationError`` hereda de
    ``ValueError``: por esa rama se guardaría otro ``failed`` encima."""
    from pydantic import ValidationError

    from services.rag import fact_sheet as fs
    from shared.tender_facts import TenderFactSheet

    with pytest.raises(ValidationError) as invalida:
        TenderFactSheet.model_validate("no es una ficha")
    with (
        patch.object(fs, "extract_fact_sheet_on_demand", side_effect=invalida.value),
        patch.object(fs, "TenderFactSheetsRepository") as repo,
    ):
        assert fs.run_background_extraction("EXP-BG-INV", model="gpt-6-luna") is True

    repo.return_value.upsert.assert_not_called()


@pytest.mark.parametrize("fallo", [None, RuntimeError("BD caída")])
def test_background_extraction_vuelca_las_tecnologias_sin_depender_de_ellas(fallo):
    """La ficha extraída alimenta la señal de tecnología; si eso falla, no lanza."""
    from services.rag import fact_sheet as fs

    ficha = {"licitacion_id": "EXP-BG-OK"}
    with (
        patch.object(fs, "extract_fact_sheet_on_demand", return_value=ficha),
        patch("services.tech_signal.ingest_llm_technologies", side_effect=fallo) as ingest,
    ):
        assert fs.run_background_extraction("EXP-BG-OK", model="gpt-6-luna") is True

    ingest.assert_called_once_with(ficha)
