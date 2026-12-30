"""Idempotency-Key en ``/feedback`` y ``/webhooks``, altas de claves y purga de su tabla."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock

import pytest
from fastapi import HTTPException

from config.settings import Settings
from tests.claves import clave_de_prueba, dueno_de_prueba


@pytest.fixture()
def auth(api_db):
    """``/feedback`` pide un titular administrador."""
    dueno = dueno_de_prueba(admin=True)
    return {"X-API-Key": clave_de_prueba("test-ola1", scopes="*", user_id=dueno)}


def _filas_de_feedback(db, expediente: str) -> int:
    """Lo que importa de la clave: estas filas entrenan los clasificadores."""
    with db.connect_read() as c:
        (n,) = c.execute(
            "SELECT COUNT(*) FROM ml_feedback WHERE expediente = %s", (expediente,)
        ).fetchone()
    return int(n)


def test_feedback_con_la_misma_clave_devuelve_la_respuesta_guardada(client, auth, db):
    headers = {**auth, "Idempotency-Key": "test-idem-fb-001"}
    body = {"expediente": "PRO/2024/IDM1", "relevante": True, "nota": "test"}

    r1, r2 = (client.post("/api/v1/feedback", json=body, headers=headers) for _ in range(2))

    assert (r1.status_code, r2.status_code) == (201, 201)
    assert r1.json()["stored_at"] == r2.json()["stored_at"]
    assert _filas_de_feedback(db, "PRO/2024/IDM1") == 1


def test_feedback_sin_clave_admite_repetir(client, auth, db):
    body = {"expediente": "PRO/2024/NOKEY", "relevante": False, "nota": ""}

    r1, r2 = (client.post("/api/v1/feedback", json=body, headers=auth) for _ in range(2))

    assert (r1.status_code, r2.status_code) == (201, 201)
    assert _filas_de_feedback(db, "PRO/2024/NOKEY") == 2


def test_webhook_idempotente_sin_guardar_el_secreto_ni_admitir_otro_cuerpo(
    client, auth, db, monkeypatch
):
    # La validación SSRF resuelve el host: sin salida a la red daba 422.
    monkeypatch.setattr("api.routes.webhooks.validate_outbound_url", lambda url, **_: url)
    headers = {**auth, "Idempotency-Key": "test-idem-wh-001"}
    body = {"name": "my-hook", "url": "https://example.com/hook", "event_types": ["*"]}

    r1, r2 = (client.post("/api/v1/webhooks", json=body, headers=headers) for _ in range(2))

    assert (r1.status_code, r2.status_code) == (201, 201), r1.text
    secreto = r1.json()["secret"]
    assert (r2.json()["id"], r2.json()["secret"]) == (r1.json()["id"], secreto)
    assert len(client.get("/api/v1/webhooks", headers=auth).json()) == 1

    with db.connect_read() as c:
        (guardada,) = c.execute(
            "SELECT response_json FROM idempotency_keys WHERE idem_key = %s", ("test-idem-wh-001",)
        ).fetchone()
    assert secreto not in str(guardada)
    assert '"secret"' not in str(guardada)

    otro_cuerpo = client.post("/api/v1/webhooks", json={**body, "name": "other"}, headers=headers)
    assert otro_cuerpo.status_code == 409


def test_metrics_solo_admite_la_ip_local_por_defecto():
    assert Settings.model_fields["METRICS_ALLOWED_IPS"].default == "127.0.0.1"


def test_una_clave_desconocida_no_abre_conexion_de_escritura(api_db, monkeypatch):
    from api.auth import require_api_key

    escritura = MagicMock()
    monkeypatch.setattr("db.repositories.api_keys.connect", escritura)

    with pytest.raises(HTTPException) as exc:
        asyncio.run(require_api_key("invalid-key-xyz"))

    assert exc.value.status_code == 401
    escritura.assert_not_called()


def test_create_api_key_persiste_dueno_scopes_y_caducidad(db):
    """Que sin dueño se rechace lo fija ``tests/test_auth.py``; aquí, lo que llega a la tabla."""
    dueno = dueno_de_prueba()
    assert clave_de_prueba("con-dueno", scopes="read:*", user_id=dueno)

    with db.connect_read() as c:
        nombre, scopes, user_id, expires_at = c.execute(
            "SELECT name, scopes, user_id, expires_at FROM api_keys"
        ).fetchone()
    assert (nombre, scopes, user_id) == ("con-dueno", "read:*", dueno)
    assert expires_at


def test_la_retencion_purga_las_claves_de_idempotencia_de_mas_de_un_dia(db):
    from scheduler.retention import run_retention

    with db.connect() as c:
        c.execute(
            "INSERT INTO idempotency_keys (idem_key, endpoint, response_json, created_at) "
            "VALUES ('old-key', 'feedback', '{}', %s)",
            ((datetime.now(UTC) - timedelta(days=2)).isoformat(),),
        )

    purgadas = run_retention(apply=True, plazos={"idempotency_keys": 1})
    assert purgadas["idempotency_keys"] == 1

    with db.connect_read() as c:
        assert c.execute("SELECT COUNT(*) FROM idempotency_keys").fetchone()[0] == 0
