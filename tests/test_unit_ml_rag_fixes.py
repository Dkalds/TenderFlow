"""RAG y clasificadores: presupuesto del LLM, citas literales, paridad de texto y lotes."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import numpy as np
import pandas as pd
import pytest

from llm.budget import LLMBudgetExceeded
from llm.prompts import _TRUNCATION_MARK, _doc_block, build_context_block
from services.ml import baja_model as baja_model_mod
from services.ml.classifier_pipeline import (
    _TECH_TEXT_MAX_CHARS,
    _build_multilabel_dataset,
    preparar_texto_tecnologia,
)
from services.ml.classifier_training import precompute_ml_tecnologias
from services.ml.features import CATEGORICAL_COLUMNS, FEATURE_COLUMNS
from services.ml.tech_classifier import TechnologyClassifier
from services.rag.fact_sheet import _extraer_documentos
from services.rag.guion_oferta import (
    GuionCriterio,
    GuionOferta,
    PuntoGuion,
    firma_de,
    generar_guion,
    marcar_sin_base,
)
from shared.tender_facts import EvidenceRef, TenderFactSheet, WeightedCriterion
from tests.ml_comun import fila_sintetica

# El agotamiento de presupuesto se propaga: ni fail-open ni error genérico


def _pagina(texto: str) -> dict[str, Any]:
    return {
        "documento_id": 1,
        "page_number": 1,
        "tipo": "legal",
        "filename": "pcap.pdf",
        "texto": texto,
    }


def _cita(quote: str, documento_id: int = 1, page_number: int = 1) -> EvidenceRef:
    return EvidenceRef(documento_id=documento_id, page_number=page_number, quote=quote)


def test_extraer_documentos_propaga_budget_exceeded(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "services.rag.fact_sheet._llamar_modelo",
        MagicMock(side_effect=LLMBudgetExceeded("daily", 5.0, 5.0)),
    )
    paginas = [_pagina("El Sobre nº 1 contendrá el DEUC y la declaración responsable.")]
    with pytest.raises(LLMBudgetExceeded):
        _extraer_documentos(paginas, licitacion_id="EXP-1", model="test-model")


def test_generar_guion_propaga_budget_exceeded(monkeypatch: pytest.MonkeyPatch) -> None:
    ficha = TenderFactSheet(
        award_criteria=[
            WeightedCriterion(
                name="Arquitectura técnica",
                description="Calidad de la propuesta técnica.",
                weight_pct=40.0,
                criterion_type="judgement",
                confidence=0.9,
                evidence=[_cita("Calidad de la propuesta técnica")],
            )
        ]
    )
    paginas = [_pagina("Calidad de la propuesta técnica valorada hasta 40 puntos.")]
    monkeypatch.setattr(
        "services.rag.fact_sheet.get_fact_sheet", lambda _id: SimpleNamespace(facts=ficha)
    )
    monkeypatch.setattr("services.dedupe.expediente_del_pliego", lambda lic_id: lic_id)
    monkeypatch.setattr(
        "db.repositories.documentos.DocumentosRepository.list_pages_by_licitacion",
        lambda _self, _id: paginas,
    )
    monkeypatch.setattr("services.rag.guion_oferta._leer_cache", lambda _id, _firma: None)
    monkeypatch.setattr(
        "llm.client.stream_llm_response",
        MagicMock(side_effect=LLMBudgetExceeded("daily", 5.0, 5.0, scope="user")),
    )
    with pytest.raises(LLMBudgetExceeded):
        generar_guion("EXP-1")


# Guion de oferta: citas y firma de caché


def test_marcar_sin_base_verifica_cita_literal_en_texto_de_pagina() -> None:
    """Una cita inventada en una página existente se descarta; una literal se acepta."""
    literal = "plan de migración a SAP S/4HANA en un plazo máximo de seis meses"
    guion = GuionOferta(
        licitacion_id="EXP-2",
        criterios=[
            GuionCriterio(
                criterio="Metodología",
                peso_pct=30.0,
                puntos=[
                    PuntoGuion(texto="Detallar.", evidencia=[_cita(literal, 10, 3)]),
                    PuntoGuion(
                        texto="Incluir certificación inventada.",
                        evidencia=[_cita("certificación cuántica obligatoria en órbita", 10, 3)],
                    ),
                ],
            )
        ],
    )

    verificado = marcar_sin_base(
        guion, {(10, 3)}, textos_pagina={(10, 3): f"La oferta técnica detallará el {literal}."}
    )

    punto_real, punto_inventado = verificado.criterios[0].puntos
    assert punto_real.sin_base is False
    assert len(punto_real.evidencia) == 1
    assert punto_inventado.sin_base is True
    assert punto_inventado.evidencia == []
    # El guion original conserva su evidencia sin tocar.
    assert len(guion.criterios[0].puntos[1].evidencia) == 1


def test_firma_de_varia_con_model_y_max_criterios() -> None:
    def firma(model: str, max_criterios: int) -> str:
        docs = [{"id": 1, "page_number": 1}]
        return firma_de(TenderFactSheet(), docs, model=model, max_criterios=max_criterios)

    assert firma("modelo-a", 12) == firma("modelo-a", 12)
    assert len({firma("modelo-a", 12), firma("modelo-b", 12), firma("modelo-a", 6)}) == 3


def test_paridad_train_serve_texto_largo_tecnologias() -> None:
    """Train, ``predict_one`` y ``predict_batch`` preparan exactamente el mismo texto."""
    titulo = "Servicio de evolución tecnológica " + ("A" * 600)
    descripcion = ("B" * 800) + " MARCADOR_TRAS_MIL_CHARS"
    texto = f"{titulo} {descripcion}"
    extras = {"cpv": "72000000", "importe": 150_000.0}
    assert len(texto) > _TECH_TEXT_MAX_CHARS
    assert len(preparar_texto_tecnologia(texto)) == _TECH_TEXT_MAX_CHARS

    fila = {"titulo": titulo, "descripcion": descripcion, "tecnologia": "SAP", **extras}
    [de_train], _, _ = _build_multilabel_dataset(pd.DataFrame([fila]), ["SAP"])
    assert "MARCADOR_TRAS_MIL_CHARS" not in de_train
    assert "CPV_TI" in de_train

    pipe = MagicMock()
    pipe.predict_proba.side_effect = lambda xs: np.array([[0.2, 0.8]] * len(xs))
    clf = TechnologyClassifier()
    clf.labels = ["SAP"]
    clf._tier = {"SAP": "ml_ready"}
    clf._thresholds = {"SAP": 0.5}
    clf._models = {"SAP": pipe}
    clf._trained = True

    clf.predict_one(texto, **extras)
    clf.predict_batch([{"text": texto, **extras}])

    assert [list(c.args[0]) for c in pipe.predict_proba.call_args_list] == [[de_train]] * 2


def test_los_bloques_de_contexto_se_detienen_en_el_presupuesto() -> None:
    """Los chunks posteriores al presupuesto ni siquiera se consumen."""
    consumidos: list[int] = []

    def chunks() -> Iterator[dict[str, Any]]:
        consumidos.clear()
        for idx in range(1, 50):
            consumidos.append(idx)
            yield {**_pagina(f"BLOQUE_{idx}_" + "X" * 120), "page_number": idx}

    doc = {"id_externo": "EXP-1", "titulo": "Primero", "descripcion": "Desc 1"}

    bloque = _doc_block({**doc, "chunks": chunks()}, [], max_chars=260)
    assert len(consumidos) < 5
    assert "BLOQUE_10_" not in bloque

    docs = [
        {**doc, "chunks": chunks()},
        {"id_externo": "EXP-2", "titulo": "Segundo que no entra", "descripcion": "Desc 2"},
    ]
    ctx = build_context_block(docs, [], max_chars=240)
    assert ctx.endswith(_TRUNCATION_MARK)
    assert len(ctx.removesuffix(_TRUNCATION_MARK)) <= 240
    assert len(consumidos) < 5
    assert "EXP-2" not in ctx


def test_buscar_hiper_codifica_cada_fold_una_sola_vez(monkeypatch: pytest.MonkeyPatch) -> None:
    """Matrices y pesos se precalculan por fold, fuera del bucle de combinaciones."""
    filas = [
        fila_sintetica(f"L-{i}", f"2025-{i + 1:02d}-15", 0.10 + (i % 4) * 0.02, cpv2=f"c{i % 3}")
        for i in range(11)
    ]
    folds = [(filas[:6], filas[6:9]), (filas[:8], filas[8:11])]
    codificar = MagicMock(wraps=baja_model_mod._codificar)
    pesos = MagicMock(wraps=baja_model_mod._pesos_recencia)
    estimador = SimpleNamespace(predict=lambda X: np.full(len(X), 0.12))
    monkeypatch.setattr(baja_model_mod, "_codificar", codificar)
    monkeypatch.setattr(baja_model_mod, "_pesos_recencia", pesos)
    monkeypatch.setattr(baja_model_mod, "_fit_quantil", lambda *_a, **_kw: estimador)

    cat_mask = [col in CATEGORICAL_COLUMNS for col in FEATURE_COLUMNS]
    _mejor, n_explorados = baja_model_mod._buscar_hiper(folds, cat_mask, n_combos=4, halflife=18.0)

    assert n_explorados == 5
    # Train y valid por fold, sin depender de las 5 combinaciones.
    assert codificar.call_count == 2 * len(folds)
    assert pesos.call_count == len(folds)


def test_precompute_ml_tecnologias_consume_iter_por_lotes(monkeypatch: pytest.MonkeyPatch) -> None:
    filas = [
        {
            "id_externo": f"EXT-{i}",
            "titulo": f"Contrato SAP {i}",
            "descripcion": "Implantación",
            "cpv": "72000000",
            "importe": 100_000.0,
            "tecnologia": "SAP",
        }
        for i in range(1, 4)
    ]
    prediccion = {
        "predicted": ["SAP"],
        "max_proba": 0.9,
        "principal": "SAP",
        "scores": {"SAP": 0.9},
        "thresholds": {"SAP": 0.5},
    }
    clf = MagicMock()
    clf.predict_batch.side_effect = lambda items: [prediccion] * len(items)
    iterar = MagicMock(return_value=iter(filas))
    guardar = MagicMock()
    clase = "services.ml.tech_classifier.TechnologyClassifier"
    monkeypatch.setattr(f"{clase}.resolve_artifact", lambda: Path("fake_tech.pkl"))
    monkeypatch.setattr(f"{clase}.load", lambda _path=None: clf)
    monkeypatch.setattr("db.repositories.ml_dataset.iter_filas_pendientes_ml_tecnologias", iterar)
    monkeypatch.setattr("db.repositories.ml_dataset.guardar_scores_tecnologia", guardar)
    monkeypatch.setattr(
        "db.repositories.tecnologia_pliego.TecnologiaPliegoRepository.respuestas_llm_vigentes",
        lambda _self, _ids: {},
    )
    monkeypatch.setattr("services.sap_sin_mencion.sin_mencion", lambda _ids: [])

    res = precompute_ml_tecnologias(batch_size=2, force=False)

    assert res == {"updated": 3, "scores_inserted": 3, "skipped_no_model": False}
    iterar.assert_called_once_with(force=False, licitacion_ids=None, batch_size=2)
    assert [len(c.args[0]) for c in clf.predict_batch.call_args_list] == [2, 1]
    assert guardar.call_count == 2
