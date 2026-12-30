"""Tests para api/routes/feedback.py — submit, stats y queue (mocks de repositorio)."""

from __future__ import annotations

from unittest.mock import MagicMock, patch

import pytest

from services.ml.senal_clasificador import EstadoSenal


@pytest.fixture()
def auth_admin(api_db):
    """Clave de scope estrecho cuyo dueño es admin: lo que exige `POST /feedback`."""
    from tests.claves import clave_de_prueba, dueno_de_prueba

    dueno = dueno_de_prueba("feedback-admin", admin=True)
    return {"X-API-Key": clave_de_prueba("feedback-admin", scopes="feedback:write", user_id=dueno)}


class TestFeedbackEndpoints:
    """Cover feedback.py uncovered lines."""

    @patch("api.routes.feedback.log_event")
    @patch("api.routes.feedback._repo")
    def test_submit_feedback_db_error(self, mock_repo, mock_log, client, auth_admin):
        mock_repo.exists_idempotency = MagicMock(return_value=None)
        mock_repo.insert = MagicMock(side_effect=RuntimeError("db error"))
        resp = client.post(
            "/api/v1/feedback",
            json={"expediente": "EXP/001", "relevante": True, "nota": "test"},
            headers=auth_admin,
        )
        assert resp.status_code == 500

    @patch("api.routes.feedback.log_event")
    @patch("api.routes.feedback._repo")
    def test_submit_feedback_success(self, mock_repo, mock_log, client, auth_admin):
        mock_repo.exists_idempotency = MagicMock(return_value=None)
        mock_repo.insert = MagicMock(return_value="2024-01-01T00:00:00Z")
        mock_repo.store_idempotency = MagicMock()
        resp = client.post(
            "/api/v1/feedback",
            json={"expediente": "EXP/001", "relevante": True, "nota": ""},
            headers=auth_admin,
        )
        assert resp.status_code == 201
        assert resp.json()["status"] == "ok"

    @patch("api.routes.feedback._repo")
    def test_feedback_stats(self, mock_repo, client, auth):
        # Las claves son las que devuelve FeedbackRepository.stats y las que
        # exige el DTO FeedbackStats; el mock antiguo (`relevant`) no coincidía
        # con ninguno de los dos y solo pasaba porque la respuesta era un dict
        # sin tipar.
        mock_repo.stats = MagicMock(
            return_value={
                "total": 5,
                "positivos": 3,
                "negativos": 2,
                "last_feedback_at": "2026-01-01T00:00:00Z",
            }
        )
        resp = client.get("/api/v1/feedback/stats", headers=auth)
        assert resp.status_code == 200
        assert resp.json() == {
            "total": 5,
            "positivos": 3,
            "negativos": 2,
            "last_feedback_at": "2026-01-01T00:00:00Z",
        }

    @patch("api.routes.feedback._lic_repo")
    def test_feedback_queue_random(self, mock_lic, client, auth):
        mock_lic.get_unlabelled_random = MagicMock(return_value=[{"id_externo": "x"}])
        resp = client.get("/api/v1/feedback/queue?strategy=random&limit=5", headers=auth)
        assert resp.status_code == 200
        assert resp.json()["strategy"] == "random"

    @patch("api.routes.feedback._senal_clasificador", lambda: EstadoSenal(True, version=1))
    @patch("api.routes.feedback._lic_repo")
    def test_feedback_queue_uncertainty_no_candidates(self, mock_lic, client, auth):
        mock_lic.get_unlabelled_candidates = MagicMock(return_value=[])
        resp = client.get("/api/v1/feedback/queue?strategy=uncertainty", headers=auth)
        assert resp.status_code == 200
        data = resp.json()
        assert data["items"] == []
        assert data["strategy"] == "uncertainty"

    @patch("api.routes.feedback._senal_clasificador", lambda: EstadoSenal(True, version=1))
    @patch("api.routes.feedback._lic_repo")
    def test_feedback_queue_uncertainty_exception_fallback(self, mock_lic, client, auth):
        mock_lic.get_unlabelled_candidates = MagicMock(side_effect=RuntimeError("fail"))
        mock_lic.get_unlabelled_random = MagicMock(return_value=[])
        resp = client.get("/api/v1/feedback/queue?strategy=uncertainty", headers=auth)
        assert resp.status_code == 200
        assert resp.json()["strategy"] == "random"


class TestFeedbackModelInfo:
    """``GET /feedback/model-info``: el registry real, sin mocks."""

    def test_sin_modelo_registrado_responde_vacio(self, client, auth):
        resp = client.get("/api/v1/feedback/model-info", headers=auth)

        assert resp.status_code == 200, resp.text
        assert resp.json() == {
            "name": "nivel1",
            "active": None,
            "feedbacks_since_train": 0,
            "history": [],
        }

    def test_resume_la_version_activa_del_registry(self, client, auth):
        """El registry guarda la versión como entero; sin convertirla a texto la ruta daba 400."""
        from db.model_registry import register_version

        # El que sustituyó: su versión sigue en el registro y ya no sirve.
        register_version(name="sap_classifier", path="s.pkl", sha256="b" * 64, activate=True)
        metricas = {"pr_auc": 0.81, "evaluacion": {"pr_auc": {"A": {"valor": 0.81}}}}
        version = register_version(
            name="nivel1",
            path="data/models/nivel1.pkl",
            sha256="a" * 64,
            metrics=metricas,
            activate=True,
        )

        resp = client.get("/api/v1/feedback/model-info", headers=auth)

        assert resp.status_code == 200, resp.text
        cuerpo = resp.json()
        assert cuerpo["name"] == "nivel1"
        assert cuerpo["active"]["version"] == version
        assert [h["version"] for h in cuerpo["history"]] == [str(version)]
        assert cuerpo["history"][0]["metrics"] == metricas
        assert cuerpo["feedbacks_since_train"] == 0

    def test_sin_credenciales_es_401(self, client):
        resp = client.get("/api/v1/feedback/model-info")

        assert resp.status_code == 401, resp.text
