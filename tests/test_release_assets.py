"""``shared/release_assets.py``: localizar un asset entre Releases y bajarlo por el 302 al CDN."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import patch

import pytest
import requests

from shared import release_assets
from shared.ssrf import ResolucionRechazada

_REPO = "Dkalds/TenderFlow"
_CDN = "https://release-assets.githubusercontent.com/repos/1/2?token=abc"
_API = f"https://api.github.com/repos/{_REPO}/releases"
_URL_TAG = f"{_API}/tags/{release_assets.ML_MODELS_RELEASE_TAG}"
_URL_LATEST = f"{_API}/latest"
_URL_RECIENTES = f"{_API}?per_page=30"
_DNS_RARO = ResolucionRechazada("Host resuelve a una dirección no global")


class _Respuesta:
    """Doble de ``PinnedHttpsResponse`` con la superficie que se usa aquí."""

    def __init__(self, status_code: int = 200, body: bytes = b"", **headers: str) -> None:
        self.status_code = status_code
        self.headers = headers
        self._body = body

    def raise_for_status(self) -> None:
        # Misma regla que el transporte real: todo >= 300 es un error.
        if self.status_code >= 300:
            raise requests.HTTPError(f"Pinned HTTPS response status {self.status_code}")

    def iter_content(self, chunk_size: int = 8192) -> Any:
        yield self._body

    def __enter__(self) -> _Respuesta:
        return self

    def __exit__(self, *_exc: object) -> None:
        return None


class _Rota(_Respuesta):
    def iter_content(self, chunk_size: int = 8192) -> Any:
        yield b"mitad"
        raise OSError("conexión cortada")


def _json(datos: object) -> _Respuesta:
    return _Respuesta(body=json.dumps(datos).encode())


def _red(efecto: Any) -> Any:
    """Sustituye la red: una lista de respuestas en orden, una excepción o un callable."""
    return patch.object(release_assets, "pinned_https_request", side_effect=efecto)


@pytest.fixture
def esperas(monkeypatch: pytest.MonkeyPatch) -> list[float]:
    """Las pausas entre intentos, sin esperarlas."""
    pausas: list[float] = []
    monkeypatch.setattr("tenacity.nap.time.sleep", pausas.append)
    return pausas


def test_la_descarga_sigue_el_302_hasta_el_cdn_sin_credenciales(tmp_path) -> None:
    """El ``Location`` es una URL prefirmada: reenviar el token lo filtraría."""
    dest = tmp_path / "m.pkl"
    with _red([_Respuesta(302, Location=_CDN), _Respuesta(body=b"modelo")]) as request:
        assert release_assets.download_asset(_REPO, 42, dest, token="secreto") is True

    assert dest.read_bytes() == b"modelo"
    primera, segunda = request.call_args_list
    assert primera.kwargs["allowed_hosts"] == frozenset({"api.github.com"})
    assert primera.kwargs["headers"]["Authorization"] == "Bearer secreto"
    assert segunda.args[1] == _CDN
    assert "Authorization" not in segunda.kwargs["headers"]
    assert "release-assets.githubusercontent.com" in segunda.kwargs["allowed_hosts"]
    assert "api.github.com" not in segunda.kwargs["allowed_hosts"]


@pytest.mark.parametrize(
    "respuestas",
    [
        pytest.param(
            [_Respuesta(302, Location=_CDN), _Respuesta(302, Location="https://evil.example/x")],
            id="segundo_redirect",
        ),
        pytest.param([_Respuesta(302)], id="redirect_sin_location"),
        # `is_available()` es un `Path.exists()`: un parcial se daría por bueno.
        pytest.param([_Rota()], id="descarga_cortada"),
    ],
)
def test_una_descarga_fallida_no_deja_fichero(tmp_path, respuestas: list[_Respuesta]) -> None:
    dest = tmp_path / "m.pkl"
    with _red(respuestas):
        assert release_assets.download_asset(_REPO, 42, dest) is False

    assert not dest.exists()


def test_respuesta_200_directa_tambien_vale(tmp_path) -> None:
    dest = tmp_path / "m.pkl"
    with _red([_Respuesta(body=b"m")]):
        assert release_assets.download_asset(_REPO, 42, dest) is True

    assert dest.read_bytes() == b"m"


@pytest.mark.parametrize(
    "repo",
    ["Dkalds/TenderFlow?redirect=https://internal.example", "Dkalds/Tender/Flow", "sin-barra"],
)
def test_repositorio_invalido_no_sale_a_la_red(repo: str, tmp_path) -> None:
    """El repo no puede inyectar rutas ni query en la URL de la GitHub API."""
    with _red(None) as request:
        assert release_assets.fetch_latest_release(repo) is None
        assert release_assets.fetch_release_by_tag(repo, "ml-models") is None
        assert release_assets.fetch_recent_releases(repo) == []
        assert release_assets.locate_release_asset(repo, "m.pkl") is None
        assert release_assets.download_asset(repo, 42, tmp_path / "m.pkl") is False

    request.assert_not_called()


@pytest.mark.parametrize("tag", ["../latest", "a/b", "ml-models?per_page=1", "", "..", "%2e%2e"])
def test_un_tag_invalido_no_sale_a_la_red(tag: str) -> None:
    with _red(None) as request:
        assert release_assets.fetch_release_by_tag(_REPO, tag) is None

    request.assert_not_called()


def test_download_checksum_sidecar_usa_el_nombre_co_ubicado(tmp_path) -> None:
    """``<modelo>.pkl`` ⇒ ``<modelo>.sha256``, que es lo que busca load()."""
    release = {"tag_name": "v1", "assets": [{"name": "tech_classifier.sha256", "id": 9}]}
    target = tmp_path / "tech_classifier.pkl"
    with _red([_Respuesta(body=b"deadbeef")]):
        assert release_assets.download_checksum_sidecar(_REPO, release, target) is True

    assert (tmp_path / "tech_classifier.sha256").read_bytes() == b"deadbeef"

    with _red(None) as request:
        assert release_assets.download_checksum_sidecar(_REPO, {"assets": []}, target) is False
    request.assert_not_called()


# Localizar: tag fijo `ml-models` → *latest* → recientes. `release.yml` crea una
# *latest* sin modelos con cada tag `v*`: mirar solo esa dejaba al scoring sin artefactos.


def _rel(tag: str, *ids: int, nombre: str = "baja_model.pkl", draft: bool = False) -> Any:
    return {"tag_name": tag, "draft": draft, "assets": [{"name": nombre, "id": i} for i in ids]}


@pytest.mark.parametrize(
    ("rutas", "esperado", "peticiones"),
    [
        pytest.param(
            {_URL_TAG: _rel("ml-models", 11), _URL_LATEST: _rel("v2.0.0", 22)},
            (11, "ml-models"),
            1,
            id="gana_el_tag_fijo",
        ),
        pytest.param({_URL_LATEST: _rel("v0", 7)}, (7, "v0"), 2, id="sin_tag_cae_a_latest"),
        pytest.param(
            {_URL_LATEST: _rel("v1.5.0"), _URL_RECIENTES: [_rel("v1.5.0"), _rel("v0", 5)]},
            (5, "v0"),
            3,
            id="entre_las_recientes",
        ),
        pytest.param(
            {
                _URL_TAG: _rel("ml-models", 1, nombre="retencion_model.pkl"),
                _URL_LATEST: _rel("v2.0.0"),
                _URL_RECIENTES: [_rel("v2.0.0"), _rel("ml-models")],
            },
            None,
            3,
            id="en_ninguna",
        ),
        pytest.param(
            {_URL_TAG: requests.ConnectionError("reset"), _URL_LATEST: _rel("v0", 5)},
            (5, "v0"),
            2,
            id="un_fallo_de_red_no_corta_la_busqueda",
        ),
        pytest.param(
            {_URL_RECIENTES: [_rel("v9.9.9", 99, draft=True), _rel("v0", 5)]},
            (5, "v0"),
            3,
            id="los_borradores_no_cuentan",
        ),
    ],
)
def test_localiza_el_asset_y_no_pide_mas_de_lo_necesario(
    rutas: dict[str, Any], esperado: tuple[int, str] | None, peticiones: int
) -> None:
    def github(_method: str, url: str, **_kwargs: object) -> _Respuesta:
        respuesta = rutas.get(url)
        if isinstance(respuesta, Exception):
            raise respuesta
        return _Respuesta(404) if respuesta is None else _json(respuesta)

    with _red(github) as request:
        encontrado = release_assets.locate_release_asset(_REPO, "baja_model.pkl", token="t")

    assert (encontrado and (encontrado.asset_id, encontrado.release["tag_name"])) == esperado
    llamadas = request.call_args_list
    assert [c.args[1] for c in llamadas] == [_URL_TAG, _URL_LATEST, _URL_RECIENTES][:peticiones]
    # Todas van a la API, con su allowlist y su token: el CDN es solo de la descarga.
    assert all(c.kwargs["allowed_hosts"] == frozenset({"api.github.com"}) for c in llamadas)
    assert all(c.kwargs["headers"]["Authorization"] == "Bearer t" for c in llamadas)


def test_un_dns_que_se_recupera_no_pierde_la_release(esperas: list[float]) -> None:
    with _red([_DNS_RARO, _json(_rel("ml-models", 11))]) as request:
        encontrado = release_assets.locate_release_asset(_REPO, "baja_model.pkl")

    assert encontrado is not None and encontrado.asset_id == 11
    assert [c.args[1] for c in request.call_args_list] == [_URL_TAG, _URL_TAG]
    assert len(esperas) == 1


def test_con_el_dns_caido_solo_espera_en_la_primera_release(esperas: list[float]) -> None:
    """Las tres van al mismo host, y la API resuelve el modelo con un lock tomado."""
    with _red(_DNS_RARO) as request:
        assert release_assets.locate_release_asset(_REPO, "m.pkl") is None

    urls = [c.args[1] for c in request.call_args_list]
    assert urls == [_URL_TAG, _URL_TAG, _URL_TAG, _URL_LATEST, _URL_RECIENTES]
    assert sum(esperas) <= 20


def test_un_dns_que_se_recupera_no_pierde_la_descarga(tmp_path, esperas: list[float]) -> None:
    destino = tmp_path / "m.pkl"
    al_cdn = _Respuesta(302, Location=_CDN)
    with _red([_DNS_RARO, al_cdn, _DNS_RARO, _Respuesta(body=b"modelo")]):
        assert release_assets.download_asset(_REPO, 11, destino) is True

    assert destino.read_bytes() == b"modelo"
    assert len(esperas) == 2


def test_un_destino_fuera_de_la_allowlist_no_se_reintenta(tmp_path, esperas: list[float]) -> None:
    """También es un ``ValueError``, pero esperar no lo cambia."""
    fuera = _Respuesta(302, Location="https://otro.example/x")
    with _red([fuera, ValueError("Host no incluido en la allowlist")]):
        assert release_assets.download_asset(_REPO, 11, tmp_path / "m.pkl") is False

    assert esperas == []


def test_las_recientes_son_una_pagina_y_se_descarta_lo_que_no_es_release() -> None:
    """GitHub no sirve más de 100 por página: pedir más no puede romper la URL."""
    with _red([_json([{"id": 1}, "basura", 3])]) as request:
        assert release_assets.fetch_recent_releases(_REPO, limit=500) == [{"id": 1}]

    assert [c.args[1] for c in request.call_args_list] == [f"{_API}?per_page=100"]
