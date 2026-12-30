"""Tests para scraper.resilience: retries y circuit breaker."""

from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from types import SimpleNamespace

import pybreaker
import pytest
import requests

from config import settings
from scraper.resilience import (
    RecursoNoServidoError,
    _AdaptiveBackoffListener,
    _is_transient,
    _nuevo_breaker,
    http_retry,
    llamar_con_circuito,
    placsp_breaker,
    status_de,
)
from shared.outbound_http import PinnedHttpsResponse


@pytest.fixture(autouse=True)
def _backoff_sin_espera_real(monkeypatch: pytest.MonkeyPatch) -> None:
    """tenacity dormía el backoff real (2+4+8 s más jitter) en cada test que agota los intentos."""
    monkeypatch.setattr("tenacity.nap.time.sleep", lambda _segundos: None)


def _http_error(status_code: int, mensaje: str = "") -> requests.HTTPError:
    respuesta = requests.Response()
    respuesta.status_code = status_code
    return requests.HTTPError(mensaje, response=respuesta)


def _http_error_del_transporte_fijado(status_code: int) -> requests.HTTPError:
    """El ``HTTPError`` que da el ``raise_for_status`` real del transporte fijado.

    ``PinnedHttpsResponse`` lo construye sin ``response=``: el estado solo va en
    el mensaje. Se usa el método de verdad para que un cambio en su redacción
    rompa estos tests en vez de devolver la clasificación a «reintento».
    """
    respuesta = PinnedHttpsResponse.__new__(PinnedHttpsResponse)
    respuesta.status_code = status_code
    with pytest.raises(requests.HTTPError) as fallo:
        respuesta.raise_for_status()
    assert fallo.value.response is None
    return fallo.value


@pytest.mark.parametrize(
    ("exc", "transitorio"),
    [
        (requests.ConnectionError("network down"), True),
        (requests.Timeout("slow"), True),
        (_http_error(503), True),
        (_http_error(429), True),
        (_http_error(404), False),
        (ValueError("payload too big"), False),
        # Sin ``response`` y sin código en el mensaje no hay con qué decidir.
        (requests.HTTPError("el servidor contestó algo ilegible"), True),
        # El 500 con el que PLACSP contesta por un documento concreto: se pedía
        # cuatro veces, y ninguno de los 417 reintentos dio otro resultado.
        (RecursoNoServidoError("Pinned HTTPS response status 500"), False),
    ],
    ids=repr,
)
def test_que_errores_son_transitorios(exc: Exception, transitorio: bool) -> None:
    assert _is_transient(exc) is transitorio


@pytest.mark.parametrize(
    ("status", "transitorio"),
    [
        # Dan lo mismo al cuarto intento que al primero; tomarlos por
        # transitorios costaba ~19 s de espera por documento.
        *((status, False) for status in (301, 302, 400, 401, 403, 404, 410)),
        *((status, True) for status in (408, 429, 500, 502, 503, 504)),
    ],
)
def test_que_estados_del_transporte_fijado_se_reintentan(status: int, transitorio: bool) -> None:
    assert _is_transient(_http_error_del_transporte_fijado(status)) is transitorio


def test_status_de_prefiere_la_respuesta_y_cae_al_mensaje():
    assert status_de(_http_error(404, "503 Server Error")) == 404
    assert status_de(_http_error_del_transporte_fijado(410)) == 410
    assert status_de(requests.HTTPError("sin código")) is None


@pytest.mark.parametrize(
    ("exc", "intentos"),
    [
        (requests.ConnectionError("down"), 4),
        (ValueError("not transient"), 1),
        (_http_error_del_transporte_fijado(404), 1),
    ],
    ids=["red", "no_transitorio", "404_del_transporte_fijado"],
)
def test_http_retry_relanza_el_error_tras_sus_intentos(exc: Exception, intentos: int) -> None:
    llamadas = []

    @http_retry
    def _pedir():
        llamadas.append(1)
        raise exc

    with pytest.raises(type(exc)):
        _pedir()
    assert len(llamadas) == intentos


def test_recurso_no_servido_no_cuenta_para_el_circuito():
    """El servidor contestó: lo roto es el recurso pedido, no la plataforma."""
    assert issubclass(RecursoNoServidoError, requests.HTTPError)
    circuito = _nuevo_breaker("test_recurso_no_servido")

    @circuito
    def pedir() -> None:
        raise RecursoNoServidoError("Pinned HTTPS response status 500")

    for _ in range(circuito.fail_max + 1):
        with pytest.raises(RecursoNoServidoError):
            pedir()

    assert circuito.current_state == "closed"
    assert circuito.fail_counter == 0


class TestLlamarConCircuito:
    """``breaker.call`` tiene su cerrojo cogido toda la descarga; esto no."""

    def test_dos_hilos_descargan_a_la_vez(self):
        circuito = pybreaker.CircuitBreaker(fail_max=2)
        juntos = threading.Barrier(2, timeout=5)
        with ThreadPoolExecutor(2) as pool:
            tareas = [pool.submit(llamar_con_circuito, circuito, juntos.wait) for _ in range(2)]
            assert sorted(t.result() for t in tareas) == [0, 1]

    def test_los_fallos_lo_abren_y_abierto_no_llama(self):
        circuito = pybreaker.CircuitBreaker(fail_max=2, reset_timeout=60)
        llamadas = []

        def _falla():
            llamadas.append(1)
            raise requests.ConnectionError("caido")

        with pytest.raises(requests.ConnectionError):
            llamar_con_circuito(circuito, _falla)
        # Como en ``call``, el fallo que lo abre ya sale como circuito abierto.
        with pytest.raises(pybreaker.CircuitBreakerError):
            llamar_con_circuito(circuito, _falla)
        with pytest.raises(pybreaker.CircuitBreakerError):
            llamar_con_circuito(circuito, _falla)
        assert len(llamadas) == 2

    def test_un_exito_pone_a_cero_los_fallos(self):
        circuito = pybreaker.CircuitBreaker(fail_max=3)
        with pytest.raises(ZeroDivisionError):
            llamar_con_circuito(circuito, lambda: 1 // 0)
        assert circuito.fail_counter == 1
        assert llamar_con_circuito(circuito, lambda: "ok") == "ok"
        assert circuito.fail_counter == 0

    def test_lo_descargado_vale_aunque_otro_hilo_lo_abra_entretanto(self):
        circuito = pybreaker.CircuitBreaker(fail_max=1, reset_timeout=60)

        def _descarga():
            circuito.open()
            return b"pliego"

        assert llamar_con_circuito(circuito, _descarga) == b"pliego"
        assert circuito.current_state == pybreaker.STATE_OPEN


def test_el_circuito_de_placsp_sale_de_settings():
    assert (placsp_breaker.name, placsp_breaker.fail_max) == ("placsp", 5)
    assert placsp_breaker.reset_timeout == settings.BREAKER_BASE_TIMEOUT


def test_el_plazo_se_dobla_en_cada_apertura_hasta_el_tope_y_vuelve_al_cerrar():
    """Sin tope, la fuente quedaría horas sin reintentar."""
    listener = _AdaptiveBackoffListener(base_timeout=60, max_timeout=480)
    circuito = pybreaker.CircuitBreaker(reset_timeout=60, listeners=[listener])

    for antes, despues, plazo in (
        ("closed", "open", 60),
        ("half-open", "open", 120),
        ("half-open", "open", 240),
        ("half-open", "open", 480),
        ("half-open", "open", 480),
        ("half-open", "closed", 60),
        # Y la apertura siguiente vuelve a empezar por la base.
        ("closed", "open", 60),
    ):
        listener.state_change(circuito, SimpleNamespace(name=antes), SimpleNamespace(name=despues))
        assert circuito.reset_timeout == plazo, (antes, despues)
