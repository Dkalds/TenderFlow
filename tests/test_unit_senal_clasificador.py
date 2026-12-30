"""D55: sin versión activa que haya pasado el gate, ``ml_proba`` no es señal.

No ordena ni puntúa el Radar, y ningún contrato ni la cola de etiquetado la enseñan. La
definición de «validada» vive en ``services/ml/senal_clasificador.py``.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

import api.routes.feedback as rutas
from api.app import app
from services.analytics._scoring_core import _puntuar, _ScoringContext
from services.analytics.scoring_signals import CompetenciaStats, MargenStats
from services.ml import senal_clasificador as senal
from services.ml.senal_clasificador import EstadoSenal
from tests.usuarios import autenticado_como

_RAIZ = Path(__file__).resolve().parents[1]

# ── La regla: qué cuenta como versión validada ──────────────────────────────


def _activa(**metricas: Any) -> dict[str, Any]:
    return {"return_value": {"version": 3, "metrics": metricas}}


@pytest.mark.parametrize(
    ("registro", "esperado"),
    [
        (_activa(promocionable=True), EstadoSenal(validada=True, version=3)),
        # Activadas a mano: la que suspendió el gate y la que nunca lo pasó.
        (_activa(promocionable=False), EstadoSenal(False, senal.MOTIVO_NO_PASA_EL_GATE, 3)),
        (_activa(), EstadoSenal(False, senal.MOTIVO_NO_PASA_EL_GATE, 3)),
        ({"return_value": None}, EstadoSenal(False, senal.MOTIVO_SIN_VERSION_ACTIVA)),
        (
            {"side_effect": RuntimeError("sin conexión")},
            EstadoSenal(False, senal.MOTIVO_REGISTRY_ILEGIBLE),
        ),
    ],
    ids=["paso el gate", "lo suspendio", "sin gate", "sin version activa", "ilegible"],
)
def test_solo_valida_la_version_activa_que_paso_el_gate(
    registro: dict[str, Any], esperado: EstadoSenal
) -> None:
    with patch("db.model_registry.get_active", **registro) as get_active:
        assert senal.estado_senal() == esperado
    get_active.assert_called_once_with("nivel1")


# ── El Radar: la probabilidad no ordena ni puntúa ───────────────────────────


def test_ningun_modulo_del_radar_lee_ml_proba() -> None:
    """La ruta, el scoring y sus señales, la proyección SQL y los predicados de universo.

    Como palabra: ``ml_proba_max`` es del clasificador multi-etiqueta (ADR-026).
    """
    modulos = [
        _RAIZ / "api/routes/radar.py",
        *(_RAIZ / "api/routes").glob("*analytics*.py"),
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

    def candidatos(_limit: int, *, con_modelo: bool) -> list[dict[str, Any]]:
        assert con_modelo is rutas._senal_clasificador().validada
        return [_CANDIDATO_DESACUERDO]

    monkeypatch.setattr("db.repositories.revision_ti.candidatos_desacuerdo", candidatos)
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


def test_sin_version_activa_la_cola_por_incertidumbre_es_la_aleatoria(
    cola: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Una probabilidad sin validar tampoco ordena lo que se etiqueta."""
    filas = [{"id_externo": i, "titulo": i, "ml_proba": p} for i, p in (("A", 0.9), ("B", 0.55))]
    repo = MagicMock()
    repo.get_unlabelled_random.return_value = filas
    monkeypatch.setattr(rutas, "_lic_repo", repo)

    cuerpo = cola.get("/api/v1/feedback/queue?strategy=uncertainty&limit=5").json()

    assert cuerpo["strategy"] == "random"
    tarjetas = [(i["id_externo"], i["sin_confianza"], i["confidence"]) for i in cuerpo["items"]]
    assert tarjetas == [("A", True, 0.5), ("B", True, 0.5)]
    assert cuerpo["senal_clasificador"]["validada"] is False
