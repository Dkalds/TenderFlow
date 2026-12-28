"""El reentrenamiento automático no entrena ni activa nada en ningún plano.

Lanza ``ml-entrenar.yml``, el único camino que entrena **y** publica el artefacto:
una versión activada aquí dejaría en el registro un sha256 que nadie publicó. Si
no puede lanzarlo, avisa de que toca hacerlo a mano.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock, patch

import pytest

_ACTIONS = {
    "SCHEDULER_PLANE": "actions",
    "GITHUB_TOKEN": "token-de-prueba",
    "GITHUB_REPOSITORY": "Dkalds/TenderFlow",
    "GITHUB_REF_NAME": "master",
}


def _sin(variable: str) -> dict[str, str]:
    return {k: v for k, v in _ACTIONS.items() if k != variable}


@pytest.fixture()
def entorno(monkeypatch: pytest.MonkeyPatch):
    """Fija las variables dadas y quita las demás: la suite corre dentro de Actions."""

    def _fijar(variables: dict[str, str]) -> None:
        for nombre in _ACTIONS:
            monkeypatch.delenv(nombre, raising=False)
        for nombre, valor in variables.items():
            monkeypatch.setenv(nombre, valor)

    _fijar(_ACTIONS)
    return _fijar


def _correr(
    n_feedbacks: int, *, dispatch: bool = True, **kwargs: Any
) -> tuple[dict[str, Any], MagicMock, MagicMock]:
    """``(resultado, dispatch_workflow, notify)``, comprobando que nada entrenó ni activó."""
    from scheduler.concept_drift import maybe_retrain_classifier

    with (
        patch(
            "db.model_registry.feedbacks_since_last_train", return_value=n_feedbacks
        ) as feedbacks,
        patch("db.model_registry.get_active", return_value=None),
        patch("db.model_registry.register_version") as registrar,
        patch("services.ml.sap_classifier.SAPClassifier") as clf,
        patch("services.ml.classifier_training.precompute_ml_proba") as precompute,
        patch("services.ml.promotion.promote_if_better") as promote,
        patch("shared.github_actions.dispatch_workflow", return_value=dispatch) as lanzar,
        patch("scheduler.concept_drift.notify") as notificar,
    ):
        result = maybe_retrain_classifier(**kwargs)
    for camino_de_entrenamiento in (registrar, clf, precompute, promote):
        camino_de_entrenamiento.assert_not_called()
    assert "new_version" not in result
    # Desde la última registrada: un candidato rechazado ya gastó las etiquetas.
    feedbacks.assert_called_once_with("sap_classifier", desde_ultimo_registro=True)
    return result, lanzar, notificar


@pytest.mark.parametrize(
    "variables", [_ACTIONS, _sin("SCHEDULER_PLANE")], ids=["actions", "sin_plano_declarado"]
)
def test_lanza_el_workflow_que_entrena_y_publica(entorno, variables: dict[str, str]) -> None:
    """Lo que decide es poder lanzar el workflow, no el plano declarado."""
    entorno(variables)

    result, lanzar, notificar = _correr(59)

    lanzar.assert_called_once_with(
        "Dkalds/TenderFlow", "ml-entrenar.yml", ref="master", token="token-de-prueba"
    )
    assert result["triggered"] is False
    assert result["retrain_lanzado"] is True
    assert "retrain_pendiente" not in result
    notificar.assert_called_once()
    _nivel, titulo, cuerpo = notificar.call_args[0]
    assert "lanzado" in titulo
    assert "59" in cuerpo


@pytest.mark.parametrize(
    ("variables", "lanzamientos", "plano"),
    [
        # Token sin `actions: write` o API caída.
        pytest.param(_ACTIONS, 1, "actions", id="github_lo_rechaza"),
        pytest.param(_sin("GITHUB_TOKEN"), 0, "actions", id="sin_token"),
        pytest.param({"SCHEDULER_PLANE": "docker"}, 0, "docker", id="docker"),
        pytest.param({"SCHEDULER_PLANE": "worker"}, 0, "worker", id="worker"),
        # Un checkout local comparte `model_versions` con producción, pero no su disco.
        pytest.param({}, 0, "sin SCHEDULER_PLANE", id="checkout_local"),
    ],
)
def test_si_no_puede_lanzarlo_avisa_con_el_comando(
    entorno, variables: dict[str, str], lanzamientos: int, plano: str
) -> None:
    entorno(variables)

    result, lanzar, notificar = _correr(59, dispatch=False)

    assert lanzar.call_count == lanzamientos
    assert result["triggered"] is False
    assert result["retrain_pendiente"] is True
    assert "retrain_lanzado" not in result
    _nivel, titulo, cuerpo = notificar.call_args[0]
    assert "reentrenar" in titulo
    assert "59" in cuerpo
    assert plano in cuerpo
    assert "gh workflow run ml-entrenar.yml -f modelo=sap" in cuerpo


def test_por_debajo_del_umbral_no_hace_nada(entorno) -> None:
    result, lanzar, notificar = _correr(10)

    assert result["triggered"] is False
    assert "retrain_pendiente" not in result
    assert "retrain_lanzado" not in result
    lanzar.assert_not_called()
    notificar.assert_not_called()


def test_el_dry_run_no_lanza_nada(entorno) -> None:
    result, lanzar, notificar = _correr(59, dry_run=True)

    assert result["triggered"] is True
    assert result["dry_run"] is True
    lanzar.assert_not_called()
    notificar.assert_not_called()
