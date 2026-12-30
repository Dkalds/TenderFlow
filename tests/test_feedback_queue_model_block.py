"""``GET /feedback/queue``: campos de contexto y bloque ``model`` del clasificador de tecnologías."""

from __future__ import annotations

from typing import Any

import pytest

from services.ml.tech_classifier import TechnologyClassifier

_FILA = {
    "id_externo": "Q-001",
    "titulo": "Sistema SAP ERP para AEAT",
    "descripcion": "Implantación SAP S/4HANA. " * 30,
    "organo_contratacion": "AEAT",
    "importe": 500000.0,
    "estado": "PUB",
    "fecha_publicacion": "2025-01-15",
    "ccaa": "Madrid",
    "cpv": "72000000",
    "url": "https://example.com/q/001",
    "tecnologia": "SAP",
}


class _Clasificador:
    def predict_batch(self, items: list[Any]) -> list[dict[str, Any]]:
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


@pytest.fixture()
def item(client, monkeypatch, request) -> dict[str, Any]:
    """El elemento de ``_FILA`` en una cola de dos, con el clasificador disponible o no."""
    from db.upsert import Licitacion, upsert_licitaciones
    from tests.claves import clave_de_prueba

    upsert_licitaciones([Licitacion(**{**_FILA, "id_externo": i}) for i in ("Q-001", "Q-002")])
    monkeypatch.setattr(TechnologyClassifier, "is_available", lambda path=None: request.param)
    monkeypatch.setattr(TechnologyClassifier, "load", lambda path=None: _Clasificador())
    resp = client.get(
        "/api/v1/feedback/queue?strategy=random&limit=10",
        headers={"X-API-Key": clave_de_prueba("feedback-reader", scopes="feedback:read")},
    )
    assert resp.status_code == 200
    cola = {i["id_externo"]: i for i in resp.json()["items"]}
    assert set(cola) == {"Q-001", "Q-002"}
    return cola["Q-001"]


@pytest.mark.parametrize("item", [False], indirect=True, ids=["sin_clasificador"])
def test_trae_el_contexto_y_sin_clasificador_no_hay_bloque_model(item):
    assert item["descripcion"] == _FILA["descripcion"][:500]
    assert item["organo"] == "AEAT"
    assert item["url_origen"] == _FILA["url"]
    for campo in ("titulo", "cpv", "importe", "ccaa", "fecha_publicacion"):
        assert item[campo] == _FILA[campo]
    assert item["model"] is None


@pytest.mark.parametrize("item", [True], indirect=True, ids=["con_clasificador"])
def test_el_bloque_model_redondea_a_tres_decimales(item):
    assert item["model"] == {
        "tech_scores": {"SAP": 0.723, "SALESFORCE": 0.101},
        "tech_predicted": ["SAP"],
        "tech_principal": "SAP",
        "tech_max_proba": 0.723,
        "tech_thresholds": {"SAP": 0.512, "SALESFORCE": 0.6},
    }
