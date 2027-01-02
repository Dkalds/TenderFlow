"""Modelo de baja por lote, sin base de datos: batch, upsert, desglose y backtest.

El default no se mueve: el batch agregado escribe la fila del expediente y el de
por lote solo corre con ``ML_BAJA_POR_LOTE``. El SQL real está en
``tests/test_ml_calibration_lote.py``.
"""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

import services.ml.scoring as scoring
from api.routes.predicciones import PrediccionBajaResult, get_prediccion_baja
from config import settings
from db.repositories import predicciones as predicciones_repo
from scheduler.jobs import ml_predicciones
from services.ml.comparacion_lote import _metricas, comparar_sobre_pares
from services.ml.features import FilaDataset, _como_lote
from tests.ml_comun import fila_sintetica


def _fila(lote: str | None) -> FilaDataset:
    return FilaDataset("E1", fecha="2026-09-01", features={}, lote_numero=lote)


@pytest.mark.parametrize(
    ("por_lote", "lotes_de_las_filas", "escritos"),
    [
        pytest.param(False, [None], [None], id="agregado"),
        # Una fila con lote en el camino agregado rompería la unicidad agregada.
        pytest.param(False, ["7"], [None], id="agregado_no_hereda_el_lote"),
        pytest.param(True, ["1", "2"], ["1", "2"], id="por_lote"),
    ],
)
def test_el_batch_escribe_en_su_granularidad(monkeypatch, por_lote, lotes_de_las_filas, escritos):
    """Sin modelo activo: baseline, ``model_version`` NULL."""
    features = MagicMock(return_value=[_fila(lote) for lote in lotes_de_las_filas])
    repo = MagicMock()
    repo.guardar_baja.side_effect = len
    buscar_modelo = MagicMock(return_value=None)
    monkeypatch.setattr(scoring, "features_licitaciones_abiertas", features)
    monkeypatch.setattr(scoring, "PrediccionesRepository", lambda: repo)
    monkeypatch.setattr(scoring, "_media_global_baja", lambda **kw: 0.2)
    monkeypatch.setattr(scoring, "_offset_baseline", lambda **kw: 0.0)
    monkeypatch.setattr("db.model_registry.get_active", buscar_modelo)

    batch = (
        scoring.score_predicciones_baja_por_lote if por_lote else scoring.score_predicciones_baja
    )
    resultado = batch()

    assert resultado["granularidad"] == ("lote" if por_lote else "expediente")
    assert features.call_args.kwargs.get("por_lote", False) is por_lote
    filas = [fila for llamada in repo.guardar_baja.call_args_list for fila in llamada.args[0]]
    assert [(f[0], f[1], f[5]) for f in filas] == [("E1", lote, None) for lote in escritos]
    if por_lote:
        buscar_modelo.assert_called_once_with("baja_model_lote")


def test_el_job_solo_corre_el_batch_por_lote_si_esta_activo_y_aisla_su_fallo(monkeypatch):
    with patch(
        "services.ml.scoring.score_predicciones_baja_por_lote", side_effect=RuntimeError("x")
    ) as batch:
        monkeypatch.setattr(settings, "ML_BAJA_POR_LOTE", False)
        assert ml_predicciones._score_baja_por_lote_si_activo() == {"status": "desactivado"}
        batch.assert_not_called()

        monkeypatch.setattr(settings, "ML_BAJA_POR_LOTE", True)
        assert ml_predicciones._score_baja_por_lote_si_activo()["status"] == "error"


def test_guardar_baja_usa_un_arbitro_por_indice_parcial():
    conexion = MagicMock()
    ctx = MagicMock()
    ctx.__enter__.return_value = conexion
    with patch.object(predicciones_repo, "connect", return_value=ctx):
        predicciones_repo.PrediccionesRepository().guardar_baja(
            [("E1", lote, 0.1, 0.2, 0.3, None, "t", None) for lote in (None, "1", "2")]
        )

    [(sql_agregado, filas_agregado), (sql_lote, filas_lote)] = [
        llamada.args for llamada in conexion.executemany.call_args_list
    ]
    assert "ON CONFLICT (licitacion_id) WHERE lote_numero IS NULL" in sql_agregado
    assert [f[1] for f in filas_agregado] == [None]
    assert "ON CONFLICT (licitacion_id, lote_numero) WHERE lote_numero IS NOT NULL" in sql_lote
    assert [f[1] for f in filas_lote] == ["1", "2"]


@pytest.mark.parametrize(
    ("importe_lote", "esperado"), [(40_000.0, 40_000.0), (None, 90_000.0), (0, 90_000.0)]
)
def test_la_fila_por_lote_toma_el_importe_del_lote_si_lo_tiene(importe_lote, esperado):
    assert _como_lote({"importe": 90_000.0, "importe_lote": importe_lote})["importe"] == esperado


# Desglose por lote en la respuesta del expediente

_LOTE = {
    "lote_id": 11,
    "lote_numero": "1",
    "p10": 0.05,
    "p50": 0.15,
    "p90": 0.25,
    "model_version": None,
    "computed_at": "2026-09-18T03:00:00+00:00",
}


def _prediccion_expediente(desglose: list[dict[str, Any]]) -> dict[str, Any]:
    repo = MagicMock()
    repo.prediccion_materializada.return_value = {
        "p10": 0.1,
        "p50": 0.2,
        "p90": 0.3,
        "model_version": 3,
        "computed_at": "2026-09-18T03:00:00+00:00",
    }
    repo.predicciones_por_lote.return_value = desglose
    with (
        patch.object(scoring, "PrediccionesRepository", return_value=repo),
        patch.object(scoring, "_baja_real", return_value=None),
        # De las dos, solo la mediana del modelo por lote merece cifra.
        patch.object(scoring, "merece_cifra", lambda modelo, _v: modelo == scoring.MODEL_NAME_LOTE),
    ):
        data = scoring.prediccion_baja("E1")
    # El expediente pide la fila agregada, sin lote.
    repo.prediccion_materializada.assert_called_once_with("E1")
    assert data is not None
    return data


def test_sin_filas_por_lote_la_respuesta_del_expediente_no_cambia():
    data = _prediccion_expediente([])
    assert "lotes" not in data
    # `exclude_unset`: la clave ni siquiera aparece serializada.
    assert "lotes" not in PrediccionBajaResult(**data).model_dump(exclude_unset=True)


def test_el_desglose_por_lote_viaja_junto_a_la_cifra_agregada():
    data = _prediccion_expediente([_LOTE, {**_LOTE, "lote_numero": "2", "model_version": 2}])
    assert data["p50"] == 0.2  # la cifra servida sigue siendo la agregada

    with patch("api.routes.predicciones.prediccion_baja", return_value=data):
        servido = asyncio.run(get_prediccion_baja("E1", _ctx={}))

    assert servido.lotes is not None
    assert [
        (x.lote_id, x.lote_numero, x.p50, x.model_version, x.serving, x.p50_fiable)
        for x in servido.lotes
    ] == [
        # El baseline es la media del segmento: nunca la mejora.
        (11, "1", 0.15, None, "baseline", False),
        (11, "2", 0.15, 2, "modelo", True),
    ]
    assert servido.p50_fiable is False


# Comparación por lote vs agregado: ``_metricas`` recibe (real, agregado, lote)


@pytest.mark.parametrize(
    ("pares", "delta", "recomendacion"),
    [
        pytest.param(
            [(0.20, 0.25, 0.20)] * 40 + [(0.10, 0.05, 0.10)] * 40,
            -0.05,
            "candidato_a_sustituir",
            id="el_lote_acierta_siempre",
        ),
        # Gana por 0.002 de media, pero el delta pareado oscila ±0.05.
        pytest.param(
            [(0.20, 0.252, 0.20)] * 20 + [(0.20, 0.20, 0.248)] * 20,
            -0.002,
            "mantener_agregado",
            id="mejora_por_debajo_de_su_ruido",
        ),
        pytest.param([(0.20, 0.20, 0.30)] * 40, 0.10, "mantener_agregado", id="el_lote_empeora"),
        pytest.param([(0.2, 0.3, 0.2)] * 5, None, "sin_datos_suficientes", id="pocos_pares"),
        pytest.param([], None, "sin_datos_suficientes", id="sin_pares"),
    ],
)
def test_metricas_recomienda_sustituir_solo_si_el_delta_supera_su_ruido(
    pares, delta, recomendacion
):
    metricas = _metricas(pares)
    assert metricas["recomendacion"] == recomendacion
    if delta is not None:
        assert metricas["delta_mae_p50"] == pytest.approx(delta)


def test_comparar_sobre_pares_sin_train_suficiente():
    res = comparar_sobre_pares(train_expediente=[], train_lote=[], eval_expediente=[], eval_lote=[])
    assert res["status"] == "datos_insuficientes"


def test_el_backtest_detecta_un_lote_que_el_agregado_promedia():
    """Un lote baja un 30 % y el otro un 5 %: el agregado solo puede dar la media,
    y el modelo por lote los separa por su CPV."""

    def bloque(desde: int, n: int, mes: int) -> tuple[list[FilaDataset], list[FilaDataset]]:
        fecha = f"2025-{mes:02d}-15"
        exp, lotes = [], []
        for i in range(desde, desde + n):
            exp.append(fila_sintetica(f"X{i}", fecha, 0.175, cpv4="mix"))
            lotes.append(fila_sintetica(f"X{i}", fecha, 0.30, "1", cpv4="A"))
            lotes.append(fila_sintetica(f"X{i}", fecha, 0.05, "2", cpv4="B"))
        return exp, lotes

    train_exp, train_lote = bloque(0, 220, 1)
    eval_exp, eval_lote = bloque(1000, 40, 9)
    res = comparar_sobre_pares(
        train_expediente=train_exp,
        train_lote=train_lote,
        eval_expediente=eval_exp,
        eval_lote=eval_lote,
        halflife=0.0,
    )
    assert res["status"] == "ok"
    assert res["todos"]["n"] == 80
    assert res["todos"]["mae_p50_lote"] < res["todos"]["mae_p50_agregado"]
    assert res["recomendacion"] == "candidato_a_sustituir"
