"""Activación de un modelo predictivo desde ``operaciones-datos.yml`` (``activar-predictivo``).

Solo se activa lo que el scoring podría servir: versión promocionable,
artefacto resuelto con su sha256 y, en baja, el layout de features actual. Sin
``--aplicar`` no escribe nada.
"""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

import db.model_registry as registro
import scheduler.jobs.ml_predicciones as job
import services.ml.baja_model as baja_model_mod
import services.ml.model_artifacts as artefactos
import services.ml.retencion_model as retencion_model_mod
from shared.model_integrity import ArtefactoIncompatible

_SHA = "ab" * 32
_ASSET = "baja_model-abc123.pkl"


def _release(sha256: str) -> list[dict[str, Any]]:
    """La Release `ml-models` tal como la devuelve la API de GitHub."""
    asset = {"id": 11, "name": _ASSET, "digest": f"sha256:{sha256}"}
    return [{"id": 1, "tag_name": "ml-models", "assets": [asset]}]


def _version(version: int, *, promocionable: bool = True) -> dict[str, Any]:
    return {
        "version": version,
        "metrics": {
            "promocionable": promocionable,
            "promotion_reason": f"razón v{version}",
        },
        "notes": "",
        "path": f"data/models/{_ASSET}",
        "sha256": _SHA,
    }


@pytest.fixture()
def entorno(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> dict[str, Any]:
    pkl = tmp_path / "baja_model-abc123.pkl"
    estado: dict[str, Any] = {
        "versiones": [_version(6), _version(5, promocionable=False)],
        "activada": None,
        "artefacto": pkl,
        "modelo": MagicMock(),
        "releases": _release(_SHA),
    }
    monkeypatch.setattr(artefactos, "fetch_model_releases", lambda: estado["releases"])
    monkeypatch.setattr("scheduler.jobs.ml_training_run._ESPERA_VERIFICACION_SEGUNDOS", 0.0)
    monkeypatch.setattr(registro, "list_versions", lambda _n: estado["versiones"])
    monkeypatch.setattr(registro, "get_active", lambda _n: {"version": 4})

    def activar(nombre: str, version: int, *, por: str, motivo: str, esperada: int | None) -> bool:
        estado["activada"] = (nombre, version)
        estado["firma"] = (por, motivo)
        return True

    monkeypatch.setattr(registro, "activate_version", activar)
    monkeypatch.setattr(artefactos, "resolve_version_artifact", lambda _n, _v: estado["artefacto"])
    monkeypatch.setattr(
        baja_model_mod.BajaModel, "load", classmethod(lambda _cls, *_a, **_k: estado["modelo"])
    )
    return estado


def test_sin_aplicar_comprueba_y_no_activa(entorno: dict[str, Any]) -> None:
    r = job.activar_predictivo("baja_model", 6, aplicar=False)
    assert r["activada"] is False and r["version_anterior"] == 4
    assert r["artefacto"] == "baja_model-abc123.pkl"
    assert entorno["activada"] is None
    entorno["modelo"].verificar_features.assert_called_once_with()


def test_con_aplicar_activa_la_version(entorno: dict[str, Any]) -> None:
    assert job.activar_predictivo("baja_model", 6, aplicar=True)["activada"] is True
    assert entorno["activada"] == ("baja_model", 6)
    assert entorno["firma"] == ("manual", "razón v6")


@pytest.mark.parametrize(
    ("releases", "estado"),
    [([], "sin_publicar"), (_release("cd" * 32), "divergente")],
    ids=["sin publicar", "otro contenido"],
)
def test_rechaza_lo_que_la_release_no_publica(
    entorno: dict[str, Any], releases: list[dict[str, Any]], estado: str
) -> None:
    """El fichero está en este disco, pero el runner del scoring no lo encontraría."""
    entorno["releases"] = releases
    with pytest.raises(job.ActivacionRechazada, match=estado):
        job.activar_predictivo("baja_model", 6, aplicar=True)
    assert entorno["activada"] is None


def test_rechaza_una_version_que_no_paso_el_gate(entorno: dict[str, Any]) -> None:
    with pytest.raises(job.ActivacionRechazada, match="no pasó el gate: razón v5"):
        job.activar_predictivo("baja_model", 5, aplicar=True)
    assert entorno["activada"] is None


def test_rechaza_un_artefacto_irresoluble(entorno: dict[str, Any]) -> None:
    entorno["artefacto"] = None
    with pytest.raises(job.ActivacionRechazada, match="no se puede resolver"):
        job.activar_predictivo("baja_model", 6, aplicar=True)
    assert entorno["activada"] is None


@pytest.mark.parametrize(
    ("nombre", "clase"),
    [
        ("baja_model", baja_model_mod.BajaModel),
        ("retencion_model", retencion_model_mod.RetencionModel),
    ],
)
def test_rechaza_un_artefacto_de_otra_version_de_las_librerias(
    entorno: dict[str, Any], monkeypatch: pytest.MonkeyPatch, nombre: str, clase: type
) -> None:
    monkeypatch.setattr(
        clase, "load", MagicMock(side_effect=ArtefactoIncompatible("No module named '_loss'"))
    )
    with pytest.raises(job.ActivacionRechazada, match="_loss"):
        job.activar_predictivo(nombre, 6, aplicar=True)
    assert entorno["activada"] is None


def test_rechaza_un_layout_de_features_distinto(entorno: dict[str, Any]) -> None:
    entorno["modelo"].verificar_features.side_effect = baja_model_mod.FeatureSchemaMismatch("x")
    with pytest.raises(job.ActivacionRechazada):
        job.activar_predictivo("baja_model", 6, aplicar=True)
    assert entorno["activada"] is None


@pytest.mark.parametrize(("nombre", "version"), [("sap_classifier", 6), ("baja_model", 99)])
def test_rechaza_modelos_y_versiones_que_no_existen(
    entorno: dict[str, Any], nombre: str, version: int
) -> None:
    with pytest.raises(job.ActivacionRechazada):
        job.activar_predictivo(nombre, version, aplicar=True)


def test_el_cli_devuelve_1_y_lo_resume_al_rechazar(
    entorno: dict[str, Any], monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    resumen = tmp_path / "resumen.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(resumen))
    assert job.activar_cli(["baja_model:5", "--aplicar"]) == 1
    assert "Versión NO activada" in resumen.read_text(encoding="utf-8")


def test_el_cli_retira_la_version_activa_solo_con_aplicar(
    tmp_db: Any, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """``modelo:base`` deja el modelo sin versión activa, y se puede volver a ella."""
    for nombre in ("retencion_model", "baja_model"):
        registro.register_version(
            name=nombre, path="x.pkl", sha256="0" * 64, metrics={}, n_samples=1, activate=True
        )
    resumen = tmp_path / "resumen.md"
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(resumen))

    assert job.activar_cli(["retencion_model:base"]) == 0
    assert registro.get_active("retencion_model") is not None

    assert job.activar_cli(["retencion_model:base", "--aplicar"]) == 0
    assert registro.get_active("retencion_model") is None
    assert registro.get_active("baja_model") is not None
    assert len(registro.list_versions("retencion_model")) == 1
    assert "Versión retirada" in resumen.read_text(encoding="utf-8")

    # Repetirlo no es un éxito mudo: dice que ya no hay nada que retirar.
    assert job.activar_cli(["retencion_model:base", "--aplicar"]) == 1
    assert job.activar_cli(["sap_classifier:base", "--aplicar"]) == 1


@pytest.mark.parametrize(
    ("objetivo", "valido"),
    [
        ("retencion_model:8", True),
        ("retencion_model:base", True),
        ("retencion_model", False),
        ("retencion_model:", False),
        ("retencion_model:basex", False),
        ("retencion_model:8; rm", False),
    ],
)
def test_el_workflow_acepta_lo_mismo_que_el_cli(
    entorno: dict[str, Any], objetivo: str, valido: bool
) -> None:
    # 2 es «no entiendo el argumento»; una versión inexistente da 1.
    assert (job.activar_cli([objetivo]) != 2) is valido

    yml = Path(__file__).resolve().parents[1] / ".github" / "workflows" / "operaciones-datos.yml"
    patron = re.search(r'"\$OBJETIVO" =~ (\S+) \]\]', yml.read_text(encoding="utf-8"))
    assert patron is not None
    assert (re.search(patron.group(1), objetivo) is not None) is valido


def test_el_cli_exige_modelo_y_version(entorno: dict[str, Any]) -> None:
    assert job.activar_cli(["baja_model"]) == 2
