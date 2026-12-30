"""D55: sin versión activa que haya pasado el gate, ``ml_proba`` no es señal.

``ml_proba`` es P(es TI) del modelo ``nivel1`` (ADR-045); hasta que se active
una versión conserva lo que dejó el clasificador SAP. Mientras no haya una
versión validada, esa probabilidad:

- no ordena ni puntúa el Radar (que la proyección del scoring no la lee y que
  cambiarla no mueve ni un punto);
- no aparece en ningún contrato de la API ni en la tarjeta de la cola de
  etiquetado, que lo declara con ``senal_clasificador``.

La definición de «validada» vive en ``services/ml/senal_clasificador.py``.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
import pytest
from fastapi.testclient import TestClient

from services.ml import senal_clasificador as senal
from services.ml.senal_clasificador import EstadoSenal

_RAIZ = Path(__file__).resolve().parents[1]


# ── La regla: qué cuenta como versión validada ──────────────────────────────


@pytest.mark.parametrize(
    ("metricas", "esperado"),
    [
        ({"promocionable": True}, EstadoSenal(validada=True, version=3)),
        # Activadas a mano: la que suspendió el gate y la que nunca lo pasó.
        ({"promocionable": False}, EstadoSenal(False, senal.MOTIVO_NO_PASA_EL_GATE, 3)),
        ({}, EstadoSenal(False, senal.MOTIVO_NO_PASA_EL_GATE, 3)),
    ],
)
def test_solo_valida_la_version_activa_que_paso_el_gate(
    monkeypatch: pytest.MonkeyPatch, metricas: dict[str, Any], esperado: EstadoSenal
) -> None:
    import db.model_registry as registro

    monkeypatch.setattr(registro, "get_active", lambda _n: {"version": 3, "metrics": metricas})

    assert senal.estado_senal() == esperado


def test_un_registro_ilegible_esconde_la_senal(monkeypatch: pytest.MonkeyPatch) -> None:
    import db.model_registry as registro

    def roto(_name: str) -> dict[str, Any] | None:
        raise RuntimeError("sin conexión")

    monkeypatch.setattr(registro, "get_active", roto)

    estado = senal.estado_senal()

    assert estado.validada is False
    assert estado.motivo == senal.MOTIVO_REGISTRY_ILEGIBLE


def test_lee_la_version_activa_del_clasificador_es_ti(monkeypatch: pytest.MonkeyPatch) -> None:
    import db.model_registry as registro

    pedidos: list[str] = []

    def get_active(name: str) -> dict[str, Any] | None:
        pedidos.append(name)
        return None

    monkeypatch.setattr(registro, "get_active", get_active)

    assert senal.estado_senal() == senal.NO_VALIDADA_SIN_VERSION
    assert pedidos == ["nivel1"]


# ── El Radar: la probabilidad no ordena ni puntúa ───────────────────────────

#: Los módulos por los que pasa el Radar: la ruta, el scoring y sus señales,
#: la proyección SQL y los predicados de universo.
_MODULOS_DEL_RADAR = (
    "api/routes/radar.py",
    *sorted(p.relative_to(_RAIZ).as_posix() for p in (_RAIZ / "api/routes").glob("*analytics*.py")),
    *sorted(
        p.relative_to(_RAIZ).as_posix() for p in (_RAIZ / "db/repositories/aggregates").glob("*.py")
    ),
    "db/sql_fragments.py",
    "services/sql_fragments.py",
    *sorted(p.relative_to(_RAIZ).as_posix() for p in (_RAIZ / "services/analytics").glob("*.py")),
)

#: ``ml_proba`` como palabra: no casa con ``ml_proba_max``, que deriva el
#: clasificador multi-etiqueta, el LLM y el pliego (ADR-026), no el binario.
_ML_PROBA = re.compile(r"\bml_proba\b")


def test_ningun_modulo_del_radar_lee_ml_proba() -> None:
    lectores = [
        ruta
        for ruta in _MODULOS_DEL_RADAR
        if (_RAIZ / ruta).exists() and _ML_PROBA.search((_RAIZ / ruta).read_text(encoding="utf-8"))
    ]

    assert lectores == [], (
        "D55: la probabilidad del clasificador no ordena ni puntúa el Radar mientras "
        "no tenga versión activa validada (services/ml/senal_clasificador.py)."
    )


def test_la_proyeccion_del_scoring_no_trae_ml_proba() -> None:
    from db.repositories.aggregates import AggregateRepository

    columnas = {c.strip() for c in AggregateRepository._SCORING_COLS.split(",")}

    assert "ml_proba" not in columnas


def test_cambiar_ml_proba_no_mueve_el_score_ni_el_orden() -> None:
    from services.analytics.scoring import _puntuar, _ScoringContext
    from services.analytics.scoring_signals import CompetenciaStats, MargenStats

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
    sesgada_a = _puntuar(base.assign(ml_proba=[0.99, 0.01, 0.01]), ctx)
    sesgada_c = _puntuar(base.assign(ml_proba=[0.01, 0.01, 0.99]), ctx)

    for otra in (sesgada_a, sesgada_c):
        assert otra.ids == sin_columna.ids
        np.testing.assert_array_equal(otra.score, sin_columna.score)
        assert otra.bandas == sin_columna.bandas


# ── Ninguna pantalla la enseña ──────────────────────────────────────────────


def test_ningun_contrato_de_la_api_expone_ml_proba() -> None:
    """La web solo ve lo que el OpenAPI describe (invariante 8)."""
    from api.app import app

    esquemas = app.openapi()["components"]["schemas"]
    con_ml_proba = sorted(
        nombre
        for nombre, esquema in esquemas.items()
        if "ml_proba" in (esquema.get("properties") or {})
    )

    assert con_ml_proba == []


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
    import api.routes.feedback as rutas
    import db.repositories.revision_ti as revision
    from api.app import app
    from api.routes.dual_auth import require_any_auth

    def candidatos(_limit: int, *, con_modelo: bool) -> list[dict[str, Any]]:
        assert con_modelo is rutas._senal_clasificador().validada
        return [dict(_CANDIDATO_DESACUERDO)]

    monkeypatch.setattr(revision, "candidatos_desacuerdo", candidatos)
    monkeypatch.setattr(rutas, "_cargar_tech_classifier", lambda: None)
    monkeypatch.setattr(rutas, "_senal_clasificador", lambda: senal.NO_VALIDADA_SIN_VERSION)
    app.dependency_overrides[require_any_auth] = lambda: {"user_id": 1, "is_admin": True}
    try:
        yield TestClient(app, raise_server_exceptions=True)
    finally:
        app.dependency_overrides.clear()


def test_sin_version_activa_la_cola_por_desacuerdo_no_ensena_la_confianza(
    cola: TestClient,
) -> None:
    cuerpo = cola.get("/api/v1/feedback/queue?strategy=desacuerdo&limit=5").json()

    item = cuerpo["items"][0]
    assert item["sin_confianza"] is True
    assert item["confidence"] == pytest.approx(0.5)
    assert item["uncertainty"] == pytest.approx(0.0)
    assert cuerpo["senal_clasificador"] == {
        "validada": False,
        "motivo": "sin_version_activa",
        "version": None,
    }


@pytest.fixture
def puntuados(monkeypatch: pytest.MonkeyPatch) -> None:
    """Cuatro sin etiquetar con lo que dejó el clasificador; uno, sin puntuar."""
    from unittest.mock import MagicMock

    import api.routes.feedback as rutas

    filas = [
        {"id_externo": i, "titulo": i, "ml_proba": p}
        for i, p in (("A", 0.9), ("B", 0.55), ("C", None), ("D", 0.3))
    ]
    repo = MagicMock()
    repo.get_unlabelled_candidates.return_value = filas
    repo.get_unlabelled_random.return_value = filas
    monkeypatch.setattr(rutas, "_lic_repo", repo)


@pytest.mark.usefixtures("puntuados")
def test_sin_version_activa_la_cola_por_incertidumbre_es_la_aleatoria(cola: TestClient) -> None:
    """Una probabilidad sin validar tampoco ordena lo que se etiqueta."""
    cuerpo = cola.get("/api/v1/feedback/queue?strategy=uncertainty&limit=5").json()

    assert cuerpo["strategy"] == "random"
    assert all(i["sin_confianza"] for i in cuerpo["items"])
    assert {i["confidence"] for i in cuerpo["items"]} == {0.5}
    assert cuerpo["senal_clasificador"]["validada"] is False


@pytest.mark.usefixtures("puntuados")
def test_con_version_validada_la_incertidumbre_ordena_por_lo_guardado(
    cola: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import api.routes.feedback as rutas

    monkeypatch.setattr(rutas, "_senal_clasificador", lambda: EstadoSenal(validada=True, version=3))

    cuerpo = cola.get("/api/v1/feedback/queue?strategy=uncertainty&limit=2").json()

    assert cuerpo["strategy"] == "uncertainty"
    assert [(i["id_externo"], i["confidence"]) for i in cuerpo["items"]] == [
        ("B", pytest.approx(0.55)),
        ("D", pytest.approx(0.3)),
    ]
    assert not any(i["sin_confianza"] for i in cuerpo["items"])


def test_con_version_validada_la_cola_ensena_la_confianza(
    cola: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    import api.routes.feedback as rutas

    monkeypatch.setattr(rutas, "_senal_clasificador", lambda: EstadoSenal(validada=True, version=3))

    cuerpo = cola.get("/api/v1/feedback/queue?strategy=desacuerdo&limit=5").json()

    assert cuerpo["items"][0]["confidence"] == pytest.approx(0.97)
    assert cuerpo["items"][0]["sin_confianza"] is False
    assert cuerpo["senal_clasificador"] == {"validada": True, "motivo": None, "version": 3}
