"""Integridad de los artefactos (pin out-of-band y checksum co-ubicado) y de dónde se bajan."""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from config import settings
from services.ml.baja_model import BajaModel
from services.ml.retencion_model import RetencionModel
from services.ml.sap_classifier import SAPClassifier
from services.ml.tech_classifier import TechnologyClassifier
from shared.release_assets import ML_MODELS_RELEASE_TAG, AssetLocalizado


@pytest.fixture(
    params=[
        (SAPClassifier, SAPClassifier, "ML_MODEL_SHA256"),
        (
            BajaModel,
            lambda: BajaModel(modelos={}, categorias={}, metadata={}),
            "ML_BAJA_MODEL_SHA256",
        ),
        (
            RetencionModel,
            lambda: RetencionModel(clf=None, metadata={}),
            "ML_RETENCION_MODEL_SHA256",
        ),
    ],
    ids=["sap", "baja", "retencion"],
)
def artefacto(request, tmp_path) -> tuple[Callable[[], Any], Path, str]:
    """Modelo guardado (``.pkl`` + ``.sha256``): cómo se carga, dónde está y su setting de pin."""
    clase, crear, pin = request.param
    ruta = tmp_path / "m.pkl"
    crear().save(ruta)
    return lambda: clase.load(ruta), ruta, pin


def _sha256(ruta: Path) -> str:
    return hashlib.sha256(ruta.read_bytes()).hexdigest()


def test_un_pin_que_no_coincide_se_rechaza(artefacto, monkeypatch) -> None:
    cargar, _, pin = artefacto
    monkeypatch.setattr(settings, pin, "de" * 32)
    with pytest.raises(RuntimeError, match=pin):
        cargar()


@pytest.mark.parametrize("formato", [str.lower, str.upper], ids=["minusculas", "mayusculas"])
def test_el_pin_correcto_se_acepta(artefacto, monkeypatch, formato) -> None:
    """En ENV=prod y sin ``.sha256``: lo único que lo deja pasar es el pin."""
    cargar, ruta, pin = artefacto
    ruta.with_suffix(".sha256").unlink()
    monkeypatch.setattr(settings, "ENV", "prod")
    monkeypatch.setattr(settings, pin, formato(_sha256(ruta)))
    assert cargar() is not None


def test_el_pin_detecta_una_release_comprometida(artefacto, monkeypatch) -> None:
    """El atacante cambia el ``.pkl`` y regenera el ``.sha256`` que viaja con él."""
    cargar, ruta, pin = artefacto
    monkeypatch.setattr(settings, pin, _sha256(ruta))
    ruta.write_bytes(b"contenido manipulado")
    ruta.with_suffix(".sha256").write_text(_sha256(ruta), encoding="utf-8")
    with pytest.raises(RuntimeError, match=pin):
        cargar()


@pytest.mark.parametrize("entorno", ["dev", "prod"])
def test_sin_pin_basta_el_checksum_co_ubicado(artefacto, monkeypatch, entorno) -> None:
    cargar, _, pin = artefacto
    monkeypatch.setattr(settings, pin, "")
    monkeypatch.setattr(settings, "ENV", entorno)
    assert cargar() is not None


def test_en_prod_sin_pin_ni_checksum_no_se_carga(artefacto, monkeypatch) -> None:
    cargar, ruta, pin = artefacto
    ruta.with_suffix(".sha256").unlink()
    monkeypatch.setattr(settings, pin, "")
    monkeypatch.setattr(settings, "ENV", "prod")
    with pytest.raises(RuntimeError, match="Sin verificación de integridad"):
        cargar()


# Descarga desde la Release


def test_ensure_downloaded_rechaza_un_repositorio_que_no_es_de_github(tmp_path) -> None:
    """El repositorio no puede inyectar rutas ni consultas en la GitHub API."""
    with patch("shared.release_assets.pinned_https_request") as request:
        assert not SAPClassifier.ensure_downloaded(
            path=tmp_path / "model.pkl",
            repo="Dkalds/TenderFlow?redirect=https://internal.example",
        )
    request.assert_not_called()


def test_ensure_downloaded_baja_tambien_el_checksum_co_ubicado(tmp_path) -> None:
    """Sin el ``.sha256`` de la MISMA Release, ``load()`` con ENV=prod rechaza el artefacto."""
    destino = tmp_path / "sap_classifier.pkl"
    release = {"id": 2, "tag_name": "v1.0.0-models", "assets": []}
    with (
        patch(
            "shared.release_assets.locate_release_asset", return_value=AssetLocalizado(release, 7)
        ),
        patch("shared.release_assets.download_asset", return_value=True) as descarga,
        patch("shared.release_assets.download_checksum_sidecar", return_value=True) as sidecar,
    ):
        assert SAPClassifier.ensure_downloaded(path=destino) is True

    assert descarga.call_args.args[2] == destino
    assert sidecar.call_args.args[2] == destino
    assert sidecar.call_args.args[1] is release


def test_ensure_downloaded_busca_el_nombre_fijo(tmp_path) -> None:
    """Los de nombre por contenido son de versiones registradas y los resuelve
    ``resolve_active_artifact`` cotejando su sha256."""
    with patch("shared.release_assets.locate_release_asset", return_value=None) as localizar:
        assert SAPClassifier.ensure_downloaded(path=tmp_path / "sap_classifier.pkl") is False

    args, kwargs = localizar.call_args
    assert args == ("Dkalds/TenderFlow", "sap_classifier.pkl")
    assert kwargs["tag_fijo"] == "ml-models"


def test_ensure_downloaded_encuentra_el_asset_fuera_de_latest(tmp_path) -> None:
    """*latest* es una Release de software sin modelos; el asset está en otra."""
    api = "https://api.github.com/repos/Dkalds/TenderFlow/releases"
    fija = {"id": 1, "tag_name": ML_MODELS_RELEASE_TAG, "assets": []}
    software = {"id": 3, "tag_name": "v2.0.0", "assets": []}
    modelos = {
        "id": 2,
        "tag_name": "v1.0.0-models",
        "assets": [{"name": "sap_classifier.pkl", "id": 21, "digest": None}],
    }
    respuestas = {
        f"{api}/tags/{ML_MODELS_RELEASE_TAG}": fija,
        f"{api}/latest": software,
        f"{api}?per_page=30": [software, fija, modelos],
    }
    with (
        patch(
            "shared.release_assets._get_api_json",
            side_effect=lambda url, _repo, **_kw: respuestas.get(url),
        ),
        patch("shared.release_assets.download_asset", return_value=True) as descarga,
        patch("shared.release_assets.download_checksum_sidecar", return_value=True),
    ):
        assert SAPClassifier.ensure_downloaded(path=tmp_path / "sap_classifier.pkl") is True

    assert descarga.call_args.args[1] == 21


# Tercer canal: en un runner efímero no hay fila en `model_versions` ni fichero
# local, así que el artefacto sale de la Release por su nombre.

_RESOLVEDOR = "services.ml.model_artifacts.resolve_servable_artifact"


def test_resolve_artifact_prefiere_el_registro_y_no_descarga(tmp_path) -> None:
    registrado = tmp_path / "del_registro.pkl"
    with (
        patch(_RESOLVEDOR, return_value=registrado),
        patch.object(SAPClassifier, "ensure_downloaded") as descarga,
    ):
        assert SAPClassifier.resolve_artifact() == registrado
    descarga.assert_not_called()


@pytest.mark.parametrize(
    ("clase", "descargado", "nombre"),
    [
        (SAPClassifier, True, "sap_classifier.pkl"),
        (TechnologyClassifier, True, "tech_classifier.pkl"),
        (SAPClassifier, False, None),
    ],
    ids=["sap", "tecnologias", "la_release_tampoco_lo_tiene"],
)
def test_resolve_artifact_cae_a_la_release(clase, descargado, nombre) -> None:
    with (
        patch(_RESOLVEDOR, return_value=None),
        patch.object(clase, "ensure_downloaded", return_value=descargado) as descarga,
    ):
        resuelto = clase.resolve_artifact()
    descarga.assert_called_once()
    assert (resuelto and resuelto.name) == nombre
