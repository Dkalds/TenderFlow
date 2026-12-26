"""Tests para db/cache_signal.py — señal de invalidación de caché."""

from __future__ import annotations

import time
from pathlib import Path
from unittest.mock import patch


def _patch_path(tmp_path: Path):
    """Helper: parchea _signal_path para usar tmp_path."""
    signal_file = tmp_path / ".cache_invalidation"
    return patch("db.cache_signal._signal_path", return_value=signal_file)


def test_signal_writes_file(tmp_path):
    with _patch_path(tmp_path):
        from db.cache_signal import signal_cache_invalidation

        signal_cache_invalidation()
    assert (tmp_path / ".cache_invalidation").exists()


def test_get_signal_timestamp_no_file(tmp_path):
    with _patch_path(tmp_path):
        from db.cache_signal import get_signal_timestamp

        assert get_signal_timestamp() == 0.0


def test_get_signal_timestamp_returns_mtime(tmp_path):
    with _patch_path(tmp_path):
        from db.cache_signal import get_signal_timestamp, signal_cache_invalidation

        before = time.time() - 1
        signal_cache_invalidation()
        ts = get_signal_timestamp()
    assert ts > before


def test_kpi_precompute_avisa_despues_de_persistir(monkeypatch):
    """Antes de persistir, la API recargaría lo precalculado en la pasada anterior."""
    import db.database
    import scheduler.kpi_precompute as mod

    orden: list[str] = []
    monkeypatch.setattr(db.database, "init_db", lambda: None)
    monkeypatch.setattr(
        mod.kpi_db,
        "compute_and_persist_snapshots",
        lambda _filas, **_kw: orden.append("persistir") or 1,
    )
    monkeypatch.setattr(mod, "_filas_de_servicios", list)
    monkeypatch.setattr(mod, "signal_cache_invalidation", lambda: orden.append("avisar"))

    mod.run_kpi_precompute()

    assert orden == ["persistir", "avisar"]


def test_aggregates_precompute_avisa_despues_de_refrescar(monkeypatch):
    import db.repositories.empresas
    import scheduler.aggregates_precompute as mod

    orden: list[str] = []
    monkeypatch.setattr(mod, "record_event", lambda *_a, **_kw: None)
    monkeypatch.setattr(mod, "refrescar_vista_canonicas", lambda: orden.append("vista") or 1)
    monkeypatch.setattr(
        db.repositories.empresas,
        "refrescar_agregados_empresas",
        lambda: orden.append("empresas") or 1,
    )
    monkeypatch.setattr(mod, "_recalcular_tasas_anulacion", lambda: orden.append("tasas") or 1)
    monkeypatch.setattr(mod, "signal_cache_invalidation", lambda: orden.append("avisar"))

    mod.run_aggregates_precompute()

    assert orden == ["vista", "empresas", "tasas", "avisar"]


def test_signal_write_failure_no_crash(tmp_path):
    """Si falla la escritura (directorio de solo lectura), no explota."""
    signal_file = tmp_path / ".cache_invalidation"
    with (
        patch("db.cache_signal._signal_path", return_value=signal_file),
        patch("pathlib.Path.write_text", side_effect=OSError("read-only")),
    ):
        from db.cache_signal import signal_cache_invalidation

        signal_cache_invalidation()  # no debe lanzar excepción


def test_signal_read_failure_returns_zero(tmp_path):
    """Si falla la lectura del mtime, no hay señal (``0.0``) y no explota."""
    signal_file = tmp_path / ".cache_invalidation"
    signal_file.write_text("0.0", encoding="utf-8")
    with (
        patch("db.cache_signal._signal_path", return_value=signal_file),
        patch("pathlib.Path.stat", side_effect=OSError("permission denied")),
    ):
        from db.cache_signal import get_signal_timestamp

        assert get_signal_timestamp() == 0.0


def test_database_signal_is_visible_without_shared_filesystem(tmp_db, tmp_path):
    """Otro proceso puede observar la señal usando solo el Postgres común."""
    from db.cache_signal import (
        _reset_signal_poll_cache,
        get_signal_timestamp,
        signal_cache_invalidation,
    )

    missing_local_file = tmp_path / "other-process" / ".cache_invalidation"
    with (
        patch("db.cache_signal._database_signal_enabled", return_value=True),
        patch("db.cache_signal._write_local_signal"),
        patch("db.cache_signal._signal_path", return_value=missing_local_file),
    ):
        _reset_signal_poll_cache()
        signal_cache_invalidation()
        _reset_signal_poll_cache()  # simula el estado inicial del proceso lector

        assert get_signal_timestamp() > 0.0

    _reset_signal_poll_cache()


def test_un_sondeo_en_curso_no_hace_esperar_a_los_demas(monkeypatch):
    """Con una base lenta, los aciertos de caché siguen con la última marca conocida."""
    from db import cache_signal

    monkeypatch.setattr(cache_signal, "_database_signal_enabled", lambda: True)
    monkeypatch.setattr(cache_signal, "_shared_signal_ts", 42.0)
    # Vencido: tocaría sondear, pero otro hilo ya tiene el lock.
    monkeypatch.setattr(cache_signal, "_shared_last_poll", time.monotonic() - 60)
    with (
        cache_signal._shared_signal_lock,
        patch("db.events.get_latest_cache_invalidation_timestamp") as consulta,
    ):
        assert cache_signal._get_shared_signal_timestamp() == 42.0
    consulta.assert_not_called()
