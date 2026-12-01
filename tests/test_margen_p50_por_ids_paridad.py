"""C3.2 — la señal de margen ya no carga ``predicciones_baja`` entera.

``PrediccionesRepository.baja_p50_con_origen`` leía todas las predicciones por
expediente a un dict cacheado para usar, por request, el p50 de las licitaciones
puntuadas y dos conteos por origen. Son ahora un conteo agregado
(``baja_conteo_por_origen``) y una lectura por ids (``baja_p50_por_ids``).

Estos tests comparan las dos formas sobre la misma muestra sembrada en Postgres,
con los casos que las separarían si se implementaran a la ligera: filas del
modelo y del baseline, filas por lote (no son la señal del expediente), un p50
NaN y predicciones de licitaciones que no se puntúan.
"""

from __future__ import annotations

import math
from unittest.mock import patch

import pandas as pd
import pytest

from services.analytics import scoring as sc_mod
from services.analytics.scoring_signals import (
    MargenStats,
    _load_margen_stats_raw,
    clear_scoring_signals_cache,
    load_margen_stats,
)

_COMPUTED = "2026-11-30T00:00:00+00:00"
_VIVA = "2099-12-31T00:00:00+00:00"

#: (licitacion_id, lote_numero, p50, model_version)
_PREDICCIONES: list[tuple[str, str | None, float, int | None]] = [
    ("PAR-MOD-1", None, 0.12, 3),
    ("PAR-MOD-2", None, 0.45, 3),
    ("PAR-BASE-1", None, 0.20, None),
    ("PAR-NAN", None, math.nan, None),
    # El expediente PAR-MOD-1 tiene además lotes: no son su señal.
    ("PAR-MOD-1", "1", 0.90, 3),
    ("PAR-MOD-1", "2", 0.01, 3),
    # Predicción de una licitación que no está en el lote puntuado.
    ("PAR-FUERA", None, 0.33, 3),
]
#: Lo que se puntúa: PAR-SIN no tiene predicción y cae a la media del segmento.
_PUNTUADAS = ["PAR-MOD-1", "PAR-MOD-2", "PAR-BASE-1", "PAR-NAN", "PAR-SIN"]


@pytest.fixture(autouse=True)
def _sin_cache_de_senales():
    clear_scoring_signals_cache()
    yield
    clear_scoring_signals_cache()


@pytest.fixture
def muestra(tmp_db) -> None:
    from db.database import connect

    with connect() as c:
        for lic in {*_PUNTUADAS, "PAR-FUERA"}:
            c.execute(
                "INSERT INTO licitaciones (id_externo, titulo, cpv, importe, estado, "
                "fecha_limite, fecha_extraccion) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (lic, f"Servicio {lic}", "72000000", 100_000.0, "ADM", _VIVA, _COMPUTED),
            )
        for lic, lote, p50, version in _PREDICCIONES:
            c.execute(
                "INSERT INTO predicciones_baja (licitacion_id, lote_numero, p10, p50, p90, "
                "model_version, computed_at) VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (lic, lote, 0.0, p50, 1.0, version, _COMPUTED),
            )


# ── Referencia: la lectura que se sustituyó ─────────────────────────────────


def _lectura_antigua() -> tuple[dict[str, float], int, int]:
    """``baja_p50_con_origen`` y su bucle en ``_load_margen_stats_raw``, tal cual eran."""
    from db.database import connect_read
    from db.repositories.base import rows_to_dicts

    with connect_read() as c:
        filas = rows_to_dicts(
            c.execute(
                "SELECT licitacion_id, p50, model_version FROM predicciones_baja "
                "WHERE lote_numero IS NULL"
            )
        )
    p50: dict[str, float] = {}
    n_modelo = n_baseline = 0
    for r in filas:
        if r["licitacion_id"] is None or r["p50"] is None:
            continue
        p50[str(r["licitacion_id"])] = float(r["p50"])
        if r.get("model_version") is None:
            n_baseline += 1
        else:
            n_modelo += 1
    return p50, n_modelo, n_baseline


def _iguales(a: dict[str, float], b: dict[str, float]) -> bool:
    """Igualdad de dicts que trata NaN como igual a NaN."""
    return a.keys() == b.keys() and all(
        (math.isnan(a[k]) and math.isnan(b[k])) or a[k] == b[k] for k in a
    )


# ── con_p50_del_lote, sin BD ────────────────────────────────────────────────


def test_sin_predicciones_contadas_no_consulta() -> None:
    from services.analytics import scoring_signals as ss

    stats = MargenStats(baja_media_global=0.2, status="ok")
    with patch.object(ss._repo_predicciones, "baja_p50_por_ids") as lectura:
        assert ss.con_p50_del_lote(stats, ["X"]) is stats
    lectura.assert_not_called()


def test_rellena_el_p50_de_los_ids_del_lote() -> None:
    from services.analytics import scoring_signals as ss

    stats = MargenStats(status="ok", n_modelo=1)
    with patch.object(
        ss._repo_predicciones, "baja_p50_por_ids", return_value={"X": 0.1}
    ) as lectura:
        con = ss.con_p50_del_lote(stats, ["X", "Y"])
    lectura.assert_called_once_with(["X", "Y"])
    assert con.p50_por_licitacion == {"X": 0.1}
    assert (con.status, con.n_modelo) == ("ok", 1)


def test_si_la_lectura_falla_el_margen_queda_en_error() -> None:
    from services.analytics import scoring_signals as ss

    stats = MargenStats(baja_media_global=0.2, status="ok", n_baseline=4)
    with patch.object(ss._repo_predicciones, "baja_p50_por_ids", side_effect=RuntimeError):
        con = ss.con_p50_del_lote(stats, ["X"])
    assert con.status == ss.SIGNAL_ERROR
    assert con.p50_por_licitacion == {}
    assert con.baja_media_global == 0.2


# ── Paridad ─────────────────────────────────────────────────────────────────


def test_conteo_por_origen_igual_que_la_lectura_entera(muestra: None) -> None:
    _, n_modelo, n_baseline = _lectura_antigua()

    stats = _load_margen_stats_raw()

    assert (stats.n_modelo, stats.n_baseline) == (n_modelo, n_baseline) == (3, 2)
    assert stats.p50_por_licitacion == {}


def test_p50_por_ids_igual_que_el_dict_entero_restringido_al_lote(muestra: None) -> None:
    from db.repositories.predicciones import PrediccionesRepository

    antiguo, _, _ = _lectura_antigua()

    nuevo = PrediccionesRepository().baja_p50_por_ids(_PUNTUADAS)

    esperado = {k: v for k, v in antiguo.items() if k in _PUNTUADAS}
    assert _iguales(nuevo, esperado)
    assert nuevo["PAR-MOD-1"] == pytest.approx(0.12)


def test_score_igual_con_la_lectura_entera_y_por_ids(muestra: None) -> None:
    """El score y la banda de cada fila no cambian: es el contrato que se conserva."""
    from db.repositories.aggregates import AggregateRepository

    # Sin PAR-NAN: un p50 NaN no tiene score entero y el scoring lanza, con las
    # dos lecturas (`test_un_p50_nan_revienta_igual_que_antes`).
    ids = [i for i in _PUNTUADAS if i != "PAR-NAN"]
    df = pd.DataFrame(AggregateRepository().licitaciones_by_ids(ids))
    df = df.assign(
        importe=pd.to_numeric(df["importe"], errors="coerce"),
        fecha_limite_dt=pd.to_datetime(df["fecha_limite"], errors="coerce", utc=True),
    )

    nuevo = sc_mod.score_dataframe(df, df)

    antiguo_p50, n_modelo, n_baseline = _lectura_antigua()
    vigente = load_margen_stats()
    antiguas = MargenStats(
        p50_por_licitacion=antiguo_p50,
        baja_media_por_cpv4=vigente.baja_media_por_cpv4,
        baja_media_global=vigente.baja_media_global,
        status=vigente.status,
        n_modelo=n_modelo,
        n_baseline=n_baseline,
    )

    def sin_lectura_por_ids(stats: MargenStats, _ids: list[str]) -> MargenStats:
        return stats

    with (
        patch.object(sc_mod, "load_margen_stats", return_value=antiguas),
        patch.object(sc_mod, "con_p50_del_lote", side_effect=sin_lectura_por_ids),
    ):
        antiguo = sc_mod.score_dataframe(df, df)

    por_id = nuevo.set_index("id_externo")["score"]
    # El p50 llega al score: misma fila salvo la baja (12 % frente a 45 %).
    assert por_id["PAR-MOD-1"] > por_id["PAR-MOD-2"]
    assert nuevo.sort_values("id_externo").to_dict("records") == antiguo.sort_values(
        "id_externo"
    ).to_dict("records")
