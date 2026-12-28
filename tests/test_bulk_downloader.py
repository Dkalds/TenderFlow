"""Tests para scraper/bulk_downloader.py (iter_xml_files, download_month logic)."""

from __future__ import annotations

import io
import zipfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pybreaker
import pytest
import requests

from scraper.bulk_downloader import CircuitOpenError, download_month, iter_xml_files


def _zip(files: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in files.items():
            zf.writestr(name, content)
    return buf.getvalue()


@pytest.mark.parametrize(
    ("ficheros", "leidos"),
    [
        ({}, []),
        (
            {"feed.xml": b"<data/>", "otro.txt": b"no", "FEED.ATOM": b"<a/>", "B.XML": b"<b/>"},
            [("feed.xml", b"<data/>"), ("FEED.ATOM", b"<a/>"), ("B.XML", b"<b/>")],
        ),
    ],
    ids=["vacio", "xml-y-atom-sin-distinguir-mayusculas"],
)
def test_iter_xml_files(tmp_path, ficheros, leidos):
    zpath = tmp_path / "test.zip"
    zpath.write_bytes(_zip(ficheros))
    assert list(iter_xml_files(zpath)) == leidos


@pytest.fixture()
def descargas(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    monkeypatch.setattr("scraper.bulk_downloader.settings.DOWNLOADS_DIR", tmp_path)
    monkeypatch.setattr("scraper.bulk_downloader.ensure_data_dirs", lambda: None)
    monkeypatch.setattr("scraper.bulk_downloader.time.sleep", lambda _s: None)
    return tmp_path


def _download_que_falla(error: Exception):
    return patch("scraper.bulk_downloader._download", side_effect=error)


_NO_PUBLICADO = requests.HTTPError(response=MagicMock(status_code=404))


def test_un_zip_valido_en_cache_no_se_descarga(descargas):
    dest = descargas / "placsp_202401.zip"
    dest.write_bytes(_zip({"feed.xml": b"<x/>"}))

    with patch("scraper.bulk_downloader._download") as descargar:
        assert download_month(2024, 1) == dest
    descargar.assert_not_called()


def test_force_descarga_aunque_haya_cache(descargas):
    dest = descargas / "placsp_202401.zip"
    dest.write_bytes(_zip({"viejo.xml": b"<x/>"}))
    nuevo = _zip({"nuevo.xml": b"<x/>"})
    respuesta = MagicMock(headers={}, iter_content=MagicMock(return_value=[nuevo]))
    respuesta.__enter__.return_value = respuesta

    with patch("requests.get", return_value=respuesta):
        assert download_month(2024, 1, force=True) == dest
    assert dest.read_bytes() == nuevo


# Los límites válidos de mes y año llegan a pedir la descarga.
@pytest.mark.parametrize(("year", "month"), [(2024, 1), (2024, 12), (2000, 1)])
def test_un_mes_no_publicado_devuelve_none(descargas, year, month):
    with _download_que_falla(_NO_PUBLICADO) as descargar:
        assert download_month(year, month) is None
    url = descargar.call_args.args[0]
    assert url.startswith("https://")
    assert f"{year}{month:02d}" in url


def test_el_circuito_abierto_es_circuit_open_error(descargas):
    with (
        _download_que_falla(pybreaker.CircuitBreakerError("open")),
        pytest.raises(CircuitOpenError),
    ):
        download_month(2024, 1)


def test_un_zip_corrupto_en_cache_se_borra_y_se_vuelve_a_pedir(descargas):
    dest = descargas / "placsp_202402.zip"
    dest.write_bytes(b"NOT A ZIP FILE")

    with _download_que_falla(_NO_PUBLICADO) as descargar:
        assert download_month(2024, 2) is None
    descargar.assert_called_once()
    assert not dest.exists()


@pytest.mark.parametrize(
    ("year", "month", "motivo"),
    [
        (2024, 0, "month must be 1-12"),
        (2024, 13, "month must be 1-12"),
        (2024, -1, "month must be 1-12"),
        (1999, 6, "year must be >= 2000"),
    ],
)
def test_un_mes_o_ano_fuera_de_rango_falla(year, month, motivo):
    with pytest.raises(ValueError, match=motivo):
        download_month(year, month)
