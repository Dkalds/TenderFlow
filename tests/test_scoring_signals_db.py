"""SQL de las señales de scoring, contra Postgres.

Ejecutan las queries de verdad porque sus loaders degradan a neutro en silencio:
una columna inexistente dejó la señal de margen muerta durante semanas, con
todos los tests en verde sobre loaders doblados.
"""

from __future__ import annotations

from functools import partial
from typing import Any

import pytest

import services.analytics.scoring_signals as sig_mod
from db.database import connect
from db.repositories.aggregates import AggregateRepository
from db.repositories.kpi_snapshots import read_bajas_snapshot, read_competencia_snapshot
from scheduler.kpi_precompute import run_kpi_precompute
from services.analytics.scoring_signals import (
    _load_competencia_stats_raw,
    _load_importe_percentiles_raw,
    _load_margen_stats_raw,
    con_p50_del_lote,
)
from tests.ml_comun import (
    sembrar_adjudicacion,
    sembrar_licitacion,
    sembrar_lote,
    sembrar_prediccion,
)

pytestmark = pytest.mark.usefixtures("tmp_db")

# Plazo lejano: el loader real corta con el reloj del sistema.
_VIVA = "2099-12-31T00:00:00+00:00"
_RECIENTE = "2026-05-01"


def _sembrar(
    *ofertas: int,
    importe: float = 80_000.0,
    fecha: str = _RECIENTE,
    **campos: Any,
) -> None:
    """Un expediente de 100.000 € adjudicado por cada número de ofertas."""
    with connect() as c:
        for i, n in enumerate(ofertas):
            sembrar_licitacion(c, f"L-{i}", **campos)
            sembrar_adjudicacion(c, f"L-{i}", importe, n_ofertas=n, fecha=fecha)


def test_competencia_agrega_ofertas_por_cpv4() -> None:
    _sembrar(3, 4, 5)

    stats = _load_competencia_stats_raw()

    assert stats.media_por_cpv4["7200"] == pytest.approx(4.0)
    assert stats.media_global == pytest.approx(4.0)


def test_competencia_toma_el_maximo_por_licitacion_multilote() -> None:
    """Un expediente con varias adjudicaciones cuenta una vez, no una por lote."""
    _sembrar(9, 3, 3)
    with connect() as c:
        for n_ofertas in (2, 1):
            sembrar_adjudicacion(c, "L-0", 80_000, n_ofertas=n_ofertas, fecha=_RECIENTE)

    assert _load_competencia_stats_raw().media_por_cpv4["7200"] == pytest.approx((9 + 3 + 3) / 3)


def test_competencia_exige_tres_licitaciones_por_segmento() -> None:
    _sembrar(2, 2, cpv="48000000")

    stats = _load_competencia_stats_raw()

    assert "4800" not in stats.media_por_cpv4
    # La global sí las cuenta: es el fallback cuando el segmento no da muestra.
    assert stats.media_global == pytest.approx(2.0)


@pytest.mark.parametrize(
    "ajeno",
    [
        pytest.param({"fecha": "2019-01-01"}, id="fuera de los 24 meses"),
        pytest.param({"analysis_universe": "watched_company_awards_observed"}, id="otro universo"),
    ],
)
def test_competencia_no_cuenta_lo_ajeno_al_radar(ajeno: dict[str, str]) -> None:
    _sembrar(8, 8, 8, **ajeno)

    stats = _load_competencia_stats_raw()

    assert stats.media_por_cpv4 == {}
    assert stats.media_global is None


def test_margen_lee_las_predicciones_por_licitacion() -> None:
    """El loader cacheado solo las cuenta; el p50 se lee por ids del lote puntuado."""
    with connect() as c:
        sembrar_licitacion(c, "PRED-1")
        sembrar_prediccion(c, "PRED-1", 0.05, 0.18, 0.30, version=None)

    stats = _load_margen_stats_raw()

    assert (stats.n_modelo, stats.n_baseline) == (0, 1)
    assert con_p50_del_lote(stats, ["PRED-1"]).p50_por_licitacion["PRED-1"] == pytest.approx(0.18)


def test_margen_historico_por_cpv4_es_fraccion_y_descarta_pares_imposibles() -> None:
    """En 0-1, porque el scoring la divide entre 0.40. ``VALID_PAIR_LOTE`` deja fuera
    un adjudicado que supera el presupuesto en más del 50 %."""
    _sembrar(1, 1, 1, importe=75_000.0)
    with connect() as c:
        sembrar_licitacion(c, "OUT-X")
        sembrar_adjudicacion(c, "OUT-X", 400_000.0, fecha=_RECIENTE)

    stats = _load_margen_stats_raw()

    assert stats.baja_media_por_cpv4["7200"] == pytest.approx(0.25)
    assert stats.baja_media_global == pytest.approx(0.25)


def test_margen_usa_el_presupuesto_del_lote_no_el_del_expediente() -> None:
    """Dos lotes de 50.000 € adjudicados en 40.000 € son una baja del 20 %; contra
    los 100.000 € del expediente saldría un 60 %."""
    with connect() as c:
        for lic in ("LOTE-0", "LOTE-1", "LOTE-2"):
            sembrar_licitacion(c, lic)
            for numero in ("1", "2"):
                lote_id = sembrar_lote(c, lic, numero, 50_000.0)
                sembrar_adjudicacion(c, lic, 40_000.0, lote_id=lote_id, fecha=_RECIENTE)

    assert _load_margen_stats_raw().baja_media_por_cpv4["7200"] == pytest.approx(0.20)


def test_margen_sin_datos_devuelve_stats_vacias_sin_reventar() -> None:
    stats = _load_margen_stats_raw()

    assert stats.p50_por_licitacion == {}
    assert stats.baja_media_por_cpv4 == {}
    assert stats.baja_media_global is None


# 1, 2 y 4 ofertas: una media periódica, que no cabe exacta en JSON.
_sembrar_competencia_y_baja = partial(_sembrar, 1, 2, 4, importe=77_777.0)


def test_las_senales_precalculadas_son_las_calculadas_en_vivo(monkeypatch) -> None:
    """Mismo valor por los dos caminos, y con el snapshot no se lanza la consulta cara."""
    _sembrar_competencia_y_baja()
    en_vivo = _load_competencia_stats_raw(), _load_margen_stats_raw()
    assert en_vivo[0].media_por_cpv4 and en_vivo[1].baja_media_por_cpv4

    run_kpi_precompute()

    def _recalculado(*_a: object, **_kw: object) -> None:
        raise AssertionError("recalculada en vivo")

    monkeypatch.setattr(sig_mod._repo, "competencia_ofertas_por_cpv4", _recalculado)
    monkeypatch.setattr(sig_mod, "bajas_medias_del_scoring", _recalculado)

    assert (_load_competencia_stats_raw(), _load_margen_stats_raw()) == en_vivo


def test_con_el_precalculo_caducado_las_senales_salen_en_vivo() -> None:
    run_kpi_precompute()  # BD vacía: si se sirviera, no habría segmentos
    _sembrar_competencia_y_baja()
    assert _load_competencia_stats_raw().media_por_cpv4 == {}

    with connect() as c:
        c.execute("UPDATE kpi_snapshots SET computed_at = '2020-01-01T00:00:00+00:00'")

    assert read_competencia_snapshot() is None
    assert read_bajas_snapshot() is None
    assert "7200" in _load_competencia_stats_raw().media_por_cpv4
    assert "7200" in _load_margen_stats_raw().baja_media_por_cpv4


def test_percentiles_solo_cuentan_las_oportunidades_vivas() -> None:
    """La referencia de la dimensión importe es el mercado abierto de hoy."""
    with connect() as c:
        for i in range(60):
            sembrar_licitacion(
                c, f"VIVA-{i:03d}", 1_000.0 * (i + 1), estado="ADM", fecha_limite=_VIVA
            )
        # Ruido que el predicado debe excluir: adjudicada, vencida y sin plazo.
        for lic, estado, plazo in (
            ("CERRADA", "ADJ", _VIVA),
            ("VENCIDA", "ADM", "2020-01-01T00:00:00Z"),
            ("SIN-PLAZO", "ADM", None),
        ):
            sembrar_licitacion(c, lic, 99_000_000.0, estado=estado, fecha_limite=plazo)
        # Un 0 es «no informado»: diez bajarían el P10 a 0.
        for i in range(10):
            sembrar_licitacion(c, f"CERO-{i}", 0.0, estado="ADM", fecha_limite=_VIVA)

    p10, p90, n = AggregateRepository().importe_percentiles_universo(hoy_iso="2026-08-12")

    assert n == 60
    assert p90 < 99_000_000.0
    # percentile_cont interpola: 0.10 * (60-1) = 5.9 → entre 6.000 y 7.000.
    assert p10 == pytest.approx(6_900.0)


def test_percentiles_caen_al_global_si_el_universo_es_minusculo() -> None:
    with connect() as c:
        sembrar_licitacion(c, "UNA", 5_000.0, estado="ADM", fecha_limite=_VIVA)
        for i in range(10):
            sembrar_licitacion(c, f"HIST-{i}", 1_000.0 * (i + 1), estado="ADM")
            sembrar_licitacion(c, f"CERO-{i}", 0.0, estado="ADM")

    pct = _load_importe_percentiles_raw()

    assert pct.fuente == "global"
    assert pct.p90 > pct.p10 >= 1_000.0
