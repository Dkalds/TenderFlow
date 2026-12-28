"""``scripts/ml_clasificadores.py``: despacho, informes y las entradas de siempre (``python -m``)."""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path
from typing import Any

import pytest

from scripts import ml_clasificadores as cli


def test_help_sale_con_cero_y_lista_los_comandos(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["--help"]) == 0

    salida = capsys.readouterr().out
    for comando in cli.COMANDOS:
        assert comando in salida


def test_un_comando_desconocido_sale_con_uno(capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.main(["entrenar-todo"]) == 1

    assert "Comando desconocido: entrenar-todo" in capsys.readouterr().out


def test_sin_comando_entrena(monkeypatch: pytest.MonkeyPatch) -> None:
    llamados: list[list[str]] = []
    monkeypatch.setitem(cli._DESPACHO, "train", lambda argv: llamados.append(list(argv)) or 0)

    assert cli.main([]) == 0
    assert llamados == [[]]


def test_precompute_pasa_force(monkeypatch: pytest.MonkeyPatch) -> None:
    vistos: list[bool] = []

    def _precompute(*, force: bool) -> dict[str, int]:
        vistos.append(force)
        return {"updated": 3}

    monkeypatch.setattr("services.ml.classifier_training.precompute_ml_proba", _precompute)

    assert cli.main(["precompute", "--force"]) == 0
    assert vistos == [True]


def _informe_sap(resultado: dict[str, Any]) -> list[str]:
    return cli.lineas_entrenamiento_sap(
        resultado, min_muestras=50, ruta_modelo=Path("data/models/sap_classifier.pkl")
    )


def test_el_informe_sap_de_una_version_registrada_dice_que_no_esta_activa() -> None:
    """`train_from_db` no activa: el informe no puede decir que ya se sirve."""
    promocion = {
        "version": 4,
        "pendiente_de_activar": True,
        "artefacto": "data/models/sap_classifier-abc123def456.pkl",
    }
    lineas = _informe_sap({"f1": 0.9, "promotion": promocion})

    assert lineas[0] == "  f1: 0.9"
    assert not any("promotion" in linea for linea in lineas)
    assert any("Versión 4 registrada SIN activar" in linea for linea in lineas)
    assert any("sap_classifier-abc123def456.pkl" in linea for linea in lineas)
    assert lineas[-1].endswith("gh workflow run ml-entrenar.yml -f modelo=sap")


def test_el_informe_sap_explica_por_que_no_hay_version() -> None:
    rechazo = {"version": 5, "motivos_rechazo": ["recall_no_keyword"]}
    ultima = _informe_sap({"f1": 0.2, "promotion": rechazo})[-1]
    assert "rechazó la versión 5: recall_no_keyword" in ultima

    una_clase = _informe_sap({"error": "single_class", "n_positive": 80, "n_negative": 0})
    assert any("clase única" in linea for linea in una_clase)
    assert una_clase[-1].endswith(f"{cli.PROGRAMA} seed-negatives")

    pocas = _informe_sap({"error": "insufficient_data", "n_samples": 12})
    assert "12 muestras (mínimo 50)" in pocas[-1]


def test_el_informe_de_entrenamiento_tech_desglosa_por_tecnologia() -> None:
    metricas = {
        "micro_f1_all_labels": 0.8,
        "labels_circulares": False,
        "per_tech": {
            "SAP": {"tier": "ml", "n_positive": 120, "threshold": 0.5, "f1": 0.91234},
            "Salesforce": {"tier": "rules", "n_positive": 3, "threshold": None, "f1": None},
        },
    }

    lineas = cli.lineas_entrenamiento_tech(metricas, ruta_modelo=Path("m.pkl"))

    assert "F1=0.912" in next(linea for linea in lineas if "- SAP" in linea)
    assert "F1=—" in next(linea for linea in lineas if "- Salesforce" in linea)
    error = cli.lineas_entrenamiento_tech({"error": "x"}, ruta_modelo=Path("m.pkl"))
    assert error[-1].startswith("[ERROR]")


@pytest.mark.parametrize(
    ("modulo", "argumento", "codigo", "texto"),
    [
        ("services.ml.sap_classifier", "--help", 0, "scripts/ml_clasificadores.py"),
        ("scraper.ml_classifier", "comando-inexistente", 1, "Comando desconocido"),
    ],
)
def test_python_m_de_los_modulos_de_siempre_llega_al_cli(
    modulo: str, argumento: str, codigo: int, texto: str
) -> None:
    """Runbooks y manos los siguen usando: no pueden volverse un no-op silencioso."""
    proceso = subprocess.run(
        [sys.executable, "-m", modulo, argumento],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )

    assert proceso.returncode == codigo, proceso.stderr
    assert texto in proceso.stdout
