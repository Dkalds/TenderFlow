"""Artefactos de modelo con el sha256 en el nombre.

Con un nombre fijo, el reentrenamiento registraba vN+1 sin activarla y pisaba
en la Release el asset de la vN activa: el sha256 dejaba de cuadrar y el scoring
caía. ``entrenar`` publica ``<stem>-<sha256[:12]>.pkl`` con su ``.sha256`` al
lado, registra esa ruta y el CLI del workflow sube esos dos ficheros.
"""

from __future__ import annotations

import hashlib
from datetime import date, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from services.ml import baja_model, retencion_model
from services.ml.model_artifacts import content_addressed_path, rename_to_content_address
from shared.model_integrity import verify_model_integrity


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _guardado(path: Path, contenido: bytes) -> Path:
    """Lo que deja ``save()``: el ``.pkl`` y su ``.sha256`` con el nombre base."""
    path.write_bytes(contenido)
    path.with_suffix(".sha256").write_text(_sha(contenido), encoding="utf-8")
    return path


def test_el_pkl_y_su_sidecar_pasan_a_llamarse_por_su_sha256(tmp_path):
    base = _guardado(tmp_path / "baja_model.pkl", b"modelo")

    ruta, sha256 = rename_to_content_address(base)

    assert sha256 == _sha(b"modelo")
    assert ruta == tmp_path / f"baja_model-{sha256[:12]}.pkl"
    assert ruta.read_bytes() == b"modelo"
    assert ruta.with_suffix(".sha256").read_text(encoding="utf-8") == sha256
    assert not base.exists()
    assert not base.with_suffix(".sha256").exists()
    # Lo publicado se puede cargar en ENV=prod.
    verify_model_integrity(
        ruta,
        pinned_sha256="",
        pin_setting_name="ML_BAJA_MODEL_SHA256",
        model_label="baja_model",
        env="prod",
    )
    # Un ``path`` que ya lleva su prefijo no acumula otro sufijo.
    assert rename_to_content_address(ruta) == (ruta, sha256)
    assert ruta.exists()


def test_publicar_la_version_nueva_no_pisa_la_activa(tmp_path):
    activa, _ = rename_to_content_address(_guardado(tmp_path / "baja_model.pkl", b"modelo-vN"))
    nueva, _ = rename_to_content_address(_guardado(tmp_path / "baja_model.pkl", b"modelo-vN+1"))

    assert activa != nueva
    assert activa.read_bytes() == b"modelo-vN"
    assert activa.with_suffix(".sha256").read_text(encoding="utf-8") == _sha(b"modelo-vN")
    assert nueva.read_bytes() == b"modelo-vN+1"


def test_mismo_contenido_mismo_nombre(tmp_path):
    """Por eso ``--clobber`` es inocuo: solo puede reescribir los mismos bytes."""
    primera, _ = rename_to_content_address(_guardado(tmp_path / "baja_model.pkl", b"igual"))
    segunda, _ = rename_to_content_address(_guardado(tmp_path / "baja_model.pkl", b"igual"))

    assert primera == segunda
    assert segunda.read_bytes() == b"igual"


def test_el_nombre_del_sap_sale_de_la_misma_regla(tmp_path):
    """``promote_if_better`` escribe en ``content_addressed_path`` sin renombrar:
    un asset no puede tener dos nombres según quién lo publique."""
    sha256 = _sha(b"sap")
    base = tmp_path / "sap_classifier.pkl"
    esperada = tmp_path / f"sap_classifier-{sha256[:12]}.pkl"

    assert content_addressed_path(base, sha256) == esperada
    assert content_addressed_path(esperada, sha256) == esperada
    assert rename_to_content_address(_guardado(base, b"sap"))[0] == esperada


def _comprobar_publicado(resumen: dict[str, Any], registro: MagicMock, base: Path) -> Path:
    """La ruta del resumen, la registrada y la del disco son la misma, por contenido."""
    assert resumen["status"] == "ok"
    ruta = Path(resumen["path"])
    registrado = registro.call_args.kwargs
    assert registrado["path"] == str(ruta)
    assert registrado["sha256"] == _sha(ruta.read_bytes())
    assert ruta.name == f"{base.stem}-{registrado['sha256'][:12]}.pkl"
    assert ruta.with_suffix(".sha256").read_text(encoding="utf-8") == registrado["sha256"]
    # Nada queda con el nombre base: es el que compartían todas las versiones.
    assert not base.exists()
    assert not base.with_suffix(".sha256").exists()
    return ruta


@pytest.fixture
def registro(monkeypatch):
    falso = MagicMock(return_value=7)
    monkeypatch.setattr("db.model_registry.register_version", falso)
    return falso


def _filas_baja() -> list[Any]:
    """Tres años de filas ordenadas por fecha: da para los folds por defecto."""
    from services.ml.features import CATEGORICAL_COLUMNS, FilaDataset

    inicio = date(2022, 1, 1)
    return [
        FilaDataset(
            licitacion_id=f"L-{i}",
            fecha=(inicio + timedelta(days=3 * i)).isoformat(),
            features={
                **{col: f"{col}-{i % 3}" for col in CATEGORICAL_COLUMNS},
                "log_importe": 10.0 + i % 7,
            },
            baja=0.05 + 0.01 * (i % 20),
        )
        for i in range(360)
    ]


def test_entrenar_baja_registra_el_nombre_por_contenido(tmp_path, monkeypatch, registro):
    from sklearn.dummy import DummyRegressor

    from config import settings

    def _ajuste_rapido(q, X, y, _pesos, _cat_mask, _hiper):
        # Lo que se prueba es el artefacto, no la calidad del ajuste.
        return DummyRegressor(strategy="quantile", quantile=q).fit(X, y)

    monkeypatch.setattr(baja_model, "MIN_TRAIN_SAMPLES", 40)
    monkeypatch.setattr(baja_model, "construir_dataset_baja", lambda **_kw: (_filas_baja(), None))
    monkeypatch.setattr(baja_model, "_fechas_adjudicacion", lambda *_a, **_kw: {})
    monkeypatch.setattr(baja_model, "_fit_quantil", _ajuste_rapido)
    monkeypatch.setattr(settings, "ML_BAJA_SEARCH_COMBOS", 0, raising=False)

    base = tmp_path / "baja_model.pkl"
    ruta = _comprobar_publicado(baja_model.entrenar(activar=False, model_path=base), registro, base)
    assert isinstance(baja_model.BajaModel.load(ruta), baja_model.BajaModel)


def _pares_retencion() -> list[Any]:
    from services.ml.retencion_labels import FEATURE_COLUMNS_RETENCION, ParRetencion

    inicio = date(2020, 1, 1)
    return [
        ParRetencion(
            licitacion_id=f"P-{i}",
            sucesor_id=f"S-{i}",
            empresa_id=i % 7,
            organo="Organo",
            fecha_fin=(inicio + timedelta(days=5 * i)).isoformat(),
            # `entrenar` asume el orden por fecha de sucesor.
            fecha_sucesor=(inicio + timedelta(days=5 * i + 30)).isoformat(),
            label=int(i % 3 != 0),
            features={
                col: float((i + j) % 5) + int(i % 3 != 0)
                for j, col in enumerate(FEATURE_COLUMNS_RETENCION)
            },
        )
        for i in range(200)
    ]


def test_entrenar_retencion_registra_el_nombre_por_contenido(tmp_path, monkeypatch, registro):
    monkeypatch.setattr("services.ml.retencion_labels.construir_pares", _pares_retencion)

    base = tmp_path / "retencion_model.pkl"
    ruta = _comprobar_publicado(
        retencion_model.entrenar(activar=False, model_path=base), registro, base
    )
    assert isinstance(retencion_model.RetencionModel.load(ruta), retencion_model.RetencionModel)


def test_el_cli_del_workflow_sube_el_pkl_y_su_sidecar_por_contenido(tmp_path, monkeypatch):
    from scheduler.jobs import ml_predicciones

    ruta, _ = rename_to_content_address(_guardado(tmp_path / "baja_model.pkl", b"modelo"))
    salida = tmp_path / "gh_output"
    monkeypatch.setenv("GITHUB_OUTPUT", str(salida))
    resultados = {
        "baja": {"status": "ok", "version": 4, "path": str(ruta)},
        "retencion": {"status": "datos_insuficientes", "n": 3},
    }
    with (
        patch.object(ml_predicciones, "run_retrain", return_value=resultados),
        patch("db.database.init_db"),
    ):
        assert ml_predicciones.run_retrain_cli() == 0

    # La línea entera y no `split()`: `tmp_path` puede llevar espacios fuera de CI.
    sidecar = ruta.with_suffix(".sha256")
    assert salida.read_text(encoding="utf-8").strip() == f"artefactos={ruta} {sidecar}"
