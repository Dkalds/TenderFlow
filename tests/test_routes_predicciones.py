"""``GET /licitaciones/{id}/prediccion-baja`` y ``GET /predicciones/calibracion``."""

from __future__ import annotations

import asyncio
from collections.abc import Iterator

import pytest

import api.routes.predicciones as pred_mod
from db.database import connect
from services.ml.calibration import CalibracionBajaDTO
from shared.cache import reset_cache
from tests.ml_comun import sembrar_expediente, sembrar_pares, sembrar_prediccion

CALIBRACION = "/api/v1/predicciones/calibracion"


@pytest.fixture(autouse=True)
def _reset_ml_cache() -> Iterator[None]:
    """``@cache_response(namespace='ml')`` sobrevive al vaciado de la BD entre tests."""
    reset_cache("ml")
    yield
    reset_cache("ml")


@pytest.mark.parametrize("ruta", ["/api/v1/licitaciones/CUALQUIERA/prediccion-baja", CALIBRACION])
def test_sin_credencial_es_401(client, ruta):
    assert client.get(ruta).status_code == 401


@pytest.mark.parametrize("licitacion_id", ["NO-EXISTE", "SIN-BATCH"])
def test_sin_prediccion_ni_adjudicacion_es_404(client, auth, licitacion_id):
    with connect() as c:
        sembrar_expediente(c, "SIN-BATCH", {})
    r = client.get(f"/api/v1/licitaciones/{licitacion_id}/prediccion-baja", headers=auth)
    assert r.status_code == 404
    assert "predicci" in r.json()["detail"].lower()


# `model_version` es INTEGER en la base y texto en el contrato: sin convertir daba 500.
_ESTIMACION = {"p10": 0.05, "p50": 0.12, "p90": 0.20, "model_version": "3", "serving": "modelo"}
_REAL = {"baja_real": pytest.approx(0.2), "importe_adjudicado": 80_000}


@pytest.mark.parametrize(
    ("estimada", "adjudicada", "presente", "ausente"),
    [
        pytest.param(True, False, _ESTIMACION, _REAL, id="solo_estimacion"),
        pytest.param(True, True, {**_ESTIMACION, **_REAL}, {}, id="las_dos"),
        pytest.param(False, True, _REAL, _ESTIMACION, id="solo_baja_real"),
    ],
)
def test_cada_bloque_va_solo_si_lo_hay(client, auth, estimada, adjudicada, presente, ausente):
    """Lo que falta va ausente, no nulo: un ``p50`` nulo diría que el batch la puntuó."""
    with connect() as c:
        sembrar_expediente(c, "PRED", {}, *([(None, 80_000)] if adjudicada else []))
        if estimada:
            sembrar_prediccion(c, "PRED", 0.05, 0.12, 0.20, version=3)

    r = client.get("/api/v1/licitaciones/PRED/prediccion-baja", headers=auth)

    assert r.status_code == 200
    data = r.json()
    assert {k: data[k] for k in presente} == presente
    assert ausente.keys().isdisjoint(data)


@pytest.mark.parametrize(
    ("reales", "intervalo", "estado", "cobertura"),
    [
        pytest.param([], (0.10, 0.20, 0.30), "insuficiente", None, id="sin_datos"),
        pytest.param([0.20] * 40, (0.10, 0.20, 0.30), "ok", 1.0, id="bien_calibrada"),
        pytest.param([0.05, 0.40] * 20, (0.19, 0.20, 0.21), "degradado", 0.0, id="sobreconfiada"),
    ],
)
def test_calibracion(client, auth, reales, intervalo, estado, cobertura):
    with connect() as c:
        sembrar_pares(c, reales, *intervalo)

    r = client.get(CALIBRACION, headers=auth)

    assert r.status_code == 200
    data = r.json()
    assert (data["estado"], data["n_evaluadas"]) == (estado, len(reales))
    assert data["cobertura"] == cobertura
    assert data["cobertura_nominal"] == pytest.approx(0.80)


def test_calibracion_comparte_cache_entre_usuarios(monkeypatch):
    """Es global (``user_scoped=False``): dos usuarios comparten el cálculo."""
    llamadas: list[bool] = []

    def _fake_calibracion(incluir_lote: bool = False) -> CalibracionBajaDTO:
        llamadas.append(incluir_lote)
        return CalibracionBajaDTO(
            estado="insuficiente",
            n_evaluadas=0,
            cobertura=None,
            cobertura_nominal=0.80,
            mae_p50=None,
            sesgo_p50=None,
            umbral_min_evaluadas=30,
        )

    monkeypatch.setattr(pred_mod, "calibracion_baja_dto", _fake_calibracion)

    async def _llamar():
        for user_id in (1, 2):
            ctx = {"user_id": user_id, "auth_method": "session"}
            assert await pred_mod.get_calibracion_baja(incluir_lote=False, _ctx=ctx) is not None

    asyncio.run(_llamar())

    assert llamadas == [False]
