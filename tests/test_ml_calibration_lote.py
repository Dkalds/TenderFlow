"""Granularidad de lote del dataset, de ``predicciones_baja`` y de su calibración.

Se puja por lote, pero lo que se **sirve** sigue siendo el agregado por
expediente: esto es la instrumentación para medir si conviene cambiarlo.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

import observability.alerts as alerts_mod
import services.ml.calibration as cal_mod
from db.repositories.ml_dataset import MlDatasetRepository
from db.repositories.predicciones import PrediccionesRepository
from services.ml.calibration import (
    calibracion_baja_dto,
    comparar_mae_p50,
    comprobar_calibracion_baja,
)
from tests.ml_comun import (
    marcar_duplicado,
    sembrar_adjudicacion,
    sembrar_expediente,
    sembrar_licitacion,
    sembrar_lote,
    sembrar_pares,
    sembrar_prediccion,
)

# Dataset por lote


def test_multilote_da_una_fila_por_lote_con_su_propio_presupuesto(db):
    with db.connect() as c:
        sembrar_licitacion(c, "ML1")
        for numero, importe, cpv, adjudicado in (
            ("1", 60_000, "72100000", 45_000),
            ("2", 40_000, None, 36_000),
        ):
            lote = sembrar_lote(c, "ML1", numero, importe, cpv=cpv)
            sembrar_adjudicacion(c, "ML1", adjudicado, lote_id=lote)

    filas = sorted(MlDatasetRepository().pares_baja_por_lote(), key=lambda f: f["lote_numero"])

    # CPV del lote cuando existe; el del expediente cuando no.
    assert [
        (f["lote_numero"], f["presupuesto_efectivo"], f["total_adjudicado"], f["cpv"])
        for f in filas
    ] == [("1", 60_000, 45_000, "72100000"), ("2", 40_000, 36_000, "72000000")]

    # El agregado sigue viendo una fila.
    [agregado] = MlDatasetRepository().pares_baja_agregada()
    assert agregado["total_adjudicado"] == pytest.approx(81_000.0)


@pytest.mark.parametrize(
    ("lotes", "adjudicado", "esperadas"),
    [
        # Sin lotes parseados el expediente es la unidad, no una fila perdida.
        pytest.param({}, [(None, 40_000)], [(None, None, 100_000, 40_000)], id="sin_lotes"),
        pytest.param(
            {"1": 100_000},
            [("1", 40_000), ("1", 35_000)],
            [("1", "id", 100_000, 75_000)],
            id="dos_empresas_en_un_lote",
        ),
        # La parte sin lote no tiene denominador propio: el del expediente ya lo cuenta el lote.
        pytest.param(
            {"1": 60_000},
            [("1", 45_000), (None, 30_000)],
            [("1", "id", 60_000, 45_000)],
            id="mixto_descarta_la_fila_sin_lote",
        ),
        pytest.param({"1": 0}, [("1", 45_000)], [], id="lote_sin_presupuesto"),
    ],
)
def test_una_observacion_por_unidad_de_compra(db, lotes, adjudicado, esperadas):
    with db.connect() as c:
        ids = sembrar_expediente(c, "E1", lotes, *adjudicado)

    filas = MlDatasetRepository().pares_baja_por_lote()

    assert [
        (f["lote_numero"], f["lote_id"], f["presupuesto_efectivo"], f["total_adjudicado"])
        for f in filas
    ] == [
        (numero, ids[numero] if lote_id else None, presupuesto, total)
        for numero, lote_id, presupuesto, total in esperadas
    ]


def test_un_lote_de_dos_empresas_cuenta_su_presupuesto_una_vez(db):
    """Ni en el dataset agregado ni en la baja real que se sirve del lote, que
    tampoco mezcla otros lotes ni otros expedientes."""
    with db.connect() as c:
        ids = sembrar_expediente(c, "DOS", {"1": 90_000}, ("1", 40_000), ("1", 35_000))
        otros = sembrar_expediente(
            c, "OTRO", {"1": 90_000, "2": 10_000}, ("1", 80_000), ("2", 9_000)
        )

    agregado = {f["id_externo"]: f for f in MlDatasetRepository().pares_baja_agregada()}["DOS"]
    assert (agregado["presupuesto_efectivo"], agregado["total_adjudicado"]) == (90_000, 75_000)

    repo = PrediccionesRepository()
    assert repo.baja_real_de_lote("DOS", ids["1"]) == {
        "presupuesto": 90_000,
        "total_adjudicado": 75_000,
    }
    assert repo.baja_real_de_lote("OTRO", otros["1"])["total_adjudicado"] == 80_000
    lote = repo.lote_de("DOS", ids["1"])
    assert lote is not None
    assert (lote["id"], lote["numero"]) == (ids["1"], "1")

    # El lote existe, pero es de otro expediente.
    assert repo.baja_real_de_lote("OTRO", ids["1"]) is None
    assert repo.lote_de("OTRO", ids["1"]) is None


def test_la_baja_real_del_lote_exige_un_presupuesto_sin_iva(db):
    """Con IVA en el denominador, la «baja» sería en parte el impuesto."""
    with db.connect() as c:
        ids = sembrar_expediente(c, "BRUTO", {"1": 90_000}, ("1", 75_000))
        c.execute("UPDATE lotes SET importe_tipo = 'con_iva' WHERE id = %s", (ids["1"],))

    assert PrediccionesRepository().baja_real_de_lote("BRUTO", ids["1"]) is None


def test_no_se_mezclan_bases_de_lote_ni_se_sustituye_la_suma_por_el_expediente(db):
    with db.connect() as c:
        lotes = {"1": 60_000, "2": 48_400}
        ids = sembrar_expediente(c, "IVA", lotes, ("1", 25_000), ("2", 20_000))
        c.execute("UPDATE lotes SET importe_tipo = 'con_iva' WHERE id = %s", (ids["2"],))

    repo = MlDatasetRepository()
    assert [fila["lote_id"] for fila in repo.pares_baja_por_lote()] == [ids["1"]]
    assert repo.pares_baja_agregada() == []


def test_excluye_duplicados_confirmados_por_lote(db):
    with db.connect() as c:
        sembrar_expediente(c, "DUP1", {"1": 100_000}, ("1", 80_000))
        sembrar_licitacion(c, "DUP2")
        marcar_duplicado(c, "DUP1", "DUP2")

    assert MlDatasetRepository().pares_baja_por_lote() == []


# Calibración por lote


def test_calibracion_por_lote_cuenta_un_par_por_lote(db):
    """Donde el agregado ve 35 pares, la vista por lote ve 70."""
    with db.connect() as c:
        for i in range(35):
            sembrar_expediente(
                c, f"CL{i}", {"1": 50_000, "2": 50_000}, ("1", 40_000), ("2", 40_000)
            )
            sembrar_prediccion(c, f"CL{i}")

    por_lote = comprobar_calibracion_baja("lote")

    assert comprobar_calibracion_baja()["n"] == 35
    assert por_lote["n"] == 70
    assert por_lote["granularidad"] == "lote"
    assert por_lote["cobertura"] == pytest.approx(1.0, abs=0.01)
    # Ningún par usa predicción propia: es el modelo actual visto por lote.
    assert por_lote["n_prediccion_por_lote"] == 0

    assert calibracion_baja_dto().por_lote is None
    dto = calibracion_baja_dto(incluir_lote=True)
    assert dto.granularidad == "expediente"
    assert dto.n_evaluadas == 35
    assert dto.por_lote is not None
    assert dto.por_lote.n_evaluadas == 70
    assert dto.por_lote.n_prediccion_por_lote == 0


def test_la_prediccion_del_lote_gana_a_la_del_expediente(db):
    with db.connect() as c:
        for i in range(35):
            sembrar_expediente(c, f"PP{i}", {"1": 100_000}, ("1", 80_000))  # baja 20%
            sembrar_prediccion(c, f"PP{i}", 0.45, 0.50, 0.55)
            sembrar_prediccion(c, f"PP{i}", 0.15, 0.20, 0.25, lote_numero="1")

    res = comprobar_calibracion_baja("lote")
    assert res["n"] == 35
    assert res["n_prediccion_por_lote"] == 35
    assert res["mae_p50"] == pytest.approx(0.0, abs=0.001)


def test_lote_sin_prediccion_aplicable_no_entra_en_el_par(db):
    """Ni propia ni agregada: no se empareja con nada."""
    with db.connect() as c:
        sembrar_expediente(c, "PAR1", {"1": 50_000, "2": 50_000}, ("1", 40_000), ("2", 40_000))
        sembrar_prediccion(c, "PAR1", lote_numero="1")

    medido = MlDatasetRepository().calibracion_baja_por_lote()
    assert medido["n"] == 1
    assert medido["n_prediccion_por_lote"] == 1


# predicciones_baja: agregada y por lote conviven, sin duplicarse


@pytest.mark.parametrize("lote_numero", [None, "1"])
def test_impide_duplicados_en_cada_granularidad(db, lote_numero):
    """Los dos únicos parciales: ni dos agregadas ni dos del mismo lote."""
    with db.connect() as c:
        sembrar_licitacion(c, "DUPP1")
        sembrar_prediccion(c, "DUPP1", lote_numero=lote_numero)
    # `Exception` y no la clase de psycopg: la conexión puede envolverla.
    with pytest.raises(Exception) as error:
        with db.connect() as c:
            sembrar_prediccion(c, "DUPP1", lote_numero=lote_numero)
    assert type(error.value).__name__ == "UniqueViolation" or "unique" in str(error.value).lower()


def test_guardar_baja_es_idempotente_en_las_dos_granularidades(db):
    with db.connect() as c:
        # Solo se sirve la predicción de un lote con base acreditada.
        sembrar_expediente(c, "UPS1", {"1": 60_000, "2": 40_000})
    repo = PrediccionesRepository()
    for p50 in (0.20, 0.99):
        repo.guardar_baja(
            [
                ("UPS1", lote, 0.10, p50, 0.99, None, "2026-09-18T00:00:00+00:00", None)
                for lote in (None, "1", "2")
            ]
        )

    for lote in (None, "1", "2"):
        assert repo.prediccion_materializada("UPS1", lote)["p50"] == pytest.approx(0.99)
    with db.connect() as c:
        assert c.execute("SELECT COUNT(*) FROM predicciones_baja").fetchone()[0] == 3


def test_la_prediccion_del_lote_sobrevive_a_la_reingesta(db):
    """El motivo de ``lote_numero``: `replace_lotes` renumera `lotes.id`."""
    from db.upsert import Lote, replace_lotes

    with db.connect() as c:
        sembrar_expediente(c, "REI1", {"1": 60_000})
        sembrar_prediccion(c, "REI1", lote_numero="1")

    lote = Lote(licitacion_id="REI1", numero="1", importe=60_000.0, importe_tipo="sin_iva")
    nuevos = replace_lotes("REI1", [lote])

    repo = PrediccionesRepository()
    desglose = repo.predicciones_por_lote("REI1")
    assert [(f["lote_id"], f["lote_numero"]) for f in desglose] == [(nuevos["1"], "1")]

    # Sin base acreditada, la predicción guardada deja de servirse.
    lote.importe_tipo = "desconocido"
    replace_lotes("REI1", [lote])
    assert repo.predicciones_por_lote("REI1") == []
    assert repo.prediccion_materializada("REI1", "1") is None


# Comparación: mide y recomienda; la granularidad servida no se mueve


def test_comparar_mae_p50_no_sustituye_nada(db):
    with db.connect() as c:
        sembrar_pares(c, [0.20] * 40)

    res = comprobar_calibracion_baja()
    assert res["status"] == "ok"
    assert res["n"] == 40
    assert res["granularidad"] == "expediente"
    assert res["cobertura"] == pytest.approx(1.0)

    comparacion = comparar_mae_p50()
    assert comparacion["expediente"]["granularidad"] == "expediente"
    assert comparacion["lote"]["granularidad"] == "lote"
    # Sin lotes, las dos vistas miden lo mismo, y empatar no basta para cambiar.
    assert comparacion["comparable"] is True
    assert comparacion["delta_mae_p50"] == pytest.approx(0.0)
    assert comparacion["recomendacion"] == "mantener_agregado"
    assert cal_mod.GRANULARIDAD_SERVIDA == "expediente"


def _con_medidas(monkeypatch, por_lote: dict, agregado: dict | None = None) -> None:
    repo = MagicMock()
    repo.calibracion_baja.return_value = agregado or {
        "n": 100,
        "cobertura": 0.82,
        "mae": 0.10,
        "sesgo": 0.01,
    }
    repo.calibracion_baja_por_lote.return_value = {**por_lote, "n_prediccion_por_lote": 0}
    # Sin régimen que declarar, la severidad queda sobre el agregado.
    repo.regimen_servido.return_value = None
    monkeypatch.setattr(cal_mod, "MlDatasetRepository", lambda: repo)


@pytest.mark.parametrize(
    ("por_lote", "esperado"),
    [
        (
            {"n": 200, "cobertura": 0.81, "mae": 0.07, "sesgo": 0.0},
            (True, -0.03, True, "candidato_a_sustituir"),
        ),
        (
            {"n": 200, "cobertura": 0.70, "mae": 0.14, "sesgo": 0.0},
            (True, 0.04, False, "mantener_agregado"),
        ),
        (
            {"n": 3, "cobertura": None, "mae": None, "sesgo": None},
            (False, None, False, "sin_datos_suficientes"),
        ),
    ],
    ids=["el_lote_mejora", "el_lote_empeora", "pocos_pares_por_lote"],
)
def test_comparar_mae_p50_recomienda_segun_el_error_por_lote(monkeypatch, por_lote, esperado):
    _con_medidas(monkeypatch, por_lote)

    res = comparar_mae_p50()

    comparable, delta, mejora, recomendacion = esperado
    assert res["comparable"] is comparable
    assert res["delta_mae_p50"] == (None if delta is None else pytest.approx(delta))
    assert bool(res["mejora_lote"]) is mejora
    assert res["recomendacion"] == recomendacion


_MAL = {"n": 200, "cobertura": 0.10, "mae": 0.30, "sesgo": 0.2}


def test_solo_alerta_la_granularidad_servida(monkeypatch):
    """La guardia no se despierta por una granularidad que nadie está viendo."""
    canal = MagicMock()
    monkeypatch.setattr(alerts_mod, "notify", canal)

    _con_medidas(monkeypatch, _MAL)
    assert comprobar_calibracion_baja("lote")["status"] == "crit"
    canal.assert_not_called()

    _con_medidas(monkeypatch, _MAL, agregado=_MAL)
    assert comprobar_calibracion_baja()["status"] == "crit"
    canal.assert_called_once()
