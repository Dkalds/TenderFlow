"""CCAA sin distinguir mayúsculas, clave de usuario heredada, formato del log y descarga atómica."""

from __future__ import annotations

import inspect
import logging
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import structlog

from config import settings
from db.watchlist import matches_licitacion
from observability.logging import configure_logging
from scraper.bulk_downloader import _download
from shared.user_key import user_key


@pytest.mark.parametrize(("regla", "licitacion"), [("cataluña", "Cataluña"), ("MADRID", "Madrid")])
def test_la_ccaa_de_la_regla_no_distingue_mayusculas(regla: str, licitacion: str) -> None:
    entry = {"cpv_prefix": "72", "keyword": None, "min_importe": None, "ccaa": regla}
    assert matches_licitacion(entry, {"cpv": "72", "ccaa": licitacion})


def test_la_clave_de_usuario_es_estable_y_depende_de_la_semilla(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("DASHBOARD_PASSWORD", "alpha")
    clave = user_key()
    assert clave == user_key()
    assert len(clave) == 16

    monkeypatch.setenv("DASHBOARD_PASSWORD", "beta")
    assert user_key() != clave


def test_volver_a_configurar_el_log_cambia_de_consola_a_json_sin_duplicar_la_salida() -> None:
    configure_logging(json_logs=False)
    assert isinstance(structlog.get_config()["processors"][-1], structlog.dev.ConsoleRenderer)
    configure_logging(json_logs=True)
    assert isinstance(structlog.get_config()["processors"][-1], structlog.processors.JSONRenderer)
    assert len(logging.getLogger().handlers) == 1


@pytest.fixture
def destino(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """Un ZIP mensual ya descargado, y un tope de 10 bytes para el siguiente."""
    monkeypatch.setattr(settings, "MAX_DOWNLOAD_SIZE_BYTES", 10)
    fichero = tmp_path / "placsp_202601.zip"
    fichero.write_bytes(b"anterior")
    return fichero


def _descargar(
    destino: Path, *trozos: bytes, longitud: int | None = None, corte: Exception | None = None
) -> Path:
    def iter_content(**_: object) -> Iterator[bytes]:
        yield from trozos
        assert destino.read_bytes() == b"anterior"
        if corte:
            raise corte

    cabeceras = {} if longitud is None else {"Content-Length": str(longitud)}
    respuesta = MagicMock(headers=cabeceras, iter_content=iter_content)
    respuesta.__enter__.return_value = respuesta
    with patch("scraper.bulk_downloader.requests.get", return_value=respuesta):
        # Sin el reintento ni el circuit breaker, que es global al proceso.
        return inspect.unwrap(_download)("https://example.test/x.zip", destino)


def _ficheros(destino: Path) -> dict[str, bytes]:
    return {f.name: f.read_bytes() for f in destino.parent.iterdir()}


@pytest.mark.parametrize(
    ("trozos", "extra", "error"),
    [
        pytest.param(
            [b"medio"], {"corte": ConnectionError("corte")}, ConnectionError, id="corte_a_mitad"
        ),
        pytest.param([b"123456", b"789012"], {}, ValueError, id="mas_grande_de_lo_admitido"),
        pytest.param([b"corto"], {"longitud": 11}, ValueError, id="se_declara_enorme"),
    ],
)
def test_una_descarga_fallida_no_toca_el_fichero_anterior(
    destino: Path, trozos: list[bytes], extra: dict[str, Any], error: type[Exception]
) -> None:
    with pytest.raises(error):
        _descargar(destino, *trozos, **extra)

    assert _ficheros(destino) == {destino.name: b"anterior"}


def test_una_descarga_completa_sustituye_al_anterior(destino: Path) -> None:
    assert _descargar(destino, b"12345", b"67890") == destino
    assert _ficheros(destino) == {destino.name: b"1234567890"}
