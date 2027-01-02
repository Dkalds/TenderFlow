"""Tests para db/cache_signal.py — señal de invalidación de caché."""

from __future__ import annotations

import time
from pathlib import Path
from unittest.mock import patch

import pytest

import scheduler.aggregates_precompute as agregados
import scheduler.kpi_precompute as kpis
from db import cache_signal
from db.cache_signal import get_signal_timestamp, signal_cache_invalidation


@pytest.fixture()
def fichero(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    ruta = tmp_path / ".cache_invalidation"
    monkeypatch.setattr(cache_signal, "_signal_path", lambda: ruta)
    return ruta


def test_cada_proceso_de_pytest_tiene_su_propia_senal(tmp_path_factory):
    """Compartida, la ingesta de un test invalidaría la caché que mide otro."""
    assert cache_signal._signal_path().parent == tmp_path_factory.getbasetemp()


def test_la_senal_es_la_fecha_del_fichero_y_sin_el_es_cero(fichero):
    assert get_signal_timestamp() == 0.0

    before = time.time() - 1
    signal_cache_invalidation()

    assert fichero.exists()
    assert get_signal_timestamp() > before


def test_un_fallo_al_escribir_la_senal_no_explota(fichero):
    with patch("pathlib.Path.write_text", side_effect=OSError("read-only")):
        signal_cache_invalidation()


def test_un_fallo_al_leer_la_senal_es_como_no_tenerla(fichero):
    fichero.write_text("0.0", encoding="utf-8")
    with patch("pathlib.Path.stat", side_effect=OSError("permission denied")):
        assert get_signal_timestamp() == 0.0


def test_kpi_precompute_avisa_despues_de_persistir(monkeypatch):
    """Antes de persistir, la API recargaría lo precalculado en la pasada anterior."""
    orden: list[str] = []
    monkeypatch.setattr("db.database.init_db", lambda: None)
    monkeypatch.setattr(
        kpis.kpi_db,
        "compute_and_persist_snapshots",
        lambda _filas, **_kw: orden.append("persistir") or 1,
    )
    monkeypatch.setattr(kpis, "_filas_de_servicios", list)
    monkeypatch.setattr(
        "services.competitive.competencia_esperada.recalcular_ofertas_esperadas",
        lambda: orden.append("ofertas esperadas") or 1,
    )
    monkeypatch.setattr(kpis, "signal_cache_invalidation", lambda: orden.append("avisar"))

    kpis.run_kpi_precompute()

    assert orden == ["persistir", "ofertas esperadas", "avisar"]


def test_aggregates_precompute_avisa_despues_de_refrescar(monkeypatch):
    orden: list[str] = []
    monkeypatch.setattr(agregados, "record_event", lambda *_a, **_kw: None)
    monkeypatch.setattr(agregados, "refrescar_vista_canonicas", lambda: orden.append("vista") or 1)
    monkeypatch.setattr(
        "db.repositories.empresas.refrescar_agregados_empresas",
        lambda: orden.append("empresas") or 1,
    )
    monkeypatch.setattr(
        agregados, "_recalcular_tasas_anulacion", lambda: orden.append("tasas") or 1
    )
    monkeypatch.setattr(agregados, "signal_cache_invalidation", lambda: orden.append("avisar"))

    agregados.run_aggregates_precompute()

    assert orden == ["vista", "empresas", "tasas", "avisar"]


def test_la_senal_se_ve_sin_disco_compartido(tmp_db, fichero, monkeypatch):
    """Otro proceso puede observar la señal usando solo el Postgres común."""
    monkeypatch.setattr(cache_signal, "_database_signal_enabled", lambda: True)
    monkeypatch.setattr(cache_signal, "_write_local_signal", lambda: None)

    cache_signal._reset_signal_poll_cache()
    signal_cache_invalidation()
    cache_signal._reset_signal_poll_cache()  # el estado inicial del proceso lector
    try:
        assert not fichero.exists()
        assert get_signal_timestamp() > 0.0
    finally:
        cache_signal._reset_signal_poll_cache()


def test_un_sondeo_en_curso_no_hace_esperar_a_los_demas(monkeypatch):
    """Con una base lenta, los aciertos de caché siguen con la última marca conocida."""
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
