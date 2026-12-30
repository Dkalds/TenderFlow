"""CCAA sin distinguir mayúsculas, clave de usuario heredada, formato del log y descarga atómica."""

from __future__ import annotations

import logging
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest
import structlog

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


def test_una_descarga_cortada_no_toca_el_fichero_anterior(tmp_path: Path) -> None:
    destino = tmp_path / "placsp_202601.zip"
    destino.write_bytes(b"anterior")

    def trozos(**_: object):
        yield b"a medias"
        assert destino.read_bytes() == b"anterior"
        raise ConnectionError("cortada")

    respuesta = MagicMock(headers={}, iter_content=trozos)
    respuesta.__enter__.return_value = respuesta
    with (
        patch("scraper.bulk_downloader.requests.get", return_value=respuesta),
        pytest.raises(ConnectionError),
    ):
        _download.__wrapped__("https://example.test/x.zip", destino)

    assert {f.name: f.read_bytes() for f in tmp_path.iterdir()} == {destino.name: b"anterior"}
