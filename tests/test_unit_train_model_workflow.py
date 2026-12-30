"""``ml-entrenar.yml`` (job ``sap``) sube el fichero cuyo sha256 quedó registrado, y activa después.

Publicar un modelo son dos escrituras: la fila de ``model_versions`` y el asset de
la Release. Si nombran ficheros distintos, o la versión se activa sin el asset
subido, ``resolve_active_artifact`` cae por ``ModelArtifactMismatch`` en todos los
runners (pasó el 2026-09-29). ``tests/test_ml_promotion_gate.py`` fija la primera
mitad; aquí, lo que vive en YAML.
"""

from __future__ import annotations

from typing import Any

from scheduler.concept_drift import _WORKFLOW_ENTRENAMIENTO
from services.ml.classifier_training import _MODEL_DIR
from services.ml.sap_classifier import _MODEL_PATH
from shared.release_assets import ML_MODELS_RELEASE_TAG
from tests.workflows_comun import leer, pasos

_DOC = leer("ml-entrenar.yml")
_STEPS: list[dict[str, Any]] = _DOC["jobs"]["sap"]["steps"]
_SCRAPE = leer("scrape-daily.yml")
_RESCORE = leer("operaciones-datos.yml")

_ENTRENAMIENTO = "Train model"
_SUBIDA = "Upload model to release"
_ACTIVACION = "Activar la versión publicada"
_PROMOVIDO = "steps.train.outputs.promoted == 'true'"
_TOKEN = "${{ github.token }}"
_BD = "${{ secrets.DATABASE_URL }}"


def _step(nombre: str, steps: list[dict[str, Any]] = _STEPS) -> dict[str, Any]:
    return next(step for step in steps if step.get("name") == nombre)


def _script(nombre: str) -> str:
    """El ``run:`` con las continuaciones de línea ya unidas."""
    return str(_step(nombre)["run"]).replace("\\\n", " ")


def test_la_ruta_base_del_publicado_es_la_del_nombre_fijo() -> None:
    """El gate publica junto a ella ``sap_classifier-<sha12>.pkl``; la de nombre fijo es
    la que ``SAPClassifier.resolve_artifact`` sirve sin versión activa."""
    assert _MODEL_PATH.parent == _MODEL_DIR
    assert _MODEL_PATH.name == "sap_classifier.pkl"


def test_el_workflow_sube_lo_que_emitio_el_entrenamiento() -> None:
    """Las rutas de ``artefactos``, ya con el sha256 en el nombre: uno escrito en el YAML
    volvería a ser uno solo para todas las versiones."""
    paso, script = _step(_SUBIDA), _script(_SUBIDA)

    assert paso["if"] == _PROMOVIDO  # un candidato rechazado no deja artefacto que subir
    assert paso["env"]["ARTEFACTOS"] == "${{ steps.train.outputs.artefactos }}"
    assert 'gh release upload "$TAG" $ARTEFACTOS --clobber' in script
    assert "sap_classifier.pkl" not in script
    assert "sap_classifier.sha256" not in script
    # ``gh release upload`` sale 0 aunque el asset acabe con otro nombre.
    assert "gh release view \"$TAG\" --json assets -q '.assets[].name'" in script
    assert 'grep -Fqx "$nombre"' in script


def test_sube_a_la_release_fija_donde_se_busca_primero() -> None:
    """No a *latest*, que una Release de software puede desplazar."""
    assert _step(_SUBIDA)["env"]["TAG"] == ML_MODELS_RELEASE_TAG
    (crear,) = [linea for linea in _script(_SUBIDA).splitlines() if "gh release create" in linea]
    assert "--latest=false" in crear
    assert "release_tag" not in {step.get("id") for step in _STEPS}


def test_ningun_script_borra_assets_ni_interpola_expresiones() -> None:
    """Borrar el asset anterior dejaba a los runners sin modelo si la subida fallaba; y una
    expresión en ``run:`` se sustituye antes de que bash lea la línea: va por ``env``."""
    for step in _STEPS:
        run = str(step.get("run", ""))
        ordenes = [linea for linea in run.splitlines() if not linea.lstrip().startswith("#")]
        assert not any("delete-asset" in linea for linea in ordenes), step.get("name")
        assert "${{" not in run, step.get("name")


def test_la_verificacion_falla_si_el_gate_paso_sin_artefacto() -> None:
    paso = _step("Verify model artifact")

    assert paso["env"]["ARTEFACTOS"] == "${{ steps.train.outputs.artefactos }}"
    assert 'if [ -z "$ARTEFACTOS" ]' in str(paso["run"])
    assert "exit 1" in str(paso["run"])


def test_la_version_se_activa_despues_de_subir_el_artefacto() -> None:
    """Con otro orden, un fallo en medio deja activa una versión que nadie puede bajar.
    La auditoría va tras activar: el ``precompute`` forzado vive ahí, y medir antes daría
    la distribución del modelo anterior."""
    nombres = [step.get("name") for step in _STEPS]

    assert nombres[nombres.index(_ENTRENAMIENTO) :] == [
        _ENTRENAMIENTO,
        "Report rejected candidate",
        "Verify model artifact",
        _SUBIDA,
        _ACTIVACION,
        "Medir la discriminación del clasificador",
    ]


def test_solo_activa_su_paso_y_con_la_version_del_entrenamiento() -> None:
    """Sin subcomando el entrypoint entrena sin activar."""
    assert str(_step(_ENTRENAMIENTO)["run"]).strip() == "python -m scheduler.jobs.ml_training_run"
    assert [
        step["name"] for step in _STEPS if "ml_training_run activar" in str(step.get("run", ""))
    ] == [_ACTIVACION]

    paso = _step(_ACTIVACION)
    assert paso["if"] == _PROMOVIDO
    assert '--version "$VERSION"' in str(paso["run"])
    assert paso["env"]["VERSION"] == "${{ steps.train.outputs.version }}"
    # Lee la Release y escribe en la BD.
    assert paso["env"]["GITHUB_TOKEN"] == _TOKEN
    assert paso["env"]["DATABASE_URL"] == _BD
    assert paso["env"]["ENV"] == "prod"


def test_dos_entrenamientos_no_corren_a_la_vez() -> None:
    """Lo lanzan una persona y el paso semanal: los dos numeran y activan."""
    grupo = str(_DOC["concurrency"]["group"])

    # Un grupo por modelo, no por run: el dispatch sin entradas cae en el del SAP.
    assert grupo.startswith("ml-entrenar-${{")
    assert "inputs.modelo || 'sap'" in grupo
    assert "run_id" not in grupo
    assert _DOC["concurrency"]["cancel-in-progress"] is False


def test_scrape_daily_puede_lanzar_el_entrenamiento() -> None:
    """``workflow_dispatch`` por la API pide ``actions: write``; sin él, 403. Y sigue sin
    poder publicar: ``contents`` se queda en lectura."""
    assert _SCRAPE["permissions"] == {"contents": "read", "actions": "write"}
    cierre = _step("Cierre de la pasada (pasos post-ingesta)", pasos(_SCRAPE))
    assert cierre["env"]["GITHUB_TOKEN"] == _TOKEN

    assert _WORKFLOW_ENTRENAMIENTO == "ml-entrenar.yml"
    # El dispatch no manda entradas: el default tiene que ser el modelo SAP.
    assert _DOC[True]["workflow_dispatch"]["inputs"]["modelo"]["default"] == "sap"


def test_el_rescore_se_lanza_a_mano_no_publica_y_tiene_lo_que_necesita() -> None:
    """Reescribe una columna entera de producción: nunca por calendario."""
    assert list(_RESCORE[True]) == ["workflow_dispatch"]
    assert _RESCORE["permissions"] == {"contents": "read"}

    paso = _step("Rescore", pasos(_RESCORE))
    assert str(paso["run"]).strip() == "python -m scheduler.jobs.ml_training_run rescore"
    assert paso["env"]["ENV"] == "prod"
    assert paso["env"]["DATABASE_URL"] == _BD
    # Sin token el artefacto no se baja de la Release y no hay modelo.
    assert paso["env"]["GITHUB_TOKEN"] == _TOKEN
