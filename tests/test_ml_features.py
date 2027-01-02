"""Extracción de features de los modelos de baja: anti-fuga temporal, columnas y scoring."""

from __future__ import annotations

import math
from datetime import datetime
from typing import Any

import pytest

from services.ml.features import (
    FEATURE_COLUMNS,
    _ancla,
    _banda_importe,
    _fecha_dt,
    _fecha_opt,
    construir_dataset_baja,
    features_licitaciones_abiertas,
)
from tests.ml_comun import sembrar_adjudicacion, sembrar_licitacion, sembrar_lote


def _sembrar(db, *pares: tuple[str, str, float], importe: float = 100_000.0, **adj: Any) -> None:
    """Licitaciones ``(id, fecha, importe adjudicado)``, publicadas y adjudicadas ese día."""
    with db.connect() as c:
        for lic_id, fecha, adjudicado in pares:
            sembrar_licitacion(c, lic_id, importe, fecha_publicacion=fecha)
            sembrar_adjudicacion(c, lic_id, adjudicado, fecha=fecha, **adj)


def _features(**filtros: Any) -> dict[str, dict[str, Any]]:
    return {f.licitacion_id: f.features for f in construir_dataset_baja(**filtros)}


# Anti-fuga temporal


def test_agregados_no_incluyen_filas_posteriores_ni_la_propia(db):
    _sembrar(
        db, ("L1", "2026-01-10", 85_000), ("L2", "2026-02-10", 90_000), ("L3", "2026-03-10", 70_000)
    )
    por_id = _features()

    assert por_id["L1"]["baja_media_organo"] is None  # sin histórico
    # L2 solo ve L1 (15%), nunca su propia baja (10%) ni la de L3 (30%).
    assert por_id["L2"]["baja_media_organo"] == pytest.approx(0.15)
    assert por_id["L2"]["baja_media_cpv4"] == pytest.approx(0.15)
    assert por_id["L3"]["baja_media_organo"] == pytest.approx(0.125)


def test_hasta_excluye_filas_posteriores_al_corte(db):
    _sembrar(db, ("L1", "2026-01-10", 85_000), ("L2", "2026-06-10", 85_000))
    assert list(_features(hasta="2026-03-01")) == ["L1"]


def test_ventana_movil_expira_a_24_meses(db):
    _sembrar(
        db,
        ("VIEJA", "2023-01-10", 50_000),
        ("RECIENTE", "2025-06-10", 80_000),
        ("OBJETIVO", "2026-01-10", 85_000),
    )
    # La baja del 50% de hace 3 años expiró; solo cuenta la del 20%.
    assert _features()["OBJETIVO"]["baja_media_organo"] == pytest.approx(0.20)


def test_hhi_segmento_es_estrictamente_anterior(db):
    _sembrar(db, ("L1", "2026-01-10", 80_000), ("L3", "2026-03-10", 85_000), nombre="Alfa SL")
    _sembrar(db, ("L2", "2026-02-10", 80_000), nombre="Beta SL")
    por_id = _features()

    assert por_id["L1"]["hhi_segmento"] is None  # sin histórico
    assert por_id["L2"]["hhi_segmento"] == pytest.approx(10_000.0)  # monopolio L1
    assert por_id["L3"]["hhi_segmento"] == pytest.approx(5_000.0)  # 50/50


def test_edicion_anterior_es_la_de_titulo_mas_parecido_y_entre_iguales_la_ultima(db):
    portal = "Mantenimiento del portal web municipal"
    with db.connect() as c:
        for lic_id, fecha, adjudicado, titulo in (
            ("PORTAL_1", "2024-01-10", 90_000, portal),
            ("PORTAL_2", "2025-01-10", 80_000, portal.upper()),
            ("SEDE", "2025-03-10", 70_000, "Mantenimiento del portal web y la sede electrónica"),
            ("PCS", "2025-06-10", 60_000, "Suministro de ordenadores portátiles"),
            ("PORTAL_3", "2026-01-10", 50_000, portal),
        ):
            sembrar_licitacion(c, lic_id, fecha_publicacion=fecha, titulo=titulo)
            sembrar_adjudicacion(c, lic_id, adjudicado, fecha=fecha)

    edicion = {lic_id: f["baja_edicion_anterior"] for lic_id, f in _features().items()}

    assert edicion["PORTAL_1"] is None  # nunca su propia baja ni una posterior
    assert edicion["PORTAL_2"] == pytest.approx(0.10)
    # Ni SEDE, más reciente pero menos parecida, ni la primera edición.
    assert edicion["PORTAL_3"] == pytest.approx(0.20)
    # Mismo órgano y CPV, otro objeto: SEDE comparte medio título con PORTAL y no llega a 0,5.
    assert edicion["SEDE"] is None and edicion["PCS"] is None


def test_otro_lote_del_mismo_expediente_no_es_su_edicion_anterior(db):
    """Publicado tras adjudicarse por partes, el segundo lote veía la baja del primero."""
    with db.connect() as c:
        sembrar_licitacion(c, "EXP", fecha_publicacion="2026-03-01")
        for numero, fecha in (("1", "2026-01-10"), ("2", "2026-02-10")):
            lote = sembrar_lote(c, "EXP", numero, 50_000, titulo="Licencias")
            sembrar_adjudicacion(c, "EXP", 40_000, fecha=fecha, lote_id=lote)

    filas = construir_dataset_baja(por_lote=True)

    assert [f.lote_numero for f in filas] == ["1", "2"]
    assert [f.features["baja_edicion_anterior"] for f in filas] == [None, None]


@pytest.mark.parametrize(
    ("por_lote", "esperadas"),
    [(False, {None: 0.20}), (True, {"1": 0.10, "2": 0.30})],
    ids=["agregado", "por_lote"],
)
def test_edicion_anterior_llega_al_scoring_y_distingue_lotes(db, por_lote, esperadas):
    lotes = (("1", "Licencias de ofimática", 45_000), ("2", "Cableado de red", 35_000))
    with db.connect() as c:
        sembrar_licitacion(c, "VIEJA", fecha_publicacion="2025-01-10", titulo="Servicios TIC")
        sembrar_licitacion(
            c, "NUEVA", fecha_publicacion="2026-05-01", titulo="Servicios TIC", estado="PUB"
        )
        for numero, titulo, adjudicado in lotes:
            lote = sembrar_lote(c, "VIEJA", numero, 50_000, titulo=titulo)
            sembrar_adjudicacion(c, "VIEJA", adjudicado, fecha="2025-02-10", lote_id=lote)
            sembrar_lote(c, "NUEVA", numero, 50_000, titulo=titulo)

    filas = features_licitaciones_abiertas(ahora="2026-05-10", por_lote=por_lote)

    assert {f.lote_numero: f.features["baja_edicion_anterior"] for f in filas} == pytest.approx(
        esperadas
    )


# Forma del dataset y features estáticas


def test_target_y_columnas(db):
    _sembrar(db, ("L1", "2026-02-10", 170_000), importe=200_000.0, n_ofertas=5)

    [fila] = construir_dataset_baja()

    assert fila.baja == pytest.approx(0.15)
    assert set(FEATURE_COLUMNS) == set(fila.features)
    esperadas = {
        "cpv2": "72",
        "cpv4": "7200",
        "banda_importe": "b3",  # 143k ≤ 200k < 221k
        "log_importe": pytest.approx(math.log1p(200_000.0)),
        "mes": 2.0,
        "trimestre": 1.0,
        # La competencia entra por el histórico del segmento, aquí vacío.
        "n_ofertas_media_cpv4": None,
        "n_obs_cpv4": 0.0,
        "n_lotes": 0.0,
    }
    assert {col: fila.features[col] for col in esperadas} == esperadas
    # `n_ofertas_recibidas` solo existe DESPUÉS de adjudicar: en scoring sería NaN siempre.
    assert "n_ofertas" not in fila.features


def test_pares_invalidos_quedan_fuera(db):
    # OUTLIER se adjudica por el doble de su presupuesto.
    _sembrar(db, ("OK", "2026-01-10", 85_000), ("OUTLIER", "2026-01-12", 200_000))
    _sembrar(db, ("SIN_IMPORTE", "2026-01-11", 85_000), importe=0.0)
    assert list(_features()) == ["OK"]


@pytest.mark.parametrize(
    ("importe", "banda"), [(None, "b_na"), (10_000, "b0"), (100_000, "b2"), (10_000_000, "b6")]
)
def test_banda_importe(importe, banda):
    assert _banda_importe(importe) == banda


def test_features_abiertas_usa_historico_y_excluye_adjudicadas(db):
    _sembrar(db, ("HIST", "2026-01-10", 85_000), n_ofertas=4)
    with db.connect() as c:
        sembrar_licitacion(c, "ABIERTA", 500_000, estado="PUB", fecha_publicacion="2026-06-01")

    [fila] = features_licitaciones_abiertas(ahora="2026-06-10")

    assert fila.licitacion_id == "ABIERTA"
    assert fila.baja is None
    assert fila.features["baja_media_organo"] == pytest.approx(0.15)
    # La competencia esperada sale del histórico del segmento, no de la adjudicación.
    assert fila.features["n_ofertas_media_cpv4"] == pytest.approx(4.0)
    # El ancla es la publicación de la propia licitación, no `ahora`.
    assert fila.fecha == "2026-06-01"
    assert fila.features["mes"] == 6.0


@pytest.mark.parametrize("por_lote", [False, True], ids=["agregado", "por_lote"])
def test_procedimiento_tramitacion_y_peso_precio_llegan_a_train_y_scoring(db, por_lote):
    train = {"procedimiento": "1", "tramitacion": "2", "peso_precio_pct": 0.0}
    abierta = {"procedimiento": "2", "tramitacion": "1", "peso_precio_pct": 60.5}
    with db.connect() as c:
        sembrar_licitacion(c, "ADJ", fecha_publicacion="2026-01-10", **train)
        lote = sembrar_lote(c, "ADJ", "1", 100_000, cpv="72000000")
        sembrar_adjudicacion(c, "ADJ", 85_000, fecha="2026-02-10", lote_id=lote)
        sembrar_licitacion(
            c, "ABI", 200_000, estado="PUB", fecha_publicacion="2026-05-01", **abierta
        )
        sembrar_lote(c, "ABI", "1", 200_000, cpv="72000000")

    [fila_train] = construir_dataset_baja(por_lote=por_lote)
    [fila_abierta] = features_licitaciones_abiertas(ahora="2026-05-10", por_lote=por_lote)

    assert {col: fila_train.features[col] for col in train} == train
    assert {col: fila_abierta.features[col] for col in abierta} == abierta


# Años de menos de cuatro cifras. `%Y` no es simétrico: `strptime` exige cuatro
# dígitos y el `strftime` de glibc no rellena con ceros, así que una fecha
# '0019-12-10' se reserializaba como '19-12-10' y reventaba el siguiente parseo.


@pytest.mark.parametrize(
    ("texto", "esperada"),
    [("0019-12-10", None), ("0202-02-27", None), ("2024-05-01", datetime(2024, 5, 1))],
)
def test_fecha_opt_descarta_los_anios_de_menos_de_cuatro_cifras(texto, esperada):
    assert _fecha_opt(texto) == esperada


def test_el_ancla_cae_a_la_publicacion_cuando_el_anchor_tiene_anio_corto():
    fila = {"fecha_anchor": "0019-12-10", "fecha_publicacion": "2024-05-01"}
    assert _ancla(fila, datetime(2030, 1, 1)) == datetime(2024, 5, 1)


def test_la_fecha_serializada_siempre_se_puede_volver_a_parsear():
    assert _fecha_dt(datetime(19, 12, 10).date().isoformat()) == datetime(19, 12, 10)
