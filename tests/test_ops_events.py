"""El healthcheck lee ``ops_events``. El buffer y el flush: ``test_unit_ops_events_backend.py``."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from db.database import connect
from observability.alerts import AVISO_OPERADOR
from observability.errores import UMBRAL_REPETIDO
from observability.mailer import EVENTO_CORREO_FALLIDO
from scheduler.healthcheck import run_check


def _sembrar(evento: str, *, horas: int = 1, veces: int = 1) -> None:
    ts = (datetime.now(UTC) - timedelta(hours=horas)).isoformat()
    with connect() as c:
        c.execute(
            "INSERT INTO ops_events (ts, event_type, value) "
            "SELECT %s, %s, 1 FROM generate_series(1, %s)",
            (ts, evento, veces),
        )


def _check() -> dict[str, Any]:
    return run_check(freshness_hours=9999, dlq_threshold=9999)


@pytest.fixture()
def con_corpus(tmp_db, monkeypatch) -> None:
    """La vista pública tiene corpus, sin sembrarlo ni refrescarla."""
    monkeypatch.setattr("scheduler.healthcheck._comprobar_vista_canonicas", lambda *_a: True)


@pytest.mark.parametrize(
    ("evento", "veces", "aviso"),
    [("write_slow", 20, "write_slow_high:20"), ("writers_high", 1, "writers_high:1")],
    ids=["write_slow", "writers_high"],
)
def test_avisa_en_cuanto_los_eventos_llegan_al_umbral(tmp_db, evento, veces, aviso):
    _sembrar(evento, veces=veces)

    result = _check()

    assert aviso in result["warnings"]
    assert {"name": f"ops_events_{evento}", "ok": False} in result["checks"]


def test_avisa_de_errores_capturados_repetidos(tmp_db):
    """El espejo de ``*ErroresCapturados`` para los procesos efímeros."""
    _sembrar("error_capturado:scraper_conector:dedupe", veces=UMBRAL_REPETIDO)
    _sembrar("error_capturado:pipeline_runs:competitor_alerts")

    result = _check()

    assert f"errores_capturados:scraper_conector:dedupe:{UMBRAL_REPETIDO}" in result["warnings"]
    assert not any("pipeline_runs" in w for w in result["warnings"])
    assert {"name": "ops_events_errores_capturados", "ok": False} in result["checks"]


def test_sin_eventos_ni_corpus_no_avisa_de_nada(tmp_db):
    """Un entorno nuevo no emite nada y no es una avería."""
    result = _check()
    for aviso in ("write_slow", "writers_high", "ops_events_sin_eventos_24h"):
        assert not any(aviso in w for w in result["warnings"])
    assert {"name": "ops_events_recientes", "ok": True} in result["checks"]


@pytest.mark.parametrize(("horas", "recientes"), [(48, 0), (10, 1)])
def test_con_corpus_avisa_si_pasa_un_dia_sin_eventos(con_corpus, horas, recientes):
    """Corpus publicándose y tabla vacía es que el flush falla."""
    _sembrar("mv_canonicas_refresh", horas=horas)

    result = _check()

    assert ("ops_events_sin_eventos_24h" in result["warnings"]) is not bool(recientes)
    assert {"name": "ops_events_recientes", "ok": bool(recientes)} in result["checks"]
    assert result["info"]["ops_events_24h"] == recientes
    assert result["info"]["ops_events_6h"] == {}


def test_los_avisos_del_propio_chequeo_no_tapan_el_silencio(con_corpus):
    """Su correo deja evento: si contara, el aviso se apagaría solo al darse."""
    _sembrar(AVISO_OPERADOR, veces=UMBRAL_REPETIDO)

    result = _check()

    assert "ops_events_sin_eventos_24h" in result["warnings"]
    assert not any(w.startswith("errores_capturados") for w in result["warnings"])


def test_un_correo_fallido_no_tapa_el_silencio(con_corpus):
    """Lo deja el propio aviso del healthcheck: con el correo roto, no volvería a avisar."""
    _sembrar(EVENTO_CORREO_FALLIDO)

    assert "ops_events_sin_eventos_24h" in _check()["warnings"]


def test_si_no_se_pueden_leer_se_dice_que_no_se_midio(tmp_db, monkeypatch):
    """Sin el aviso, el chequeo salía en verde sin haber mirado los fallos repetidos."""

    def _caida(*_a: object) -> None:
        raise RuntimeError("la base no contesta")

    monkeypatch.setattr("scheduler.healthcheck.sql.ops_events_por_tipo", _caida)

    assert "ops_events_no_medido" in _check()["warnings"]


@pytest.mark.schema_propio  # tira `ops_events`
def test_la_tabla_ausente_se_informa_y_no_rompe(tmp_db):
    with connect() as c:
        c.execute("DROP TABLE IF EXISTS ops_events")
    assert _check()["info"]["ops_events_missing"] is True
