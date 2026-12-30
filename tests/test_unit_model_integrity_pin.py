"""Pin fuera de banda de los modelos ``.pkl`` y avisos cuando falta.

El ``.pkl`` y su ``.sha256`` salen de la misma Release: quien la controle sustituye los
dos. Solo ``ML_*_SHA256`` (en el entorno del proceso) lo impide, así que tiene que ganar
al checksum co-ubicado en todos los cargadores, y su ausencia tiene que dejar un aviso.
"""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from config import settings
from services.ml import sap_classifier, tech_classifier
from services.ml.baja_model import BajaModel
from services.ml.retencion_model import RetencionModel
from services.ml.sap_classifier import SAPClassifier
from services.ml.tech_classifier import TechnologyClassifier
from shared import model_integrity
from shared.model_integrity import ArtefactoIncompatible, verify_model_integrity, write_checksum
from shared.release_assets import AssetLocalizado


@pytest.fixture
def modelo(tmp_path: Path) -> Path:
    """Un ``.pkl`` con su ``.sha256`` co-ubicado, como lo deja ``save()``."""
    destino = tmp_path / "modelo.pkl"
    destino.write_bytes(b"contenido del artefacto")
    write_checksum(destino)
    return destino


@pytest.fixture
def registro(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """El log de los tres módulos que avisan."""
    registro = MagicMock()
    for modulo in (model_integrity, sap_classifier, tech_classifier):
        monkeypatch.setattr(modulo, "log", registro)
    return registro


def _avisos(registro: MagicMock) -> list[str]:
    return [llamada.args[0] for llamada in registro.warning.call_args_list]


def _sha(ruta: Path) -> str:
    return hashlib.sha256(ruta.read_bytes()).hexdigest()


def _verificar(ruta: Path, *, pin: str, env: str) -> str:
    return verify_model_integrity(
        ruta, pinned_sha256=pin, pin_setting_name="ML_X_SHA256", model_label="x", env=env
    )


@pytest.mark.parametrize("env", ["prod", "staging"])
def test_solo_con_el_checksum_co_ubicado_avisa_en_prod_y_staging(modelo, registro, env) -> None:
    assert _verificar(modelo, pin="", env=env) == _sha(modelo)  # carga igual: no es un fallo
    assert _avisos(registro) == ["model_integrity.sin_pin_fuera_de_banda"]
    assert registro.warning.call_args.kwargs["pin"] == "ML_X_SHA256"


def test_en_dev_o_con_pin_no_avisa(modelo, registro) -> None:
    _verificar(modelo, pin="", env="dev")
    _verificar(modelo, pin=_sha(modelo), env="prod")
    assert _avisos(registro) == []


def test_el_pin_gana_aunque_el_checksum_co_ubicado_cuadre(modelo) -> None:
    """Release comprometida: el atacante sustituye el ``.pkl`` y regenera su ``.sha256``."""
    pin = _sha(modelo)
    modelo.write_bytes(b"codigo del atacante")
    write_checksum(modelo)
    with pytest.raises(RuntimeError, match="ML_X_SHA256"):
        _verificar(modelo, pin=pin, env="prod")


def test_en_prod_sin_pin_ni_checksum_no_se_carga(modelo) -> None:
    modelo.with_suffix(".sha256").unlink()
    with pytest.raises(RuntimeError, match="Sin verificación de integridad"):
        _verificar(modelo, pin="", env="prod")


@pytest.mark.parametrize(
    ("clase", "ajuste"),
    [
        (TechnologyClassifier, "ML_TECH_MODEL_SHA256"),
        (RetencionModel, "ML_RETENCION_MODEL_SHA256"),
    ],
)
def test_el_cargador_honra_su_pin_y_su_entorno(
    modelo, monkeypatch, clase: Any, ajuste: str
) -> None:
    monkeypatch.setattr(settings, "ENV", "prod")
    monkeypatch.setattr(settings, ajuste, "de" * 32)
    with pytest.raises(RuntimeError, match=ajuste):
        clase.load(modelo)

    monkeypatch.setattr(settings, ajuste, "")
    modelo.with_suffix(".sha256").unlink()
    with pytest.raises(RuntimeError, match="Sin verificación de integridad"):
        clase.load(modelo)


@pytest.mark.parametrize("con_pin", [True, False], ids=["con pin", "solo el checksum"])
def test_lo_que_guarda_save_se_vuelve_a_cargar(tmp_path, monkeypatch, con_pin) -> None:
    ruta = tmp_path / "ret.pkl"
    RetencionModel(clf=None, metadata={"v": 1}).save(ruta)
    monkeypatch.setattr(settings, "ML_RETENCION_MODEL_SHA256", _sha(ruta) if con_pin else "")
    assert RetencionModel.load(ruta).metadata["v"] == 1


# ── deserializar_verificado: íntegro no significa cargable ───────────────────

#: Pickle que apunta a un módulo que este entorno no tiene, como los
#: ``HistGradientBoosting*`` de scikit-learn 1.8 (``_loss``) leídos con 1.10.
_PKL_DE_OTRA_VERSION = b"c_modulo_que_ya_no_existe\nHalfSquaredError\n."


@pytest.mark.parametrize("clase", [BajaModel, RetencionModel])
def test_un_artefacto_de_otra_version_es_incompatible_solo_si_es_integro(modelo, clase) -> None:
    """El scoring degrada con ``ArtefactoIncompatible``; un hash que no cuadra propaga."""
    modelo.write_bytes(_PKL_DE_OTRA_VERSION)  # sin regenerar el .sha256
    with pytest.raises(RuntimeError, match="Integridad del modelo") as fallo:
        clase.load(modelo)
    assert not isinstance(fallo.value, ArtefactoIncompatible)

    write_checksum(modelo)
    with pytest.raises(ArtefactoIncompatible, match="_modulo_que_ya_no_existe"):
        clase.load(modelo)


# ── ensure_downloaded: el pin se comprueba al bajar, el aviso si falta ───────

_CARGADORES = pytest.mark.parametrize(
    ("clase", "ajuste", "prefijo"),
    [
        pytest.param(TechnologyClassifier, "ML_TECH_MODEL_SHA256", "tech_classifier", id="tech"),
        pytest.param(SAPClassifier, "ML_MODEL_SHA256", "ml_classifier", id="sap"),
    ],
)
_PKL = b"pkl descargado"


def _bajar(clase: Any, destino: Path, *, sidecar: bool = True) -> bool:
    def _descargar(_repo: object, _asset_id: object, dest: Path, **_: object) -> bool:
        dest.write_bytes(_PKL)
        return True

    release = {"id": 1, "tag_name": "v1", "assets": []}
    with (
        patch(
            "shared.release_assets.locate_release_asset", return_value=AssetLocalizado(release, 7)
        ),
        patch("shared.release_assets.download_asset", side_effect=_descargar),
        patch("shared.release_assets.download_checksum_sidecar", return_value=sidecar),
    ):
        resultado: bool = clase.ensure_downloaded(path=destino)
        return resultado


@_CARGADORES
def test_sin_asset_en_ninguna_release_no_descarga(tmp_path, clase, ajuste, prefijo) -> None:
    """Ni tag fijo, ni *latest*, ni recientes: ``False`` y el caller degrada."""
    destino = tmp_path / "descargado.pkl"
    with (
        patch("shared.release_assets.locate_release_asset", return_value=None) as localizar,
        patch("shared.release_assets.download_asset") as descargar,
    ):
        assert clase.ensure_downloaded(path=destino) is False
    localizar.assert_called_once()
    descargar.assert_not_called()
    assert not destino.exists()


@_CARGADORES
def test_descarga_con_pin_que_no_coincide_se_borra_y_no_se_sirve(
    tmp_path, monkeypatch, clase, ajuste, prefijo
) -> None:
    monkeypatch.setattr(settings, ajuste, "de" * 32)
    destino = tmp_path / "descargado.pkl"
    assert _bajar(clase, destino) is False
    assert not destino.exists()


@pytest.mark.parametrize(
    ("pin", "sidecar", "avisos"),
    [
        (hashlib.sha256(_PKL).hexdigest(), True, []),
        ("", True, ["verificacion_circular"]),
        ("", False, ["sin_verificacion_de_integridad"]),
    ],
    ids=["pin correcto", "solo el sidecar", "ni pin ni sidecar"],
)
@_CARGADORES
def test_lo_que_avisa_una_descarga_que_se_sirve(
    tmp_path, monkeypatch, registro, clase, ajuste, prefijo, pin, sidecar, avisos
) -> None:
    monkeypatch.setattr(settings, ajuste, pin)
    assert _bajar(clase, tmp_path / "descargado.pkl", sidecar=sidecar) is True
    assert _avisos(registro) == [f"{prefijo}.{aviso}" for aviso in avisos]
