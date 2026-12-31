"""Los errores capturados en los módulos calientes cuentan y pueden alertar.

``observability/errores.py`` da a cada módulo un ``<modulo>_errores_total{paso}``
y un evento ``error_capturado:<modulo>:<paso>`` en ``ops_events``.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import prometheus_client
import pytest
import yaml

import db.connection as conn_mod
import observability.ops_events as oe
from db.repositories.source_health import SourceHealthRepository
from llm.client import _PRICE_PER_MTOK, _record_usage, stream_llm_response
from observability import errores
from observability.runtime_metrics import db_connection_errores_total
from scheduler import pipeline_cierre, pipeline_pasos_impl
from scheduler.jobs import documentos_embeddings
from scraper.connectors import base
from services import deadline_reminders as recordatorios

_RULES = Path(__file__).resolve().parent.parent / "observability" / "alert_rules.yml"


@contextmanager
def cuenta(modulo: str, paso: str, veces: int = 1) -> Iterator[None]:
    """El bloque incrementa ``<modulo>_errores_total{paso}`` ``veces`` veces."""

    def valor() -> float:
        muestra = prometheus_client.REGISTRY.get_sample_value(
            f"{modulo}_errores_total", {"paso": paso}
        )
        return muestra or 0.0

    antes = valor()
    yield
    assert valor() == antes + veces


def _eventos(nombre: str) -> list[dict[str, Any]]:
    with oe._lock:
        return [e for e in oe._buffer if e["event_type"] == f"error_capturado:{nombre}"]


def _roto(*_: object, **__: object) -> Any:
    raise RuntimeError("caído")


# ── El helper ────────────────────────────────────────────────────────────────


def test_los_eventos_tienen_tope_por_paso_pero_el_contador_no() -> None:
    """Diez mil documentos fallando igual no son diez mil filas de ops_events."""
    contar = errores.ContadorDeErrores("db_connection", db_connection_errores_total)
    with cuenta("db_connection", "prueba"):
        contar("prueba")
    assert [e["value"] for e in _eventos("db_connection:prueba")] == [1.0]

    veces = errores._TOPE_EVENTOS_POR_PASO + 7
    with cuenta("db_connection", "prueba", veces):
        for _ in range(veces):
            contar("prueba")
    assert len(_eventos("db_connection:prueba")) == errores._TOPE_EVENTOS_POR_PASO
    assert errores._TOPE_EVENTOS_POR_PASO > errores.UMBRAL_REPETIDO


def test_errores_repetidos_aplica_el_umbral_y_quita_el_prefijo() -> None:
    conteos = {
        "write_slow": 99,
        "error_capturado:scraper_conector:dedupe": errores.UMBRAL_REPETIDO,
        "error_capturado:pipeline_runs:avisos_competidores": errores.UMBRAL_REPETIDO - 1,
    }
    assert errores.errores_repetidos(conteos) == {
        "scraper_conector:dedupe": errores.UMBRAL_REPETIDO
    }


def test_las_reglas_de_prometheus_usan_el_umbral_del_codigo() -> None:
    """Y solo existen para los contadores que emite la API: las de los procesos
    efímeros serían alertas muertas, los vigila el healthcheck."""
    grupos = yaml.safe_load(_RULES.read_text(encoding="utf-8"))["groups"]
    (reglas,) = (g["rules"] for g in grupos if g["name"] == "errores_capturados")

    contadores = {
        "DbConnectionErroresCapturados": "db_connection_errores_total",
        "LlmClientErroresCapturados": "llm_client_errores_total",
    }
    assert {r["alert"] for r in reglas} == set(contadores)
    for regla in reglas:
        assert contadores[regla["alert"]] in regla["expr"]
        assert "sum by (paso)" in regla["expr"]
        assert regla["expr"].rstrip().endswith(f">= {errores.UMBRAL_REPETIDO}")
        assert regla["annotations"]["summary"]


# ── db/connection.py ─────────────────────────────────────────────────────────


def test_un_ping_fallido_cuenta(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(conn_mod, "connect_read", _roto)
    with cuenta("db_connection", "ping"):
        assert conn_mod.ping() is False


def test_devolver_una_conexion_que_el_pool_rechaza_cuenta_y_la_cierra() -> None:
    pool, raw = MagicMock(), MagicMock()
    pool.putconn.side_effect = ValueError("it doesn't come from any pool")
    with cuenta("db_connection", "devolver_conexion"):
        conn_mod._return_pg_connection(conn_mod._PgConnAdapter(raw, pool=pool))
    raw.close.assert_called_once()


# ── llm/client.py ────────────────────────────────────────────────────────────


def test_un_candidato_que_lanza_antes_del_primer_token_cuenta(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    for var in ("NVIDIA_API_KEY", "OPENAI_API_KEY"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")  # pragma: allowlist secret

    with (
        patch("llm.providers.openai_provider.stream", _roto),
        patch("llm.providers.anthropic_provider.stream", lambda *_a, **_k: iter(["ok"])),
        cuenta("llm_client", "modelo_fallido"),
    ):
        assert list(stream_llm_response("pregunta de prueba", [], "gpt-6-luna", [])) == ["ok"]


def test_un_presupuesto_que_no_se_alimenta_cuenta() -> None:
    modelo = next(iter(_PRICE_PER_MTOK))
    guard = MagicMock(record=_roto)
    with (
        patch("llm.budget.get_budget_guard", return_value=guard),
        cuenta("llm_client", "presupuesto"),
    ):
        _record_usage(modelo, "openai", {"input_tokens": 100, "output_tokens": 10})


# ── scraper/connectors/base.py ───────────────────────────────────────────────


def test_un_paso_del_cierre_que_falla_cuenta_y_el_resto_sigue(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    derivar = MagicMock()
    monkeypatch.setattr("services.entity_resolution.resolve_all_unlinked", lambda **_: None)
    monkeypatch.setattr("services.dedupe.detect_duplicates", _roto)
    monkeypatch.setattr("services.contract_events.derive_new_events", derivar)
    monkeypatch.setattr("db.cache_signal.signal_cache_invalidation", lambda: None)

    with cuenta("scraper_conector", "dedupe"):
        base._post_ingestion("pscp")

    derivar.assert_called_once_with()
    assert _eventos("scraper_conector:dedupe")


def test_el_paso_de_documentos_que_falla_cuenta() -> None:
    with cuenta("scraper_conector", "completar_documentos"):
        base._completar_documentos("pscp", _roto)


def test_la_salud_de_la_fuente_que_no_se_escribe_cuenta(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(SourceHealthRepository, "mark_started", _roto)
    with cuenta("scraper_conector", "salud_inicio"):
        base.record_source_started("pscp")


# ── scheduler/ ───────────────────────────────────────────────────────────────

_AVISOS = {
    "watchlist": "scheduler.watchlist_alerts.check_and_notify",
    "avisos_competidores": "scheduler.competitor_alerts.check_and_notify",
    "reglas": "scheduler.watchlist_rules_alerts.check_rules_and_notify",
    "recordatorios_plazo": "services.deadline_reminders.check_all_users_deadlines",
    "adjudicaciones_oportunidades": "services.pursuit_awards.notify_detected_awards",
    "puntuaciones_acta": "services.puntuaciones_acta.encolar_pendientes",
}


@pytest.mark.parametrize("paso", [paso for paso in _AVISOS if paso != "watchlist"])
def test_un_aviso_roto_deja_correr_a_los_demas(monkeypatch: pytest.MonkeyPatch, paso: str) -> None:
    """Los secundarios solo cuentan; las reglas sin evaluar ponen además el paso en error."""
    corridos: list[str] = []

    def _anota(nombre: str) -> Callable[[], int]:
        return lambda: corridos.append(nombre) or 0

    for nombre, destino in _AVISOS.items():
        monkeypatch.setattr(destino, _roto if nombre == paso else _anota(nombre))

    if paso == "reglas":
        with pytest.raises(RuntimeError, match="reglas de watchlist"):
            pipeline_pasos_impl._run_watchlist_notify()
    else:
        with cuenta("pipeline_runs", paso):
            pipeline_pasos_impl._run_watchlist_notify()

    assert corridos == [nombre for nombre in _AVISOS if nombre != paso]


def test_los_recordatorios_que_fallan_por_dentro_cuentan(monkeypatch: pytest.MonkeyPatch) -> None:
    """``check_all_users_deadlines`` no propaga: sin contarlos, el healthcheck no los vería."""
    monkeypatch.setattr(recordatorios._repo_watchlist, "usuarios_con_favoritos", lambda: [1])
    monkeypatch.setattr(recordatorios._repo_watchlist, "favoritos_con_organizacion", _roto)
    monkeypatch.setattr(recordatorios.PursuitRepository, "deadline_rows", _roto)
    monkeypatch.setattr(recordatorios, "hitos_pendientes", _roto)
    monkeypatch.setattr("db.radar_dismissals.pospuestos_vencidos", _roto)

    with cuenta("pipeline_runs", "recordatorios_plazo", veces=4):
        assert recordatorios.check_all_users_deadlines() == 0


def test_una_oportunidad_sin_preparar_cuenta(monkeypatch: pytest.MonkeyPatch) -> None:
    fila = {
        "pursuit_id": 1,
        "organization_id": "no-es-un-id",
        "licitacion_id": "LIC-1",
        "responsible_user_id": 3,
        "responsible_email": "ana@example.com",
    }
    monkeypatch.setattr(recordatorios.PursuitRepository, "deadline_rows", lambda *_, **__: [fila])
    with cuenta("pipeline_runs", "recordatorios_plazo"):
        assert recordatorios.check_pursuit_deadlines() == 0


def test_el_aviso_de_un_paso_roto_que_no_sale_cuenta(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("observability.alerts.notify", _roto)
    with cuenta("pipeline_runs", "aviso_paso"):
        pipeline_cierre._notify_step_failure("dlq_retry", RuntimeError("roto"))


@pytest.mark.parametrize(
    ("paso", "funcion", "args"),
    [
        ("fetch_revivir", "_revivir_descargas_fallidas", ()),
        ("embed_paginas", "_paginas_del_documento", (7,)),
        ("fetch_marcar_error", "_marcar_error_inesperado", ({"id": 7}, ValueError("bytes NUL"))),
    ],
)
def test_las_fases_de_pliegos_cuentan_lo_que_capturan(
    paso: str, funcion: str, args: tuple[Any, ...]
) -> None:
    repo = MagicMock(revivir_descargas_fallidas=_roto, inicios_de_pagina=_roto, mark_error=_roto)
    with cuenta("documentos_embeddings", paso):
        getattr(documentos_embeddings, funcion)(repo, *args)
    assert _eventos(f"documentos_embeddings:{paso}")
