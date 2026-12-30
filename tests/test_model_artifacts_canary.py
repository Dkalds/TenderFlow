"""Canary de artefactos de modelo (scheduler/jobs/model_artifacts_canary).

Compara el sha256 de cada versión activa de ``model_versions`` con el que la API de
Releases publica para su asset, sin descargar nada: una versión activa cuyo ``.pkl`` no
llegó a publicarse deja ``ml_scoring`` en rojo hasta que alguien mira.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest

import scheduler.pipeline_pasos_impl as pr
from scheduler.jobs.model_artifacts_canary import run
from tests.releases_comun import API, GitHubFalso

# sha256 de artefactos, no credenciales: el pragma es para detect-secrets, y cada
# literal vive aquí una sola vez para que no haga falta repetirlo.
_SHA_REGISTRADO = (
    "c45898eea9f30793907ddc5847c056cac30a4024384f8f56141f23ccff675279"  # pragma: allowlist secret
)
_SHA_PUBLICADO = (
    "5ddcc0eecd07b6985a8033e21c070fd7fbd255f7b2297d0c64dd77f26eab2252"  # pragma: allowlist secret
)
_SHA_BAJA = "0fdb397d651e" + "0" * 52  # pragma: allowlist secret

_NOMBRE_FIJO = "data/models/sap_classifier.pkl"
_POR_CONTENIDO = f"/home/runner/work/data/models/sap_classifier-{_SHA_REGISTRADO[:12]}.pkl"


def _asset(nombre: str, asset_id: int, sha256: str | None) -> dict[str, object]:
    return {"name": nombre, "id": asset_id, "digest": f"sha256:{sha256}" if sha256 else None}


def _github(*en_la_fija: dict[str, object], sap: str | None = _SHA_PUBLICADO) -> GitHubFalso:
    """Las dos Releases del repo: ``ml-models`` (tag fijo) con los predictivos por
    contenido, y ``v1.0.0-models`` (*latest*) con un ``sap_classifier.pkl`` antiguo."""
    baja = _asset("baja_model-0fdb397d651e.pkl", 11, _SHA_BAJA)
    fija = {"id": 1, "tag_name": "ml-models", "assets": [baja, *en_la_fija]}
    latest = {
        "id": 2,
        "tag_name": "v1.0.0-models",
        "assets": [_asset("sap_classifier.pkl", 21, sap)],
    }
    return GitHubFalso(
        {
            f"{API}/tags/ml-models": fija,
            f"{API}/latest": latest,
            f"{API}?per_page=30": [fija, latest],
        }
    )


#: ``ml-models`` publica además el SAP con nombre por contenido.
_SAP_EN_LA_FIJA = _asset(f"sap_classifier-{_SHA_REGISTRADO[:12]}.pkl", 13, _SHA_REGISTRADO)


def _sap(sha256: str, path: str = _NOMBRE_FIJO, version: int = 2) -> dict[str, Any]:
    return {"name": "sap_classifier", "version": version, "path": path, "sha256": sha256}


def _correr(activas: list[dict[str, Any]], github: Any) -> dict[str, Any]:
    with (
        patch("db.model_registry.list_active", return_value=activas),
        patch("shared.release_assets.pinned_https_request", side_effect=github),
    ):
        return run()


def _caido(*_args: object, **_kwargs: object) -> None:
    raise OSError("DNS caído")


def test_registro_y_release_divergentes_se_detectan() -> None:
    result = _correr([_sap(_SHA_REGISTRADO)], _github())

    assert result == {
        "checked": 1,
        "error": None,
        "sin_publicar": [],
        "divergentes": [
            {
                "name": "sap_classifier",
                "version": 2,
                "asset": "sap_classifier.pkl",
                "registrado": _SHA_REGISTRADO,
                "publicado": _SHA_PUBLICADO,
                "release": "v1.0.0-models",
            }
        ],
    }


@pytest.mark.parametrize(
    ("activas", "github"),
    [
        pytest.param(
            [
                _sap(_SHA_PUBLICADO),
                {
                    "name": "baja_model",
                    "version": 4,
                    "path": "/home/runner/work/data/models/baja_model-0fdb397d651e.pkl",
                    "sha256": _SHA_BAJA,
                },
            ],
            _github(),
            id="cada una en su Release",
        ),
        pytest.param(
            [_sap(_SHA_REGISTRADO, _POR_CONTENIDO)],
            _github(_SAP_EN_LA_FIJA),
            id="por contenido, sin mezclarse con el de nombre fijo",
        ),
        pytest.param(
            [_sap(_SHA_PUBLICADO)],
            _github(_SAP_EN_LA_FIJA),
            id="de nombre fijo, con los dos nombres publicados",
        ),
        pytest.param(
            # Dos Releases publican el mismo nombre: cuenta la que bajaría un runner.
            [_sap(_SHA_REGISTRADO)],
            _github(_asset("sap_classifier.pkl", 12, _SHA_REGISTRADO)),
            id="mira la misma Release que el resolvedor",
        ),
        # Sin hash publicado no hay nada que comparar; lo decide la descarga.
        pytest.param([_sap(_SHA_REGISTRADO)], _github(sap=None), id="asset sin digest"),
    ],
)
def test_sin_divergencia_no_hay_hallazgos(activas, github) -> None:
    assert _correr(activas, github) == {
        "checked": len(activas),
        "divergentes": [],
        "sin_publicar": [],
        "error": None,
    }


def test_una_fila_sin_sha256_no_se_compara() -> None:
    result = _correr([_sap("")], _github())
    assert result["divergentes"] == result["sin_publicar"] == []


@pytest.mark.parametrize("path", [_POR_CONTENIDO, "data/models/sap_classifier_v1.pkl"])
def test_una_version_activa_sin_asset_publicado_es_un_hallazgo(path) -> None:
    """Se busca por el nombre registrado: el asset de nombre fijo no la cubre."""
    result = _correr([_sap(_SHA_REGISTRADO, path)], _github())

    assert result["divergentes"] == []
    assert [(h["asset"], h["publicado"]) for h in result["sin_publicar"]] == [
        (path.rsplit("/", 1)[-1], None)
    ]


def test_sin_versiones_activas_no_sale_a_la_red() -> None:
    github = _github()
    assert _correr([], github) == {
        "checked": 0,
        "divergentes": [],
        "sin_publicar": [],
        "error": None,
    }
    assert github.urls == []


def test_un_fallo_de_red_no_es_un_hallazgo() -> None:
    """Fail-open: sin Releases legibles no se puede afirmar que algo falte."""
    result = _correr([_sap(_SHA_REGISTRADO)], _caido)

    assert result["divergentes"] == result["sin_publicar"] == []
    assert result["error"]


# ── El paso canónico ─────────────────────────────────────────────────────────


def _correr_paso(monkeypatch: pytest.MonkeyPatch, github: Any) -> str:
    """Ejecuta el paso sin ``db.job_locks``: la cadencia no es lo que se prueba."""

    def _directo(_name: str, _ttl: int, fn: Any) -> str:
        fn()
        return "ok"

    monkeypatch.setattr(pr, "_run_periodic", _directo)
    monkeypatch.setattr("db.model_registry.list_active", lambda: [_sap(_SHA_REGISTRADO)])
    monkeypatch.setattr("shared.release_assets.pinned_https_request", github)
    return pr._run_model_artifacts_canary()


def test_el_paso_lanza_con_los_dos_hashes(monkeypatch: pytest.MonkeyPatch) -> None:
    """Un hallazgo sale como fallo del paso: así llega el email, no solo el log."""
    with pytest.raises(RuntimeError) as exc:
        _correr_paso(monkeypatch, _github())

    for dato in ("sap_classifier v2", _SHA_REGISTRADO[:12], _SHA_PUBLICADO[:12], "v1.0.0-models"):
        assert dato in str(exc.value)


def test_el_paso_no_lanza_por_un_fallo_de_red(monkeypatch: pytest.MonkeyPatch) -> None:
    assert _correr_paso(monkeypatch, _caido) == "ok"
