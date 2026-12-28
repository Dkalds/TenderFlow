"""``db/audit.py`` contra Postgres: lo que se escribe, la cadena y el rastro por organización."""

from __future__ import annotations

import json

import pytest

from db.audit import log_action, log_event, purgar_extremo_antiguo, verify_hash_chain
from db.database import connect, connect_read

_DICT_GRANDE = {f"key_{i}": "v" * 100 for i in range(50)}


@pytest.mark.parametrize(
    ("evento", "fila"),
    [
        pytest.param(
            {"event_type": "test.event", "user_key": "user1", "session_hash": "sess1"},
            ("user1", "sess1", "test.event", "event=test.event | outcome=success"),
            id="sin detalle",
        ),
        pytest.param(
            {"event_type": "api_key.created", "detail": {"key_id": 42, "name": "my_key"}},
            (
                "system",
                "-",
                "api_key.created",
                'event=api_key.created | outcome=success | {"key_id": 42, "name": "my_key"}',
            ),
            id="sin actor y con dict",
        ),
        pytest.param(
            {
                "event_type": "model.activated",
                "user_key": "admin",
                "session_hash": "s123",
                "outcome": "failure",
                "ip": "10.0.0.1",
                "resource": "model:99",
                "detail": "activated new model",
            },
            (
                "admin",
                "s123",
                "model.activated",
                "event=model.activated | outcome=failure | ip=10.0.0.1 | resource=model:99"
                " | activated new model",
            ),
            id="todos los campos",
        ),
        pytest.param(
            {"event_type": "long.event", "detail": "x" * 5000},
            ("system", "-", "long.event", f"event=long.event | outcome=success | {'x' * 2000}"),
            id="texto recortado",
        ),
        pytest.param(
            {"event_type": "big.event", "detail": _DICT_GRANDE},
            (
                "system",
                "-",
                "big.event",
                f"event=big.event | outcome=success | {json.dumps(_DICT_GRANDE)[:2000]}",
            ),
            id="dict recortado",
        ),
    ],
)
def test_log_event_guarda_una_fila(tmp_db, evento, fila):
    log_event(**evento)

    with connect_read() as c:
        filas = c.execute("SELECT user_key, session_hash, action, detail FROM audit_log").fetchall()
    assert [tuple(f) for f in filas] == [fila]


@pytest.mark.parametrize(
    ("borrada", "error"),
    [
        ("second", "interrumpida"),
        # Borrar la cola no rompe la continuidad: la delata la cabecera firmada.
        ("third", "cabecera anclada"),
    ],
)
def test_verify_hash_chain_detecta_una_fila_borrada(tmp_db, borrada, error):
    for accion in ("first", "second", "third"):
        log_action("u", "s", accion)
    with connect() as c:
        c.execute("DELETE FROM audit_log WHERE action = %s", (borrada,))

    result = verify_hash_chain()
    assert result["valid"] is False
    assert error in str(result["error"])


def test_purga_de_retencion_reancla_la_cadena(tmp_db):
    for i in range(5):
        log_action("u", "s", f"accion_{i}")
    with connect_read() as c:
        corte = c.execute(
            "SELECT created_at FROM audit_log ORDER BY id OFFSET 3 LIMIT 1"
        ).fetchone()[0]

    assert purgar_extremo_antiguo(corte, apply=False) == 3
    assert purgar_extremo_antiguo(corte, apply=True) == 3

    result = verify_hash_chain()
    assert result["valid"] is True, result
    assert result["checked"] == 2


def test_log_event_no_deja_que_un_nombre_plante_eventos_en_otra_organizacion(tmp_db):
    """`name` de una API key con `| resource=org:N |` no entra en el rastro de la org N."""
    from db.repositories.audit import AuditRepository

    log_event(event_type="org.created", actor="1", resource="org:7", detail={"user_id": 1})
    log_event(
        event_type="api_key.created",
        actor="2",
        resource="user:2",
        detail={"name": "x | resource=org:7 | y"},
    )
    log_event(
        event_type="feedback.submitted",
        actor="2",
        resource="licitacion:a | resource=org:7",
        detail={},
    )

    filas = AuditRepository().list_for_organization(7)

    assert [f["event_type"] for f in filas] == ["org.created"]
