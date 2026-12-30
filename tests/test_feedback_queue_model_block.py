"""Tests for /api/v1/feedback/queue — model block with tech_scores."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

#: Más de los 500 caracteres que enseña la cola.
_DESCRIPCION_LARGA = "Implantacion SAP S/4HANA Cloud para gestion financiera. " * 11


@pytest.fixture()
def seeded_db(api_db):
    from db.database import connect
    from tests.claves import clave_de_prueba

    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones "
            "(id_externo, titulo, descripcion, organo_contratacion, importe, estado, "
            "fecha_publicacion, ccaa, cpv, url, tecnologia, ml_tecnologias, "
            "ml_proba_max, ml_tech_principal, fecha_extraccion) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
            [
                "Q-001",
                "Sistema SAP ERP para AEAT",
                _DESCRIPCION_LARGA,
                "AEAT",
                500000.0,
                "PUB",
                "2025-01-15",
                "Madrid",
                "72000000",
                "https://example.com/q/001",
                "SAP",
                '["SAP"]',
                0.82,
                "SAP",
                "2025-01-01",
            ],
        )
        c.execute(
            "INSERT INTO licitaciones "
            "(id_externo, titulo, descripcion, organo_contratacion, importe, estado, "
            "fecha_publicacion, ccaa, cpv, url, tecnologia, ml_tecnologias, "
            "ml_proba_max, ml_tech_principal, fecha_extraccion) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
            [
                "Q-002",
                "CRM Salesforce para Comunidad de Madrid",
                "Implementacion Salesforce Service Cloud",
                "Comunidad de Madrid",
                250000.0,
                "PUB",
                "2025-02-10",
                "Madrid",
                "72212000",
                "https://example.com/q/002",
                "SALESFORCE",
                '["SALESFORCE","SAP"]',
                0.65,
                "SALESFORCE",
                "2025-02-01",
            ],
        )
        c.commit()

    from api.app import app

    client = TestClient(app, raise_server_exceptions=True)
    client._api_key = clave_de_prueba("feedback-reader", scopes="feedback:read")
    return client


def _auth(seeded_db):
    return {"X-API-Key": seeded_db._api_key}


def _cola(seeded_db) -> dict[str, dict]:
    """Los candidatos de la cola por ``id_externo``: siempre los dos sembrados."""
    resp = seeded_db.get(
        "/api/v1/feedback/queue?strategy=random&limit=10", headers=_auth(seeded_db)
    )
    assert resp.status_code == 200
    items = {item["id_externo"]: item for item in resp.json()["items"]}
    assert items.keys() == {"Q-001", "Q-002"}
    return items


class TestFeedbackQueueContextFields:
    def test_queue_returns_context_fields(self, seeded_db):
        item = _cola(seeded_db)["Q-001"]

        esperado = {
            "titulo": "Sistema SAP ERP para AEAT",
            "descripcion": _DESCRIPCION_LARGA[:500],
            "cpv": "72000000",
            "importe": 500000.0,
            "organo": "AEAT",
            "ccaa": "Madrid",
            "fecha_publicacion": "2025-01-15",
            "url_origen": "https://example.com/q/001",
        }
        assert {campo: item[campo] for campo in esperado} == esperado


class TestFeedbackQueueModelBlock:
    def test_model_block_null_when_tech_classifier_unavailable(self, seeded_db, monkeypatch):
        monkeypatch.setattr(
            "services.ml.tech_classifier.TechnologyClassifier.is_available",
            classmethod(lambda cls, path=None: False),
        )

        assert [item["model"] for item in _cola(seeded_db).values()] == [None, None]

    def test_model_block_lleva_los_scores_a_3_decimales(self, seeded_db, monkeypatch):
        class _FakeClf:
            def predict_batch(self, items):
                return [
                    {
                        "scores": {"SAP": 0.723456, "SALESFORCE": 0.101111},
                        "predicted": ["SAP"],
                        "principal": "SAP",
                        "max_proba": 0.723456,
                        "thresholds": {"SAP": 0.512345, "SALESFORCE": 0.6},
                    }
                    for _ in items
                ]

        monkeypatch.setattr(
            "services.ml.tech_classifier.TechnologyClassifier.is_available",
            classmethod(lambda cls, path=None: True),
        )
        monkeypatch.setattr(
            "services.ml.tech_classifier.TechnologyClassifier.load",
            classmethod(lambda cls, path=None: _FakeClf()),
        )

        for item in _cola(seeded_db).values():
            assert item["model"] == {
                "tech_scores": {"SAP": 0.723, "SALESFORCE": 0.101},
                "tech_predicted": ["SAP"],
                "tech_principal": "SAP",
                "tech_max_proba": 0.723,
                "tech_thresholds": {"SAP": 0.512, "SALESFORCE": 0.6},
            }
