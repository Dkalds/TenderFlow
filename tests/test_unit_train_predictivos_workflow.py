"""``ml-entrenar.yml`` (job ``predictivos``) publica donde el resolvedor busca primero.

Subía a *latest*, y ``release.yml`` crea una *latest* nueva —sin assets de
modelo— con cada tag ``v*``: publicar software dejaba a ``ml-scoring`` sin
artefactos. Ahora hay una Release de tag fijo, y el tag vive dos veces: en el
YAML y en ``shared.release_assets.ML_MODELS_RELEASE_TAG``.
"""

from __future__ import annotations

from typing import Any

import pytest

from shared.release_assets import ML_MODELS_RELEASE_TAG
from tests.workflows_comun import leer

_STEPS: list[dict[str, Any]] = leer("ml-entrenar.yml")["jobs"]["predictivos"]["steps"]
_SUBIDA = "Upload artifacts to release"
_REENTRENO = "Retrain predictive models"
_OVERRIDES = "Exportar overrides de repositorio definidos"


def _step(nombre: str, steps: list[dict[str, Any]] = _STEPS) -> dict[str, Any]:
    return next(step for step in steps if step.get("name") == nombre)


def test_publica_en_la_release_fija_que_el_resolvedor_consulta_primero() -> None:
    assert _step(_SUBIDA)["env"]["TAG"] == ML_MODELS_RELEASE_TAG
    script = str(_step(_SUBIDA)["run"]).replace("\\\n", " ")
    lineas = script.splitlines()

    (crear,) = [linea for linea in lineas if "gh release create" in linea]
    assert '"$TAG"' in crear
    assert "--latest=false" in crear
    # ``gh release view`` sin tag resuelve *latest*: toda consulta lleva el tag.
    vistas = [linea for linea in lineas if "gh release view" in linea]
    assert vistas
    assert all('"$TAG"' in linea for linea in vistas)
    # Y verifica nombre a nombre lo subido.
    assert 'gh release upload "$TAG" $ARTEFACTOS --clobber' in script
    assert 'grep -Fqx "$nombre"' in script


def test_alert_min_level_solo_se_exporta_si_la_variable_existe() -> None:
    """Sin ``|| 'literal'`` en el YAML, el default vigente es el de ``config/settings.py``."""
    step = _step(_OVERRIDES)

    assert step["env"]["IN_ALERT_MIN_LEVEL"] == "${{ vars.ALERT_MIN_LEVEL }}"
    assert 'if [ -n "${IN_ALERT_MIN_LEVEL:-}" ]; then' in step["run"]
    assert 'echo "ALERT_MIN_LEVEL=$IN_ALERT_MIN_LEVEL" >> "$GITHUB_ENV"' in step["run"]
    assert "ALERT_MIN_LEVEL" not in _step(_REENTRENO)["env"]
    assert not [p["name"] for p in _STEPS if "||" in str(list((p.get("env") or {}).values()))]


def test_las_versiones_se_revisan_despues_de_publicar() -> None:
    """Antes de la subida, activar dejaría servida una versión que nadie encuentra."""
    nombres = [step.get("name") for step in _STEPS]

    assert nombres.index("Revisar versiones") > nombres.index(_SUBIDA)
    revisar = _step("Revisar versiones")
    assert revisar["run"] == "python -m scheduler.jobs.ml_predicciones revisar"
    # Sin token la API de GitHub responde 403: ni se lee la Release ni se baja la
    # versión activa con la que comparar al entrenar.
    for paso in (revisar, _step(_REENTRENO)):
        assert paso["env"]["GITHUB_TOKEN"] == "${{ github.token }}"


@pytest.mark.parametrize(
    "steps",
    [_STEPS, leer("ml-scoring.yml")["jobs"]["scoring"]["steps"]],
    ids=["ml-entrenar", "ml-scoring"],
)
def test_la_activacion_automatica_se_apaga_con_una_variable_de_repositorio(
    steps: list[dict[str, Any]],
) -> None:
    paso = _step(_OVERRIDES, steps)
    assert paso["env"]["IN_ML_PRED_AUTO_ACTIVATE"] == "${{ vars.ML_PRED_AUTO_ACTIVATE }}"
    assert 'echo "ML_PRED_AUTO_ACTIVATE=$IN_ML_PRED_AUTO_ACTIVATE" >> "$GITHUB_ENV"' in paso["run"]
