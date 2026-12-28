"""Monitor de calibración del modelo de baja: cobertura real, a quién se atribuye y qué alerta."""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

import observability.alerts as alerts_mod
import services.ml.calibration as cal_mod
from db.repositories.ml_dataset import MlDatasetRepository
from services.ml.calibration import calibracion_baja_dto, comprobar_calibracion_baja
from tests.ml_comun import marcar_duplicado, sembrar_expediente, sembrar_pares, sembrar_prediccion


@pytest.fixture(autouse=True)
def canal(monkeypatch) -> MagicMock:
    doble = MagicMock(return_value="enviada")
    monkeypatch.setattr(alerts_mod, "notify", doble)
    return doble


def test_sin_suficientes_evaluadas_no_juzga(db):
    with db.connect() as c:
        sembrar_pares(c, [0.20] * 5)

    res = comprobar_calibracion_baja()
    assert res["status"] == "sin_datos"
    assert res["n"] == 5

    dto = calibracion_baja_dto()
    assert dto.estado == "insuficiente"
    assert dto.n_evaluadas == 5
    assert dto.cobertura is None
    # Exponer un régimen vacío como si se hubiera medido sería peor que no darlo.
    assert dto.modelo is None and dto.baseline is None
    assert dto.regimen_servido == "modelo"


def test_intervalos_bien_calibrados_status_ok(db):
    with db.connect() as c:
        sembrar_pares(c, [0.20] * 36)
        sembrar_pares(c, [0.20] * 4, 0.50, 0.55, 0.60, prefijo="FUERA")

    res = comprobar_calibracion_baja()
    assert res["status"] == "ok"
    assert res["n"] == 40
    assert res["cobertura"] == pytest.approx(0.90, abs=0.01)

    dto = calibracion_baja_dto()
    assert dto.estado == "ok"
    assert dto.n_evaluadas == 40
    assert dto.cobertura == pytest.approx(0.90)
    assert dto.cobertura_nominal == pytest.approx(0.80)
    assert dto.mae_p50 is not None
    assert dto.sesgo_p50 is not None


def test_intervalos_sobreconfiados_alertan(db, canal):
    with db.connect() as c:
        sembrar_pares(c, [0.05, 0.40] * 20, 0.19, 0.20, 0.21)

    res = comprobar_calibracion_baja()
    assert res["status"] == "crit"
    assert res["cobertura"] == 0.0
    canal.assert_called_once()

    dto = calibracion_baja_dto()
    assert dto.estado == "degradado"
    assert dto.n_evaluadas == 40


def test_un_p50_corto_con_buena_cobertura_tambien_alerta(db, canal):
    with db.connect() as c:
        # 1 de cada 8 por encima de p90, 5 de 8 entre p50 y p90, 2 por debajo.
        sembrar_pares(c, [0.35, 0.15, 0.15, 0.25, 0.25, 0.25, 0.25, 0.25] * 20)

    res = comprobar_calibracion_baja()

    assert res["cobertura"] == pytest.approx(0.875)
    assert res["status"] == "warn"
    canal.assert_called_once()
    nivel, titulo = canal.call_args.args[:2]
    assert nivel == "warn"
    assert "75% de bajas por encima de p50" in titulo
    # 12,5 % sobre p90 no pasa la tolerancia: solo se avisa de la mediana.
    assert canal.call_args.kwargs["dedup_key"].endswith(":p50_corto")
    # La pantalla explica «degradado» como falta de cobertura, y no falta.
    assert calibracion_baja_dto().estado == "ok"


def test_la_cola_superior_alerta_por_su_cuenta(db):
    with db.connect() as c:
        # Mediana centrada (mitad y mitad) y un 25 % por encima de p90.
        sembrar_pares(c, [0.40, 0.25, 0.15, 0.15] * 40)

    res = comprobar_calibracion_baja()

    assert res["status"] == "warn"
    assert res["motivos"] == ["25% de bajas sobre p90 vs 10% nominal"]


def test_multilote_no_infla_la_cobertura(db):
    """Un expediente multi-lote cuenta como UN par y usa la baja agregada."""
    with db.connect() as c:
        for i in range(35):
            sembrar_expediente(c, f"ML{i}", {}, (None, 40_000), (None, 40_000))
            sembrar_prediccion(c, f"ML{i}")

    res = comprobar_calibracion_baja()

    assert res["n"] == 35
    assert res["cobertura"] == pytest.approx(1.0, abs=0.01)
    assert res["status"] == "ok"


def test_excluye_duplicados_confirmados(db):
    with db.connect() as c:
        sembrar_pares(c, [0.20] * 40)
        for i in range(10):
            marcar_duplicado(c, f"L{i}", "L39")

    assert comprobar_calibracion_baja()["n"] == 30


def test_fail_open_si_falla_la_query(monkeypatch):
    """Al cliente no le llegan detalles del error: es «sin señal fiable todavía»."""
    repo = MagicMock()
    repo.calibracion_baja.side_effect = RuntimeError("db caída")
    monkeypatch.setattr(cal_mod, "MlDatasetRepository", lambda: repo)

    assert comprobar_calibracion_baja()["status"] == "error"
    dto = calibracion_baja_dto()
    assert dto.estado == "insuficiente"
    assert dto.cobertura is None


def test_pares_baseline_resueltos_da_el_p50_de_lo_que_sirvio_el_baseline(db):
    """Es el insumo de la conformalización: ni filas del modelo ni el intervalo
    guardado, que ya viene ensanchado y congelaría la corrección."""
    with db.connect() as c:
        sembrar_pares(c, [0.40] * 3, 0.00, 0.20, 0.55, version=None)
        sembrar_pares(c, [0.20] * 2, version=7, prefijo="MOD")

    pares = MlDatasetRepository().pares_baseline_resueltos()

    assert pares == [(pytest.approx(0.20), pytest.approx(0.40))] * 3


# Régimen de serving: la severidad se juzga sobre lo que se sirve hoy


def _sembrar_dos_regimenes(db, *, modelo: str, baseline: str) -> None:
    """35 pares del modelo, todos cubiertos, y 35 del baseline, ninguno: el 50 %
    de la mezcla no describe a ninguno de los dos."""
    with db.connect() as c:
        sembrar_pares(c, [0.20] * 35, version=3, computed_at=modelo, prefijo="MOD")
        sembrar_pares(c, [0.20] * 35, 0.30, 0.35, 0.40, version=None, computed_at=baseline)


def test_severidad_se_atribuye_al_baseline_cuando_es_lo_servido(db):
    _sembrar_dos_regimenes(db, modelo="2026-02-01", baseline="2026-05-01")

    res = comprobar_calibracion_baja()

    assert res["n"] == 70
    assert res["cobertura"] == pytest.approx(0.50), "el agregado sigue siendo el agregado"
    assert res["por_regimen"]["modelo"]["n"] == 35
    assert res["por_regimen"]["modelo"]["cobertura"] == pytest.approx(1.0)
    assert res["por_regimen"]["baseline"]["n"] == 35
    assert res["por_regimen"]["baseline"]["cobertura"] == pytest.approx(0.0)
    assert res["regimen_servido"] == "baseline"
    assert res["severidad_sobre"] == "baseline"
    # Sobre la mezcla (50%) saldría "warn".
    assert res["status"] == "crit"

    dto = calibracion_baja_dto()
    assert dto.regimen_servido == "baseline"
    assert dto.baseline is not None and dto.modelo is not None
    assert dto.baseline.estado == "degradado"
    assert dto.baseline.n_evaluadas == 35
    assert dto.modelo.estado == "ok"


def test_severidad_no_arrastra_al_modelo_recien_activado(db):
    _sembrar_dos_regimenes(db, modelo="2026-05-01", baseline="2026-02-01")

    res = comprobar_calibracion_baja()

    assert res["regimen_servido"] == "modelo"
    assert res["severidad_sobre"] == "modelo"
    assert res["status"] == "ok", "la mezcla habría alertado; el modelo servido está bien"
    assert res["cobertura"] == pytest.approx(0.50), "el agregado no se maquilla"


def test_severidad_cae_al_total_sin_pares_propios_del_regimen(db):
    """Lo servido es la última pasada, no la mayoría histórica; con 5 pares su
    cifra sería ruido y se juzga el total."""
    with db.connect() as c:
        sembrar_pares(
            c, [0.20] * 40, 0.30, 0.35, 0.40, version=3, computed_at="2026-02-01", prefijo="MOD"
        )
        sembrar_pares(c, [0.20] * 5, version=None, computed_at="2026-05-01")

    res = comprobar_calibracion_baja()

    assert res["regimen_servido"] == "baseline"
    assert res["severidad_sobre"] == "total"
    assert res["status"] == "crit"


def test_la_alerta_va_deduplicada_por_severidad_y_por_lo_servido(monkeypatch, canal):
    """Una escalada o un modelo recién activado no esperan a que caduque la ventana."""
    for regimen, cobertura in (("baseline", 0.60), ("baseline", 0.10), ("modelo", 0.10)):
        bloque: dict[str, Any] = {"n": 200, "cobertura": cobertura, "mae": 0.30, "sesgo": 0.20}
        repo = MagicMock()
        repo.calibracion_baja.return_value = {**bloque, "por_regimen": {regimen: bloque}}
        repo.regimen_servido.return_value = regimen
        monkeypatch.setattr(cal_mod, "MlDatasetRepository", lambda repo=repo: repo)
        comprobar_calibracion_baja()

    assert [(c.args[0], c.kwargs["dedup_key"]) for c in canal.call_args_list] == [
        ("warn", "ml_calibracion_baja:warn:baseline:baseline"),
        ("error", "ml_calibracion_baja:crit:baseline:baseline"),
        ("error", "ml_calibracion_baja:crit:modelo:modelo"),
    ]
    assert canal.call_args.kwargs["cooldown_s"] == alerts_mod.COOLDOWN_MONITOR_DIARIO_S
