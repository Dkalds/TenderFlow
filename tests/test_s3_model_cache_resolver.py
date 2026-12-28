"""Activar una versión tiene que cambiar el artefacto que sirve la API.

``POST /api/v1/models/{name}/activate/{version}`` invalida la caché de proceso, pero eso
solo sirve si la recarga resuelve un artefacto distinto. Sin red ni BD: se inyecta
``api.model_cache._resolve_artifact``, la única dependencia externa de la caché.
"""

from __future__ import annotations

import tempfile
from collections.abc import Iterator
from pathlib import Path
from unittest.mock import Mock

import pytest

import api.model_cache as cache_mod
from config.settings import settings
from services.ml.model_artifacts import ModelArtifactMismatch, artifact_cache_dir
from services.ml.sap_classifier import DEGRADACION_VERSION_MISMATCH, SAPClassifier

_V1, _V2 = Path("sap_classifier_v1.pkl"), Path("sap_classifier_v2.pkl")


class _ClasificadorFalso:
    """Recuerda de qué ruta se cargó, para poder afirmar cuál se está sirviendo."""

    def __init__(self, path: Path | None) -> None:
        self.path = path
        self.serving_degradado = None if path is not None else DEGRADACION_VERSION_MISMATCH

    @classmethod
    def load(cls, path: Path | None = None) -> _ClasificadorFalso:
        return cls(path)


@pytest.fixture()
def resolver(monkeypatch: pytest.MonkeyPatch) -> Iterator[Mock]:
    """El resolvedor inyectado; sirve la v1 hasta que el test diga otra cosa."""
    resolver = Mock(return_value=_V1)
    monkeypatch.setattr(cache_mod, "_resolve_artifact", resolver)
    monkeypatch.setattr("services.ml.sap_classifier.SAPClassifier", _ClasificadorFalso)
    cache_mod.invalidate_classifier_cache()
    yield resolver
    cache_mod.invalidate_classifier_cache()


def test_activar_otra_version_cambia_lo_servido_al_invalidar(resolver: Mock) -> None:
    primero = cache_mod.get_classifier()
    assert primero.path == _V1
    assert cache_mod.classifier_degradation() is None

    # Sin invalidar se sigue sirviendo el anterior: a los procesos que no
    # recibieron la petición los cubre el TTL.
    resolver.return_value = _V2
    assert cache_mod.get_classifier() is primero

    cache_mod.invalidate_classifier_cache()
    assert cache_mod.get_classifier().path == _V2


def test_sin_version_activa_se_sirve_el_local_y_se_publica_el_motivo(resolver: Mock) -> None:
    resolver.return_value = None
    cache_mod.get_classifier()
    # `load()` sin ruta deja su propio motivo, más preciso que el genérico.
    assert cache_mod.classifier_degradation() == DEGRADACION_VERSION_MISMATCH


def test_resolver_roto_no_tumba_la_api(resolver: Mock) -> None:
    resolver.side_effect = RuntimeError("registry ilegible")
    assert cache_mod.get_classifier() is not None
    assert cache_mod.classifier_degradation() is not None


def test_mismatch_de_sha256_propaga(resolver: Mock) -> None:
    """Servir explicaciones de otro modelo es peor que un 500."""
    resolver.side_effect = ModelArtifactMismatch("el sha256 no coincide")
    with pytest.raises(ModelArtifactMismatch):
        cache_mod.get_classifier()


def test_la_degradacion_llega_a_la_respuesta_de_explain() -> None:
    """No solo al log: el DTO de /explain ya tiene `warning` y por ahí sale."""
    clf = SAPClassifier.__new__(SAPClassifier)
    clf.serving_degradado = DEGRADACION_VERSION_MISMATCH
    payload = clf._con_degradacion({"prediction": True, "confidence": 0.9})
    assert payload["degradado"] == DEGRADACION_VERSION_MISMATCH
    assert "Degradado" in str(payload["warning"])

    clf.serving_degradado = None
    sano = clf._con_degradacion({"prediction": True, "confidence": 0.9})
    assert sano == {"prediction": True, "confidence": 0.9}


def test_la_descarga_cae_al_temp_si_data_dir_no_se_puede_crear(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # DATA_DIR apuntando a un FICHERO: crear `<fichero>/models` es un OSError en
    # cualquier plataforma, como en el contenedor de solo lectura.
    fichero = tmp_path / "no-soy-un-directorio"
    fichero.write_text("x", encoding="utf-8")
    monkeypatch.setattr(settings, "DATA_DIR", fichero, raising=False)

    assert str(artifact_cache_dir()).startswith(tempfile.gettempdir())
