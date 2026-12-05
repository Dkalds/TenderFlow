"""v197: ``completed_at`` y ``lease_until`` en ``domain_event_dispatches``.

Verifica:
* Unit (sin BD): cadena con ``v196``, columnas con ``lock_timeout``, backfill
  de históricos para no reenviar eventos antiguos, índice parcial concurrente,
  downgrade limpio y semántica SQL de ``claim_channel`` / ``complete_channel`` /
  ``reabrir_reclamos_caducados``.
* Postgres (``tmp_db``): un reclamo sin completar cuyo lease caduca se retoma,
  mientras que un canal completado nunca vuelve a reclamarse.
"""

from __future__ import annotations

import importlib.util
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

_RUTA = (
    Path(__file__).resolve().parents[1]
    / "db"
    / "alembic"
    / "versions"
    / "v197_domain_event_dispatches_lease.py"
)


def _cargar() -> Any:
    spec = importlib.util.spec_from_file_location("v197_domain_event_dispatches_lease", _RUTA)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _emitido_con_autocommit(
    funcion: str, *, dialecto: str = "postgresql"
) -> list[tuple[bool, str]]:
    modulo = _cargar()
    emitido: list[tuple[bool, str]] = []
    en_autocommit = False

    @contextmanager
    def _autocommit_block() -> Any:
        nonlocal en_autocommit
        en_autocommit = True
        try:
            yield
        finally:
            en_autocommit = False

    with patch.object(modulo, "op") as op_falso:
        op_falso.get_bind.return_value.dialect.name = dialecto
        op_falso.get_context.return_value.autocommit_block.side_effect = _autocommit_block
        op_falso.execute.side_effect = lambda sql: emitido.append((en_autocommit, sql))
        getattr(modulo, funcion)()
    return emitido


def _emitido(funcion: str, *, dialecto: str = "postgresql") -> list[str]:
    return [sql for _, sql in _emitido_con_autocommit(funcion, dialecto=dialecto)]


def test_encadena_con_v196() -> None:
    modulo = _cargar()
    assert modulo.revision == "v197_domain_event_dispatches_lease"
    assert modulo.down_revision == "v196_mv_canonicas_anuncio_previo_al_final"


def test_anade_columnas_backfill_e_indice_parcial_concurrente() -> None:
    pasos = _emitido_con_autocommit("upgrade")
    emitido = [sql for _, sql in pasos]

    alters = [
        (auto, sql)
        for auto, sql in pasos
        if "ALTER TABLE domain_event_dispatches ADD COLUMN IF NOT EXISTS" in sql
    ]
    assert len(alters) == 3
    assert any("completed_at TEXT" in sql for _, sql in alters)
    assert any("lease_until TEXT" in sql for _, sql in alters)
    assert any("lease_token TEXT" in sql for _, sql in alters)
    # Los ALTER TABLE corren antes de autocommit_block(), que confirma y libera
    # ACCESS EXCLUSIVE inmediatamente antes del UPDATE backfill.
    assert all(not auto for auto, _ in alters)

    (backfill,) = [
        (auto, sql)
        for auto, sql in pasos
        if "UPDATE domain_event_dispatches SET completed_at = created_at" in sql
    ]
    assert backfill[0] is True

    (crear,) = [(auto, sql) for auto, sql in pasos if "CREATE INDEX" in sql]
    assert crear[0] is True
    assert (
        "CONCURRENTLY IF NOT EXISTS ix_domain_event_dispatches_en_vuelo "
        "ON domain_event_dispatches (lease_until) WHERE completed_at IS NULL" in crear[1]
    )
    assert emitido[-2:] == ["RESET lock_timeout", "RESET statement_timeout"]


def test_downgrade_y_fuera_de_postgres() -> None:
    pasos = _emitido_con_autocommit("downgrade")
    emitido = [sql for _, sql in pasos]
    assert pasos[0] == (
        True,
        "DROP INDEX CONCURRENTLY IF EXISTS ix_domain_event_dispatches_en_vuelo",
    )
    assert any("DROP COLUMN IF EXISTS lease_token" in s for s in emitido)
    assert any("DROP COLUMN IF EXISTS lease_until" in s for s in emitido)
    assert any("DROP COLUMN IF EXISTS completed_at" in s for s in emitido)
    assert emitido[-1] == "RESET lock_timeout"
    assert _emitido("upgrade", dialecto="sqlite") == []


def test_claim_y_complete_channel_emiten_lease_y_cierre(monkeypatch: pytest.MonkeyPatch) -> None:
    from db import events as mod

    consultas: list[tuple[str, tuple[object, ...]]] = []
    rowcounts: list[int] = []

    class _Cur:
        def __init__(self, rowcount: int) -> None:
            self.rowcount = rowcount

    class _Conn:
        def execute(self, sql: str, params: tuple[object, ...] = ()) -> _Cur:
            consultas.append((sql, params))
            rc = rowcounts.pop(0) if rowcounts else 1
            return _Cur(rc)

    @contextmanager
    def _fake_connect() -> Any:
        yield _Conn()

    t0 = datetime(2026, 11, 30, 12, 0, 0, tzinfo=UTC)
    monkeypatch.setattr(mod, "connect", _fake_connect)
    monkeypatch.setattr(mod, "now_utc", lambda: t0)
    monkeypatch.setattr(mod, "now_utc_iso", lambda: t0.isoformat())

    # 1. claim_channel guarda lease_token y lo recuerda en el contexto.
    assert mod.claim_channel(99, "webhook", lease_seconds=120) is True
    sql_claim, params_claim = consultas[0]
    assert "ON CONFLICT (event_id, canal) DO UPDATE" in sql_claim
    assert "lease_token = EXCLUDED.lease_token" in sql_claim
    assert "completed_at IS NULL" in sql_claim
    assert params_claim[:4] == (
        99,
        "webhook",
        t0.isoformat(),
        (t0 + timedelta(seconds=120)).isoformat(),
    )
    token_webhook = params_claim[4]
    assert isinstance(token_webhook, str) and len(token_webhook) == 32

    # 2. complete_channel exige AND lease_token = %s y AND completed_at IS NULL.
    mod.complete_channel(99, "webhook")
    sql_complete, params_complete = consultas[1]
    assert "SET completed_at = %s, lease_until = NULL, lease_token = NULL" in sql_complete
    assert "AND completed_at IS NULL AND lease_token = %s" in sql_complete
    assert params_complete == (t0.isoformat(), 99, "webhook", token_webhook)

    # Sin token en contexto (llamada manual) solo exige completed_at IS NULL.
    mod.complete_channel(100, "webhook")
    sql_complete_manual, params_complete_manual = consultas[2]
    assert "AND completed_at IS NULL" in sql_complete_manual
    assert "lease_token = %s" not in sql_complete_manual
    assert params_complete_manual == (t0.isoformat(), 100, "webhook")

    # 3. release_channel con token exige AND lease_token = %s y AND completed_at IS NULL.
    assert mod.claim_channel(101, "digest", lease_seconds=60) is True
    token_digest = consultas[3][1][4]
    mod.release_channel(101, "digest")
    sql_rel_del, params_rel_del = consultas[4]
    sql_rel_reopen, params_rel_reopen = consultas[5]
    assert "DELETE FROM domain_event_dispatches" in sql_rel_del
    assert "AND completed_at IS NULL AND lease_token = %s" in sql_rel_del
    assert params_rel_del == (101, "digest", token_digest)
    assert "UPDATE domain_events SET dispatched_at = NULL" in sql_rel_reopen
    assert params_rel_reopen == (101,)

    # Si otro worker robó el lease (DELETE rowcount == 0), no reabre domain_events.
    assert mod.claim_channel(102, "digest", lease_seconds=60) is True
    n_antes = len(consultas)
    rowcounts.append(0)
    mod.release_channel(102, "digest")
    assert len(consultas) == n_antes + 1

    # 4. mark_dispatched con expected_channels exige todos los canales completados.
    idx_mark = len(consultas)
    assert mod.mark_dispatched(99, expected_channels=("in_app", "webhook")) is True
    sql_mark, params_mark = consultas[idx_mark]
    assert "SELECT COUNT(DISTINCT canal) FROM domain_event_dispatches" in sql_mark
    assert "AND canal = ANY(%s) AND completed_at IS NOT NULL" in sql_mark
    assert params_mark == (t0.isoformat(), 99, 99, ["in_app", "webhook"], 2)

    rowcounts.append(0)
    assert mod.mark_dispatched(99, expected_channels=("in_app", "webhook")) is False

    # 5. reabrir_reclamos_caducados sigue reabriendo eventos con lease caducado.
    idx_reabrir = len(consultas)
    reabiertos = mod.reabrir_reclamos_caducados(t0.isoformat())
    assert reabiertos == 1
    assert "SET dispatched_at = NULL" in consultas[idx_reabrir][0]


@pytest.mark.usefixtures("tmp_db")
def test_lease_caducado_se_retoma_y_completado_no_se_duplica() -> None:
    from db.database import connect
    from db.events import (
        append_domain_event,
        claim_channel,
        complete_channel,
        mark_dispatched,
        reabrir_reclamos_caducados,
    )

    event_id = append_domain_event(
        "pursuit.created",
        10,
        "pursuit",
        {"pursuit_id": 10, "licitacion_id": "LIC-V195", "organization_id": 1},
        organization_id=1,
    )

    assert claim_channel(event_id, "webhook", lease_seconds=60) is True
    # Mientras el lease está vivo otro worker no puede robarlo.
    assert claim_channel(event_id, "webhook", lease_seconds=60) is False

    # Simulamos muerte del proceso (lease vencido y evento marcado por otra pasada).
    mark_dispatched(event_id)
    pasado = (datetime.now(UTC) - timedelta(minutes=10)).isoformat()
    with connect() as c:
        c.execute(
            "UPDATE domain_event_dispatches SET lease_until = %s WHERE event_id = %s AND canal = %s",
            (pasado, event_id, "webhook"),
        )

    assert reabrir_reclamos_caducados() >= 1
    assert claim_channel(event_id, "webhook", lease_seconds=60) is True

    # Tras completarlo no vuelve a reclamarse jamás.
    complete_channel(event_id, "webhook")
    assert claim_channel(event_id, "webhook", lease_seconds=60) is False
