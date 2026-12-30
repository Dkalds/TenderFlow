"""La comparación que deja entrar sola una dependencia que carga modelos (ADR-047)."""

from __future__ import annotations

import math
from pathlib import Path

import joblib
import pytest

from scripts import comparar_puntuacion as c


def test_solo_cuentan_los_pines_de_lo_que_carga_modelos() -> None:
    base = "numpy==2.5.5 \\\n    --hash=sha256:aa\nfastapi==1.0.0 \\\n    # via numpy==9.9.9\n"
    assert c.pines(base) == {"numpy": "2.5.5"}
    assert c.pines(base) == c.pines(base.replace("fastapi==1.0.0", "fastapi==2.0.0"))
    assert c.pines(base) != c.pines(base.replace("numpy==2.5.5", "numpy==3.0.0"))


@pytest.mark.parametrize(
    "ahora",
    [
        {"m": [0.1, 0.20001]},  # otra puntuación
        {"m": [0.1, math.nan]},
        {"m": [0.1]},
        {},  # un modelo que ya no se compara
    ],
)
def test_no_puntuar_igual_se_dice(ahora: c.Puntuaciones) -> None:
    assert len(c.diferencias({"m": [0.1, 0.2]}, ahora)) == 1


def test_el_ruido_de_coma_flotante_no_es_una_diferencia() -> None:
    assert c.diferencias({"m": [0.1, 0.2]}, {"m": [0.1 + 1e-12, 0.2]}) == []


def test_ve_un_artefacto_que_ya_no_predice_lo_mismo(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Con los modelos de la aplicación, entrenados y leídos de disco."""
    monkeypatch.delenv("EMBEDDINGS_ONNX_DIR", raising=False)
    assert c.main(["guardar", str(tmp_path)]) == 0
    assert c.main(["comparar", str(tmp_path)]) == 0

    artefacto = tmp_path / "retencion.pkl"
    modelo = joblib.load(artefacto)
    modelo.clf.calibrated_classifiers_ = modelo.clf.calibrated_classifiers_[:1]
    modelo.save(artefacto)
    assert c.main(["comparar", str(tmp_path)]) == 1
