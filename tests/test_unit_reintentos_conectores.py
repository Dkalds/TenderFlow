"""TED y los RSS regionales reintentan un fallo HTTP transitorio.

Sin red: sesiones de mentira, y las esperas de tenacity anuladas.
"""

from __future__ import annotations

from io import BytesIO
from unittest.mock import Mock

import pytest
import requests

from scraper.connectors.galicia import GaliciaRssConnector
from scraper.connectors.ted import TedConnector
from scraper.resilience import pedir_con_reintentos


def _respuesta(estado: int, contenido: bytes = b"") -> requests.Response:
    respuesta = requests.Response()
    respuesta.status_code = estado
    respuesta.raw = BytesIO(contenido)
    return respuesta


def _sesion(*respuestas: requests.Response | Exception) -> Mock:
    """Las da en orden, sea ``get`` o ``post``; una excepción se lanza."""
    pedir = Mock(side_effect=respuestas)
    return Mock(get=pedir, post=pedir)


@pytest.fixture(autouse=True)
def _sin_esperas(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(pedir_con_reintentos.retry, "sleep", lambda _s: None)  # type: ignore[attr-defined]


def test_ted_reintenta_un_503_de_la_api() -> None:
    sesion = _sesion(_respuesta(503), _respuesta(200, b'{"notices": [], "totalNoticeCount": 0}'))

    assert list(TedConnector(session=sesion).fetch(None)) == []
    assert sesion.post.call_count == 2


@pytest.mark.parametrize(
    "fallo",
    [requests.Timeout("lento"), requests.exceptions.ChunkedEncodingError("cortado")],
    ids=["timeout", "corte_a_medias"],
)
def test_rss_regional_reintenta_un_fallo_de_red(fallo: Exception) -> None:
    rss = b'<?xml version="1.0"?><rss version="2.0"><channel></channel></rss>'
    sesion = _sesion(fallo, _respuesta(200, rss))

    assert list(GaliciaRssConnector(session=sesion).fetch(None)) == []
    assert sesion.get.call_count == 2


def test_un_404_no_se_reintenta() -> None:
    sesion = _sesion(_respuesta(404), _respuesta(200))

    with pytest.raises(requests.HTTPError):
        pedir_con_reintentos(sesion.get)
    assert sesion.get.call_count == 1
