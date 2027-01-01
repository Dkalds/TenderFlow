"""Ficha de pliego: contrato estricto, citas y persistencia."""

from __future__ import annotations

import json
import re
from datetime import UTC, datetime, timedelta
from typing import Any, get_args
from unittest.mock import MagicMock, patch

import pytest
from pydantic import ValidationError

from config import settings
from db.database import DocumentoReferencia, connect
from db.repositories.documentos import DocumentosRepository
from db.repositories.tecnologia_pliego import TecnologiaPliegoRepository
from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
from llm.client import MAX_INTERNAL_QUESTION_LEN, _validate_request
from services.rag import fact_sheet as fs
from services.rag._fact_sheet_parsing import facts_summary_text
from services.rag.fact_sheet import (
    _EXTRACTION_QUESTION,
    EXTRACTION_VERSION,
    extract_fact_sheet,
    extract_fact_sheet_on_demand,
    get_fact_sheet,
)
from services.tech_signal import ingest_llm_technologies
from shared.tender_facts import (
    EvidenceRef,
    FactItem,
    LotFact,
    TenderFactSheet,
    TenderFactSheetRecord,
    WeightedCriterion,
)
from tests.escenarios import sembrar_licitacion

_PAGINA = "El criterio precio tendrá una ponderación del 60 por ciento."
_CITA = "criterio precio tendrá una ponderación del 60 por ciento"


def _pliego(
    licitacion_id: str = "FACT-1", *, uri: str = "https://example.test/pcap.pdf", **campos: Any
) -> int:
    """Licitación con un pliego pendiente de descargar; devuelve su ``documento_id``."""
    sembrar_licitacion(licitacion_id, "Contrato con pliego", **campos)
    repo = DocumentosRepository()
    repo.upsert_meta(licitacion_id, [DocumentoReferencia(tipo="legal", uri=uri)])
    return int(repo.list_by_licitacion(licitacion_id)[0]["id"])


def _extraido(documento_id: int, texto: str = _PAGINA) -> None:
    DocumentosRepository().mark_extracted(documento_id, texto=texto, sha256="abc", pages=[texto])


def _con_pagina(licitacion_id: str = "FACT-1", texto: str = _PAGINA, **campos: Any) -> int:
    documento_id = _pliego(licitacion_id, **campos)
    _extraido(documento_id, texto)
    return documento_id


def _hecho(documento_id: int, quote: str = _CITA, **campos: Any) -> dict[str, Any]:
    return {
        "description": "Un hecho del pliego",
        "confidence": 0.9,
        "evidence": [{"documento_id": documento_id, "page_number": 1, "quote": quote}],
        **campos,
    }


def _precio(documento_id: int, quote: str = _CITA) -> dict[str, Any]:
    return _hecho(documento_id, quote, name="Precio", weight_pct=60, criterion_type="price")


def _responde(**familias: Any) -> Any:
    """El modelo contesta ``familias``; las ausentes deben caer a lista vacía."""
    return patch(
        "services.rag.fact_sheet.stream_llm_response", return_value=iter([json.dumps(familias)])
    )


def _extraer(licitacion_id: str = "FACT-1", **familias: Any) -> TenderFactSheetRecord:
    with _responde(**familias):
        return extract_fact_sheet(licitacion_id, model="gpt-6-luna")


@pytest.mark.usefixtures("tmp_db")
class TestExtraccion:
    def test_extract_fact_sheet_validates_and_anchors_quote(self):
        record = _extraer(award_criteria=[_precio(_con_pagina())])

        assert record.status == "extracted"
        assert (record.field_count, record.evidence_count) == (1, 1)
        assert record.facts is not None
        evidence = record.facts.award_criteria[0].evidence[0]
        assert evidence.page_number == 1
        assert evidence.start_offset == _PAGINA.find(_CITA)
        assert evidence.end_offset == evidence.start_offset + len(_CITA)

    def test_la_ficha_guarda_el_modelo_de_relevo_que_la_extrajo(self):
        documento_id = _con_pagina()
        with patch("llm.disponibilidad.modelo_servido", return_value="gpt-4o"):
            assert _extraer(award_criteria=[_precio(documento_id)]).model == "gpt-4o"

    def test_un_hecho_sin_cita_y_sin_segundo_lector_no_se_ensena(self):
        documento_id = _con_pagina()
        inventado = _hecho(documento_id, "Esta cita no aparece en el pliego", name="Oracle")

        record = _extraer(award_criteria=[_precio(documento_id)], technologies=[inventado])
        assert (record.status, record.field_count) == ("extracted", 1)
        assert record.facts is not None
        assert record.facts.technologies == []

    def test_sin_ningun_hecho_comprobado_la_ficha_queda_fallida(self):
        """Una ficha vacía diría que el pliego no pide nada."""
        inventado = _precio(_con_pagina(), "Esta cita no aparece en el pliego")
        with pytest.raises(ValueError, match="se pudo confirmar"):
            _extraer(award_criteria=[inventado])

        record = get_fact_sheet("FACT-1")
        assert record is not None
        assert (record.status, record.facts, record.field_count) == ("failed", None, 0)

    def test_document_pages_are_replaced_idempotently(self):
        documento_id = _con_pagina()
        repo = DocumentosRepository()

        repo.mark_extracted(
            documento_id, texto="Primera\nSegunda", sha256="def", pages=["Primera", "Segunda"]
        )

        assert [
            (p["page_number"], p["start_offset"], p["end_offset"])
            for p in repo.paginas_de([documento_id])[documento_id]
        ] == [(1, 0, 7), (2, 8, 15)]

    def test_pre_v2_persisted_row_without_technologies_key_still_validates(self):
        """El modelo es ``extra='forbid'``: una clave de menos no puede romper la lectura."""
        sembrar_licitacion("FACT-1", "Contrato viejo")
        _guardar_ficha("FACT-1", version="tender-facts-v1", facts={"award_criteria": []})
        cruda = TenderFactSheetsRepository().get("FACT-1")
        assert cruda is not None and "technologies" not in cruda["facts"]

        record = get_fact_sheet("FACT-1")

        assert record is not None and record.facts is not None
        assert record.facts.technologies == []

    def test_extract_fact_sheet_v3_families_with_valid_evidence(self):
        cita = "Lote 1: implantación del ERP"
        documento_id = _con_pagina(texto=f"El contrato se divide en lotes. {cita} y soporte.")

        record = _extraer(
            lots=[_hecho(documento_id, cita, lot_number="1", name="SAP", amount_eur=1200000)],
            service_levels=[_hecho(documento_id, cita, name="Disponibilidad", target="99,9%")],
            certifications=[_hecho(documento_id, cita, name="ISO 27001", scope="company")],
        )

        assert record.status == "extracted"
        assert record.extraction_version == EXTRACTION_VERSION
        assert record.facts is not None
        assert [(lot.lot_number, lot.amount_eur) for lot in record.facts.lots] == [("1", 1200000)]
        assert record.facts.service_levels[0].target == "99,9%"
        assert record.facts.certifications[0].scope == "company"
        assert record.facts.award_criteria == []

    def test_invalid_items_are_dropped_and_the_valid_ones_survive(self):
        """El contrato es estricto, pero una desviación del LLM no tira la ficha entera."""
        documento_id = _con_pagina()

        record = _extraer(
            award_criteria=[
                _precio(documento_id),
                # criterion_type traducido: el Literal del modelo lo rechaza.
                _hecho(documento_id, name="Calidad", criterion_type="calidad"),
            ],
            # Fecha en formato español, no ISO.
            critical_deadlines=[_hecho(documento_id, name="Plazo", date_value="15/10/2026")],
            # Cita por encima del máximo de 600 caracteres de EvidenceRef.
            guarantees=[_hecho(documento_id, "x" * 900)],
            penalties={"description": "no es una lista"},
            # Clave que el modelo no conoce: se ignora (y se loguea).
            presupuesto_total=[{"description": "1.000.000 EUR"}],
        )

        assert record.status == "extracted"
        assert record.facts is not None
        assert [c.name for c in record.facts.award_criteria] == ["Precio"]
        assert record.facts.critical_deadlines == []
        assert record.facts.guarantees == []
        assert record.facts.penalties == []
        assert (record.field_count, record.evidence_count) == (1, 1)

    def test_family_over_its_cap_is_trimmed_so_the_row_can_be_read_back(self):
        """``guarantees`` declara ``max_length=30``: 40 se escribirían, pero la relectura
        valida el mismo modelo y fallaría."""
        documento_id = _con_pagina()

        record = _extraer(guarantees=[_hecho(documento_id, amount_eur=i) for i in range(1, 41)])

        assert record.facts is not None
        assert len(record.facts.guarantees) == 30
        assert record.status == "extracted"


def test_extraction_question_fits_llm_limit():
    """``stream_llm_response`` rechaza una pregunta larga ANTES de llamar al proveedor, y
    los demás tests la doblan: aquí se comprueba contra el validador real."""
    assert len(_EXTRACTION_QUESTION) <= MAX_INTERNAL_QUESTION_LEN
    _validate_request(_EXTRACTION_QUESTION, [], settings.PLIEGO_FACTS_MODEL, mode="extraction")


@pytest.mark.parametrize("familia", TenderFactSheet.model_fields)
def test_extraction_question_lists_required_fields_per_family(familia):
    """Hay modelos que leen las llaves como el esquema completo: un campo obligatorio que
    solo nombre la frase general falta en todos los hechos."""
    (modelo,) = get_args(TenderFactSheet.model_fields[familia].annotation)
    llaves = re.search(rf"^{familia}: \{{([^}}]*)\}}", _EXTRACTION_QUESTION, re.M)
    assert llaves, f"la pregunta no declara la familia {familia}"
    pedidos = {c.strip() for c in llaves.group(1).split(",")}
    assert {n for n, f in modelo.model_fields.items() if f.is_required()} <= pedidos


@pytest.mark.usefixtures("tmp_db")
class TestExtractFactSheetOnDemand:
    @pytest.mark.parametrize("error_previo", [False, True])
    def test_fetches_the_documents_then_extracts(self, error_previo):
        """Un documento en ``error`` se reintenta cuando no hay nada extraído."""
        documento_id = _pliego()
        if error_previo:
            DocumentosRepository().mark_error(documento_id, error_detail="token caducado")

        def _descargar(documento: dict[str, Any]) -> str:
            _extraido(int(documento["id"]))
            return "extracted"

        with (
            patch(
                "scraper.document_fetcher.fetch_and_extract", side_effect=_descargar
            ) as fetch_mock,
            _responde(award_criteria=[_precio(documento_id)]),
        ):
            record = extract_fact_sheet_on_demand("FACT-1", model="gpt-6-luna")

        assert fetch_mock.call_count == 1
        assert (record.status, record.field_count) == ("extracted", 1)

    def test_without_documents_raises_actionable_message(self):
        sembrar_licitacion("FACT-1", "Contrato sin pliego")
        with pytest.raises(ValueError, match="no referencia ningún pliego"):
            extract_fact_sheet_on_demand("FACT-1", model="gpt-6-luna")

    def test_without_pliegos_extra_skips_fetch_and_keeps_docs_pending(self):
        """Sin pypdfium2 el fetch marcaría ``error`` y el cron nocturno no lo vería."""
        _pliego()
        with (
            patch("services.rag.fact_sheet._pdf_extraction_available", return_value=False),
            pytest.raises(ValueError, match="cola de procesado"),
        ):
            extract_fact_sheet_on_demand("FACT-1", model="gpt-6-luna")

        assert DocumentosRepository().list_by_licitacion("FACT-1")[0]["status"] == "pending"

    def test_failed_downloads_produce_dead_link_message(self):
        _pliego()

        def _fallar(documento: dict[str, Any]) -> str:
            DocumentosRepository().mark_error(int(documento["id"]), error_detail="fallida: 500")
            return "error"

        with (
            patch("scraper.document_fetcher.fetch_and_extract", side_effect=_fallar),
            pytest.raises(ValueError, match="descargas fallaron"),
        ):
            extract_fact_sheet_on_demand("FACT-1", model="gpt-6-luna")

    @pytest.mark.parametrize("status", ["pending", "error"])
    def test_pliego_sin_publicar_no_se_intenta_y_se_dice(self, status):
        """PLACSP anuncia el pliego antes de servirlo: da 500 hasta el ``DOC_CD``."""
        documento_id = _pliego(
            estado="PUB",
            tipos_anuncio="DOC_CN",
            uri="https://contrataciondelestado.es/FileSystem/servlet/"
            "GetDocumentByIdServlet?cifrado=C&DocumentIdParam=T",
        )
        if status == "error":
            DocumentosRepository().mark_error(documento_id, error_detail="token caducado: 500")

        with (
            patch("scraper.document_fetcher.fetch_and_extract") as fetch_mock,
            pytest.raises(ValueError, match="todavía no ha publicado"),
        ):
            extract_fact_sheet_on_demand("FACT-1", model="gpt-6-luna")

        assert fetch_mock.call_count == 0
        assert DocumentosRepository().list_by_licitacion("FACT-1")[0]["status"] == status


def _guardar_ficha(
    licitacion_id: str,
    status: str = "extracted",
    *,
    version: str = "tender-facts-v2",
    facts: dict[str, Any] | None = None,
    error: str | None = None,
) -> None:
    TenderFactSheetsRepository().upsert(
        licitacion_id=licitacion_id,
        status=status,
        extraction_version=version,
        model="gpt-6-luna",
        facts=None if status == "failed" else facts or {},
        field_count=0,
        evidence_count=0,
        error_detail=error,
    )


def _pendientes() -> list[str]:
    return TenderFactSheetsRepository().list_pending_licitaciones(
        extraction_version="tender-facts-v2"
    )


@pytest.mark.usefixtures("tmp_db")
class TestListPendingLicitacionesSelector:
    """La demanda y los reintentos están en ``tests/test_ficha_cobertura_selector.py``."""

    @staticmethod
    def _abierta(licitacion_id: str, **campos: Any) -> int:
        """Una ficha ``failed`` solo vuelve al lote si su licitación sigue abierta."""
        limite = (datetime.now(UTC) + timedelta(days=30)).date().isoformat()
        return _con_pagina(licitacion_id, estado="PUB", fecha_limite=limite, **campos)

    def test_priority_order_is_never_attempted_then_stale_then_failed(self):
        for licitacion_id in ("A-FAILED", "B-STALE", "C-NEVER", "D-VIGENTE"):
            self._abierta(licitacion_id)
        _guardar_ficha("A-FAILED", "failed", version="tender-facts-v1", error="x")
        _guardar_ficha("B-STALE", version="tender-facts-v1")
        _guardar_ficha("D-VIGENTE")
        # Cerrada, la de otra versión también vuelve: solo se excluye la fallida.
        _con_pagina("E-STALE", estado="ADJ")
        _guardar_ficha("E-STALE", version="tender-facts-v1")

        assert _pendientes() == ["C-NEVER", "B-STALE", "A-FAILED", "E-STALE"]

    def test_failed_tier_is_pure_fifo_not_starved_by_tech_priority(self):
        """Un backlog de ``failed`` con tecnología bloqueaba para siempre a las que aún no
        tienen ninguna señal, que son las que este selector existe para descubrir."""
        self._abierta("SIN-TECNOLOGIA")
        self._abierta("CON-TECNOLOGIA", tecnologia="SAP")
        for licitacion_id in ("SIN-TECNOLOGIA", "CON-TECNOLOGIA"):  # falla antes la primera
            _guardar_ficha(licitacion_id, "failed", version="tender-facts-v1", error="boom")

        assert _pendientes() == ["SIN-TECNOLOGIA", "CON-TECNOLOGIA"]

    def test_a_document_withdrawn_after_the_sheet_makes_it_pending_once(self):
        """v194: la ficha hecha con un pliego que la fuente retiró se rehace sin él."""
        retirado = _con_pagina()
        _guardar_ficha("FACT-1")
        # Queda otro documento vigente con páginas: la licitación sigue candidata.
        docs = DocumentosRepository()
        docs.upsert_meta(
            "FACT-1",
            [DocumentoReferencia(tipo="technical", uri="https://example.test/ppt-v2.pdf")],
        )
        _extraido(int(docs.list_pendientes()[0]["id"]), "PPT rectificado")

        def _retirar(cuando: str) -> None:
            with connect() as c:
                c.execute(
                    "UPDATE documentos SET retirado_at = now() + %s::interval WHERE id = %s",
                    (cuando, retirado),
                )

        _retirar("1 minute")
        assert _pendientes() == ["FACT-1"]

        _retirar("-1 minute")
        _guardar_ficha("FACT-1")
        assert _pendientes() == []

    @pytest.mark.parametrize("estado_bueno", ["extracted", "needs_review"])
    def test_failed_never_overwrites_a_good_sheet(self, estado_bueno):
        """La ficha es dato compartido entre organizaciones."""
        _con_pagina()
        _guardar_ficha("FACT-1", estado_bueno, facts={"lots": []})

        _guardar_ficha("FACT-1", "failed", error="presupuesto agotado")

        ficha = TenderFactSheetsRepository().get("FACT-1")
        assert ficha is not None
        assert (ficha["status"], ficha["facts"]) == (estado_bueno, {"lots": []})
        assert ficha["error_detail"] is None

        _guardar_ficha("FACT-1", facts={"lots": [1]})
        assert TenderFactSheetsRepository().get("FACT-1")["facts"] == {"lots": [1]}


class TestIngestLlmTechnologies:
    def test_normalizes_to_tech_labels_persists_signal_and_merges(self, tmp_db):
        cita = "migración e implantación de SAP S/4HANA"
        documento_id = _con_pagina(texto=f"El proyecto consiste en la {cita}.")

        record = _extraer(technologies=[_hecho(documento_id, cita, name="SAP S/4HANA")])

        assert record.status == "extracted"
        assert record.facts is not None
        (mencion,) = record.facts.technologies
        assert (mencion.name, mencion.evidence[0].quote) == ("SAP S/4HANA", cita)
        assert ingest_llm_technologies(record) == 1
        rows = TecnologiaPliegoRepository().list_for_licitacion("FACT-1")
        assert [(r["tecnologia"], r["method"]) for r in rows] == [("SAP", "llm")]
        with connect() as c:
            assert c.execute("SELECT ml_tecnologias FROM licitaciones").fetchone()[0] == "SAP"

    def test_unmapped_name_is_skipped_without_raising(self, tmp_db):
        cita = "plataforma propietaria llamada Zzyzx"
        documento_id = _con_pagina(texto=f"El proyecto usa una {cita}.")

        record = _extraer(technologies=[_hecho(documento_id, cita, name="Zzyzx")])

        assert record.field_count == 1
        assert ingest_llm_technologies(record) == 0

    @pytest.mark.parametrize(
        ("cita", "etiquetas"),
        [
            ("Memoria técnica: hasta 40 puntos", []),
            ("la migración a S/4 HANA de SAP", ["SAP"]),
            ("soporte del entorno S/4HANA", ["SAP"]),
        ],
    )
    def test_solo_etiqueta_la_tecnologia_que_nombra_su_cita(self, tmp_db, cita, etiquetas):
        documento_id = _con_pagina(texto=f"Objeto del contrato: {cita}.")

        record = _extraer(technologies=[_hecho(documento_id, cita, name="SAP S/4HANA")])

        assert ingest_llm_technologies(record) == len(etiquetas)
        rows = TecnologiaPliegoRepository().list_for_licitacion("FACT-1")
        assert [r["tecnologia"] for r in rows] == etiquetas

    def test_record_without_facts_is_a_noop(self):
        record = TenderFactSheetRecord(
            licitacion_id="X",
            status="pending",
            extraction_version="tender-facts-v2",
            model=None,
            facts=None,
            updated_at="2026-08-04T00:00:00+00:00",
        )
        assert ingest_llm_technologies(record) == 0


class TestFactsSummaryText:
    EV = EvidenceRef(documento_id=1, page_number=2, quote="cita")

    def test_renders_families_and_attributes(self):
        text = facts_summary_text(
            TenderFactSheet(
                lots=[
                    LotFact(
                        description="Lote de implantación",
                        confidence=0.9,
                        evidence=[self.EV],
                        lot_number="1",
                        name="Implantación",
                        amount_eur=120000.0,
                    )
                ],
                award_criteria=[
                    WeightedCriterion(
                        description="Oferta económica",
                        confidence=0.8,
                        evidence=[self.EV],
                        name="Precio",
                        weight_pct=60.0,
                        criterion_type="price",
                    )
                ],
            )
        )

        for esperado in ("Lotes:", "Criterios de adjudicación:", "Precio", "peso 60.0%"):
            assert esperado in text
        assert "120000.0 EUR" in text
        # Familias vacías no aparecen (no meter ruido en el contexto).
        assert "Garantías" not in text
        assert facts_summary_text(TenderFactSheet()) == ""

    def test_respects_max_chars(self):
        requisito = FactItem(description="requisito " * 50, confidence=0.5, evidence=[self.EV])
        facts = TenderFactSheet(technical_solvency=[requisito] * 20)
        assert len(facts_summary_text(facts, max_chars=500)) <= 500


class TestBackgroundExtraction:
    """``run_background_extraction`` nunca lanza: reventaría el BackgroundTask."""

    def test_never_raises_even_if_failed_upsert_fails(self):
        with (
            patch.object(fs, "extract_fact_sheet_on_demand", side_effect=ValueError("sin páginas")),
            patch.object(fs, "TenderFactSheetsRepository") as repo,
        ):
            repo.return_value.upsert.side_effect = RuntimeError("FK violada")
            fs.run_background_extraction("EXP-BG", model="gpt-6-luna")

        repo.return_value.upsert.assert_called_once()

    def test_swallows_unexpected_errors(self):
        caido = RuntimeError("proveedor caído")
        with patch.object(fs, "extract_fact_sheet_on_demand", side_effect=caido):
            assert fs.run_background_extraction("EXP-BG", model="gpt-6-luna") is True

    def test_no_pisa_el_failed_de_una_ficha_invalida(self):
        """``extract_fact_sheet`` ya guardó el detalle, y ``ValidationError`` hereda de
        ``ValueError``: por esa rama se guardaría otro ``failed`` encima."""
        with pytest.raises(ValidationError) as invalida:
            TenderFactSheet.model_validate("no es una ficha")
        with (
            patch.object(fs, "extract_fact_sheet_on_demand", side_effect=invalida.value),
            patch.object(fs, "TenderFactSheetsRepository") as repo,
        ):
            assert fs.run_background_extraction("EXP-BG", model="gpt-6-luna") is True

        repo.return_value.upsert.assert_not_called()

    @pytest.mark.parametrize("fallo", [None, RuntimeError("BD caída")])
    def test_vuelca_las_tecnologias_sin_depender_de_ellas(self, fallo):
        ficha = MagicMock()
        with (
            patch.object(fs, "extract_fact_sheet_on_demand", return_value=ficha),
            patch("services.tech_signal.ingest_llm_technologies", side_effect=fallo) as ingest,
        ):
            assert fs.run_background_extraction("EXP-BG", model="gpt-6-luna") is True

        ingest.assert_called_once_with(ficha)
