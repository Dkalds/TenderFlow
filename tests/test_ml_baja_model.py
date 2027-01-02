"""El modelo de baja: codificación, folds, conformal, gate, registro y scoring batch."""

from __future__ import annotations

import itertools
import math
from datetime import datetime
from pathlib import Path

import numpy as np
import pytest
from sklearn.ensemble import HistGradientBoostingRegressor

import services.ml.baja_model as baja_model_mod
from config import settings
from db.database import connect
from db.model_registry import activate_version, get_active, list_versions, register_version
from services.ml.baja_model import (
    CATEGORIA_OTRAS,
    MAX_CATEGORIAS,
    MODEL_NAME,
    QUANTILES,
    BajaModel,
    FeatureSchemaMismatch,
    _codificar,
    _cuantil_conformal,
    _folds_rolling,
    _offsets_conformal_por_lado,
    _separar_calibracion,
    _split_temporal,
    entrenar,
    intervalo_baseline,
    motivos_cobertura,
    offset_conformal_baseline,
    predecir_baseline,
)
from services.ml.features import (
    CATEGORICAL_COLUMNS,
    FEATURE_COLUMNS,
    FilaDataset,
    construir_dataset_baja,
    features_licitaciones_abiertas,
)
from services.ml.scoring import _media_global_baja, prediccion_baja, score_predicciones_baja
from shared.model_integrity import ArtefactoIncompatible, write_checksum
from tests.ml_comun import (
    fila_sintetica,
    registrar_version_de_baja,
    sembrar_adjudicacion,
    sembrar_expediente,
    sembrar_licitacion,
    sembrar_prediccion,
)


def _mes(indice: int, dia: int, desde: int = 2025) -> str:
    return f"{desde + indice // 12}-{indice % 12 + 1:02d}-{dia}"


def _sembrar_historico(c, n_meses=14, por_mes=8):
    """Histórico sintético: órgano A baja ~10%, órgano B ~25%, con ruido.

    Se adjudica diez días después de publicar, como un expediente abierto: los
    publicados ya adjudicados no cuentan para validar ni para calibrar.
    """
    for i in range(n_meses * por_mes):
        mes, k = divmod(i, por_mes)
        organo, base = ("Organo A", 0.10) if k % 2 == 0 else ("Organo B", 0.25)
        baja = base + (i % 7 - 3) * 0.005  # ruido determinista ±1.5%
        importe = 100_000.0 + (i % 5) * 50_000
        sembrar_licitacion(
            c, f"H{i}", importe, organo_contratacion=organo, fecha_publicacion=_mes(mes, 15)
        )
        sembrar_adjudicacion(c, f"H{i}", importe * (1 - baja), fecha=_mes(mes, 25))
    return n_meses * por_mes


def _entrenar_barato(monkeypatch, *, combos: int = 0, iteraciones: int | None = 25) -> None:
    """``MIN_TRAIN_SAMPLES`` a 40 y un ``entrenar`` que no paga lo que el test no mira.

    Sin búsqueda de hiperparámetros y con 25 árboles: casi todos los tests
    comprueban plomería. Los que miran la calidad del ajuste pasan
    ``iteraciones=None`` y conservan los hiperparámetros de producción.
    """
    monkeypatch.setattr(baja_model_mod, "MIN_TRAIN_SAMPLES", 40)
    monkeypatch.setattr(settings, "ML_BAJA_SEARCH_COMBOS", combos)
    if iteraciones is not None:
        monkeypatch.setitem(baja_model_mod._HIPER_BASE, "max_iter", iteraciones)
        monkeypatch.setitem(baja_model_mod._REJILLA, "max_iter", [iteraciones])


def _insertar_abierta(c, lic_id="ABIERTA", organo="Organo A"):
    """Plazo en 2099: sin plazo, el corte de zombis (doce meses hacia atrás desde
    hoy) la sacaría de la población. Cae fuera del rango de ``plazo_dias``, así
    que esa feature sigue a None."""
    sembrar_licitacion(
        c,
        lic_id,
        300_000,
        organo_contratacion=organo,
        estado="PUB",
        fecha_publicacion="2026-06-01",
        fecha_limite="2099-12-31",
    )


@pytest.fixture()
def historico(db):
    with db.connect() as c:
        _sembrar_historico(c)


def _sembrar_abierta_con_poco_historico() -> None:
    with connect() as c:
        _sembrar_historico(c, n_meses=3, por_mes=4)
        _insertar_abierta(c)


# Codificación de categóricas: HistGradientBoosting no admite más de 255 códigos.


def _filas_cpv4(n: int, frecuentes: int = 0) -> list[FilaDataset]:
    """``n`` códigos CPV-4 distintos; los ``frecuentes`` primeros repiten 3 veces."""
    return [
        fila_sintetica(cpv4=f"{7000 + k:04d}")
        for k in range(n)
        for _ in range(3 if k < frecuentes else 1)
    ]


def test_codificar_no_agrupa_por_debajo_del_techo():
    _, cats = _codificar(_filas_cpv4(50))

    assert len(cats["cpv4"]) == 50
    assert CATEGORIA_OTRAS not in cats["cpv4"]
    # Orden alfabético estable cuando no hay agrupación.
    assert cats["cpv4"]["7000"] == 0 and cats["cpv4"]["7049"] == 49


def test_codificar_agrupa_la_cola_larga_por_encima_del_techo():
    _, cats = _codificar(_filas_cpv4(400, frecuentes=MAX_CATEGORIAS - 1))

    assert len(cats["cpv4"]) == MAX_CATEGORIAS
    assert max(cats["cpv4"].values()) == MAX_CATEGORIAS - 1
    # Se conservan los más frecuentes; la cola larga cae en el bucket común.
    assert "7000" in cats["cpv4"] and "7399" not in cats["cpv4"]
    # Las columnas de baja cardinalidad no se tocan.
    assert len(cats["ccaa"]) == 1 and CATEGORIA_OTRAS not in cats["ccaa"]
    # Y un valor no visto va al bucket.
    X, _ = _codificar([fila_sintetica(cpv4="9999")], cats)
    assert X[0, FEATURE_COLUMNS.index("cpv4")] == cats["cpv4"][CATEGORIA_OTRAS]


def test_codificar_modelo_antiguo_sin_bucket_sigue_usando_menos_uno():
    """Un .pkl entrenado antes del bucket no lo tiene en su mapa: -1 (unseen)."""
    cats = {col: {"na": 0} for col in ("cpv2", "tipo_contrato", "ccaa", "fuente", "banda_importe")}
    cats["cpv4"] = {"7000": 0, "7001": 1}

    X, _ = _codificar([fila_sintetica(cpv4="9999")], cats)

    assert X[0, FEATURE_COLUMNS.index("cpv4")] == -1


def test_fit_con_cardinalidad_alta_ya_no_revienta():
    """``ValueError('cardinality <= 255')`` congelaba el modelo en silencio."""
    filas = _filas_cpv4(400, frecuentes=254)
    X, _ = _codificar(filas)
    y = np.array([0.10 + (i % 7) * 0.01 for i in range(len(filas))])

    est = HistGradientBoostingRegressor(
        max_iter=5,
        categorical_features=[col in CATEGORICAL_COLUMNS for col in FEATURE_COLUMNS],
        random_state=42,
    )
    est.fit(X, y)

    assert est.predict(X[:1]).shape == (1,)


# Entrenamiento y registro


def test_entrenar_sin_datos_suficientes(db):
    assert entrenar()["status"] == "datos_insuficientes"


def test_entrenar_registra_version_y_metricas(historico, monkeypatch, tmp_path):
    # Dos combinaciones extra: es el test que recorre la búsqueda de
    # hiperparámetros, incluida la rama que descarta una candidata peor.
    _entrenar_barato(monkeypatch, combos=2)

    resumen = entrenar(activar=False, model_path=tmp_path / "baja.pkl")

    assert resumen["status"] == "ok"
    assert resumen["activado"] is False
    assert {
        "mae_p50",
        "mae_baseline",
        "mejora_relativa",
        "cobertura_intervalo_80",
        "pinball_p10",
        "pinball_p90",
    } <= set(resumen)

    # Registrada sin activar: la activación es manual.
    [version] = list_versions(MODEL_NAME)
    assert version["is_active"] == 0
    assert get_active(MODEL_NAME) is None
    assert activate_version(MODEL_NAME, version["version"])
    assert get_active(MODEL_NAME)["version"] == version["version"]


def test_predicciones_del_modelo_distinguen_segmentos(historico, monkeypatch, tmp_path):
    _entrenar_barato(monkeypatch, iteraciones=None)
    with connect() as c:
        _insertar_abierta(c, "AB-A", organo="Organo A")
        _insertar_abierta(c, "AB-B", organo="Organo B")

    entrenar(activar=False, model_path=tmp_path / "baja.pkl")
    activate_version(MODEL_NAME, 1)

    assert score_predicciones_baja()["serving"] == "modelo"
    pred_a, pred_b = prediccion_baja("AB-A"), prediccion_baja("AB-B")
    assert pred_a["p50"] < pred_b["p50"]
    assert pred_a["p10"] <= pred_a["p50"] <= pred_a["p90"]
    assert pred_a["model_version"] == 1 and pred_a["computed_at"]


def test_entrenar_con_bajas_a_cero_sirve_prob_sin_baja(historico, monkeypatch, tmp_path):
    """Órgano C adjudica siempre al presupuesto: el clasificador lo aprende y
    la probabilidad viaja hasta la predicción."""
    _entrenar_barato(monkeypatch, iteraciones=None)
    with connect() as c:
        for i in range(56):
            fecha = _mes(i // 4, 20)
            sembrar_licitacion(c, f"C{i}", organo_contratacion="Organo C", fecha_publicacion=fecha)
            sembrar_adjudicacion(c, f"C{i}", 100_000, fecha=fecha, n_ofertas=1)
        _insertar_abierta(c, "ABIERTA_C", organo="Organo C")
        _insertar_abierta(c, "ABIERTA_B", organo="Organo B")

    resumen = entrenar(activar=False, model_path=tmp_path / "baja.pkl")

    assert resumen["status"] == "ok"
    assert {"fallo_inferior", "fallo_superior", "brier_sin_baja", "conformal_offset_sup"} <= set(
        resumen
    )
    assert resumen["prob_sin_baja_util"] is True

    activate_version(MODEL_NAME, 1)
    score_predicciones_baja()
    prob_c = prediccion_baja("ABIERTA_C")["prob_sin_baja"]
    prob_b = prediccion_baja("ABIERTA_B")["prob_sin_baja"]
    assert prob_c > 0.5 > prob_b


def test_el_modelo_que_se_guarda_se_reajusta_con_todo_el_historico(
    historico, monkeypatch, tmp_path
):
    """Validación y calibración —el año más reciente— también entran en lo servido."""
    _entrenar_barato(monkeypatch)
    ajustes: list[int] = []
    original = baja_model_mod._ajustar

    def _espia(filas, **kwargs):
        ajustes.append(len(filas))
        return original(filas, **kwargs)

    monkeypatch.setattr(baja_model_mod, "_ajustar", _espia)
    resumen = entrenar(activar=False, model_path=tmp_path / "baja.pkl")

    assert resumen["n_train"] < resumen["n_dataset"]
    assert ajustes == [resumen["n_train"], resumen["n_dataset"]]
    assert resumen["n_train_servido"] == resumen["n_dataset"]
    assert list_versions(MODEL_NAME)[0]["trained_on_n_samples"] == resumen["n_dataset"]
    # Los offsets siguen siendo los aprendidos fuera de muestra.
    assert BajaModel.load(Path(resumen["path"])).offsets_conformal == pytest.approx(
        (resumen["conformal_offset_inf"], resumen["conformal_offset_sup"]), abs=1e-5
    )


def test_validar_fuera_de_la_poblacion_servida_no_promociona(historico, monkeypatch, tmp_path):
    _entrenar_barato(monkeypatch)
    with connect() as c:
        c.execute(
            "UPDATE adjudicaciones SET fecha_adjudicacion = l.fecha_publicacion "
            "FROM licitaciones l WHERE l.id_externo = licitacion_id"
        )

    resumen = entrenar(activar=False, model_path=tmp_path / "baja.pkl")

    assert resumen["cumple_criterios"] is False
    assert "validación fuera de la población servida" in resumen["promotion_reason"]


@pytest.mark.parametrize(
    ("n_folds", "medido", "motivo"),
    [
        # Las cifras de la v12: gana un 4 % al baseline, cuatro veces su dispersión.
        pytest.param(2, {}, None, id="mejora_pequena_y_centrada"),
        pytest.param(2, {"sobre_p50": 0.58, "bajo_p50": 0.42}, "por encima de p50", id="corta"),
        pytest.param(2, {"sobre_p50": 0.40, "bajo_p50": 0.60}, "por debajo de p50", id="larga"),
        pytest.param(2, {"mae_p50": 0.1260}, "< dispersion entre folds", id="dentro_del_ruido"),
        # Con un fold la desviación sale 0 sin que nadie haya medido el ruido.
        pytest.param(1, {}, "sin dispersion medida", id="un_solo_fold"),
    ],
)
def test_el_gate_pide_mejora_sobre_el_ruido_y_una_mediana_centrada(
    historico, monkeypatch, tmp_path, n_folds, medido, motivo
):
    _entrenar_barato(monkeypatch)
    monkeypatch.setattr(settings, "ML_BAJA_FOLDS", n_folds)
    original = baja_model_mod._metricas_fold
    desvios = itertools.cycle((-0.00133, 0.00133))

    def _como_la_v12(*args, **kwargs):
        fold = original(*args, **kwargs)
        fold |= dict.fromkeys((c for c in fold if c.startswith("fallo_")), 0.10)
        fold |= {"mae_baseline": 0.1266, "mae_p50": 0.1215, "sobre_p50": 0.52, "bajo_p50": 0.48}
        fold |= medido
        fold["mae_p50"] += next(desvios)
        return fold

    monkeypatch.setattr(baja_model_mod, "_metricas_fold", _como_la_v12)
    resumen = entrenar(activar=False, valid_meses=5, model_path=tmp_path / "baja.pkl")

    assert resumen["n_folds"] == n_folds
    assert resumen["cumple_criterios"] is (motivo is None), resumen["promotion_reason"]
    assert motivo is None or motivo in resumen["promotion_reason"]


# Comparación del candidato con la versión activa


def _entrenar_y_activar(monkeypatch, tmp_path, **kwargs) -> dict:
    _entrenar_barato(monkeypatch)
    primero = entrenar(activar=False, model_path=tmp_path / "a.pkl", **kwargs)
    activate_version(MODEL_NAME, primero["version"])
    return primero


def _nota(version: int) -> str:
    return {v["version"]: v["notes"] for v in list_versions(MODEL_NAME)}[version]


def test_el_candidato_se_compara_con_la_activa_sobre_el_mismo_valid(
    historico, monkeypatch, tmp_path
):
    """Solo sobre lo posterior a la activa, y contra el candidato ajustado con lo
    mismo que ella vio. El empate pasa; uno peor, no."""
    primero = _entrenar_y_activar(monkeypatch, tmp_path, hasta="2025-09-30")
    segundo = entrenar(activar=False, model_path=tmp_path / "b.pkl")

    assert segundo["n_por_fuente"] == {"placsp": segundo["n_dataset"]}
    assert segundo["version_activa"] == primero["version"]
    # Octubre de 2025 a febrero de 2026, ocho por mes: lo que la activa no vio.
    assert segundo["n_comparacion_activa"] == 40
    # Mismo dato, mismo entrenamiento determinista.
    assert segundo["mejora_sobre_activa"] == pytest.approx(0.0, abs=1e-9)
    assert "versión activa" not in segundo["promotion_reason"]
    # El segmento se mide sobre esos mismos cuarenta; `mae_baseline` es la media de los folds.
    nuevos = [f for f in construir_dataset_baja() if f.fecha >= "2025-10"]
    fallos = [abs(p.p50 - f.baja) for p, f in zip(predecir_baseline(nuevos), nuevos, strict=True)]
    assert segundo["mae_baseline_activa"] == pytest.approx(sum(fallos) / 40, abs=1e-5)
    assert segundo["mae_baseline_activa"] != segundo["mae_baseline"]

    monkeypatch.setitem(baja_model_mod._HIPER_BASE, "max_iter", 1)
    tercero = entrenar(activar=False, model_path=tmp_path / "c.pkl")

    assert tercero["mejora_sobre_activa"] < 0
    assert tercero["cumple_criterios"] is False
    assert "es peor que la versión activa" in tercero["promotion_reason"]


def test_sin_adjudicaciones_posteriores_a_la_activa_no_se_promociona(
    historico, monkeypatch, tmp_path
):
    primero = _entrenar_y_activar(monkeypatch, tmp_path)
    segundo = entrenar(activar=False, model_path=tmp_path / "b.pkl")

    assert segundo["dataset_sha256"] == primero["dataset_sha256"]
    assert "mejora_sobre_activa" not in segundo
    assert "sin comparar con la activa: solo 0 pares" in _nota(segundo["version"])
    assert "no se pudo comparar con la versión activa" in segundo["promotion_reason"]


@pytest.mark.parametrize(
    ("error", "bloquea", "motivo"),
    [
        (ArtefactoIncompatible, False, "artefacto_incompatible"),
        (ValueError, True, "error: ValueError"),
    ],
)
def test_no_poder_comparar_con_la_activa_se_ve_en_el_registro(
    historico, monkeypatch, tmp_path, error, bloquea, motivo
):
    """Un artefacto que esta instalación no sabe leer no se sirve: se anota y no
    bloquea. Un fallo cualquiera bloquea, porque la activa puede estar sana."""
    _entrenar_y_activar(monkeypatch, tmp_path)

    def _revienta(*_args, **_kwargs):
        raise error("roto")

    monkeypatch.setattr(BajaModel, "load", _revienta)
    segundo = entrenar(activar=False, model_path=tmp_path / "b.pkl")

    razon = segundo["promotion_reason"]
    assert ("no se pudo comparar con la versión activa" in razon) is bloquea
    assert f"sin comparar con la activa: {motivo}" in _nota(segundo["version"])


# Scoring batch


def test_scoring_sin_modelo_activo_sirve_el_baseline_crudo(db):
    """Es el contrato, no una avería: ``degradado`` queda a None. Sin pares
    resueltos suficientes tampoco se ensancha el intervalo."""
    _sembrar_abierta_con_poco_historico()

    stats = score_predicciones_baja()

    assert stats["serving"] == "baseline"
    assert stats["degradado"] is None
    assert stats["conformal_offset_baseline"] == 0.0
    assert stats["filas"] == 1
    pred = prediccion_baja("ABIERTA")
    assert pred["model_version"] is None and pred["serving"] == "baseline"
    assert 0 <= pred["p10"] <= pred["p50"] <= pred["p90"] < 1
    assert pred["p90"] - pred["p10"] == pytest.approx(0.8 * pred["p50"], rel=1e-3)

    # Repetirlo no duplica.
    assert score_predicciones_baja()["filas"] == 1
    with connect() as c:
        assert c.execute("SELECT COUNT(*) FROM predicciones_baja").fetchone()[0] == 1


def test_scoring_baseline_conformaliza_el_intervalo(db):
    """Con pares resueltos suficientes, el baseline servido ensancha su ±40 %."""
    with connect() as c:
        # p50 = 0.10 acierta en Organo A y se queda muy corto en Organo B.
        for i in range(_sembrar_historico(c, n_meses=8, por_mes=5)):
            sembrar_prediccion(c, f"H{i}", 0.06, 0.10, 0.14, version=None)
        _insertar_abierta(c)

    stats = score_predicciones_baja()

    assert stats["serving"] == "baseline"
    assert stats["conformal_offset_baseline"] > 0
    pred = prediccion_baja("ABIERTA")
    assert pred["model_version"] is None
    assert 0 <= pred["p10"] <= pred["p50"] <= pred["p90"] < 1
    assert pred["p90"] - pred["p10"] > 0.8 * pred["p50"]


def _sin_artefacto(_pkl: Path) -> None:
    return None


def _de_otra_version_de_sklearn(pkl: Path) -> Path:
    pkl.write_bytes(b"c_modulo_que_ya_no_existe\nHalfSquaredError\n.")
    write_checksum(pkl)
    return pkl


def _con_otro_layout(pkl: Path) -> Path:
    BajaModel({}, {}, metadata={"feature_columns": ["cpv2", "n_ofertas"]}).save(pkl)
    return pkl


@pytest.mark.parametrize(
    ("preparar", "motivo"),
    [
        (_sin_artefacto, "artefacto_irresoluble"),
        (_de_otra_version_de_sklearn, "artefacto_incompatible"),
        (_con_otro_layout, "feature_schema_mismatch"),
    ],
)
def test_scoring_degrada_a_baseline_si_el_activo_no_se_puede_servir(
    db, monkeypatch, tmp_path, preparar, motivo
):
    """``degradado`` distingue este baseline del honesto: el workflow se pone en
    rojo solo aquí."""
    _sembrar_abierta_con_poco_historico()
    pkl = preparar(tmp_path / "baja.pkl")
    register_version(name=MODEL_NAME, path="data/models/baja.pkl", sha256="", activate=True)
    monkeypatch.setattr(
        "services.ml.model_artifacts.resolve_active_artifact", lambda *_a, **_k: pkl
    )

    stats = score_predicciones_baja()

    assert stats["serving"] == "baseline"
    assert stats["degradado"] == motivo
    assert prediccion_baja("ABIERTA")["model_version"] is None


@pytest.mark.parametrize(
    ("metadata", "motivo"),
    [
        ({"feature_columns": ["cpv2", "n_ofertas"]}, "otras columnas"),
        ({"feature_columns": ["cpv4", "cpv2"]}, "otro orden"),
        ({}, "no registra feature_columns"),
    ],
)
def test_predict_rechaza_un_artefacto_con_otro_layout(metadata, motivo):
    """Falla cerrado: los árboles recibirían otras columnas en las mismas posiciones."""
    with pytest.raises(FeatureSchemaMismatch, match=motivo):
        BajaModel(modelos={}, categorias={}, metadata=metadata).predict([fila_sintetica()])


@pytest.mark.parametrize("clave_extra", [{}, {"feature_columns_usadas": ["cpv2", "mes"]}])
def test_anadir_una_feature_no_deja_sin_servir_al_modelo_anterior(clave_extra):
    """La activa predice con sus columnas; si no, cada feature nueva la degrada al baseline."""
    metadata = {"feature_columns": ["cpv2", "mes", "trimestre"], **clave_extra}
    suyas = clave_extra.get("feature_columns_usadas", metadata["feature_columns"])
    filas = [fila_sintetica(**{c: float(i) for c in suyas[1:]}) for i in range(40)]
    X, categorias = _codificar(filas)
    X = X[:, [FEATURE_COLUMNS.index(c) for c in suyas]]
    est = HistGradientBoostingRegressor(max_iter=20, min_samples_leaf=5).fit(
        X, np.linspace(0.0, 0.4, 40)
    )

    modelo = BajaModel(dict.fromkeys(QUANTILES, est), categorias, metadata=metadata)

    assert [p.p50 for p in modelo.predict(filas)] == pytest.approx(est.predict(X), abs=1e-4)


def test_api_prediccion_baja(client, auth):
    _sembrar_abierta_con_poco_historico()
    score_predicciones_baja()

    resp = client.get("/api/v1/licitaciones/ABIERTA/prediccion-baja", headers=auth)

    assert resp.status_code == 200
    assert {"p10", "p50", "p90", "model_version", "computed_at", "serving"} <= set(resp.json())
    assert client.get("/api/v1/licitaciones/NADA/prediccion-baja", headers=auth).status_code == 404


@pytest.mark.parametrize("fiable", [True, False])
def test_api_la_mediana_solo_es_cifra_si_el_modelo_la_merece(client, auth, fiable):
    with connect() as c:
        _insertar_abierta(c)
        sembrar_prediccion(c, "ABIERTA", 0.06, 0.10, 0.14, version=1)
    registrar_version_de_baja(con_cifra=fiable)

    datos = client.get("/api/v1/licitaciones/ABIERTA/prediccion-baja", headers=auth).json()

    assert datos["p50"] == 0.10, "el campo sigue en el contrato"
    assert datos.get("p50_fiable", False) is fiable


# Target, baja real y media global: el denominador es el presupuesto de los lotes


@pytest.mark.parametrize(
    ("lotes", "adjudicado", "esperada"),
    [
        # El lote 3 se publicó y no se adjudicó: no entra en el denominador.
        pytest.param(
            {"1": 20_000, "2": 30_000, "3": 50_000},
            [("1", 15_000), ("2", 24_000)],
            1 - 39_000 / 50_000,
            id="solo_los_lotes_adjudicados",
        ),
        pytest.param(
            {"1": 20_000},
            [("1", 8_000), ("1", 9_000)],
            1 - 17_000 / 20_000,
            id="el_lote_compartido_entra_una_vez",
        ),
        pytest.param(
            {}, [(None, 40_000), (None, 35_000)], 1 - 75_000 / 100_000, id="sin_lote_el_expediente"
        ),
    ],
)
def test_baja_real_usa_el_presupuesto_efectivo_del_expediente(db, lotes, adjudicado, esperada):
    with connect() as c:
        sembrar_expediente(c, "EXP", lotes, *adjudicado)

    datos = prediccion_baja("EXP")

    assert datos["baja_real"] == pytest.approx(esperada)
    assert datos["importe_adjudicado"] == pytest.approx(sum(importe for _, importe in adjudicado))
    # La misma magnitud que aprende el modelo, en una sola fila por expediente.
    [fila] = construir_dataset_baja()
    assert fila.baja == pytest.approx(esperada)


def test_media_global_baja_usa_presupuesto_del_lote(db):
    with connect() as c:
        sembrar_expediente(c, "LOTE-BASE", {"1": 20_000}, ("1", 15_000))

    assert _media_global_baja() == pytest.approx(0.25)


def test_no_ve_adjudicaciones_posteriores_a_su_publicacion(db):
    """Anti-fuga: el ancla de una fila es su publicación, no su adjudicación."""
    with connect() as c:
        for lic_id, publicada, adjudicada, importe in (
            ("Z", "2024-06-01", "2024-08-01", 90_000),  # baja 0.10: X sí la ve
            ("Y", "2024-12-01", "2025-03-01", 50_000),  # resuelta tras publicarse X
            ("X", "2025-01-01", "2025-06-01", 80_000),
        ):
            sembrar_licitacion(c, lic_id, fecha_publicacion=publicada)
            sembrar_adjudicacion(c, lic_id, importe, fecha=adjudicada)

    x = next(f for f in construir_dataset_baja() if f.licitacion_id == "X")

    assert x.features["baja_media_organo"] == pytest.approx(0.10)
    assert x.features["n_obs_organo"] == pytest.approx(1.0)


def test_scoring_y_entrenamiento_comparten_las_columnas(db):
    """Ninguna feature puede existir al entrenar y faltar siempre al servir."""
    with connect() as c:
        _sembrar_historico(c, n_meses=6, por_mes=6)
        _insertar_abierta(c)

    entrenamiento = construir_dataset_baja()
    scoring = features_licitaciones_abiertas()
    assert entrenamiento and scoring

    def _presentes(filas, col):
        return sum(1 for f in filas if f.features.get(col) is not None) / len(filas)

    ausentes = [
        col
        for col in FEATURE_COLUMNS[len(CATEGORICAL_COLUMNS) :]
        if _presentes(entrenamiento, col) > 0.5 and _presentes(scoring, col) == 0.0
    ]
    assert not ausentes, f"features disponibles al entrenar y nunca al servir: {ausentes}"
    assert "n_ofertas" not in FEATURE_COLUMNS


# Conformalización del baseline


@pytest.mark.parametrize(
    ("offset", "p10", "p90"), [({}, 0.12, 0.28), ({"offset": 0.10}, 0.02, 0.38)]
)
def test_predecir_baseline_aplica_el_offset_sin_tocar_la_mediana(offset, p10, p90):
    fila = FilaDataset("X", "2026-06-01", features={"baja_media_organo_cpv4": 0.20})
    [pred] = predecir_baseline([fila], **offset)
    assert (pred.p10, pred.p50, pred.p90) == pytest.approx((p10, 0.20, p90))


def _pares_simetricos(p50=0.20, n=101, paso=0.004):
    """``(p50, realizada)`` con desviaciones simétricas y deterministas."""
    return [(p50, p50 + (i - n // 2) * paso) for i in range(n)]


def _cobertura(pares, offset=0.0):
    dentro = 0
    for p50, y in pares:
        lo, hi = intervalo_baseline(p50, offset)
        dentro += lo <= y <= hi
    return dentro / len(pares)


def test_offset_conformal_baseline_alcanza_la_cobertura_nominal():
    """El ±40% relativo no cubre el 80%; el offset es lo que lo consigue."""
    pares = _pares_simetricos()
    assert _cobertura(pares) < 0.45

    offset = offset_conformal_baseline(pares)

    assert offset > 0
    # Ni por debajo de la nominal ni tan ancho que sea inútil.
    assert 0.80 <= _cobertura(pares, offset) <= 0.87


@pytest.mark.parametrize("n", [0, 29])
def test_offset_conformal_baseline_sin_muestra_no_corrige(n):
    assert offset_conformal_baseline(_pares_simetricos(n=n)) == 0.0


def test_intervalo_baseline_conserva_la_monotonia_con_offset_negativo():
    lo, hi = intervalo_baseline(0.20, offset=-0.5)
    assert lo <= 0.20 <= hi
    assert intervalo_baseline(0.20, offset=-0.02) == pytest.approx((0.14, 0.26))


def test_offset_conformal_baseline_cuenta_el_clip_en_cero():
    """El score ignora los pares que ningún offset puede capturar.

    ``p10`` se clipa a 0 y la baja puede ser negativa (sobrecoste). Contar esos
    pares como capturables corta el cuantil demasiado pronto. Se siembran con
    ``p50`` pequeño porque su score ingenuo también lo es.
    """
    pares = [(0.05, -0.005)] * 20
    pares += [(0.20, 0.20 + k * 0.005) for k in range(-40, 40)]

    p10, p90 = np.array([intervalo_baseline(p50) for p50, _ in pares]).T
    y = np.array([realizada for _, realizada in pares])
    # El cuantil ingenuo: el score de Romano sin descartar lo inalcanzable.
    ingenuo = _cuantil_conformal(np.maximum(p10 - y, y - p90), 0.80)
    corregido = offset_conformal_baseline(pares)

    assert corregido > ingenuo
    assert _cobertura(pares, ingenuo) < 0.80, "el cuantil ingenuo se queda corto"
    assert _cobertura(pares, corregido) >= 0.80


def test_offset_conformal_baseline_no_finge_una_nominal_imposible():
    """Con un 40% de sobrecostes el techo es el 60%: se sirve el offset más
    pequeño que lo alcanza, y el hueco lo reporta el monitor de calibración."""
    pares = [(0.20, -0.05)] * 40 + [(0.20, 0.20 + k * 0.002) for k in range(-30, 30)]
    offset = offset_conformal_baseline(pares)

    assert math.isfinite(offset)
    assert _cobertura(pares, offset) == pytest.approx(0.60)
    assert _cobertura(pares, offset + 0.10) == pytest.approx(0.60)


# Conformal del modelo con masa en 0: offset por lado y gate por cola


def test_offset_simetrico_se_clava_en_cero_con_masa_en_cero():
    """Con p10 = 0 y bajas = 0 el score vale 0 justo donde cae el cuantil, y el
    extremo superior, que sobra de ancho, no se puede estrechar."""
    y = np.random.default_rng(7).uniform(0.05, 0.35, 1000)
    y[:300] = 0.0
    p10, p90 = np.zeros(len(y)), np.full(len(y), 0.50)  # p90 muy holgado

    assert _cuantil_conformal(np.maximum(p10 - y, y - p90), 0.80) == 0.0
    inferior, superior = _offsets_conformal_por_lado(p10, p90, y)
    assert superior < 0, "el extremo superior debe estrecharse"
    assert float(np.mean(y > p90 + superior)) == pytest.approx(0.10, abs=0.02)
    assert float(np.mean(y < p10 - inferior)) <= 0.10


def test_artefacto_sin_offset_por_lado_usa_el_simetrico_en_los_dos():
    assert BajaModel({}, {}, metadata={"conformal_offset": 0.03}).offsets_conformal == (0.03, 0.03)


@pytest.mark.parametrize(
    ("inferior", "inferior_con_empates", "superior", "esperado"),
    [
        # Un 30 % de ceros empata con p10 = 0 y nada cae por debajo.
        pytest.param(0.0, 0.30, 0.10, None, id="masa_en_cero"),
        pytest.param(0.0, 0.0, 0.10, "cola inferior con empates", id="inferior_vacia"),
        pytest.param(0.10, 0.10, 0.20, "cola superior 0.2000", id="superior_corta"),
    ],
)
def test_motivos_cobertura_juzga_cada_cola(inferior, inferior_con_empates, superior, esperado):
    motivos = motivos_cobertura(
        {
            "fallo_inferior": inferior,
            "fallo_inferior_con_empates": inferior_con_empates,
            "fallo_superior": superior,
            "fallo_superior_con_empates": superior,
        }
    )
    if esperado is None:
        assert motivos == []
    else:
        assert any(esperado in m for m in motivos)


# Rolling-origin: los folds se cortan por la fecha en que la baja es observable


def _dataset_publicacion_vs_adjudicacion(
    *, meses: int = 48, por_mes: int = 10, retardo_meses: int = 8
) -> tuple[list[FilaDataset], dict[str, str]]:
    """Filas publicadas mes a mes y adjudicadas ``retardo_meses`` después."""

    def _fecha(indice: int) -> str:
        return datetime(2021 + indice // 12, indice % 12 + 1, 15).strftime("%Y-%m-%d")

    filas: list[FilaDataset] = []
    fechas_label: dict[str, str] = {}
    for mes in range(meses):
        for k in range(por_mes):
            lic_id = f"L{mes:02d}-{k}"
            filas.append(FilaDataset(lic_id, _fecha(mes), features={}, baja=0.1))
            fechas_label[lic_id] = _fecha(mes + retardo_meses)
    return filas, fechas_label


def test_ningun_fold_entrena_con_etiquetas_posteriores_a_su_corte():
    filas, fechas_label = _dataset_publicacion_vs_adjudicacion()

    folds = _folds_rolling(filas, 6, 3, fechas_label)

    assert len(folds) == 3
    for train, valid in folds:
        assert train and valid
        corte = min(f.fecha for f in valid)  # origen del fold
        assert max(fechas_label[f.licitacion_id] for f in train) < corte
        # Banda de embargo: publicadas antes del corte y sin adjudicar. Su baja
        # no se conocía y ya no son test; quedan fuera de los dos lados.
        usadas = {f.licitacion_id for f in (*train, *valid)}
        embargadas = {f.licitacion_id for f in filas if f.fecha < corte} - usadas
        assert embargadas
        assert all(fechas_label[lic_id] >= corte for lic_id in embargadas)


def test_el_split_unico_de_respaldo_tambien_embarga_el_train():
    """El fallback de histórico corto comparte el criterio de los folds."""
    filas, fechas_label = _dataset_publicacion_vs_adjudicacion(
        meses=12, por_mes=12, retardo_meses=2
    )

    train, valid = _split_temporal(filas, 6, fechas_label)

    assert train and valid
    corte = min(f.fecha for f in valid)
    assert max(fechas_label[f.licitacion_id] for f in train) < corte


def test_se_valida_y_calibra_solo_con_lo_que_estaba_abierto_al_publicarse():
    """La mitad de las filas aparece publicada ya adjudicada: no es lo que se sirve."""
    filas, fechas_label = _dataset_publicacion_vs_adjudicacion(por_mes=20, retardo_meses=1)
    for fila in filas[1::2]:
        fechas_label[fila.licitacion_id] = fila.fecha

    def abierta(f: FilaDataset) -> bool:
        return fechas_label[f.licitacion_id] > f.fecha

    folds = _folds_rolling(filas, 6, 3, fechas_label)

    assert len(folds) == 3
    for train, valid in folds:
        assert all(abierta(f) for f in valid)
        # El train sí las usa: quitarlas no mejoraba el error.
        assert not all(abierta(f) for f in train)

    ajuste, calibracion = _separar_calibracion(
        train, valid, valid_meses=6, fechas_label=fechas_label, usar_conformal=True
    )
    assert len(ajuste) < len(train)
    assert calibracion
    assert all(abierta(f) for f in calibracion)
