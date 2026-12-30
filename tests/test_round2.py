"""Tests no dependientes del dashboard para Ronda 2."""

from __future__ import annotations

import inspect

import pytest


class TestMatchesCcaaCaseInsensitive:
    def test_case_mismatch_still_matches(self):
        from db.watchlist import matches_licitacion

        entry = {"cpv_prefix": "72", "keyword": None, "min_importe": None, "ccaa": "cataluña"}
        assert matches_licitacion(entry, {"cpv": "72", "ccaa": "Cataluña"})

    def test_case_mismatch_reverse(self):
        from db.watchlist import matches_licitacion

        entry = {"cpv_prefix": "72", "keyword": None, "min_importe": None, "ccaa": "MADRID"}
        assert matches_licitacion(entry, {"cpv": "72", "ccaa": "Madrid"})


class TestUserKey:
    def test_returns_stable_hash(self, monkeypatch):
        monkeypatch.setenv("DASHBOARD_PASSWORD", "test_password_123")

        from shared.user_key import user_key

        k1 = user_key()
        k2 = user_key()
        assert k1 == k2
        assert len(k1) == 16

    def test_different_password_different_key(self, monkeypatch):
        from shared.user_key import user_key

        monkeypatch.setenv("DASHBOARD_PASSWORD", "alpha")
        k1 = user_key()

        monkeypatch.setenv("DASHBOARD_PASSWORD", "beta")
        k2 = user_key()
        assert k1 != k2


class _Respuesta:
    """``requests.get`` en streaming, con un corte opcional tras los trozos."""

    def __init__(self, *trozos: bytes, longitud: int | None = None, corte: Exception | None = None):
        self.headers = {} if longitud is None else {"Content-Length": str(longitud)}
        self._trozos, self._corte = trozos, corte

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return None

    def raise_for_status(self):
        return None

    def iter_content(self, chunk_size):
        yield from self._trozos
        if self._corte:
            raise self._corte


class TestAtomicDownload:
    """Un ZIP mensual a medias no puede ocupar el sitio del bueno."""

    @staticmethod
    def _descargar(dest, respuesta, monkeypatch):
        import requests

        from scraper.bulk_downloader import _download, settings

        monkeypatch.setattr(settings, "MAX_DOWNLOAD_SIZE_BYTES", 10)
        monkeypatch.setattr(requests, "get", lambda *_a, **_kw: respuesta)
        # Sin el reintento ni el circuit breaker, que es global al proceso.
        return inspect.unwrap(_download)("https://example.test/mes.zip", dest)

    @pytest.mark.parametrize(
        ("respuesta", "error"),
        [
            pytest.param(
                _Respuesta(b"medio", corte=ConnectionError("corte")),
                ConnectionError,
                id="corte_a_mitad",
            ),
            pytest.param(_Respuesta(b"123456", b"789012"), ValueError, id="mas_grande_de_lo_dicho"),
            pytest.param(_Respuesta(b"corto", longitud=11), ValueError, id="se_declara_enorme"),
        ],
    )
    def test_una_descarga_fallida_deja_el_fichero_anterior(
        self, tmp_path, monkeypatch, respuesta, error
    ):
        dest = tmp_path / "mes.zip"
        dest.write_bytes(b"anterior")

        with pytest.raises(error):
            self._descargar(dest, respuesta, monkeypatch)

        assert {f.name: f.read_bytes() for f in tmp_path.iterdir()} == {"mes.zip": b"anterior"}

    def test_una_descarga_completa_sustituye_al_anterior(self, tmp_path, monkeypatch):
        dest = tmp_path / "mes.zip"
        dest.write_bytes(b"anterior")

        assert self._descargar(dest, _Respuesta(b"12345", b"67890"), monkeypatch) == dest

        assert {f.name: f.read_bytes() for f in tmp_path.iterdir()} == {"mes.zip": b"1234567890"}
