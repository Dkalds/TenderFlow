"""Capas de resiliencia para llamadas de red del scraper.

- ``http_retry``: decorador tenacity con backoff exponencial + jitter, que
  reintenta solo en errores transitorios (timeouts, 5xx, 429, conn errors).
- ``placsp_breaker``: circuit breaker que se abre tras 5 fallos consecutivos,
  evitando saturar la plataforma cuando está caída. ``ted_breaker`` y
  ``pscp_breaker`` son sus gemelos para los documentos de esas plataformas;
  ``breaker_para_url`` elige el que toca.

El breaker ignora ``ValueError`` (validación de tamaño o URL) porque no son
fallos del servidor — un payload malicioso no debería abrir el circuito. Y, por
lo mismo, ``RecursoNoServidoError``: la respuesta con la que una plataforma
dice que no sirve un recurso concreto; y ``PlazoAgotadoError``, que es el plazo
de quien descarga.
"""

from __future__ import annotations

import contextlib
import logging
import re
import time
from collections.abc import Callable, Mapping
from urllib.parse import urlparse

import pybreaker
import requests
from tenacity import (
    before_sleep_log,
    retry,
    retry_if_exception,
    stop_after_attempt,
    wait_exponential_jitter,
)

from config import settings
from observability.logging import get_logger

log = get_logger(__name__)

# tenacity's before_sleep_log requires a stdlib logger
_stdlib_log = logging.getLogger(__name__)


class RecursoNoServidoError(requests.HTTPError):
    """El servidor contestó, y lo que dijo habla del recurso pedido, no de él.

    Lo lanza quien sabe reconocer esa respuesta en su plataforma (hoy,
    ``scraper.document_fetcher`` con el 500 del servlet de PLACSP). Ni se
    reintenta ni cuenta para el circuito: pedir otra vez lo mismo da lo mismo, y
    una plataforma que contesta en 0,2 s no está caída.

    Es un ``HTTPError`` para que quien ya trata los fallos HTTP de una descarga
    la reciba sin saber de ella; por eso :func:`_is_transient` la mira antes
    que al resto, que por su 500 la tomaría por transitoria.
    """


class PlazoAgotadoError(Exception):
    """Se acabó el plazo de quien pidió la descarga, con el cuerpo a medias.

    Ni se reintenta ni cuenta para el circuito: el plazo es del step que
    descarga, no un fallo del servidor.
    """


def _is_transient(exc: BaseException) -> bool:
    """Reintenta solo en errores transitorios de red y 5xx/429."""
    if isinstance(exc, RecursoNoServidoError):
        return False
    if isinstance(exc, requests.ConnectionError | requests.Timeout):
        return True
    if isinstance(exc, requests.HTTPError):
        codigo = status_de(exc)
        if codigo is None:
            # Sin ``response`` y sin código en el mensaje no hay con qué decidir.
            return True
        # Un 4xx o una redirección dan lo mismo al cuarto intento que al
        # primero; 408 y 429 son los dos 4xx que piden justamente esperar.
        return bool(500 <= codigo < 600 or codigo in (408, 429))
    return False


def status_de(exc: requests.HTTPError) -> int | None:
    """Código HTTP de un ``HTTPError``, venga de donde venga.

    ``PinnedHttpsResponse.raise_for_status`` (shared/outbound_http.py) construye
    el error **sin** ``response=``, así que ``exc.response`` es ``None`` en toda
    la ruta de descarga de documentos y leer ``exc.response.status_code`` a
    secas no detecta nada: ni la causa de un 500 al etiquetarlo, ni que un 404
    no merece reintento. Se cae entonces al texto del mensaje, cuyo formato fija
    esa misma función; ``test_resilience`` y ``test_document_fetcher`` ejercitan
    el ``raise_for_status`` real para que un cambio de redacción rompa los tests
    en vez de dejar la clasificación muda.
    """
    respuesta = getattr(exc, "response", None)
    codigo = getattr(respuesta, "status_code", None)
    if isinstance(codigo, int):
        return codigo
    match = re.search(r"\b(\d{3})\b", str(exc))
    return int(match.group(1)) if match else None


http_retry = retry(
    stop=stop_after_attempt(4),
    wait=wait_exponential_jitter(multiplier=2, max=30, jitter=2),
    retry=retry_if_exception(_is_transient),
    before_sleep=before_sleep_log(_stdlib_log, logging.WARNING),
    reraise=True,
)


@http_retry
def pedir_con_reintentos(enviar: Callable[[], requests.Response]) -> requests.Response:
    """Lanza la petición de *enviar* con los reintentos de ``http_retry``.

    Para los conectores que piden con su propia sesión (TED, RSS regionales,
    TACRC): un timeout o un 5xx suelto ya no tumba la pasada. *enviar* se
    vuelve a llamar en cada intento, así que tiene que ser repetible —una
    página concreta, no «la siguiente»—. Sin circuito, como
    ``scraper.connectors.pscp._pedir_pagina``: la pasada termina en la primera
    petición que agota sus intentos, así que un circuito propio nunca llegaría
    a abrirse; y ``ted_breaker``/``tacrc_breaker`` son los de la descarga de
    documentos, que un índice caído no debe parar.
    """
    try:
        resp = enviar()
    except requests.exceptions.ChunkedEncodingError as exc:
        # Cuerpo cortado a medias: ``requests`` no lo da como ``ConnectionError``,
        # que es lo que ``http_retry`` reintenta (igual que en ``pscp``).
        raise requests.ConnectionError(str(exc)) from exc
    try:
        resp.raise_for_status()
    except Exception:
        cerrar = getattr(resp, "close", None)
        if callable(cerrar):
            cerrar()
        raise
    return resp


def _tiene_streaming(resp: object) -> bool:
    """True si *resp* ofrece ``iter_content`` real (o mock configurado)."""
    if isinstance(resp, requests.Response):
        return True
    # MagicMock genera atributos al vuelo: si un test solo fijó `.content`
    # sin configurar `.iter_content`, caer al fallback evita devolver b"".
    if hasattr(resp, "_mock_children"):
        children = getattr(resp, "_mock_children", {})
        return "iter_content" in vars(resp) or (
            isinstance(children, Mapping) and "iter_content" in children
        )
    return callable(getattr(resp, "iter_content", None))


def leer_cuerpo_acotado(
    resp: requests.Response,
    *,
    max_bytes: int,
    descripcion: str,
    chunk_size: int = 65_536,
    limite: float | None = None,
) -> bytes:
    """Lee el cuerpo de *resp* en streaming abortando al superar *max_bytes*.

    Comprueba ``Content-Length`` antes de leer y corta el stream en cuanto el
    acumulado excede el límite, evitando cargar respuestas enormes en RAM.
    Mantiene fallback a ``resp.content`` para dobles simples de tests sin
    ``iter_content``.

    *limite* es un instante de ``time.monotonic()``: pasado, lanza
    :class:`PlazoAgotadoError`. El ``timeout`` de ``requests`` no lo cubre,
    porque es por lectura de socket y un cuerpo que gotea no lo agota nunca.
    """
    try:
        headers: object = getattr(resp, "headers", None)
        if isinstance(headers, Mapping):
            raw_cl = headers.get("Content-Length") or headers.get("content-length")
            if raw_cl is not None:
                try:
                    declared = int(str(raw_cl).strip())
                except ValueError:
                    declared = None
                if declared is not None and declared > max_bytes:
                    raise ValueError(
                        f"{descripcion} supera el límite seguro de {max_bytes:,} bytes "
                        f"(Content-Length: {declared:,})."
                    )

        if _tiene_streaming(resp):
            buf = bytearray()
            for chunk in resp.iter_content(chunk_size=chunk_size):
                if limite is not None and time.monotonic() >= limite:
                    raise PlazoAgotadoError(
                        f"{descripcion}: plazo agotado con {len(buf):,} bytes leídos."
                    )
                if not chunk:
                    continue
                buf.extend(chunk)
                if len(buf) > max_bytes:
                    raise ValueError(
                        f"{descripcion} supera el límite seguro de {max_bytes:,} bytes "
                        f"(abortado tras {len(buf):,} bytes)."
                    )
            return bytes(buf)

        content = resp.content
        if len(content) > max_bytes:
            raise ValueError(
                f"{descripcion} supera el límite seguro de {max_bytes:,} bytes "
                f"({len(content):,} bytes)."
            )
        return content
    finally:
        cerrar = getattr(resp, "close", None)
        if callable(cerrar):
            cerrar()


class _AdaptiveBackoffListener(pybreaker.CircuitBreakerListener):
    """Ajusta ``reset_timeout`` con backoff exponencial entre aperturas consecutivas.

    Cada vez que el circuito se abre, el timeout se dobla respecto al anterior
    (hasta ``max_timeout``). Al cerrarse exitosamente, se resetea al ``base_timeout``.
    Sustituye a ``_BreakerLogger`` — también registra los cambios de estado.
    """

    def __init__(self, base_timeout: int, max_timeout: int) -> None:
        self._base_timeout = base_timeout
        self._max_timeout = max_timeout
        self._consecutive_opens = 0

    def state_change(
        self,
        cb: pybreaker.CircuitBreaker,
        old_state: object,
        new_state: object,
    ) -> None:
        new_name = str(getattr(new_state, "name", new_state))
        old_name = str(getattr(old_state, "name", old_state))

        # D1: exportar estado a Prometheus (0=closed, 1=half-open, 2=open)
        try:
            from observability.runtime_metrics import (
                scraper_circuit_state,
                scraper_circuit_transitions_total,
            )

            mapping = {"closed": 0, "half-open": 1, "open": 2}
            scraper_circuit_state.labels(source=cb.name).set(mapping.get(new_name, 0))
            scraper_circuit_transitions_total.labels(from_state=old_name, to_state=new_name).inc()
        except Exception:
            log.debug("breaker_metrics_export_failed", breaker=cb.name, exc_info=True)

        if new_name == "open":
            self._consecutive_opens += 1
            new_timeout = min(
                self._base_timeout * (2 ** (self._consecutive_opens - 1)),
                self._max_timeout,
            )
            cb.reset_timeout = new_timeout
            log.warning(
                "placsp_breaker_state_change",
                breaker=cb.name,
                old_state=old_name,
                new_state=new_name,
                fail_counter=cb.fail_counter,
                consecutive_opens=self._consecutive_opens,
                next_reset_timeout_s=new_timeout,
            )
        elif new_name == "closed":
            self._consecutive_opens = 0
            cb.reset_timeout = self._base_timeout
            log.info(
                "placsp_breaker_state_change",
                breaker=cb.name,
                old_state=old_name,
                new_state=new_name,
                fail_counter=cb.fail_counter,
                reset_timeout_s=self._base_timeout,
            )
        else:
            log.info(
                "placsp_breaker_state_change",
                breaker=cb.name,
                old_state=old_name,
                new_state=new_name,
                fail_counter=cb.fail_counter,
            )


def _nuevo_breaker(nombre: str) -> pybreaker.CircuitBreaker:
    return pybreaker.CircuitBreaker(
        fail_max=5,
        reset_timeout=settings.BREAKER_BASE_TIMEOUT,
        exclude=[ValueError, RecursoNoServidoError, PlazoAgotadoError],
        listeners=[
            _AdaptiveBackoffListener(
                base_timeout=settings.BREAKER_BASE_TIMEOUT,
                max_timeout=settings.BREAKER_MAX_TIMEOUT,
            )
        ],
        name=nombre,
    )


placsp_breaker = _nuevo_breaker("placsp")
#: Los documentos que PLACSP enlaza por su gestor de contenidos (``/wps/wcm/``).
#: Su cortafuegos los rechaza todos desde el 2026-11-02 mientras sirve los demás:
#: con el circuito compartido, cinco seguidos paraban la descarga de PLACSP.
placsp_wcm_breaker = _nuevo_breaker("placsp_wcm")

#: Un circuito por plataforma de la que se descargan documentos. Con uno solo,
#: cinco fallos seguidos de TED o de la plataforma catalana abrían el de PLACSP
#: y paraban también la descarga de sus pliegos, que es el grueso del lote.
ted_breaker = _nuevo_breaker("ted")
pscp_breaker = _nuevo_breaker("pscp")
#: PDFs de resoluciones del TACRC (2026-10). Mismo motivo: sin el suyo, cinco
#: fallos de hacienda.gob.es abrían el de PLACSP.
tacrc_breaker = _nuevo_breaker("tacrc")
#: Pliegos de las plataformas autonómicas agregadas en PLACSP (Euskadi y Madrid
#: desde el 2026-11-04, Andalucía desde el 2026-11-09). Mismo motivo.
euskadi_breaker = _nuevo_breaker("euskadi")
madrid_breaker = _nuevo_breaker("madrid")
andalucia_breaker = _nuevo_breaker("andalucia")
#: Pliegos del portal de Navarra, que lee la pasada de TED (2026-11-19). Mismo motivo.
navarra_breaker = _nuevo_breaker("navarra")

_BREAKERS_POR_HOST: tuple[tuple[str, pybreaker.CircuitBreaker], ...] = (
    ("ted.europa.eu", ted_breaker),
    ("contractaciopublica.cat", pscp_breaker),
    ("hacienda.gob.es", tacrc_breaker),
    ("contratacion.euskadi.eus", euskadi_breaker),
    ("contratos-publicos.comunidad.madrid", madrid_breaker),
    ("juntadeandalucia.es", andalucia_breaker),
    ("hacienda.navarra.es", navarra_breaker),
)


def _relanzar(exc: Exception) -> None:
    raise exc


def llamar_con_circuito[**P, T](
    breaker: pybreaker.CircuitBreaker, func: Callable[P, T], *args: P.args, **kwargs: P.kwargs
) -> T:
    """Como ``breaker.call``, pero sin poner en fila a los demás hilos.

    ``pybreaker`` tiene su cerrojo cogido mientras dura la llamada, así que dos
    descargas de la misma plataforma no se solapaban nunca. Con el circuito
    cerrado, ``func`` corre fuera y solo su resultado pasa por él. Abierto o a
    medias sí va dentro: de esa llamada de prueba tiene que haber una.
    """
    if breaker.current_state != pybreaker.STATE_CLOSED:
        return breaker.call(func, *args, **kwargs)
    try:
        resultado = func(*args, **kwargs)
    except Exception as exc:
        breaker.call(_relanzar, exc)
        raise
    # Si otro hilo lo abrió entretanto, esta descarga sigue valiendo.
    with contextlib.suppress(pybreaker.CircuitBreakerError):
        breaker.call(lambda: None)
    return resultado


def breaker_para_url(url: str) -> pybreaker.CircuitBreaker:
    """El circuito de la plataforma que sirve *url* (ver ``placsp_wcm_breaker``)."""
    partes = urlparse(url)
    breaker = breaker_para_host(partes.hostname)
    if breaker is placsp_breaker and partes.path.startswith("/wps/wcm/"):
        return placsp_wcm_breaker
    return breaker


def breaker_para_host(host: str | None) -> pybreaker.CircuitBreaker:
    """El circuito de la plataforma que sirve *host*; PLACSP para el resto.

    PLACSP es el defecto porque es lo que era el único circuito hasta ahora: un
    host que no esté en la tabla se comporta exactamente como antes.
    """
    host_l = (host or "").lower()
    for dominio, breaker in _BREAKERS_POR_HOST:
        if host_l == dominio or host_l.endswith("." + dominio):
            return breaker
    return placsp_breaker
