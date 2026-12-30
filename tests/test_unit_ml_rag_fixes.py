"""Tests unitarios de los fixes de ML y RAG (sin BD ni red)."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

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
from services.ml.features import CATEGORICAL_COLUMNS, FEATURE_COLUMNS, FilaDataset
from services.ml.promotion import _motivos_regresion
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

# ---------------------------------------------------------------------------
# Propagación de LLMBudgetExceeded en RAG
# ---------------------------------------------------------------------------


def test_extraer_documentos_propaga_budget_exceeded(monkeypatch: pytest.MonkeyPatch) -> None:
    """El agotamiento de presupuesto no se traga como fail-open en la pasada de documentos."""
    pages: list[dict[str, Any]] = [
        {
            "documento_id": 1,
            "page_number": 1,
            "tipo": "legal",
            "filename": "pcap.pdf",
            "texto": "El Sobre nº 1 contendrá el DEUC y la declaración responsable.",
        }
    ]

    def _boom(*_args: object, **_kwargs: object) -> str:
        raise LLMBudgetExceeded("daily", 5.0, 5.0)

    monkeypatch.setattr("services.rag.fact_sheet._llamar_modelo", _boom)

    with pytest.raises(LLMBudgetExceeded):
        _extraer_documentos(pages, licitacion_id="EXP-1", model="test-model")


def test_generar_guion_propaga_budget_exceeded(monkeypatch: pytest.MonkeyPatch) -> None:
    """``generar_guion`` propaga ``LLMBudgetExceeded`` en lugar de devolver un error genérico."""
    ficha = TenderFactSheet(
        award_criteria=[
            WeightedCriterion(
                name="Arquitectura técnica",
                description="Calidad de la propuesta técnica.",
                weight_pct=40.0,
                criterion_type="judgement",
                confidence=0.9,
                evidence=[
                    EvidenceRef(
                        documento_id=1,
                        page_number=1,
                        quote="Calidad de la propuesta técnica",
                    )
                ],
            )
        ]
    )
    record = SimpleNamespace(facts=ficha)
    paginas = [
        {
            "documento_id": 1,
            "page_number": 1,
            "tipo": "legal",
            "filename": "pcap.pdf",
            "texto": "Calidad de la propuesta técnica valorada hasta 40 puntos.",
        }
    ]

    monkeypatch.setattr("services.rag.fact_sheet.get_fact_sheet", lambda _id: record)
    monkeypatch.setattr("services.dedupe.expediente_del_pliego", lambda lic_id: lic_id)
    monkeypatch.setattr(
        "db.repositories.documentos.DocumentosRepository.list_pages_by_licitacion",
        lambda _self, _id: paginas,
    )
    monkeypatch.setattr("services.rag.guion_oferta._leer_cache", lambda _id, _firma: None)

    def _boom(*_args: object, **_kwargs: object) -> Any:
        raise LLMBudgetExceeded("daily", 5.0, 5.0, scope="user")

    monkeypatch.setattr("llm.client.stream_llm_response", _boom)

    with pytest.raises(LLMBudgetExceeded):
        generar_guion("EXP-1")


# ---------------------------------------------------------------------------
# Verificación literal de citas y firma de caché en guion_oferta
# ---------------------------------------------------------------------------


def test_marcar_sin_base_verifica_cita_literal_en_texto_de_pagina() -> None:
    """Una cita inventada en una página existente se descarta; una literal se acepta."""
    paginas_validas = {(10, 3)}
    textos_pagina = {
        (10, 3): (
            "La oferta técnica detallará el plan de migración a SAP S/4HANA "
            "en un plazo máximo de seis meses."
        )
    }
    guion = GuionOferta(
        licitacion_id="EXP-2",
        criterios=[
            GuionCriterio(
                criterio="Metodología",
                peso_pct=30.0,
                puntos=[
                    PuntoGuion(
                        texto="Detallar el plan de migración.",
                        evidencia=[
                            EvidenceRef(
                                documento_id=10,
                                page_number=3,
                                quote="plan de migración a SAP S/4HANA en un plazo máximo de seis meses",
                            )
                        ],
                    ),
                    PuntoGuion(
                        texto="Incluir certificación inventada.",
                        evidencia=[
                            EvidenceRef(
                                documento_id=10,
                                page_number=3,
                                quote="certificación cuántica obligatoria en órbita lunar",
                            )
                        ],
                    ),
                ],
            )
        ],
    )

    verificado = marcar_sin_base(guion, paginas_validas, textos_pagina=textos_pagina)

    punto_real, punto_inventado = verificado.criterios[0].puntos
    assert punto_real.sin_base is False
    assert len(punto_real.evidencia) == 1
    assert punto_inventado.sin_base is True
    assert punto_inventado.evidencia == []
    # Inmutabilidad: el guion original conserva su evidencia sin tocar.
    assert len(guion.criterios[0].puntos[1].evidencia) == 1


def test_firma_de_varia_con_model_y_max_criterios() -> None:
    ficha = TenderFactSheet()
    docs = [{"id": 1, "page_number": 1}]

    base = firma_de(ficha, docs, model="modelo-a", max_criterios=12)
    misma = firma_de(ficha, docs, model="modelo-a", max_criterios=12)
    otro_modelo = firma_de(ficha, docs, model="modelo-b", max_criterios=12)
    otro_limite = firma_de(ficha, docs, model="modelo-a", max_criterios=6)

    assert base == misma
    assert base != otro_modelo
    assert base != otro_limite
    assert otro_modelo != otro_limite


# ---------------------------------------------------------------------------
# Gate de regresión en services/ml/promotion.py
# ---------------------------------------------------------------------------


def test_motivos_regresion_trata_brier_cero_como_cero() -> None:
    """``brier=0.0`` es calibración perfecta y no debe caer al default ``1.0``."""
    previas = {"f1": 0.85, "pr_auc": 0.90, "brier": 0.10}

    assert _motivos_regresion({"f1": 0.85, "pr_auc": 0.90, "brier": 0.0}, previas) == []

    motivos_none = _motivos_regresion({"f1": 0.85, "pr_auc": 0.90, "brier": None}, previas)
    assert any("brier 1.0000" in motivo for motivo in motivos_none)


# ---------------------------------------------------------------------------
# Paridad train/serve de preparación de texto en tech_classifier / pipeline
# ---------------------------------------------------------------------------


def test_paridad_train_serve_texto_largo_tecnologias() -> None:
    """Train, ``predict_one`` y ``predict_batch`` preparan exactamente el mismo texto (>1000 chars)."""
    titulo = "Servicio de evolución tecnológica " + ("A" * 600)
    descripcion = ("B" * 800) + " MARCADOR_TRAS_MIL_CHARS"
    assert len(f"{titulo} {descripcion}") > _TECH_TEXT_MAX_CHARS

    df = pd.DataFrame(
        [
            {
                "titulo": titulo,
                "descripcion": descripcion,
                "cpv": "72000000",
                "importe": 150_000.0,
                "tecnologia": "SAP",
            }
        ]
    )
    train_texts, _, _ = _build_multilabel_dataset(df, ["SAP"])
    assert len(train_texts) == 1
    assert "MARCADOR_TRAS_MIL_CHARS" not in train_texts[0]
    assert "CPV_TI" in train_texts[0]
    assert len(preparar_texto_tecnologia(f"{titulo} {descripcion}")) == _TECH_TEXT_MAX_CHARS

    vistos: list[str] = []

    class _FakePipe:
        def predict_proba(self, xs: list[str]) -> np.ndarray[Any, Any]:
            vistos.extend(xs)
            return np.array([[0.2, 0.8] for _ in xs], dtype=np.float64)

    clf = TechnologyClassifier()
    clf.labels = ["SAP"]
    clf._tier = {"SAP": "ml_ready"}
    clf._thresholds = {"SAP": 0.5}
    clf._models = {"SAP": _FakePipe()}
    clf._trained = True

    texto_combinado = f"{titulo} {descripcion}"
    clf.predict_one(texto_combinado, cpv="72000000", importe=150_000.0)
    clf.predict_batch([{"text": texto_combinado, "cpv": "72000000", "importe": 150_000.0}])

    assert vistos == [train_texts[0], train_texts[0]]


# ---------------------------------------------------------------------------
# Presupuesto de caracteres en llm/prompts.py
# ---------------------------------------------------------------------------


def test_doc_block_y_build_context_block_se_detienen_en_el_presupuesto() -> None:
    """Los chunks posteriores al presupuesto ni siquiera se consumen."""
    consumidos_doc = 0

    def _chunks_doc() -> Any:
        nonlocal consumidos_doc
        for idx in range(1, 50):
            consumidos_doc += 1
            yield {
                "documento_id": 1,
                "page_number": idx,
                "tipo": "legal",
                "filename": "pcap.pdf",
                "texto": f"BLOQUE_{idx}_" + ("X" * 120),
            }

    doc = {
        "id_externo": "EXP-BUDGET",
        "titulo": "Contrato de servicios",
        "descripcion": "Descripción breve.",
        "chunks": _chunks_doc(),
    }
    bloque = _doc_block(doc, [], max_chars=260)
    assert consumidos_doc < 5
    assert "BLOQUE_10_" not in bloque

    consumidos_ctx = 0

    def _chunks_ctx() -> Any:
        nonlocal consumidos_ctx
        for idx in range(1, 50):
            consumidos_ctx += 1
            yield {
                "documento_id": 2,
                "page_number": idx,
                "tipo": "technical",
                "filename": "ppt.pdf",
                "texto": f"CHUNK_{idx}_" + ("Y" * 120),
            }

    docs = [
        {
            "id_externo": "EXP-1",
            "titulo": "Primero",
            "descripcion": "Desc 1",
            "chunks": _chunks_ctx(),
        },
        {
            "id_externo": "EXP-2",
            "titulo": "Segundo que no entra",
            "descripcion": "Desc 2",
        },
    ]
    ctx = build_context_block(docs, [], max_chars=240)
    assert ctx.endswith(_TRUNCATION_MARK)
    assert len(ctx.removesuffix(_TRUNCATION_MARK)) <= 240
    assert consumidos_ctx < 5
    assert "EXP-2" not in ctx


# ---------------------------------------------------------------------------
# Precomputo de folds en baja_model._buscar_hiper y streaming en classifier_training
# ---------------------------------------------------------------------------


def _fila_sintetica(i: int) -> FilaDataset:
    features: dict[str, object] = {
        col: f"c{i % 3}" if col in CATEGORICAL_COLUMNS else float((i % 5) + 1)
        for col in FEATURE_COLUMNS
    }
    return FilaDataset(
        licitacion_id=f"L-{i}",
        fecha=f"2025-{(i % 12) + 1:02d}-15",
        features=features,
        baja=0.10 + (i % 4) * 0.02,
    )


def test_buscar_hiper_codifica_cada_fold_una_sola_vez(monkeypatch: pytest.MonkeyPatch) -> None:
    """``_buscar_hiper`` precalcula matrices y pesos por fold fuera del bucle de combos."""
    folds = [
        ([_fila_sintetica(i) for i in range(6)], [_fila_sintetica(i) for i in range(6, 9)]),
        ([_fila_sintetica(i) for i in range(8)], [_fila_sintetica(i) for i in range(8, 11)]),
    ]
    cat_mask = [col in CATEGORICAL_COLUMNS for col in FEATURE_COLUMNS]

    codificar_orig = baja_model_mod._codificar
    pesos_orig = baja_model_mod._pesos_recencia
    n_codificar = 0
    n_pesos = 0

    def _codificar_contado(
        filas: list[FilaDataset], categorias: dict[str, dict[str, int]] | None = None
    ) -> Any:
        nonlocal n_codificar
        n_codificar += 1
        return codificar_orig(filas, categorias)

    def _pesos_contados(filas: list[FilaDataset], halflife: float) -> Any:
        nonlocal n_pesos
        n_pesos += 1
        return pesos_orig(filas, halflife)

    class _DummyEst:
        def predict(self, X: Any) -> np.ndarray[Any, Any]:
            return np.full(len(X), 0.12, dtype=np.float64)

    monkeypatch.setattr(baja_model_mod, "_codificar", _codificar_contado)
    monkeypatch.setattr(baja_model_mod, "_pesos_recencia", _pesos_contados)
    monkeypatch.setattr(baja_model_mod, "_fit_quantil", lambda *_a, **_kw: _DummyEst())

    _mejor, n_explorados = baja_model_mod._buscar_hiper(folds, cat_mask, n_combos=4, halflife=18.0)

    assert n_explorados == 5
    # 2 llamadas por fold (train + valid), independiente de las 5 combinaciones.
    assert n_codificar == 2 * len(folds)
    assert n_pesos == len(folds)


def test_precompute_ml_tecnologias_consume_iter_por_lotes(monkeypatch: pytest.MonkeyPatch) -> None:
    """``precompute_ml_tecnologias`` lee lotes desde ``iter_filas_pendientes_ml_tecnologias``."""
    from services.ml.classifier_training import precompute_ml_tecnologias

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
    iter_calls: list[dict[str, object]] = []
    batch_sizes: list[int] = []
    guardar_calls: list[dict[str, object]] = []

    def _fake_iter(
        *, force: bool = False, licitacion_ids: list[str] | None = None, batch_size: int = 500
    ) -> Any:
        iter_calls.append(
            {"force": force, "licitacion_ids": licitacion_ids, "batch_size": batch_size}
        )
        yield from filas

    class _FakeClf:
        def predict_batch(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
            batch_sizes.append(len(items))
            return [
                {
                    "predicted": ["SAP"],
                    "max_proba": 0.9,
                    "principal": "SAP",
                    "scores": {"SAP": 0.9},
                    "thresholds": {"SAP": 0.5},
                }
                for _ in items
            ]

    monkeypatch.setattr(
        "services.ml.tech_classifier.TechnologyClassifier.resolve_artifact",
        classmethod(lambda _cls: Path("fake_tech.pkl")),
    )
    monkeypatch.setattr(
        "services.ml.tech_classifier.TechnologyClassifier.load",
        classmethod(lambda _cls, _path=None: _FakeClf()),
    )
    monkeypatch.setattr(
        "db.repositories.ml_dataset.iter_filas_pendientes_ml_tecnologias", _fake_iter
    )
    monkeypatch.setattr(
        "db.repositories.ml_dataset.guardar_scores_tecnologia",
        lambda **kwargs: guardar_calls.append(kwargs),
    )
    monkeypatch.setattr(
        "db.repositories.tecnologia_pliego.TecnologiaPliegoRepository.respuestas_llm_vigentes",
        lambda _self, _ids: {},
    )
    monkeypatch.setattr("services.sap_sin_mencion.sin_mencion", lambda _ids: [])

    res = precompute_ml_tecnologias(batch_size=2, force=False)

    assert res == {"updated": 3, "scores_inserted": 3, "skipped_no_model": False}
    assert iter_calls == [{"force": False, "licitacion_ids": None, "batch_size": 2}]
    assert batch_sizes == [2, 1]
    assert len(guardar_calls) == 2
