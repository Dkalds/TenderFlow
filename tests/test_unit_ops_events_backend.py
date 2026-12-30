"""``observability/ops_events.py``: el buffer y el flush a Postgres (ADR-019, ADR-021).

``flush_events`` traga todos los errores por diseño, así que un fallo suyo no se
ve por su efecto: se fija el contrato de cada pieza. El check que lee la tabla
está en ``test_ops_events.py``.
"""

from __future__ import annotations

import json
import threading
from unittest.mock import MagicMock

import psycopg
import pytest

from config import settings
from observability import ops_events
from scheduler import pipeline_pasos_impl


@pytest.fixture()
def escritor(monkeypatch) -> MagicMock:
    """``_flush_postgres``: el único que toca la base."""
    doble = MagicMock()
    monkeypatch.setattr(ops_events, "_flush_postgres", doble)
    return doble


def _tipos() -> list[object]:
    return [e["event_type"] for e in ops_events._buffer]


# ── Buffer ──────────────────────────────────────────────────────────────────


def test_el_buffer_tiene_tope():
    for i in range(250):
        ops_events.record_event(f"evt_{i}")
    assert _tipos() == [f"evt_{i}" for i in range(50, 250)]


def test_record_event_admite_hilos():
    hilos = [
        threading.Thread(target=ops_events.record_event, args=(f"evt_{i}",)) for i in range(50)
    ]
    for hilo in hilos:
        hilo.start()
    for hilo in hilos:
        hilo.join()
    assert sorted(_tipos()) == sorted(f"evt_{i}" for i in range(50))


def test_writers_high_se_emite_por_encima_de_tres_y_una_vez_por_minuto(monkeypatch):
    monkeypatch.setattr(ops_events, "_last_writers_high", float("-inf"))
    ops_events.record_writers_high_if_needed(3)
    assert _tipos() == []
    ops_events.record_writers_high_if_needed(4)
    ops_events.record_writers_high_if_needed(5)
    assert _tipos() == ["writers_high"]


# ── Flush ───────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("vaciar", [ops_events.flush_events, ops_events._piggyback_flush])
def test_el_flush_entrega_el_buffer_y_solo_si_hay_algo(escritor, vaciar):
    """``record_event`` no toca la base: solo escribe el flush, propio o a rebufo
    del commit de otra conexión."""
    vaciar()
    ops_events.record_event("test_event", value=1.0)
    escritor.assert_not_called()

    vaciar()
    escritor.assert_called_once()
    (evento,) = escritor.call_args.args[0]
    assert (evento["event_type"], evento["value"]) == ("test_event", 1.0)
    assert _tipos() == []


def test_un_flush_fallido_no_propaga_y_deja_rastro_una_vez(monkeypatch, escritor):
    """Se llama desde ``atexit`` y en cada commit: ni puede lanzar, ni avisar cada
    vez, ni callar del todo."""
    escritor.side_effect = RuntimeError("sin CA")
    log = MagicMock()
    monkeypatch.setattr(ops_events, "_aviso_flush_emitido", False)
    monkeypatch.setattr(ops_events, "log", log)

    for _ in range(3):
        ops_events.record_event("test_event")
        ops_events.flush_events()

    log.warning.assert_called_once()
    assert log.warning.call_args.args[0] == "ops_events_flush_failed"


def test_la_conexion_propia_lleva_la_ca_de_la_conexion_del_pool(monkeypatch):
    """Con ``sslmode=verify-full`` y sin ``sslrootcert``, libpq no encuentra la CA
    y no llega ningún evento."""
    monkeypatch.setattr(settings, "DATABASE_SSL_ROOT_CERT", "db/certs/prod-ca-2021.crt")
    monkeypatch.setattr(settings, "DB_CONNECT_TIMEOUT", 10)
    conectar = MagicMock()
    monkeypatch.setattr(psycopg, "connect", conectar)

    ops_events._flush_postgres([{"ts": "t", "event_type": "e", "value": None}])

    kwargs = conectar.call_args.kwargs
    assert kwargs["sslrootcert"] == "db/certs/prod-ca-2021.crt"
    # El flush es best-effort: no espera lo que espera una conexión del pool.
    assert kwargs["connect_timeout"] == 5


# ── El paso tech_signal_merge deja su contador ──────────────────────────────


@pytest.mark.parametrize("falla", [None, "vetadas", "sin_senal"])
def test_tech_signal_merge_deja_las_reparaciones_en_ops_events(monkeypatch, falla):
    """El paso se retira con «cero reparaciones en siete días, medido en
    ``ops_events``». Deshacer etiquetas corre antes: un fallo suyo no puede dejar la
    pasada sin la otra mitad, sin merge ni sin un evento que lo diga."""
    merge = MagicMock(
        return_value={
            "licitaciones_merged": 3,
            "events_emitted": 1,
            "errors": 0,
            "licitaciones_candidatas": 3,
            "licitaciones_reparadas": 2,
        }
    )
    record = MagicMock()
    for que in ("vetadas", "sin_senal"):
        error = RuntimeError("statement timeout") if que == falla else None
        monkeypatch.setattr(
            f"services.tech_signal.deshacer_etiquetas_{que}",
            MagicMock(return_value=3, side_effect=error),
        )
    monkeypatch.setattr("services.tech_signal.merge_doc_signals", merge)
    monkeypatch.setattr(pipeline_pasos_impl, "record_event", record)

    pipeline_pasos_impl._run_tech_signal_merge()

    # Sin ids barre los pendientes: la única pasada en la que «reparada» lo es.
    merge.assert_called_once_with()
    record.assert_called_once()
    assert record.call_args.args == (pipeline_pasos_impl.EVENTO_TECH_SIGNAL_MERGE,)
    assert record.call_args.kwargs["value"] == 2.0
    detalle = json.loads(record.call_args.kwargs["detail"])
    assert detalle["licitaciones_candidatas"] == 3
    assert "elapsed_ms" in detalle
    assert detalle["deshechas"] == {q: 3 for q in ("vetadas", "sin_senal") if q != falla}
    assert detalle["fallos"] == ({falla: "RuntimeError: statement timeout"} if falla else {})
