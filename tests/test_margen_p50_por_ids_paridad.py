"""La señal de margen: conteo agregado por origen y p50 solo de los ids que se puntúan.

La muestra lleva los casos que se colarían en una lectura a la ligera: filas del
modelo y del baseline, filas por lote (no son la señal del expediente), un p50 NaN
y predicciones de licitaciones que no se puntúan.
"""

from __future__ import annotations

import math
from collections.abc import Iterator
from dataclasses import replace
from unittest.mock import patch

import pandas as pd
import pytest

from services.analytics import scoring as sc_mod
from services.analytics import scoring_signals as ss
from services.analytics.scoring_signals import MargenStats
from tests.escenarios import sembrar_licitacion

#: (licitacion_id, lote_numero, p50, model_version)
_PREDICCIONES: list[tuple[str, str | None, float, int | None]] = [
    ("PAR-MOD-1", None, 0.12, 3),
    ("PAR-MOD-2", None, 0.45, 3),
    ("PAR-BASE-1", None, 0.20, None),
    ("PAR-NAN", None, math.nan, None),
    ("PAR-MOD-1", "1", 0.90, 3),
    ("PAR-MOD-1", "2", 0.01, 3),
    ("PAR-FUERA", None, 0.33, 3),
]
#: PAR-SIN no tiene predicción y cae a la media del segmento. PAR-NAN no se puntúa:
#: un p50 NaN no tiene score entero.
_PUNTUADAS = ["PAR-MOD-1", "PAR-MOD-2", "PAR-BASE-1", "PAR-SIN"]
_P50_DEL_EXPEDIENTE = {"PAR-MOD-1": 0.12, "PAR-MOD-2": 0.45, "PAR-BASE-1": 0.20}


@pytest.fixture(autouse=True)
def _sin_cache_de_senales() -> Iterator[None]:
    ss.clear_scoring_signals_cache()
    yield
    ss.clear_scoring_signals_cache()


@pytest.fixture
def muestra(tmp_db) -> None:
    from db.database import connect

    for lic in (*_PUNTUADAS, "PAR-NAN", "PAR-FUERA"):
        sembrar_licitacion(
            lic,
            f"Servicio {lic}",
            organo_contratacion=None,
            fecha_limite="2099-12-31T00:00:00+00:00",
        )
    with connect() as c:
        for lic, lote, p50, version in _PREDICCIONES:
            c.execute(
                "INSERT INTO predicciones_baja (licitacion_id, lote_numero, p10, p50, p90, "
                "model_version, computed_at) VALUES (%s, %s, 0, %s, 1, %s, '2026-11-30')",
                (lic, lote, p50, version),
            )


def test_sin_predicciones_contadas_no_consulta() -> None:
    stats = MargenStats(baja_media_global=0.2, status="ok")
    with patch.object(ss._repo_predicciones, "baja_p50_por_ids") as lectura:
        assert ss.con_p50_del_lote(stats, ["X"]) is stats
    lectura.assert_not_called()


def test_si_la_lectura_falla_el_margen_queda_en_error() -> None:
    stats = MargenStats(baja_media_global=0.2, status="ok", n_baseline=4)
    with patch.object(ss._repo_predicciones, "baja_p50_por_ids", side_effect=RuntimeError):
        con = ss.con_p50_del_lote(stats, ["X"])
    assert con.status == ss.SIGNAL_ERROR
    assert con.p50_por_licitacion == {}
    assert con.baja_media_global == 0.2


def test_cuenta_por_origen_y_lee_el_p50_solo_de_los_ids_pedidos(muestra: None) -> None:
    stats = ss._load_margen_stats_raw()
    assert (stats.n_modelo, stats.n_baseline) == (3, 2)
    assert stats.p50_por_licitacion == {}

    con = ss.con_p50_del_lote(stats, [*_PUNTUADAS, "PAR-NAN"])
    esperado = {**_P50_DEL_EXPEDIENTE, "PAR-NAN": math.nan}
    assert con.p50_por_licitacion == pytest.approx(esperado, nan_ok=True)
    assert (con.status, con.n_modelo) == (stats.status, 3)


def test_el_score_es_el_de_leer_todas_las_predicciones(muestra: None) -> None:
    """Las filas por lote y las de fuera del lote puntuado no cambian score ni banda."""
    from db.repositories.aggregates import AggregateRepository

    df = pd.DataFrame(AggregateRepository().licitaciones_by_ids(_PUNTUADAS))
    df = df.assign(
        importe=pd.to_numeric(df["importe"], errors="coerce"),
        fecha_limite_dt=pd.to_datetime(df["fecha_limite"], errors="coerce", utc=True),
    )

    def puntuar() -> dict[str, dict]:
        filas = sc_mod.score_dataframe(df, df).to_dict("records")
        return {fila["id_externo"]: fila for fila in filas}

    por_ids = puntuar()
    todas = {**_P50_DEL_EXPEDIENTE, "PAR-NAN": math.nan, "PAR-FUERA": 0.33}
    with patch.object(
        sc_mod,
        "con_p50_del_lote",
        side_effect=lambda stats, _ids: replace(stats, p50_por_licitacion=todas),
    ):
        assert puntuar() == por_ids
    # El p50 llega al score: misma fila salvo la baja (12 % frente a 45 %).
    assert por_ids["PAR-MOD-1"]["score"] > por_ids["PAR-MOD-2"]["score"]
