"""``scripts/verify_audit_chain.py``, la orden del runbook de auditoría."""

from __future__ import annotations

from db.audit import log_action
from db.database import connect
from scripts.verify_audit_chain import verify_chain


def test_runbook_verifier_uses_signed_chain_validation(tmp_db, capsys) -> None:
    """Borrar la última fila deja las demás coherentes entre sí: lo delata la
    cabecera firmada (hash final y número de filas), no el hash de cada fila."""
    log_action("u", "s", "first")
    log_action("u", "s", "second")
    with connect() as connection:
        connection.execute("DELETE FROM audit_log WHERE action = 'second'")

    assert verify_chain() == 1
    assert "MANIPULACIÓN" in capsys.readouterr().out
