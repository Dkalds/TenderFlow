"""services/ml/model_artifacts: resolución del artefacto activo, verificada por sha256."""

from __future__ import annotations

import hashlib
from pathlib import Path
from unittest.mock import patch

import pytest
import requests

from config.settings import settings
from db.model_registry import register_version
from services.ml import classifier_training, model_artifacts, sap_classifier, tech_classifier
from services.ml.model_artifacts import (
    ModelArtifactMismatch,
    resolve_active_artifact,
    resolve_servable_artifact,
)
from shared.model_integrity import verify_model_integrity
from shared.object_store import (
    get_object_store,
    model_artifact_key,
    reset_object_store_cache,
)
from shared.release_assets import ML_MODELS_RELEASE_TAG, AssetLocalizado
from tests.releases_comun import API, GitHubFalso

_CONTENIDO = b"modelo-serializado"


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _registrar(path: Path, contenido: bytes = _CONTENIDO) -> None:
    register_version(name="baja", path=str(path), sha256=_sha(contenido), activate=True)


@pytest.fixture
def cache_dir(tmp_path, monkeypatch) -> Path:
    """``artifact_cache_dir()`` en ``tmp_path``: si no, los tests pisarían el
    ``data/models/`` del checkout y la pasada siguiente encontraría la caché poblada."""
    data_dir = tmp_path / "datadir"
    monkeypatch.setattr(settings, "DATA_DIR", data_dir, raising=False)
    return data_dir / "models"


@pytest.fixture
def registrado(tmp_path, cache_dir) -> Path:
    """La ruta de la máquina que entrenó: aquí no existe, así que hay que descargar."""
    return tmp_path / "runner-que-entreno" / "baja_model.pkl"


def _resolver_bajando(contenido: bytes, nombre: str = "baja") -> tuple[Path | None, list[object]]:
    """Resuelve con una Release que sirve ``contenido``; devuelve también qué se le pidió."""

    def _descargar(_asset_name: str, dest: Path) -> bool:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(contenido)
        return True

    with patch.object(
        model_artifacts, "_download_release_asset", side_effect=_descargar
    ) as release:
        return resolve_active_artifact(nombre), [c.args for c in release.call_args_list]


def test_sin_version_activa_devuelve_none(tmp_db):
    assert resolve_active_artifact("modelo-inexistente") is None


def test_el_artefacto_local_se_sirve_solo_si_cuadra_con_el_registro(tmp_db, tmp_path):
    artefacto = tmp_path / "baja_model.pkl"
    artefacto.write_bytes(_CONTENIDO)
    _registrar(artefacto)
    assert resolve_active_artifact("baja") == artefacto

    artefacto.write_bytes(b"modelo-sustituido")
    with pytest.raises(ModelArtifactMismatch):
        resolve_active_artifact("baja")


def test_fichero_ausente_sin_sha_devuelve_none(tmp_db, registrado):
    register_version(name="baja", path=str(registrado), sha256="", activate=True)
    assert resolve_active_artifact("baja") is None


@pytest.mark.parametrize(
    "sidecar_previo", [None, "hash-de-un-pkl-que-ya-no-esta"], ids=["vacía", "sidecar huérfano"]
)
def test_un_fichero_ausente_se_descarga_a_la_cache_con_su_checksum(
    tmp_db, registrado, cache_dir, sidecar_previo
):
    """El asset llega sin su ``.sha256``, y ``verify_model_integrity`` aborta en prod
    si no hay ninguno junto al artefacto. La ruta del registro no se toca: en Render
    puede no ser ni creable."""
    _registrar(registrado)
    if sidecar_previo:
        cache_dir.mkdir(parents=True)
        (cache_dir / "baja_model.sha256").write_text(sidecar_previo, encoding="utf-8")

    resuelto, pedidos = _resolver_bajando(_CONTENIDO)

    destino = cache_dir / "baja_model.pkl"
    assert pedidos == [("baja_model.pkl", destino)]
    assert resuelto == destino
    assert destino.read_bytes() == _CONTENIDO
    assert (cache_dir / "baja_model.sha256").read_text(encoding="utf-8").strip() == _sha(_CONTENIDO)
    assert not registrado.exists()


def test_activar_otra_version_renueva_el_checksum_de_la_cache(tmp_db, registrado, cache_dir):
    """Las versiones de nombre fijo comparten la entrada de caché: con el ``.sha256``
    de la anterior junto al artefacto nuevo, activar una rompería el servicio en prod."""
    _registrar(registrado, b"modelo-v1")
    _resolver_bajando(b"modelo-v1")
    _registrar(registrado, b"modelo-v2")

    resuelto, _ = _resolver_bajando(b"modelo-v2")

    assert resuelto is not None and resuelto.read_bytes() == b"modelo-v2"
    sidecar = (cache_dir / "baja_model.sha256").read_text(encoding="utf-8")
    assert sidecar.strip() == _sha(b"modelo-v2")
    verify_model_integrity(
        resuelto,
        pinned_sha256="",
        pin_setting_name="ML_BAJA_SHA256",
        model_label="baja_model",
        env="prod",
    )


def test_no_pisa_un_checksum_colocado_existente(tmp_db, tmp_path):
    """Detectar una discrepancia entre él y el artefacto es trabajo de verify_model_integrity."""
    artefacto = tmp_path / "baja_model.pkl"
    artefacto.write_bytes(_CONTENIDO)
    sidecar = tmp_path / "baja_model.sha256"
    sidecar.write_text("un-hash-que-no-cuadra", encoding="utf-8")
    _registrar(artefacto)

    assert resolve_active_artifact("baja") == artefacto
    assert sidecar.read_text(encoding="utf-8") == "un-hash-que-no-cuadra"


def test_descarga_con_sha_incorrecto_falla(tmp_db, registrado, cache_dir):
    _registrar(registrado)
    with pytest.raises(ModelArtifactMismatch):
        _resolver_bajando(b"otra-cosa")
    # No se legitima con un checksum: verify_model_integrity lo seguiría rechazando.
    assert not (cache_dir / "baja_model.sha256").exists()


def test_sap_active_learning_invoca_maybe_retrain(tmp_db, monkeypatch):
    """El paso ejecuta maybe_retrain_classifier bajo la ventana periódica."""
    import scheduler.pipeline_pasos_impl as pr

    called: list[bool] = []

    def _fake_retrain(**_kw):
        called.append(True)
        return {"triggered": False, "feedbacks_new": 0}

    monkeypatch.setattr("scheduler.concept_drift.maybe_retrain_classifier", _fake_retrain)

    assert pr._run_sap_active_learning() == "ok"
    # Segunda pasada dentro de la ventana semanal: lock retenido.
    assert pr._run_sap_active_learning() == "skipped"
    assert called == [True]


# ── resolve_servable_artifact: el canal de los clasificadores ────────────────


@pytest.mark.parametrize(
    ("activo", "hay_local", "servido"),
    [
        ("del-registro.pkl", True, "del-registro.pkl"),
        (None, True, "local.pkl"),
        (None, False, None),  # el runner efímero: `data/models/` vacío
    ],
)
def test_servable_prefiere_la_version_activa_y_cae_al_local(tmp_path, activo, hay_local, servido):
    local = tmp_path / "local.pkl"
    if hay_local:
        local.write_bytes(b"local")
    resuelto = tmp_path / activo if activo else None

    with patch.object(model_artifacts, "resolve_active_artifact", return_value=resuelto):
        artefacto = resolve_servable_artifact("sap_classifier", local)

    assert artefacto == (tmp_path / servido if servido else None)


def test_servable_propaga_el_mismatch_en_vez_de_caer_al_local(tmp_path):
    """Servir el artefacto equivocado es peor que no servir ninguno."""
    local = tmp_path / "local.pkl"
    local.write_bytes(b"local")

    with (
        patch.object(
            model_artifacts, "resolve_active_artifact", side_effect=ModelArtifactMismatch("sha")
        ),
        pytest.raises(ModelArtifactMismatch),
    ):
        resolve_servable_artifact("sap_classifier", local)


def test_los_clasificadores_resuelven_por_el_canal():
    """El nombre del registro y la ruta local viajan juntos: si alguien cambia
    uno sin el otro, el artefacto deja de resolverse en silencio."""
    with patch.object(model_artifacts, "resolve_servable_artifact") as resolver:
        sap_classifier.SAPClassifier.resolve_artifact()
        tech_classifier.TechnologyClassifier.resolve_artifact()

    assert [c.args for c in resolver.call_args_list] == [
        ("sap_classifier", sap_classifier._MODEL_PATH),
        ("tech_classifier", tech_classifier._MODEL_PATH),
    ]


def test_precompute_ml_proba_sirve_el_artefacto_resuelto_no_el_local(tmp_path):
    """``is_available()`` mira el disco local, que en el runner está vacío."""
    artefacto = tmp_path / "resuelto.pkl"
    clase = sap_classifier.SAPClassifier
    with (
        patch.object(clase, "resolve_artifact", return_value=artefacto),
        patch.object(clase, "is_available") as is_available,
        patch.object(clase, "load", side_effect=RuntimeError("stop")) as load,
    ):
        resultado = classifier_training.precompute_ml_proba()

    load.assert_called_once_with(artefacto)
    is_available.assert_not_called()
    assert resultado["skipped_no_model"] is True


# ── El bucket antes que la Release ───────────────────────────────────────────
#
# La Release exige `GITHUB_TOKEN` para no chocar con el rate limit anónimo, y el
# contenedor de la API en Render no tiene ninguno.


@pytest.fixture
def bucket(tmp_path, monkeypatch):
    """Almacén de objetos sobre disco, apuntando a un directorio del test."""
    monkeypatch.setenv("DOCUMENT_BLOB_DIR", str(tmp_path / "bucket"))
    for variable in ("DOCUMENT_BLOB_BACKEND", "DOCUMENT_BLOB_BUCKET", "MODEL_BLOB_PREFIX"):
        monkeypatch.delenv(variable, raising=False)
    reset_object_store_cache()
    yield get_object_store()
    reset_object_store_cache()


def _publicar_en_bucket(bucket, contenido: bytes) -> None:
    clave = model_artifact_key("baja_model.pkl")
    assert clave is not None
    bucket.put(clave, contenido, content_type="application/octet-stream")


def test_el_bucket_resuelve_sin_token_de_github(tmp_db, registrado, cache_dir, bucket, monkeypatch):
    monkeypatch.delenv("GITHUB_TOKEN", raising=False)
    _registrar(registrado)
    _publicar_en_bucket(bucket, _CONTENIDO)

    resuelto, pedidos_a_la_release = _resolver_bajando(b"de-la-release")

    assert resuelto == cache_dir / "baja_model.pkl"
    assert resuelto.read_bytes() == _CONTENIDO
    assert pedidos_a_la_release == []


def test_si_el_bucket_no_lo_tiene_se_cae_a_la_release(tmp_db, registrado, bucket):
    _registrar(registrado)

    resuelto, pedidos_a_la_release = _resolver_bajando(_CONTENIDO)

    assert len(pedidos_a_la_release) == 1
    assert resuelto is not None and resuelto.read_bytes() == _CONTENIDO


def test_el_sha256_se_verifica_igual_viniendo_del_bucket(tmp_db, registrado, bucket):
    _registrar(registrado)
    _publicar_en_bucket(bucket, b"otro modelo distinto")

    with (
        patch.object(model_artifacts, "_download_release_asset", return_value=False),
        pytest.raises(ModelArtifactMismatch),
    ):
        resolve_active_artifact("baja")


def test_sin_bucket_configurado_el_camino_es_el_de_siempre(tmp_db, tmp_path):
    destino = tmp_path / "destino.pkl"
    assert model_artifacts._download_bucket_asset("baja_model.pkl", destino) is False


# ── La descarga de la Release ────────────────────────────────────────────────


def test_la_descarga_de_la_release_delega_en_release_assets(tmp_path, monkeypatch):
    """Usa el transporte pinned y localiza empezando por la Release de tag fijo."""
    monkeypatch.setenv("GITHUB_TOKEN", "tok")
    dest = tmp_path / "baja_model.pkl"
    with (
        patch(
            "shared.release_assets.locate_release_asset",
            return_value=AssetLocalizado({"tag_name": "ml-models"}, 9),
        ) as localizar,
        patch("shared.release_assets.download_asset", return_value=True) as descarga,
    ):
        assert model_artifacts._download_release_asset("baja_model.pkl", dest) is True
    localizar.assert_called_once_with(
        "Dkalds/TenderFlow", "baja_model.pkl", token="tok", tag_fijo=ML_MODELS_RELEASE_TAG
    )
    descarga.assert_called_once_with("Dkalds/TenderFlow", 9, dest, token="tok")


@pytest.mark.parametrize(
    ("localizado", "descargas"),
    [(None, 0), (AssetLocalizado({"tag_name": "ml-models"}, 9), 1)],
    ids=["la Release no lo tiene", "la descarga falla"],
)
def test_sin_asset_o_con_la_descarga_fallida_devuelve_false(tmp_path, localizado, descargas):
    with (
        patch("shared.release_assets.locate_release_asset", return_value=localizado),
        patch("shared.release_assets.download_asset", return_value=False) as descarga,
    ):
        assert model_artifacts._download_release_asset("baja_model.pkl", tmp_path / "x") is False
    assert descarga.call_count == descargas


def test_la_release_inaccesible_devuelve_false(tmp_path):
    """Sin red, las tres candidatas fallan y el resultado es False, sin excepción."""
    with patch(
        "shared.release_assets.pinned_https_request",
        side_effect=requests.ConnectionError("sin red"),
    ):
        assert model_artifacts._download_release_asset("baja_model.pkl", tmp_path / "x") is False
    assert not (tmp_path / "x").exists()


# ── De punta a punta sin BD: solo el registro y la red son de mentira ────────


@pytest.fixture
def activa(monkeypatch, cache_dir):
    """Deja activa la versión de ``path`` y ``contenido``, sin bucket."""
    monkeypatch.setattr(model_artifacts, "_download_bucket_asset", lambda *_: False)

    def _activar(path: Path, contenido: bytes) -> None:
        fila = {"version": 1, "path": str(path), "sha256": _sha(contenido)}
        monkeypatch.setattr("db.model_registry.get_active", lambda _name: fila)

    return _activar


def _release(tag: str, asset: str | None = None, asset_id: int = 0) -> dict[str, object]:
    assets = [{"name": asset, "id": asset_id}] if asset else []
    # Un id por Release: las ya miradas se descartan por él.
    return {"id": sum(tag.encode()), "tag_name": tag, "assets": assets}


def test_una_release_de_software_posterior_no_deja_sin_artefacto(tmp_path, cache_dir, activa):
    """*latest* pasa a ser una release sin assets, pero el artefacto está en la de
    tag fijo, así que ni llega a consultarse."""
    nombre = "baja_model-3fa9c1d2e4b5.pkl"
    activa(tmp_path / "runner" / nombre, _CONTENIDO)
    github = GitHubFalso(
        {
            f"{API}/tags/ml-models": _release("ml-models", nombre, 9),
            f"{API}/latest": _release("v2.0.0"),
            f"{API}/assets/9": _CONTENIDO,
        }
    )
    with patch("shared.release_assets.pinned_https_request", side_effect=github):
        resuelto = resolve_active_artifact("baja_model")

    assert resuelto == cache_dir / nombre
    assert resuelto.read_bytes() == _CONTENIDO
    assert f"{API}/latest" not in github.urls


def test_una_fila_con_nombre_fijo_se_sigue_resolviendo(registrado, cache_dir, activa):
    """Compatibilidad: su asset se subió a la que entonces era *latest*, así que se
    encuentra entre las recientes, por nombre, y se verifica igual."""
    activa(registrado, _CONTENIDO)
    github = GitHubFalso(
        {
            f"{API}/latest": _release("v1.5.0"),
            f"{API}?per_page=30": [
                _release("v1.5.0"),
                _release("v0.0.0-model", "baja_model.pkl", 5),
            ],
            f"{API}/assets/5": _CONTENIDO,
        }
    )
    with patch("shared.release_assets.pinned_https_request", side_effect=github):
        resuelto = resolve_active_artifact("baja_model")

    assert resuelto == cache_dir / "baja_model.pkl"
    assert resuelto.read_bytes() == _CONTENIDO
    assert (cache_dir / "baja_model.sha256").read_text(encoding="utf-8") == _sha(_CONTENIDO)


def test_dos_versiones_con_nombre_por_contenido_no_comparten_cache(tmp_path, cache_dir, activa):
    """Volver atrás no obliga a descargar otra vez."""
    versiones = {f"baja_model-{_sha(c)[:12]}.pkl": c for c in (b"modelo-v1", b"modelo-v2")}

    for nombre, contenido in versiones.items():
        activa(tmp_path / "runner" / nombre, contenido)
        assert _resolver_bajando(contenido)[0] == cache_dir / nombre

    for nombre, contenido in versiones.items():
        en_cache = cache_dir / nombre
        assert en_cache.read_bytes() == contenido
        assert en_cache.with_suffix(".sha256").read_text(encoding="utf-8") == _sha(contenido)
