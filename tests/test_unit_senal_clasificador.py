"""D55: sin versión activa que haya pasado el gate, ``ml_proba`` no es señal.

No ordena ni puntúa el Radar, y ningún contrato ni la cola de etiquetado la enseñan. La
definición de «validada» vive en ``services/ml/senal_clasificador.py``.
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from api.app import app
from api.routes.licitaciones import analitica
from services.analytics.scoring import _puntuar, _ScoringContext
from services.analytics.scoring_signals import CompetenciaStats, MargenStats
from services.ml import senal_clasificador as senal
from services.ml.senal_clasificador import EstadoSenal, evaluar_version_activa
from tests.usuarios import autenticado_como

_RAIZ = Path(__file__).resolve().parents[1]
_SHA = "a" * 64

_METRICAS_QUE_PASAN: dict[str, Any] = {
    "metrics_reliable": True,
    "split_strategy": "temporal",
    "golden_holdout_n": 80,
    "golden_holdout_n_positive": 30,
    "golden_holdout_n_negative": 50,
    "golden_holdout_threshold": 0.5,
    "golden_holdout_accuracy": 0.9,
    "golden_holdout_precision": 0.9,
    "golden_holdout_recall": 0.8,
    "golden_holdout_f1": 0.85,
    "golden_holdout_fbeta": 0.85,
    "golden_holdout_beta": 1.0,
    "golden_holdout_recall_no_keyword": 0.4,
    "golden_holdout_n_no_keyword_positive": 10,
    "golden_holdout_n_no_keyword_caught": 4,
}

# ── La regla: qué cuenta como versión validada ──────────────────────────────


def _evaluar(path: str = f"/runner/sap_classifier-{_SHA[:12]}.pkl", **metricas: Any) -> EstadoSenal:
    return evaluar_version_activa(
        {
            "version": 3,
            "path": path,
            "sha256": _SHA,
            "metrics": {**_METRICAS_QUE_PASAN, **metricas},
        }
    )


def test_una_version_publicada_por_el_gate_y_que_lo_pasa_esta_validada() -> None:
    assert _evaluar() == EstadoSenal(validada=True, version=3)


@pytest.mark.parametrize(
    "path",
    [
        "data/models/sap_classifier.pkl",  # anterior al nombre por contenido
        "/runner/data/models/sap_classifier_v1.pkl",  # candidato rechazado
        "/runner/data/models/sap_classifier-ffffffffffff.pkl",  # de otro contenido
    ],
)
def test_activar_a_mano_un_artefacto_que_el_gate_no_publico_no_la_valida(path: str) -> None:
    estado = _evaluar(path)
    assert (estado.validada, estado.motivo) == (False, senal.MOTIVO_ARTEFACTO_SIN_GATE)


@pytest.mark.parametrize(
    ("cambio", "en_el_detalle"),
    [
        ({"golden_holdout_n": 27}, "27"),  # por debajo del holdout mínimo
        ({"golden_holdout_n": None}, ""),
        ({"metrics_reliable": False}, ""),
        ({"split_strategy": "random"}, ""),
        ({"golden_holdout_recall_no_keyword": 0.0}, ""),
        ({"golden_holdout_n_no_keyword_positive": 0}, ""),
    ],
)
def test_unas_metricas_que_no_pasan_el_gate_no_validan(
    cambio: dict[str, Any], en_el_detalle: str
) -> None:
    estado = _evaluar(**cambio)
    assert (estado.validada, estado.motivo) == (False, senal.MOTIVO_NO_PASA_EL_GATE)
    assert any(en_el_detalle in motivo for motivo in estado.detalle)


@pytest.mark.parametrize(
    ("registro", "motivo"),
    [
        ({"return_value": None}, senal.MOTIVO_SIN_VERSION_ACTIVA),
        ({"side_effect": RuntimeError("sin conexión")}, senal.MOTIVO_REGISTRY_ILEGIBLE),
    ],
    ids=["sin version activa", "ilegible"],
)
def test_sin_version_legible_en_el_registro_no_hay_senal(
    registro: dict[str, Any], motivo: str
) -> None:
    with patch("db.model_registry.get_active", **registro) as get_active:
        assert senal.estado_senal_sap() == EstadoSenal(validada=False, motivo=motivo)
    get_active.assert_called_once_with("sap_classifier")


# ── El Radar: la probabilidad no ordena ni puntúa ───────────────────────────


def test_ningun_modulo_del_radar_lee_ml_proba() -> None:
    """La ruta, el scoring y sus señales, la proyección SQL y los predicados de universo.

    Como palabra: ``ml_proba_max`` es del clasificador multi-etiqueta (ADR-026).
    """
    modulos = [
        *map(_RAIZ.joinpath, ("api/routes/radar.py", "api/routes/analytics.py")),
        _RAIZ / "db/sql_fragments.py",
        *(_RAIZ / "db/repositories/aggregates").glob("*.py"),
        *(_RAIZ / "services/analytics").glob("*.py"),
    ]
    lectores = [
        str(m) for m in modulos if m.exists() and re.search(r"\bml_proba\b", m.read_text("utf-8"))
    ]
    assert lectores == []


def test_cambiar_ml_proba_no_mueve_el_score_ni_el_orden() -> None:
    ahora = pd.Timestamp("2026-10-26T10:00:00Z")
    base = pd.DataFrame(
        {
            "id_externo": ["A", "B", "C"],
            "titulo": ["Soporte SAP", "Licencias", "Mantenimiento ERP"],
            "cpv": ["72267000", "48000000", "72000000"],
            "importe": [50_000.0, 200_000.0, 900_000.0],
            "organo_contratacion": ["Ayto. A", "Ayto. B", "Ayto. C"],
            "fecha_limite_dt": [ahora + pd.Timedelta(days=d) for d in (5, 20, 40)],
        }
    )
    ctx = _ScoringContext(
        imp_p10=10_000.0,
        imp_p90=1_000_000.0,
        weights={
            "importe": 20,
            "plazo": 15,
            "competencia": 20,
            "margen": 20,
            "afinidad": 15,
            "senal_tecnica": 10,
        },
        keywords=[],
        affinity_scores={"A": 0.2, "B": 0.5},
        affinity_method="keyword_cpv_fallback",
        competencia_stats=CompetenciaStats(media_global=3.0, status="ok"),
        margen_stats=MargenStats(baja_media_global=0.15, status="ok"),
        tech_signal={"A": 0.4, "C": 0.9},
        now=ahora,
    )

    sin_columna = _puntuar(base, ctx)
    for sesgo in ([0.99, 0.01, 0.01], [0.01, 0.01, 0.99]):
        otra = _puntuar(base.assign(ml_proba=sesgo), ctx)
        assert (otra.ids, otra.bandas) == (sin_columna.ids, sin_columna.bandas)
        np.testing.assert_array_equal(otra.score, sin_columna.score)


# ── Ninguna pantalla la enseña ──────────────────────────────────────────────


def test_ningun_contrato_de_la_api_expone_ml_proba() -> None:
    """La web solo ve lo que el OpenAPI describe (invariante 8)."""
    esquemas = app.openapi()["components"]["schemas"]
    assert [n for n, e in esquemas.items() if "ml_proba" in (e.get("properties") or {})] == []


_CANDIDATO_DESACUERDO: dict[str, Any] = {
    "id_externo": "EXP-9",
    "titulo": "Manteniment del gestor documental",
    "descripcion": "",
    "cpv": "72267000-4",
    "importe": 1000.0,
    "organo_contratacion": "Ajuntament",
    "ccaa": "Cataluña",
    "fecha_publicacion": "2026-09-20",
    "url": None,
    "tecnologia": None,
    "ml_tecnologias": None,
    "ml_proba_max": None,
    "ml_tech_principal": None,
    "ml_proba": 0.97,
    "motivo": "llm_si_reglas_no",
    "llm_es_ti": True,
    "llm_confianza_es_ti": 0.7,
    "llm_familias": [],
    "llm_sin_evidencia": False,
}


@pytest.fixture
def cola(monkeypatch: pytest.MonkeyPatch) -> Iterator[TestClient]:
    """La cola de etiquetado sin BD y con el registro sin versión activa."""
    monkeypatch.setattr(
        "db.repositories.revision_ti.candidatos_desacuerdo", lambda limit: [_CANDIDATO_DESACUERDO]
    )
    monkeypatch.setattr("api.routes.feedback._cargar_tech_classifier", lambda: None)
    monkeypatch.setattr(
        "api.routes.feedback._senal_clasificador", lambda: senal.NO_VALIDADA_SIN_VERSION
    )
    with autenticado_como({"user_id": 1, "is_admin": True}):
        yield TestClient(app)


@pytest.mark.parametrize(
    ("estado", "confianza", "declarado"),
    [
        (senal.NO_VALIDADA_SIN_VERSION, 0.5, (False, "sin_version_activa", None)),
        (EstadoSenal(validada=True, version=3), 0.97, (True, None, 3)),
    ],
    ids=["sin version activa", "validada"],
)
def test_la_cola_por_desacuerdo_solo_ensena_una_confianza_validada(
    cola: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    estado: EstadoSenal,
    confianza: float,
    declarado: tuple[bool, str | None, int | None],
) -> None:
    monkeypatch.setattr("api.routes.feedback._senal_clasificador", lambda: estado)

    cuerpo = cola.get("/api/v1/feedback/queue?strategy=desacuerdo&limit=5").json()

    (item,) = cuerpo["items"]
    assert item["sin_confianza"] is not estado.validada
    assert item["confidence"] == pytest.approx(confianza)
    if item["sin_confianza"]:
        assert item["uncertainty"] == pytest.approx(0.0)
    assert cuerpo["senal_clasificador"] == dict(
        zip(("validada", "motivo", "version"), declarado, strict=True)
    )


def test_sin_version_activa_la_cola_por_incertidumbre_no_ensena_la_confianza(
    cola: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """El modelo sigue eligiendo candidatos (es muestreo), pero ninguna tarjeta lo cita."""
    vacios = {"descripcion": "", "cpv": None, "importe": None}
    repo, clf = MagicMock(), MagicMock()
    repo.get_unlabelled_candidates.return_value = [
        {"id_externo": "A", "titulo": "SAP", **vacios},
        {"id_externo": "B", "titulo": "Otro", **vacios},
    ]
    clf.predict_proba.return_value = np.array([[0.1, 0.9], [0.45, 0.55]])
    monkeypatch.setattr("api.routes.feedback._lic_repo", repo)
    monkeypatch.setattr("api.model_cache.get_classifier", lambda: clf)

    cuerpo = cola.get("/api/v1/feedback/queue?strategy=uncertainty&limit=5").json()

    assert cuerpo["strategy"] == "uncertainty"
    tarjetas = [(i["id_externo"], i["sin_confianza"], i["confidence"]) for i in cuerpo["items"]]
    assert tarjetas == [("B", True, 0.5), ("A", True, 0.5)]
    assert cuerpo["senal_clasificador"]["validada"] is False


def test_explain_declara_que_la_probabilidad_no_es_senal(monkeypatch: pytest.MonkeyPatch) -> None:
    async def run_db(fn: Any, *_args: object, **_kwargs: object) -> Any:
        if fn is analitica.estado_senal_sap:
            return senal.NO_VALIDADA_SIN_VERSION
        return ("Implantación SAP S/4HANA", "Migración", "SAP", "72000000", 250_000.0, "Ayto")

    async def run_ml(fn: Any, *args: Any, **kwargs: Any) -> Any:
        return fn(*args, **kwargs)

    clf = MagicMock()
    clf.explain.return_value = {"prediction": True, "confidence": 0.93, "top_features": []}
    monkeypatch.setattr(analitica, "run_db", run_db)
    monkeypatch.setattr(analitica, "run_ml", run_ml)
    monkeypatch.setattr(analitica, "_get_classifier", lambda: clf)

    resultado = asyncio.run(analitica.explain_licitacion(top_k=5, _ctx={}, id_externo="X-1"))

    assert resultado.senal_clasificador is not None
    assert resultado.senal_clasificador.validada is False
    assert resultado.senal_clasificador.motivo == "sin_version_activa"
    assert resultado.warning == analitica.AVISO_SENAL_NO_VALIDADA
    # Las mismas señales estructurales con las que se puntúa `ml_proba`.
    senales = clf.explain.call_args.kwargs
    assert (senales["cpv"], senales["importe"]) == ("72000000", 250_000.0)
