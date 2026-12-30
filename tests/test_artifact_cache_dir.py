"""Dónde se materializan los artefactos de modelo bajados."""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

from config.settings import settings
from services.ml.model_artifacts import artifact_cache_dir


def test_es_escribible() -> None:
    """En Render no hay disco propio: el destino tiene que poder crearse."""
    destino = artifact_cache_dir()

    assert destino.exists()
    sonda = destino / ".escritura_test"
    sonda.write_text("ok", encoding="utf-8")
    sonda.unlink()


def test_cae_al_temp_si_data_dir_no_se_puede_crear(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # DATA_DIR apuntando a un FICHERO: crear `<fichero>/models` es un
    # OSError en cualquier plataforma. Es el equivalente portable del
    # contenedor de solo lectura.
    fichero = tmp_path / "no-soy-un-directorio"
    fichero.write_text("x", encoding="utf-8")
    monkeypatch.setattr(settings, "DATA_DIR", fichero, raising=False)

    assert str(artifact_cache_dir()).startswith(tempfile.gettempdir())
