"""Modo sombra del modelo de baja.

El batch sirve lo de siempre y, además, puntúa la versión registrada más nueva
que la activa en ``predicciones_baja_sombra``. Al adjudicarse esas
licitaciones, el candidato se mide contra la realidad y contra lo servido.
"""

from __future__ import annotations

import pytest

from db.model_registry import activate_version
from db.repositories.ml_dataset import MlDatasetRepository
from db.repositories.predicciones import PrediccionesRepository
from services.ml.baja_model import MODEL_NAME, entrenar
from services.ml.calibration import calibracion_sombra
from services.ml.scoring import prediccion_baja, score_predicciones_baja
from tests.ml_comun import sembrar_adjudicacion
from tests.test_ml_baja_model import _entrenar_barato, _insertar_abierta, _sembrar_historico


def _filas_sombra(db) -> list[tuple[str, int]]:
    with db.connect() as c:
        return c.execute(
            "SELECT licitacion_id, model_version FROM predicciones_baja_sombra ORDER BY 1"
        ).fetchall()


def test_el_candidato_se_puntua_en_sombra_sin_servirse(db, monkeypatch, tmp_path):
    _entrenar_barato(monkeypatch)
    with db.connect() as c:
        _sembrar_historico(c)
        _insertar_abierta(c, "AB-1")
    entrenar(activar=False, model_path=tmp_path / "baja.pkl")

    stats = score_predicciones_baja()

    assert stats["serving"] == "baseline"
    assert stats["sombra"] == {"version": 1, "filas": 1}
    assert _filas_sombra(db) == [("AB-1", 1)]
    assert prediccion_baja("AB-1")["model_version"] is None, "lo servido sigue siendo el baseline"

    # Activada, ya no hay candidato más nuevo que ella.
    activate_version(MODEL_NAME, 1)
    assert score_predicciones_baja()["sombra"] is None


def test_un_candidato_nuevo_retira_las_filas_del_anterior(db):
    with db.connect() as c:
        _insertar_abierta(c, "AB-1")
    repo = PrediccionesRepository()
    repo.guardar_baja_sombra([("AB-1", 0.1, 0.2, 0.3, None)], model_version=1, computed_at="t1")
    repo.guardar_baja_sombra([("AB-1", 0.1, 0.2, 0.3, 0.4)], model_version=2, computed_at="t2")
    assert _filas_sombra(db) == [("AB-1", 2)]


def test_la_calibracion_de_la_sombra_compara_con_lo_servido_en_los_mismos_pares(db):
    with db.connect() as c:
        _insertar_abierta(c, "AB-1")
        # baja real = 1 - 240.000 / 300.000 = 0,20
        sembrar_adjudicacion(c, "AB-1", 240_000, fecha="2026-07-01")
    repo = PrediccionesRepository()
    repo.guardar_baja([("AB-1", None, 0.0, 0.10, 0.3, None, "t1", None)])
    repo.guardar_baja_sombra([("AB-1", 0.1, 0.18, 0.3, None)], model_version=3, computed_at="t1")

    (medida,) = MlDatasetRepository().calibracion_baja_sombra()

    assert medida["model_version"] == 3 and medida["n"] == 1
    assert float(medida["mae"]) == pytest.approx(0.02)
    assert float(medida["mae_servido"]) == pytest.approx(0.10)
    assert float(medida["cobertura"]) == 1.0


def test_calibracion_sombra_sin_pares_suficientes_no_juzga(db):
    assert calibracion_sombra()["status"] == "sin_candidato"
    assert calibracion_sombra({"version": 2, "filas": 10})["status"] == "sin_datos"
