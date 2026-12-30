"""``nivel1.yml`` y los dos workflows que rodean a ``ml_proba``.

Fija lo que solo vive en YAML: que el job que lee textos de terceros con la clave de
NVIDIA no puede publicar, que se sube el fichero que emitió el entrenamiento a la
Release fija, y que la activación va después de la subida.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

from shared.release_assets import ML_MODELS_RELEASE_TAG

_WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
_SUBIDA = "Upload artifacts to release"
_VIGILAR = "Vigilar y activar"


def _doc(nombre: str = "nivel1.yml") -> dict[Any, Any]:
    doc = yaml.safe_load((_WORKFLOWS / nombre).read_text(encoding="utf-8"))
    assert isinstance(doc, dict)
    return doc


def _disparadores(doc: dict[Any, Any]) -> dict[str, Any]:
    """El bloque ``on:``. PyYAML lee esa clave como el booleano ``True``."""
    disparadores = doc.get("on", doc.get(True))
    assert isinstance(disparadores, dict)
    return disparadores


def _step(nombre: str, job: str = "modelo", workflow: str = "nivel1.yml") -> dict[str, Any]:
    return next(s for s in _doc(workflow)["jobs"][job]["steps"] if s.get("name") == nombre)


def test_quien_lee_pliegos_no_publica_y_quien_publica_no_tiene_la_clave() -> None:
    doc = _doc()
    examen, modelo = doc["jobs"]["examen"], doc["jobs"]["modelo"]

    assert doc["permissions"] == {"contents": "read"}
    assert "permissions" not in examen
    assert modelo["permissions"] == {"contents": "write"}
    assert "NVIDIA_API_KEY" in str(examen)
    assert "NVIDIA_API_KEY" not in str(modelo) + str(doc["env"])


def test_sube_lo_que_emitio_el_entrenamiento_a_la_release_fija() -> None:
    paso = _step(_SUBIDA)

    assert paso["env"]["ARTEFACTOS"] == "${{ steps.entrenar.outputs.artefactos }}"
    assert paso["if"] == "steps.entrenar.outputs.artefactos != ''"
    assert paso["env"]["TAG"] == ML_MODELS_RELEASE_TAG
    assert 'gh release upload "$TAG" $ARTEFACTOS --clobber' in paso["run"]
    assert "--latest=false" in paso["run"]
    assert "delete-asset" not in paso["run"]


def test_activa_despues_de_subir_y_vigila_aunque_el_entrenamiento_falle() -> None:
    nombres = [s.get("name") for s in _doc()["jobs"]["modelo"]["steps"]]

    assert nombres[-3:] == ["Entrenar si toca", _SUBIDA, _VIGILAR]
    assert "!cancelled()" in _step(_VIGILAR)["if"]
    # Sin token no se coteja el sha256 publicado, y sin cotejo no hay activación.
    assert _step(_VIGILAR)["env"]["GITHUB_TOKEN"] == "${{ github.token }}"
    assert "!cancelled()" in _doc()["jobs"]["modelo"]["if"]


def test_entrenar_no_se_come_el_tiempo_de_vigilar() -> None:
    modelo = _doc()["jobs"]["modelo"]

    assert _step("Entrenar si toca")["timeout-minutes"] == 15
    gastan = sum(s.get("timeout-minutes", 0) for s in modelo["steps"])
    assert modelo["timeout-minutes"] - gastan >= 15


def test_la_muestra_de_etiquetas_no_quita_tiempo_al_examen() -> None:
    """Va después, corre aunque el examen avise y cabe entera en el límite del job."""
    examen = _doc()["jobs"]["examen"]
    nombres = [s.get("name") for s in examen["steps"]]
    muestra = _step("Leer etiquetas de tecnología", "examen")

    assert nombres[-2:] == ["Leer pliegos", "Leer etiquetas de tecnología"]
    assert "!cancelled()" in muestra["if"]
    assert "steps.schema.outcome == 'success'" in muestra["if"]
    gastan = sum(s.get("timeout-minutes", 0) for s in examen["steps"])
    assert examen["timeout-minutes"] - gastan >= 3


def test_los_scripts_no_interpolan_expresiones() -> None:
    for job in _doc()["jobs"].values():
        for step in job["steps"]:
            assert "${{" not in str(step.get("run", "")), step.get("name")


def test_dos_noches_no_se_pisan() -> None:
    assert _doc()["concurrency"] == {"group": "nivel1", "cancel-in-progress": False}


def test_la_ingesta_no_puede_publicar_ni_lanzar_entrenamientos() -> None:
    assert _doc("scrape-daily.yml")["permissions"] == {"contents": "read", "actions": "read"}


def test_el_rescore_solo_se_lanza_a_mano_y_no_publica() -> None:
    """Reescribe una columna entera de producción: nunca por calendario."""
    doc = _doc("operaciones-datos.yml")
    assert list(_disparadores(doc)) == ["workflow_dispatch"]
    assert doc["permissions"] == {"contents": "read"}

    paso = _step("Rescore", "rescore_ml_proba", "operaciones-datos.yml")
    assert str(paso["run"]).strip() == "python -m scheduler.jobs.ml_training_run rescore"
    assert paso["env"]["ENV"] == "prod"
    # Sin token el artefacto no se baja de la Release y no hay modelo.
    assert paso["env"]["GITHUB_TOKEN"] == "${{ github.token }}"
