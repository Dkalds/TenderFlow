"""La descarga de un pliego y lo que ``fetch_and_extract`` deja escrito en su fila.

El transporte es el de verdad (``pinned_https_request``) con la red sustituida
justo debajo (fixture ``red``): el estado, el mensaje y el ``raise_for_status``
son los de producción. El circuito es propio, para no ensuciar el compartido, y
tenacity no duerme (fixture ``circuito``).
"""

from __future__ import annotations

import hashlib
from collections.abc import Callable
from typing import Any
from unittest.mock import patch

import pybreaker
import pytest
import requests
import urllib3
from urllib3.exceptions import (
    ConnectTimeoutError,
    NewConnectionError,
    ProtocolError,
    ReadTimeoutError,
    SSLError,
)

from db.repositories.documentos import (
    RECHAZO_DEL_CORTAFUEGOS,
    DocumentosRepository,
    _fallo_achacable_a_la_fuente,
)
from scraper import document_fetcher
from scraper.document_fetcher import DocumentFetchError, _download_bytes, fetch_and_extract
from scraper.resilience import RecursoNoServidoError, _nuevo_breaker, status_de
from shared import outbound_http
from shared.object_store import ObjectStoreError
from shared.ssrf import PinnedHttpsTarget
from tests.documentos_comun import FRASE, binario, descarga, sembrar_documento, texto_de

_URI = "https://example.org/pliegos/pcap.pdf"
_URI_SERVLET = (
    "https://contrataciondelestado.es/FileSystem/servlet/GetDocumentByIdServlet"
    "?cifrado=QUC1GjXXSiLkydRHJBmbpw%3D%3D&DocumentIdParam=UR4k/CIhvDBfNUQ5HFSORz"
)
_PDF = b"%PDF-1.6 " + b"x" * 20_000


class _Respuesta:
    """La respuesta de urllib3 sin precargar; con ``corte``, el cuerpo se queda a medias."""

    def __init__(
        self,
        status: int,
        cuerpo: bytes = b"",
        content_type: str = "text/html",
        corte: Exception | None = None,
        **cabeceras: str,
    ) -> None:
        self.status = status
        self.headers = {
            "Content-Type": content_type,
            **{nombre.replace("_", "-"): valor for nombre, valor in cabeceras.items()},
        }
        self._cuerpo = cuerpo
        self._corte = corte

    def stream(self, amt: int, decode_content: bool = True):
        for inicio in range(0, len(self._cuerpo), amt):
            yield self._cuerpo[inicio : inicio + amt]
            if self._corte:
                raise self._corte

    def release_conn(self) -> None:
        pass


# Lo que PLACSP contesta cuando no sirve UN documento (medido: 500 en 0,15 s).
_NO_SERVIDO = _Respuesta(
    500, b"Error 500: java.lang.NullPointerException\n", "text/html;charset=ISO-8859-1"
)
_OTRO_500 = _Respuesta(500, b"<html>Service Unavailable</html>")
# El cortafuegos de PLACSP contesta esto con un 200 en lugar del pliego.
_CORTAFUEGOS = _Respuesta(
    200,
    b"<html><head><title>Request Rejected</title></head><body>The requested URL was "
    b"rejected. Please consult with your administrator.<br><br>Your support ID is: "
    b"<12205169783260119849><br><br><a href='javascript:history.back();'>[Go Back]"
    b"</body></html>",
)
_RETO_WAF_DE_TED = _Respuesta(202, x_amzn_waf_action="challenge")
_SERVIDO = _Respuesta(200, _PDF, "application/pdf")
_CONEXION_RECHAZADA = NewConnectionError(None, "Failed to establish a new connection")
_CUERPO_CORTADO = ProtocolError(
    "Connection broken: IncompleteRead(8192 bytes read, 11817 more expected)"
)

Red = Callable[..., list[urllib3.Timeout]]


@pytest.fixture
def circuito(monkeypatch: pytest.MonkeyPatch) -> pybreaker.CircuitBreaker:
    propio = _nuevo_breaker("placsp-test")
    monkeypatch.setattr(document_fetcher, "breaker_para_url", lambda _url: propio)
    monkeypatch.setattr(
        document_fetcher._download_bytes_con_reintentos.retry, "sleep", lambda _s: None
    )
    return propio


@pytest.fixture
def red(monkeypatch: pytest.MonkeyPatch) -> Red:
    """Programa lo que urllib3 va dando petición a petición; el último resultado se repite.

    Las excepciones se lanzan. Devuelve la lista de peticiones hechas (sus tiempos).
    """
    monkeypatch.setattr(
        outbound_http,
        "resolve_pinned_https_target",
        lambda _url, **_k: PinnedHttpsTarget(
            hostname="example.org", address="192.0.2.1", port=443, request_uri="/pliegos/pcap.pdf"
        ),
    )

    def programar(*resultados: Any) -> list[urllib3.Timeout]:
        pendientes = list(resultados)
        peticiones: list[urllib3.Timeout] = []

        def urlopen(pool: Any, *_args: Any, **_kwargs: Any) -> Any:
            peticiones.append(pool.timeout)
            resultado = pendientes.pop(0) if len(pendientes) > 1 else pendientes[0]
            if isinstance(resultado, Exception):
                raise resultado
            return resultado

        monkeypatch.setattr(urllib3.HTTPSConnectionPool, "urlopen", urlopen)
        return peticiones

    return programar


# ── Extracción ──────────────────────────────────────────────────────────────


def test_sin_content_type_se_asume_pdf():
    """Algunos servidores no lo envían."""
    assert FRASE in texto_de(binario("pliego_con_texto.pdf"), None)


@pytest.mark.parametrize(
    ("contenido", "content_type", "mensaje"),
    [
        (b"son bytes cualquiera", "application/pdf", "corrupto o ilegible"),
        (b"", "application/pdf", "corrupto o ilegible"),
        (b"   ", "text/plain", "vac"),
        (b"<html></html>", "text/html", "no soportado"),
    ],
)
def test_lo_que_no_se_puede_leer_da_el_error_del_dominio(contenido, content_type, mensaje):
    with pytest.raises(DocumentFetchError, match=mensaje):
        texto_de(contenido, content_type)


# ── Guardas de descarga ─────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("uri", "mensaje"),
    [
        ("http://127.0.0.1:9999/pliego.pdf", "Esquema"),
        ("https://127.0.0.1/pliego.pdf", "no global"),
        ("https://10.0.0.1.nip.io/pliego.pdf", "rebinding"),
    ],
)
def test_una_direccion_privada_se_rechaza_antes_de_pedir_nada(uri, mensaje):
    with pytest.raises(ValueError, match=mensaje):
        _download_bytes(uri)


@pytest.mark.parametrize(
    ("respuesta", "mensaje"),
    [
        (_Respuesta(200, b"", "application/pdf", Content_Length="999999"), "Content-Length"),
        # La cabecera puede mentir o faltar: el contador del cuerpo es la guarda real.
        (_Respuesta(200, b"x" * 200, "application/pdf"), "Descarga abortada"),
    ],
    ids=["declarado", "real"],
)
def test_un_documento_demasiado_grande_se_corta(circuito, red, monkeypatch, respuesta, mensaje):
    monkeypatch.setattr(document_fetcher.settings, "MAX_DOCUMENT_SIZE_BYTES", 100)
    red(respuesta)
    with pytest.raises(ValueError, match=mensaje):
        _download_bytes(_URI)


# ── Reintentos y circuito ───────────────────────────────────────────────────


def test_abrir_la_conexion_espera_menos_que_cada_lectura(circuito, red):
    """Un servidor que no contesta al abrir no gasta los 30 s de una lectura en cada intento."""
    peticiones = red(_SERVIDO)
    _download_bytes(_URI)
    (tiempos,) = peticiones
    assert tiempos.connect_timeout == 10.0 < tiempos.read_timeout


class TestServletNoSirveElDocumento:
    """El 500 de UN documento no es una caída de PLACSP: cinco seguidos abrían su
    circuito y el resto del lote nocturno se saltaba sin intentarse."""

    def test_no_se_reintenta_y_conserva_el_estado(self, circuito, red):
        peticiones = red(_NO_SERVIDO)

        with pytest.raises(RecursoNoServidoError, match="NullPointerException") as fallo:
            _download_bytes(_URI_SERVLET)

        assert len(peticiones) == 1
        assert status_de(fallo.value) == 500

    def test_cinco_seguidos_no_abren_el_circuito_y_el_lote_sigue(self, circuito, red):
        red(*[_NO_SERVIDO] * (circuito.fail_max + 1), _SERVIDO)

        for _ in range(circuito.fail_max + 1):
            with pytest.raises(RecursoNoServidoError):
                _download_bytes(_URI_SERVLET)

        assert circuito.current_state == "closed"
        assert _download_bytes(_URI_SERVLET) == (_PDF, "application/pdf")

    @pytest.mark.parametrize(
        ("respuesta", "uri"),
        [(_OTRO_500, _URI_SERVLET), (_NO_SERVIDO, _URI)],
        ids=["sin-la-firma", "fuera-del-servlet"],
    )
    def test_otro_500_sigue_siendo_de_la_plataforma(self, circuito, red, respuesta, uri):
        peticiones = red(respuesta)

        with pytest.raises(requests.HTTPError) as fallo:
            _download_bytes(uri)

        assert not isinstance(fallo.value, RecursoNoServidoError)
        assert len(peticiones) == 4
        assert circuito.fail_counter == 1


@pytest.mark.parametrize("respuesta", [_CORTAFUEGOS, _RETO_WAF_DE_TED], ids=["placsp", "ted"])
def test_el_rechazo_del_cortafuegos_es_un_fallo_de_la_fuente_y_no_un_documento(
    circuito, red, respuesta
):
    """No se reintenta en el acto (daría lo mismo), pero cuenta para el circuito: si lo
    rechaza todo, el resto del lote se queda ``pending`` en vez de gastarse."""
    peticiones = red(respuesta)

    with pytest.raises(requests.HTTPError, match=RECHAZO_DEL_CORTAFUEGOS) as fallo:
        _download_bytes(_URI_SERVLET)

    # El prefijo es el que ``fetch_and_extract`` pone a todo fallo de descarga.
    assert _fallo_achacable_a_la_fuente(f"descarga fallida: {fallo.value}")
    assert len(peticiones) == 1
    assert circuito.fail_counter == 1


def test_un_html_cualquiera_sigue_siendo_el_documento(circuito, red):
    cuerpo = b"<html><body>Pliego de prescripciones</body></html>"
    red(_Respuesta(200, cuerpo))
    assert _download_bytes(_URI_SERVLET) == (cuerpo, "text/html")


class TestFalloDeRed:
    """urllib3 no habla el idioma de ``http_retry``: sin traducirlo no se reintentaba."""

    @pytest.mark.parametrize(
        "primero",
        [_CONEXION_RECHAZADA, _Respuesta(200, _PDF, "application/pdf", corte=_CUERPO_CORTADO)],
        ids=["al-conectar", "a-mitad-de-cuerpo"],
    )
    def test_se_reintenta_y_la_descarga_sale_entera(self, circuito, red, primero):
        peticiones = red(primero, _SERVIDO)

        assert _download_bytes(_URI) == (_PDF, "application/pdf")
        assert len(peticiones) == 2
        assert circuito.fail_counter == 0

    @pytest.mark.parametrize(
        ("causa", "a_mitad"),
        [
            pytest.param(_CONEXION_RECHAZADA, False, id="conexion-rechazada"),
            pytest.param(
                ProtocolError("Connection aborted.", ConnectionResetError(104, "reset by peer")),
                False,
                id="conexion-cortada",
            ),
            pytest.param(SSLError("EOF occurred in violation of protocol"), False, id="tls"),
            pytest.param(ConnectTimeoutError(None, "timed out."), False, id="timeout-al-conectar"),
            pytest.param(
                ReadTimeoutError(None, "/pcap.pdf", "Read timed out."),
                False,
                id="timeout-esperando-respuesta",
            ),
            pytest.param(_CUERPO_CORTADO, True, id="cuerpo-incompleto"),
            pytest.param(
                ReadTimeoutError(None, "/pcap.pdf", "Read timed out."),
                True,
                id="timeout-a-mitad-de-cuerpo",
            ),
        ],
    )
    def test_agotados_los_intentos_queda_un_error_de_red_que_dice_cual(
        self, circuito, red, causa, a_mitad
    ):
        peticiones = red(
            _Respuesta(200, _PDF, "application/pdf", corte=causa) if a_mitad else causa
        )

        with pytest.raises(requests.ConnectionError) as fallo:
            _download_bytes(_URI)

        assert len(peticiones) == 4
        assert type(fallo.value) is requests.ConnectionError
        assert fallo.value.__cause__ is causa
        que = "response body" if a_mitad else "request"
        assert str(fallo.value) == f"Pinned HTTPS {que} failed ({type(causa).__name__})"
        # El circuito envuelve a los reintentos: una descarga, un fallo.
        assert circuito.fail_counter == 1

    def test_lo_que_no_viene_de_la_red_no_se_disfraza_de_red(self, circuito):
        ajeno = requests.RequestException("otra cosa")

        with (
            patch("scraper.document_fetcher.pinned_https_request", side_effect=ajeno) as transporte,
            pytest.raises(requests.RequestException) as fallo,
        ):
            _download_bytes(_URI)

        assert fallo.value is ajeno
        assert transporte.call_count == 1


@pytest.mark.parametrize(
    ("status", "intentos"),
    [(302, 1), (403, 1), (404, 1), (410, 1), (408, 4), (429, 4), (503, 4)],
)
def test_solo_se_repiten_los_estados_que_pueden_cambiar(circuito, red, status, intentos):
    peticiones = red(_Respuesta(status))
    with pytest.raises(requests.HTTPError, match=f"status {status}"):
        _download_bytes(_URI)
    assert len(peticiones) == intentos


def test_un_404_sigue_contando_para_el_circuito(circuito, red):
    """A propósito: el día que una plataforma conteste 404 a todo, sacarlo del circuito
    mandaría su lote entero a ``error`` en vez de dejarlo ``pending``."""
    red(_Respuesta(404))
    for _ in range(circuito.fail_max - 1):
        with pytest.raises(requests.HTTPError):
            _download_bytes(_URI)
    with pytest.raises(pybreaker.CircuitBreakerError):
        _download_bytes(_URI)
    assert circuito.current_state == "open"


# ── Lo que queda en la fila ─────────────────────────────────────────────────


@pytest.fixture
def repo(tmp_db) -> DocumentosRepository:
    return DocumentosRepository()


def test_un_documento_leido_queda_extraido(repo):
    doc = sembrar_documento()
    with descarga(b"Anexo tecnico en texto plano", "text/plain"):
        assert fetch_and_extract(doc) == "extracted"

    fila = repo.get(doc["id"])
    assert (fila["status"], fila["texto"]) == ("extracted", "Anexo tecnico en texto plano")
    assert fila["sha256"] == hashlib.sha256(b"Anexo tecnico en texto plano").hexdigest()


def test_con_el_circuito_abierto_la_fila_sigue_en_la_cola(repo):
    """Es una condición del servidor: marcarla ``error`` la sacaría de la cola para siempre."""
    doc = sembrar_documento()
    with descarga(pybreaker.CircuitBreakerError("circuit breaker still open")):
        assert fetch_and_extract(doc) == "skipped"

    fila = repo.get(doc["id"])
    assert (fila["status"], fila["error_detail"]) == ("pending", None)


def test_revalidar_navarra_no_sobrescribe_el_binario_anterior() -> None:
    nuevo = binario("pliego_con_texto.pdf")
    sha = hashlib.sha256(nuevo).hexdigest()
    doc = {
        "id": 7,
        "uri": _URI,
        "source_hash": "navarra-a-1",
        "blob_key": "anterior",
        "sha256_previo": "viejo",
    }
    with (
        patch("db.repositories.documentos.DocumentosRepository") as clase,
        patch.object(document_fetcher, "_guardar_binario", return_value="otro") as guardar,
    ):
        repo = clase.return_value
        with descarga(nuevo):
            repo.comprobar_navarra.return_value = 8
            assert fetch_and_extract(doc) == "extracted"
            repo.comprobar_navarra.assert_called_once_with(7, "viejo", sha)
            assert guardar.call_args.args[0] == sha
            assert repo.mark_extracted.call_args.args[0] == 8

            repo.comprobar_navarra.return_value = 7
            assert fetch_and_extract({**doc, "sha256_previo": sha}) == "sin_cambios"
            guardar.assert_called_once()

        # Una caída del portal no dice nada del documento: ni se compara ni se marca.
        with descarga(TimeoutError()):
            assert fetch_and_extract(doc) == "skipped"
        assert repo.comprobar_navarra.call_count == 2
        repo.mark_error.assert_not_called()


def test_dos_expedientes_con_la_misma_resolucion_de_nombre_no_comparten_binario() -> None:
    """«Resolución.pdf» identifica el hueco, no los bytes: la clave es la del contenido."""
    contenido = binario("pliego_con_texto.pdf")
    doc = {
        "id": 7,
        "uri": _URI,
        "source_hash": "adjudicacion-Resolución.pdf#1",
        "blob_key": None,
    }
    with (
        patch("db.repositories.documentos.DocumentosRepository"),
        patch.object(document_fetcher, "_guardar_binario", return_value="clave") as guardar,
        descarga(contenido),
    ):
        assert fetch_and_extract(doc) == "extracted"
    assert guardar.call_args.args[0] == hashlib.sha256(contenido).hexdigest()


@pytest.mark.parametrize(
    ("respuesta", "uri", "causa", "de_la_fuente"),
    [
        (_NO_SERVIDO, _URI_SERVLET, "no sirve este documento", True),
        (_OTRO_500, _URI, "token caducado (500)", True),
        (_Respuesta(503), _URI, "status 503", True),
        (_Respuesta(404), _URI, "status 404", True),
        (
            ConnectTimeoutError(None, "Connection to 192.0.2.1 timed out."),
            _URI,
            "Pinned HTTPS request failed (ConnectTimeoutError)",
            True,
        ),
        (_Respuesta(200, b"x" * 200, "application/pdf"), _URI, "Descarga abortada", False),
    ],
    ids=["no-servido", "500", "503", "404", "red", "demasiado-grande"],
)
def test_un_fallo_de_descarga_deja_escrita_su_causa(
    repo, circuito, red, monkeypatch, respuesta, uri, causa, de_la_fuente
):
    """``revivir_descargas_fallidas`` reconoce por ese texto lo que falló la fuente:
    cambiar la redacción dejaría el reintento mudo."""
    monkeypatch.setattr(document_fetcher.settings, "MAX_DOCUMENT_SIZE_BYTES", 100)
    doc = sembrar_documento()
    red(respuesta)

    assert fetch_and_extract({**doc, "uri": uri}) == "error"

    fila = repo.get(doc["id"])
    detalle = fila["error_detail"]
    assert fila["status"] == "error"
    assert detalle.startswith("descarga fallida: ")
    assert causa in detalle
    assert ("token caducado" in detalle) is (respuesta is _OTRO_500)
    assert _fallo_achacable_a_la_fuente(detalle) is de_la_fuente


def test_con_el_almacen_caido_el_texto_se_extrae_igual(repo, monkeypatch):
    """Guardar el binario es best-effort: un corte del bucket no deja pliegos sin texto."""

    class _AlmacenCaido:
        enabled = True

        def put(self, *_args: Any, **_kwargs: Any) -> None:
            raise ObjectStoreError("bucket caído")

    monkeypatch.setattr(document_fetcher, "get_object_store", _AlmacenCaido)
    doc = sembrar_documento()

    with descarga(binario("pliego_con_texto.pdf")):
        assert fetch_and_extract(doc) == "extracted"

    fila = repo.get(doc["id"])
    assert (fila["status"], fila["blob_key"]) == ("extracted", None)
    assert FRASE in fila["texto"]


def test_un_documento_que_agota_su_plazo_no_se_elige_cada_noche(repo, monkeypatch):
    doc = sembrar_documento()
    monkeypatch.setattr(document_fetcher.settings, "ENV", "prod")
    monkeypatch.setattr(document_fetcher.settings, "DOCUMENT_EXTRACTION_TIMEOUT_SECONDS", 0.01)
    with descarga(binario("adjuntos.zip"), "application/zip"):
        assert fetch_and_extract(doc) == "error"

    assert "tiempo máximo" in repo.get(doc["id"])["error_detail"]
    assert repo.revivir_descargas_fallidas() == 0
    assert repo.list_pendientes() == []


@pytest.mark.parametrize(
    ("contenido", "content_type", "status", "detalle"),
    [
        (b"no es un pdf valido", "application/pdf", "error", "corrupto"),
        # Un formato sin parser es cobertura que falta, no un fallo.
        (b"<html>no es un pliego</html>", "text/html", "unsupported", "no soportado"),
        # Existe y se abre en el navegador, pero el OCR no lo lee.
        (binario("pliego_escaneado.pdf"), "application/pdf", "sin_texto", "sin texto"),
    ],
    ids=["roto", "sin-parser", "escaneado"],
)
def test_lo_descargado_que_no_se_lee_conserva_los_datos_de_la_descarga(
    repo, monkeypatch, contenido, content_type, status, detalle
):
    monkeypatch.setattr(document_fetcher, "_ocr_pdf", lambda _datos: None)
    doc = sembrar_documento()

    with descarga(contenido, content_type):
        assert fetch_and_extract(doc) == status

    fila = repo.get(doc["id"])
    assert (fila["status"], fila["content_type"]) == (status, content_type)
    assert detalle in fila["error_detail"]
    assert fila["size_bytes"] == len(contenido)
    assert fila["sha256"] is not None
    # Cada estado se cuenta en su cubo, también en el desglose por formato.
    contados = {s: repo.status_counts()[s] for s in ("error", "unsupported", "sin_texto")}
    assert contados == {"error": 0, "unsupported": 0, "sin_texto": 0, status: 1}
    (formato,) = [f for f in repo.formato_counts() if f["content_type"] == content_type]
    assert formato[status] == 1
