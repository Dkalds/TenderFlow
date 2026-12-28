"""``/api/v1/feedback``: escribir etiquetas, estadísticas, cola y modelo activo."""

from __future__ import annotations

import json
from unittest.mock import patch

import numpy as np
import pytest

from db.database import connect_read
from tests.claves import clave_de_prueba, dueno_de_prueba


@pytest.fixture()
def post(client, api_db):
    """``POST /feedback`` con una clave de scope estrecho cuyo dueño es admin (el
    scope solo no basta: cualquier usuario puede acuñarlo)."""
    dueno = dueno_de_prueba("feedback-admin", admin=True)
    clave = clave_de_prueba("feedback-admin", scopes="feedback:write", user_id=dueno)

    def _post(**cuerpo):
        return client.post(
            "/api/v1/feedback",
            json={"expediente": "EXP/001", "relevante": True, **cuerpo},
            headers={"X-API-Key": clave},
        )

    return _post


@pytest.mark.parametrize(
    ("cuerpo", "guardado"),
    [
        (
            {"tecnologia": "SAP", "tecnologias_secundarias": ["MICROSOFT", "INFOR"]},
            (1, "SAP", ["MICROSOFT", "INFOR"]),
        ),
        (
            {"tecnologia": "oracle", "tecnologias_secundarias": ["microsoft"]},
            (1, "ORACLE", ["MICROSOFT"]),
        ),
        ({"nota": "sin tecnologia"}, (1, None, None)),
        ({"relevante": False, "tecnologia": None}, (0, None, None)),
    ],
    ids=["con-secundarias", "normaliza-a-mayusculas", "sin-tecnologia", "no-relevante"],
)
def test_submit_guarda_la_etiqueta(post, cuerpo, guardado):
    resp = post(**cuerpo)

    assert resp.status_code == 201
    assert (resp.json()["status"], resp.json()["expediente"]) == ("ok", "EXP/001")
    with connect_read() as c:
        ((relevante, tecnologia, secundarias),) = c.execute(
            "SELECT relevante, tecnologia, tecnologias_secundarias FROM ml_feedback "
            "WHERE expediente = 'EXP/001'"
        ).fetchall()
    assert (relevante, tecnologia, json.loads(secundarias or "null")) == guardado


@pytest.mark.parametrize(
    "cuerpo",
    [
        {"tecnologia": "INVALID_TECH"},
        {"tecnologia": "SAP", "tecnologias_secundarias": ["SAP", "BOGUS"]},
    ],
    ids=["principal", "secundaria"],
)
def test_submit_tecnologia_invalida_422(post, cuerpo):
    assert post(**cuerpo).status_code == 422


def test_submit_feedback_db_error(post):
    with patch("api.routes.feedback._repo") as repo:
        repo.exists_idempotency.return_value = None
        repo.insert.side_effect = RuntimeError("db error")
        assert post().status_code == 500


def test_feedback_stats(client, auth):
    stats = {
        "total": 5,
        "positivos": 3,
        "negativos": 2,
        "last_feedback_at": "2026-01-01T00:00:00Z",
    }
    with patch("api.routes.feedback._repo") as repo:
        repo.stats.return_value = stats
        resp = client.get("/api/v1/feedback/stats", headers=auth)
    assert resp.status_code == 200
    assert resp.json() == stats


@pytest.fixture()
def cola(client, auth):
    """``cola(estrategia, candidatos)``: el JSON de la cola con el repositorio doblado."""

    def _cola(estrategia, *, candidatos=None, al_azar=()):
        with patch("api.routes.feedback._lic_repo") as repo:
            repo.get_unlabelled_candidates.side_effect = [candidatos]
            repo.get_unlabelled_random.return_value = list(al_azar)
            resp = client.get(f"/api/v1/feedback/queue?strategy={estrategia}&limit=5", headers=auth)
        assert resp.status_code == 200
        return resp.json()

    return _cola


def test_feedback_queue_random(cola):
    data = cola("random", al_azar=[{"id_externo": "x"}])
    assert (data["strategy"], [i["id_externo"] for i in data["items"]]) == ("random", ["x"])


def test_feedback_queue_uncertainty_no_candidates(cola):
    data = cola("uncertainty", candidatos=[])
    assert (data["strategy"], data["items"]) == ("uncertainty", [])


def test_feedback_queue_uncertainty_pone_delante_la_mas_dudosa(cola):
    """Usa la caché de la API (la versión activa), no un `SAPClassifier.load()` propio."""
    candidatos = [
        {"id_externo": "A", "titulo": "SAP project", "descripcion": "desc"},
        {"id_externo": "B", "titulo": "Other project", "descripcion": ""},
    ]
    with patch("api.model_cache.get_classifier") as get_classifier:
        get_classifier.return_value.predict_proba.return_value = np.array([[0.3, 0.7], [0.5, 0.5]])
        data = cola("uncertainty", candidatos=candidatos)
    assert (data["strategy"], [i["id_externo"] for i in data["items"]]) == (
        "uncertainty",
        ["B", "A"],
    )


def test_feedback_queue_uncertainty_exception_fallback(cola):
    data = cola("uncertainty", candidatos=RuntimeError("fail"))
    assert data["strategy"] == "random"


# ── ``GET /feedback/model-info``: el registry real, sin mocks ────────────────


def test_model_info_exige_credencial_y_sin_modelo_responde_vacio(client, auth):
    assert client.get("/api/v1/feedback/model-info").status_code == 401

    resp = client.get("/api/v1/feedback/model-info", headers=auth)
    assert resp.status_code == 200, resp.text
    assert resp.json() == {
        "name": "sap_classifier",
        "active": None,
        "feedbacks_since_train": 0,
        "history": [],
    }


def test_model_info_resume_la_version_activa_del_registry(client, auth):
    """El registry guarda la versión como entero; sin convertirla a texto la ruta daba 400."""
    from db.model_registry import register_version

    version = register_version(
        name="sap_classifier",
        path="data/models/sap_classifier.pkl",
        sha256="a" * 64,
        metrics={"f1": 0.81},
        activate=True,
    )

    resp = client.get("/api/v1/feedback/model-info", headers=auth)

    assert resp.status_code == 200, resp.text
    cuerpo = resp.json()
    assert cuerpo["name"] == "sap_classifier"
    assert cuerpo["active"]["version"] == version
    assert [h["version"] for h in cuerpo["history"]] == [str(version)]
    assert cuerpo["history"][0]["metrics"] == {"f1": 0.81}
    assert cuerpo["feedbacks_since_train"] == 0
