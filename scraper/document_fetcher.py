"""Descarga + extracción trazable de texto de adjuntos (pliegos).

El resultado conserva el texto por página y sus offsets (``documento_pages``),
lo que permite citas verificables y reprocesado de la extracción estructurada.

Desde el stream S8 del plan 2026-09 v2 el **binario también se conserva**, en el
almacén de objetos de ``shared/object_store.py`` (clave
``documentos/{source_hash}``, columna ``documentos.blob_key`` de ``v103``).
Importa porque los enlaces de PLACSP llevan un token rotativo que caduca: hasta
ahora, re-extraer exigía volver a la fuente y el 82% de las URIs antiguas ya no
respondía. Si la descarga falla y hay binario guardado, se extrae de él y el
documento termina en ``extracted`` igual. Si no hay almacén configurado, todo
se comporta como antes de S8 (``NullObjectStore``).

Formatos soportados
-------------------
- ``application/pdf`` — texto por página real. Un PDF **sin** texto extraíble
  (escaneado) pasa por OCR (``ocrmypdf``) si el binario está disponible, y sus
  páginas quedan marcadas ``ocr = true`` en ``documento_pages``. Un PDF que sí
  trae texto no pasa por OCR, salvo que más de la mitad de sus páginas estén
  vacías (un escaneado con la hoja de firma electrónica): ahí se leen solo esas.
- ``text/plain`` — una sola página.
- Excel (``.xlsx``) — las hojas visibles, con ``openpyxl``; cada fila es una
  línea y las líneas se agrupan en páginas lógicas como las del ODS.
- Office Open XML (``.docx``) y OpenDocument (``.odt``, ``.ods``, ``.odp``),
  con la biblioteca estándar: ``zipfile`` + ``expat`` sobre ``word/document.xml``
  o ``content.xml``, rechazando cualquier DOCTYPE. No dependen de ningún extra,
  así que también se leen en la imagen de la API.
- ``application/zip`` — se expande y se procesan los PDF, DOCX y OpenDocument
  de dentro; cada entrada abre su primera página con una línea separadora que
  dice de qué fichero sale (``── nombre ──``).

El formato lo decide la **firma del contenido** (:func:`_resolver_content_type`),
no el ``Content-Type`` del servidor, que en PLACSP llega mal escrito o genérico.

**Convención de página lógica en DOCX y OpenDocument**: ninguno de los dos formatos
tiene páginas — la paginación la decide el motor de renderizado al imprimir, y
no está en el fichero. Se agrupan los párrafos no vacíos en bloques de
:data:`_PARRAFOS_POR_PAGINA_LOGICA`, en orden documental, y cada bloque es una
«página». Los offsets salen entonces
igual que en un PDF (``mark_extracted`` los calcula sobre el texto agregado),
así que una cita de la ficha sigue anclando a una región concreta y verificable
del documento; lo que no puede hacer es decir «página 3 de la impresión». Es
estable frente a re-extracciones porque sólo depende del orden de los párrafos,
con una excepción: un DOCX extraído antes de 2026-11 con ``python-docx`` (tablas
al final, sin controles de contenido ni cuadros de texto) sale distinto si se
re-extrae, y los offsets de sus citas guardadas se moverían.

**Un proceso por documento**: en producción y staging, todo lo que no es
``text/plain`` se lee en un proceso desechable (``scraper/_lectura.py``) con un
plazo (``DOCUMENT_EXTRACTION_TIMEOUT_SECONDS``) y un tope de memoria
(:data:`scraper._lectura.MAX_MEMORIA_BYTES`). Quien los agota queda en ``error``,
y el lote no lo vuelve a elegir cada noche. En un ZIP los agota solo la entrada
culpable: las demás se leen, con un tiempo total (:data:`_PLAZOS_POR_ZIP`).

**Leído en parte**: si a un ZIP le falta alguna entrada, o a un PDF casi todo el
texto, la fila es ``extracted`` y su ``error_detail`` dice qué falta.

**Zip bomb**: los límites están en :func:`scraper._lectura.leer_zip`; la lectura
de cada entrada se hace por bloques con un tope explícito en vez de fiarse de
``file_size`` de la cabecera, que la escribe quien construyó el ZIP. El
``content.xml`` de un OpenDocument y el ``word/document.xml`` de un DOCX pasan por
la misma lectura acotada. No hay recursión: un ZIP dentro de un ZIP se ignora, y
una entrada con ``..`` o ruta absoluta tampoco se lee.

Un content-type que no sepamos leer marca el documento como ``unsupported``
**con su content-type** (``v103``), no como ``error``: son cosas distintas y
sólo separadas se puede medir cuánta cobertura falta y de qué formato.

Un content-type que sí sabemos leer pero cuya dependencia opcional falta **en
este proceso** no es ninguna de las dos: la fila se queda ``pending``
(:class:`ExtractorAusenteError`), porque marcarla ``unsupported`` la sacaría
para siempre del lote, que sí la tiene. Hoy ningún formato pasa por ahí:
OpenDocument (2026-10) y DOCX (2026-11) se leen con la biblioteca estándar, sin
``odfpy`` ni ``python-docx``, que traen ``lxml``.

Configuración del OCR (variables de entorno, leídas aquí y no en
``config/settings.py`` porque sólo las usa este módulo y sólo en el runner de
``pliegos.yml``)::

    DOCUMENT_OCR_ENABLED           1 (defecto) | 0
    DOCUMENT_OCR_LANGUAGES         idiomas de tesseract (defecto: spa+eng; solo
                                   spa, cat, glg, eus y eng, ver _IDIOMAS_OCR)
    DOCUMENT_OCR_TIMEOUT_SECONDS   presupuesto por documento (defecto: 600)

El tope de páginas del OCR es ``MAX_DOCUMENT_PAGES``. Un PDF con capa de texto
no lo tiene.
"""

from __future__ import annotations

import hashlib
import math
import multiprocessing
import os
import re
import shutil
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast
from urllib.parse import urlparse

import pybreaker
import requests
import urllib3

from config import USER_AGENT, settings
from observability.logging import get_logger
from scraper._document_extractors import (
    _TIPOS_DENTRO_DE_ZIP,
    _ZIP_ALIASES,
    _ZIP_MAX_CARACTERES,
    CONTENT_TYPE_PDF,
    CONTENT_TYPE_TEXT,
    CONTENT_TYPE_ZIP,
    DocumentFetchError,
    ExtractorAusenteError,
    LecturaCortadaError,
    PaginaExtraida,
    PdfSinTextoError,
    UnsupportedDocumentError,
    _resolver_content_type,
    _separador_de_entrada,
)
from scraper._lectura import EntradaZip, leer, leer_zip, por_piezas, proceso_de_lectura
from scraper._pdf import _MSG_PDF_SIN_TEXTO, _tiene_texto, faltan_paginas
from scraper.resilience import (
    RecursoNoServidoError,
    breaker_para_url,
    http_retry,
    llamar_con_circuito,
    status_de,
)
from shared.object_store import ObjectStoreError, document_blob_key, get_object_store
from shared.outbound_http import PinnedHttpsResponse, pinned_https_request

if TYPE_CHECKING:
    from multiprocessing.context import SpawnContext

    from db.repositories.documentos import DocumentosRepository

log = get_logger(__name__)

_OCR_LOCK = threading.Lock()
_OCR_ESPERA_SEGUNDOS = 30.0

#: Servlet con el que PLACSP sirve los adjuntos de sus expedientes.
_SERVLET_PLACSP = "/FileSystem/servlet/GetDocumentByIdServlet"

#: Lo que ese servlet escribe en el cuerpo de su 500 cuando no sirve un
#: documento concreto. Entero son 42 bytes: ``Error 500: java.lang.NullPointerException``.
_FIRMA_NO_SERVIDO = b"java.lang.NullPointerException"

#: Cuánto cuerpo de un 500 se lee para buscar la firma.
_MAX_CUERPO_DE_ERROR = 512

#: Lo que escribe el cortafuegos de contrataciondelestado.es en la página con la
#: que rechaza una petición. La sirve con un 200 y ``text/html`` en lugar del
#: pliego: desde el 2026-11-03, a casi todas las descargas de ``TenderflowBot``.
_FIRMA_CORTAFUEGOS = b"The requested URL was rejected"

#: Cabecera con la que el WAF de ted.europa.eu marca el reto de JavaScript que
#: contesta en lugar del PDF del anuncio: un 202 vacío y ``text/html``. Medido
#: el 2026-11-19: 34 de los 39 anuncios de convocatorias vigentes estaban
#: ``unsupported`` por él. El reto no se resuelve: sería disfrazar el bot.
_CABECERA_RETO_WAF = "x-amzn-waf-action"

#: Espera máxima para abrir la conexión, aparte de la de cada lectura
#: (``REQUEST_TIMEOUT``). Una conexión que el servidor acepta se abre en menos
#: de un segundo; la que no se ha abierto en diez ya no se abre. Medido el
#: 2026-11-19 con hacienda.navarra.es, que dejó sin contestar 5 de 8
#: conexiones: con 30 s por intento, un documento de 700 KB tardó 114 s.
TIMEOUT_CONEXION_S = 10.0


def _es_rechazo_del_cortafuegos(content_type: str | None, cuerpo: bytes) -> bool:
    """¿Es *cuerpo* la página «Request Rejected» y no el documento pedido?

    Guardarla como el documento lo dejaba ``unsupported`` por ``text/html``,
    que es terminal: ~1.200 pliegos de PLACSP del 2026-11-03 al 2026-11-15.
    """
    return content_type == "text/html" and _FIRMA_CORTAFUEGOS in cuerpo[:_MAX_CUERPO_DE_ERROR]


def _no_sirve_el_documento(uri: str, respuesta: PinnedHttpsResponse) -> bool:
    """¿Es el 500 con el que el servlet de PLACSP dice que no sirve ESTE documento?

    Lo contesta por un enlace muerto, un token caducado o un pliego anunciado y
    aún sin publicar, y es una respuesta del documento, no una caída: llega en
    ~0,2 s y los demás documentos de PLACSP —hasta los del mismo expediente—
    responden 200 en ese momento. Tratarla como un 5xx cualquiera costaba cuatro
    intentos (~19 s) por documento, y cinco seguidos abrían el circuito y el
    resto del lote se saltaba: 536 documentos en tres noches del 2026-09-04 al
    2026-10-04, sin que PLACSP estuviera caído ninguna.

    La regla es estrecha porque solo eso está medido: el servlet, un 500 y esa
    firma en el cuerpo. Un 500 distinto (la plataforma rota de verdad) o esa
    firma en otro servidor siguen el camino de siempre.
    """
    if respuesta.status_code != 500 or _SERVLET_PLACSP not in urlparse(uri).path:
        return False
    leido = b""
    try:
        for trozo in respuesta.iter_content(chunk_size=_MAX_CUERPO_DE_ERROR):
            leido += trozo
            if len(leido) >= _MAX_CUERPO_DE_ERROR:
                break
    except Exception:
        # El cuerpo es un indicio, no un requisito: si no se deja leer, el 500
        # se queda en lo que era antes de mirarlo.
        return False
    return _FIRMA_NO_SERVIDO in leido


def _download_bytes(uri: str) -> tuple[bytes, str | None]:
    """Descarga ``uri`` en memoria con guardas SSRF + tamaño.

    Detrás del circuito de la plataforma que la sirve (``breaker_para_url``):
    PLACSP, TED y la plataforma catalana fallan por separado, y el lote de una
    no puede parar el de las otras. El circuito envuelve a los reintentos, como
    cuando era un decorador: cuenta un fallo por descarga, no por intento.
    """
    breaker = breaker_para_url(uri)
    return llamar_con_circuito(breaker, _download_bytes_con_reintentos, uri)


@http_retry
def _download_bytes_con_reintentos(uri: str) -> tuple[bytes, str | None]:
    """El cuerpo de :func:`_download_bytes`, sin el circuito.

    Cada intento es :func:`_descargar_un_intento`; lo que se añade aquí es la
    traducción de sus fallos de red a lo que ``http_retry`` sabe reintentar. El
    transporte fijado no habla ese idioma: cuando urllib3 se queda sin
    respuesta lanza un ``RequestException`` a secas —con el error de urllib3
    como causa—, y lo que se corta con el cuerpo a medias sale como el error de
    urllib3 tal cual. Ninguno es ``ConnectionError`` ni ``Timeout``, así que un
    corte de red dejaba el documento en ``error`` al primer intento.

    Se traduce aquí y no en ``shared/outbound_http.py`` porque ese transporte
    lo comparten los webhooks, el correo y la descarga de modelos, y ninguno
    decide por el tipo del error: capturan ``RequestException`` y reintentan,
    o no, con sus propias reglas.
    """
    try:
        return _descargar_un_intento(uri)
    except urllib3.exceptions.HTTPError as exc:
        # Sin envolver solo llega lo que falla con la respuesta ya empezada:
        # ``iter_content`` deja pasar el error de urllib3.
        raise _error_de_red("Pinned HTTPS response body failed", exc) from exc
    except requests.RequestException as exc:
        causa = exc.__cause__
        if not isinstance(causa, urllib3.exceptions.HTTPError):
            raise
        raise _error_de_red(str(exc), causa) from causa


def _error_de_red(mensaje: str, causa: urllib3.exceptions.HTTPError) -> requests.ConnectionError:
    """El fallo de urllib3 *causa*, como el error de red que ``http_retry`` reintenta.

    El mensaje conserva el principio del que da el transporte, que es por lo
    que se reconocen estas filas en ``error_detail``, y le añade la clase del
    fallo: sin ella, «Pinned HTTPS request failed» no dice si fue un timeout o
    una conexión rechazada. Solo la clase, porque el texto de urllib3 lleva la
    IP y la dirección en memoria de la conexión.

    Siempre ``ConnectionError``, también para un timeout: aquí nadie los trata
    distinto, y separarlos por la jerarquía de urllib3 engaña (su
    ``NewConnectionError``, una conexión rechazada, hereda de
    ``ConnectTimeoutError``).
    """
    return requests.ConnectionError(f"{mensaje} ({type(causa).__name__})")


def _descargar_un_intento(uri: str) -> tuple[bytes, str | None]:
    """Una petición de ``uri``, con los errores tal y como los da el transporte.

    DNS-pinning (mismo helper que webhooks, ``shared/ssrf.py``): resuelve y
    valida la IP en cada intento (no solo al parsear el CODICE), cerrando la
    ventana TOCTOU. Guardas de tamaño replican el patrón de
    ``scraper/bulk_downloader.py`` (Content-Length + contador de bytes en
    streaming, por si el header miente).
    """
    allowed_hosts = (
        frozenset(
            host.strip() for host in settings.DOCUMENT_ALLOWED_HOSTS.split(",") if host.strip()
        )
        if settings.ENV in ("prod", "staging")
        else frozenset()
    )
    headers = {"User-Agent": USER_AGENT}

    with pinned_https_request(
        "GET",
        uri,
        headers=headers,
        timeout_seconds=float(settings.REQUEST_TIMEOUT),
        connect_timeout_seconds=min(TIMEOUT_CONEXION_S, float(settings.REQUEST_TIMEOUT)),
        allowed_hosts=allowed_hosts or None,
    ) as r:
        if _no_sirve_el_documento(uri, r):
            # El mensaje empieza como el de ``raise_for_status`` a propósito:
            # ``status_de`` saca el código de ahí.
            raise RecursoNoServidoError(
                f"Pinned HTTPS response status {r.status_code}: el servlet de PLACSP "
                "no sirve este documento (NullPointerException)"
            )
        r.raise_for_status()
        content_type = (r.headers.get("Content-Type") or "").split(";")[0].strip().lower() or None

        content_length = r.headers.get("Content-Length")
        if content_length is not None and int(content_length) > settings.MAX_DOCUMENT_SIZE_BYTES:
            raise ValueError(
                f"Content-Length {int(content_length):,} bytes supera el límite "
                f"de {settings.MAX_DOCUMENT_SIZE_BYTES:,} bytes."
            )

        chunks: list[bytes] = []
        total = 0
        for chunk in r.iter_content(chunk_size=8192):
            total += len(chunk)
            if total > settings.MAX_DOCUMENT_SIZE_BYTES:
                raise ValueError(
                    f"Descarga abortada: tamaño real supera "
                    f"{settings.MAX_DOCUMENT_SIZE_BYTES:,} bytes."
                )
            chunks.append(chunk)

        contenido = b"".join(chunks)
        if r.headers.get(_CABECERA_RETO_WAF) or _es_rechazo_del_cortafuegos(
            content_type, contenido
        ):
            from db.repositories.documentos import RECHAZO_DEL_CORTAFUEGOS

            # Con el prefijo de ``raise_for_status``: ``status_de`` lee el 200 (no
            # se reintenta en el acto, pedir otra vez da lo mismo), el circuito lo
            # cuenta y ``revivir_descargas_fallidas`` lo reconoce como de la fuente.
            raise requests.HTTPError(
                f"Pinned HTTPS response status {r.status_code}: {RECHAZO_DEL_CORTAFUEGOS}"
            )

    return contenido, content_type


#: Cómo nace el proceso desechable de cada documento. ``spawn`` arranca un
#: intérprete entero cada vez (0,8-0,9 s de CPU para un parseo de milisegundos).
_metodo_de_proceso = "spawn"

#: Lo que importa :func:`proceso_de_lectura`. pdfium se importa al extraer, así que
#: hay que nombrarlo para que el servidor de forks ya lo tenga cargado. ``openpyxl``
#: no: trae ``numpy``, que arranca hilos al importarse.
_PRECARGA = ("scraper._lectura", "pypdfium2", "pypdfium2.raw")


def usar_forkserver(precarga: Sequence[str] = ()) -> None:
    """Los procesos de lectura nacen por ``fork`` de un servidor con todo importado.

    Sigue habiendo un proceso por documento, con los mismos topes; se ahorra
    arrancar Python. Es para un lote: el servidor se queda residente (~75 MB),
    así que la API no lo activa. Donde no hay ``forkserver`` (Windows) sigue
    ``spawn``.

    ``precarga`` son los módulos que importa el ``__main__`` de quien llama: con
    ``python -m`` cada hijo lo vuelve a ejecutar. No incluyas el propio
    ``__main__``: ``runpy`` avisaría en cada documento de que ya estaba importado.
    Ninguno puede arrancar hilos al importarse. Se llama antes del primer documento.
    """
    global _metodo_de_proceso
    if "forkserver" not in multiprocessing.get_all_start_methods():
        return
    multiprocessing.set_forkserver_preload([*_PRECARGA, *precarga])
    _metodo_de_proceso = "forkserver"


def _en_proceso_aislado(
    funcion: Callable[..., object], *argumentos: object, fin: float = math.inf
) -> Iterator[object]:
    """Lo que da *funcion*, con el plazo y la memoria de un documento.

    Si es un generador, el plazo es de cada cosa que da, y ``fin`` (del reloj
    monótono), el de todas. Pasarse, o de la memoria, es :class:`LecturaCortadaError`.

    En producción y staging se usa un proceso desechable: si un documento
    malicioso bloquea el parser, se corta al vencer el presupuesto configurado.
    En local se conserva la ejecución directa para que el ciclo de desarrollo y los
    tests no dependan de cómo arranca procesos cada sistema operativo.
    """
    timeout_seconds = float(settings.DOCUMENT_EXTRACTION_TIMEOUT_SECONDS)
    if settings.ENV not in ("prod", "staging") or timeout_seconds <= 0:
        yield from por_piezas(funcion, argumentos)
        return

    # Con un método variable typeshed da ``BaseContext``, que no declara ``Process``.
    context = cast("SpawnContext", multiprocessing.get_context(_metodo_de_proceso))
    receive_connection, send_connection = context.Pipe(duplex=False)
    process = context.Process(
        target=proceso_de_lectura,
        args=(funcion, argumentos, send_connection),
        daemon=True,
    )

    try:
        process.start()
        # El padre consume antes de hacer join: el texto puede ocupar varios MB
        # y bloquear el pipe si se esperase a que el hijo terminase primero.
        send_connection.close()
        while True:
            plazo = max(0.0, min(timeout_seconds, fin - time.monotonic()))
            if not receive_connection.poll(plazo):
                process.terminate()
                process.join(timeout=1)
                raise LecturaCortadaError(
                    "La lectura del documento agotó el tiempo máximo de extracción "
                    f"({timeout_seconds:g} segundos)"
                )

            try:
                outcome, payload = receive_connection.recv()
            except EOFError as exc:
                raise LecturaCortadaError(
                    "El proceso que leía el documento terminó inesperadamente"
                ) from exc

            if outcome == "ok":
                yield payload
                continue
            process.join(timeout=1)
            if outcome != "fin":
                raise cast("DocumentFetchError", payload)
            return
    finally:
        if process.is_alive():
            process.terminate()
            process.join(timeout=1)
        receive_connection.close()
        send_connection.close()


def _leer_aislado(content: bytes, content_type: str) -> list[str]:
    [paginas] = _en_proceso_aislado(leer, content, content_type)
    if not isinstance(paginas, list) or not all(isinstance(pagina, str) for pagina in paginas):
        raise DocumentFetchError("El extractor devolvió un resultado de páginas inválido")
    return paginas


def _extract_pdf_pages(content: bytes) -> list[str]:
    """Texto por página de un PDF, sin OCR."""
    return _leer_aislado(content, CONTENT_TYPE_PDF)


# ── OCR de PDF escaneados (S8.3) ───────────────────────────────────────────


def ocr_binario() -> str | None:
    """Ruta absoluta de ``ocrmypdf``, o ``None`` si no está en el runner.

    Se resuelve con ``shutil.which`` y se invoca por ruta absoluta: llamar a
    ``"ocrmypdf"`` a secas dejaría que el ``PATH`` del proceso decidiera qué
    binario se ejecuta.
    """
    activo = os.environ.get("DOCUMENT_OCR_ENABLED", "").strip().lower()
    if activo in {"0", "false", "no", "off"}:
        return None
    return shutil.which("ocrmypdf")


#: Idiomas de tesseract que admite ``DOCUMENT_OCR_LANGUAGES``: el castellano,
#: las otras lenguas cooficiales —hay plataformas autonómicas que publican los
#: pliegos en ellas— y el inglés. Lista cerrada porque el valor acaba en la
#: línea de comandos de ``ocrmypdf``. Admitir un código no instala su paquete:
#: el runner de ``pliegos.yml`` solo trae ``spa`` y ``eng``, y pedir otro sin
#: instalarlo hace fallar el OCR con la degradación limpia de siempre.
_IDIOMAS_OCR = ("spa", "cat", "glg", "eus", "eng")
_IDIOMAS_OCR_DEFECTO = "spa+eng"


def _idiomas_ocr() -> str:
    """``DOCUMENT_OCR_LANGUAGES`` reducida a :data:`_IDIOMAS_OCR`, en el orden pedido.

    El orden se respeta porque tesseract toma el primero como idioma principal.
    Un código fuera de la lista se descarta con aviso en vez de llegar a
    ``argv``, y si no queda ninguno se usa el defecto: la variable es
    configuración del despliegue, pero lo que se pasa a un binario externo se
    valida igual.
    """
    crudo = os.environ.get("DOCUMENT_OCR_LANGUAGES", "")
    pedidos = [codigo.strip() for codigo in crudo.split("+") if codigo.strip()]
    descartados = [codigo for codigo in pedidos if codigo not in _IDIOMAS_OCR]
    if descartados:
        log.warning("document_ocr_idioma_descartado", idiomas=descartados)
    validos = [codigo for codigo in pedidos if codigo in _IDIOMAS_OCR]
    return "+".join(dict.fromkeys(validos)) or _IDIOMAS_OCR_DEFECTO


def _presupuesto_ocr() -> float:
    return float(os.environ.get("DOCUMENT_OCR_TIMEOUT_SECONDS", "600") or 600)


def _ocr_pdf(content: bytes) -> bytes | None:
    """Devuelve el PDF con capa de texto, o ``None`` si el OCR no se pudo hacer.

    Degradación limpia y deliberada: si ``ocrmypdf`` no está instalado, falla o
    se pasa de tiempo, se devuelve ``None`` y el llamante vuelve al error de
    siempre («escaneado sin OCR»). El OCR es una mejora de cobertura; su
    ausencia no puede convertir un lote entero en rojo.
    """
    binario = ocr_binario()
    if binario is None:
        log.info("document_ocr_no_disponible")
        return None

    timeout = _presupuesto_ocr()
    idiomas = _idiomas_ocr()

    with tempfile.TemporaryDirectory(prefix="tf-ocr-") as tmp:
        entrada = Path(tmp) / "entrada.pdf"
        salida = Path(tmp) / "salida.pdf"
        entrada.write_bytes(content)
        comando = [
            binario,
            "--force-ocr",
            "--output-type",
            "pdf",
            "--optimize",
            "0",
            "--quiet",
            # El OCR es caro por página y un pliego de 400 páginas escaneadas se
            # comería el presupuesto del lote entero. El extractor ya no manda
            # aquí los que se pasan; esto cubre a quien llame por otro camino.
            "--pages",
            f"1-{settings.MAX_DOCUMENT_PAGES}",
            "-l",
            idiomas,
            str(entrada),
            str(salida),
        ]
        # De uno en uno: ``ocrmypdf`` ya usa todos los núcleos, y dos a la vez
        # agotarían cada uno su tiempo. Quien no lo consigue deja la fila pendiente
        # y sigue: esperar más pararía los hilos de su plataforma y alargaría la
        # fase otro OCR entero por encima de su tope.
        if not _OCR_LOCK.acquire(timeout=min(timeout, _OCR_ESPERA_SEGUNDOS)):
            raise ExtractorAusenteError(
                "El OCR está ocupado con otros documentos", content_type=CONTENT_TYPE_PDF
            )
        try:
            # Comando fijo y ruta absoluta resuelta por ``shutil.which``: nada
            # de lo que va aquí lo controla el documento descargado.
            proceso = subprocess.run(
                comando,
                capture_output=True,
                timeout=timeout,
                check=False,
            )
        except (subprocess.TimeoutExpired, OSError) as exc:
            log.warning("document_ocr_failed", error=str(exc))
            return None
        finally:
            _OCR_LOCK.release()
        if proceso.returncode != 0 or not salida.is_file():
            log.warning(
                "document_ocr_failed",
                returncode=proceso.returncode,
                stderr=proceso.stderr[-500:].decode("utf-8", errors="replace"),
            )
            return None
        return salida.read_bytes()


def _extract_pdf_paginas_con_ocr(content: bytes) -> list[PaginaExtraida]:
    """Páginas de un PDF, cayendo al OCR **sólo** si faltaba el texto.

    Una página con texto nunca se cambia por su transcripción (criterio de
    S8.3): el texto real es siempre mejor. El OCR corre si no hay ninguna, o si
    faltan más de la mitad (``_completar_escaneadas``).
    """
    try:
        paginas = _extract_pdf_pages(content)
    except PdfSinTextoError:
        leidas = _paginas_por_ocr(content)
        if leidas is None:
            raise
        return leidas
    return _completar_escaneadas(content, _sin_ocr(paginas))


def _sin_ocr(textos: list[str]) -> list[PaginaExtraida]:
    return [PaginaExtraida(texto=texto) for texto in textos]


def _paginas_por_ocr(content: bytes) -> list[PaginaExtraida] | None:
    """Las páginas que lee el OCR, o ``None`` si no se pudo hacer."""
    inicio = time.monotonic()
    con_texto = _ocr_pdf(content)
    if con_texto is None:
        return None
    paginas = _extract_pdf_pages(con_texto)
    # El coste del OCR por página es la medida que decide si se amplía (S8.3).
    segundos = time.monotonic() - inicio
    log.info(
        "document_ocr_extracted",
        paginas=len(paginas),
        segundos=round(segundos, 1),
        segundos_por_pagina=round(segundos / max(1, len(paginas)), 2),
    )
    return [PaginaExtraida(texto=texto, ocr=True) for texto in paginas]


def _completar_escaneadas(content: bytes, paginas: list[PaginaExtraida]) -> list[PaginaExtraida]:
    """Lee por OCR las páginas vacías de un escaneado con alguna página de texto.

    El caso es el pliego escaneado con la hoja de firma electrónica al final: esa
    hoja daba el documento por leído con las otras 43 páginas en blanco. Solo si
    faltan más de la mitad, y sin tocar las que traían texto. Si el OCR no se
    puede hacer, se queda lo que había.
    """
    if not faltan_paginas([p.texto for p in paginas]):
        return paginas
    try:
        leidas = _paginas_por_ocr(content)
    except ExtractorAusenteError:
        raise
    except DocumentFetchError as exc:
        log.warning("document_ocr_failed", error=str(exc))
        return paginas
    if leidas is None or len(leidas) != len(paginas):
        return paginas
    return [
        original if _tiene_texto([original.texto]) else leida
        for original, leida in zip(paginas, leidas, strict=True)
    ]


# ── ZIP (S8.2) ─────────────────────────────────────────────────────────────


#: Plazos de un documento que tiene un ZIP entero: uno que se atasca deja a los demás
#: el tiempo de un ZIP sano.
_PLAZOS_POR_ZIP = 2


def _leer_entradas(content: bytes) -> list[EntradaZip]:
    """Lee los documentos del ZIP en un proceso, y en otro lo que siga al que lo corte.

    Lo ya leído no se pierde: el que agota el tiempo o la memoria queda con su error,
    y también lo que no se llega a abrir.
    """
    fin = time.monotonic() + _PLAZOS_POR_ZIP * float(settings.DOCUMENT_EXTRACTION_TIMEOUT_SECONDS)
    entradas: list[EntradaZip] = []
    caracteres = quedan = 0
    while True:
        en_curso = None
        try:
            for pieza in _en_proceso_aislado(leer_zip, content, len(entradas), fin=fin):
                if not isinstance(pieza, EntradaZip):
                    en_curso, quedan = cast("tuple[str, int]", pieza)
                    continue
                en_curso = None
                entradas.append(pieza)
                if isinstance(pieza.leido, list):
                    caracteres += sum(map(len, pieza.leido))
                if caracteres > _ZIP_MAX_CARACTERES:
                    raise DocumentFetchError("El ZIP excede el máximo de texto extraíble permitido")
            return entradas
        except LecturaCortadaError as exc:
            if en_curso is not None:
                entradas.append(EntradaZip(en_curso, exc))
            elif not entradas:
                raise
            if quedan and (en_curso is None or time.monotonic() >= fin):
                entradas.append(EntradaZip(f"{quedan} más", exc))
                return entradas
            if not quedan:
                return entradas


def _extract_zip_paginas(content: bytes, sin_leer: list[str]) -> list[PaginaExtraida]:
    """Concatena las páginas de los documentos de dentro del ZIP.

    Los límites están en :func:`scraper._lectura.leer_zip`. El OCR va aquí, con el
    presupuesto de un documento para todas las entradas: agotado, no empieza otra, y la
    que se queda sin leer lo dice (``DocumentosRepository.reencolar_sin_texto``).
    """
    from db.repositories.documentos import SIN_TURNO_DE_OCR

    entradas = _leer_entradas(content)
    fin_del_ocr = time.monotonic() + _presupuesto_ocr()
    paginas: list[PaginaExtraida] = []
    escaneados = sin_turno = 0
    corte: LecturaCortadaError | None = None
    for entrada in entradas:
        agotado = entrada.para_ocr is not None and time.monotonic() >= fin_del_ocr
        sin_turno += agotado
        try:
            de_la_entrada = _paginas_de_entrada(
                entrada.leido, None if agotado else entrada.para_ocr
            )
        except ExtractorAusenteError:
            # El OCR está ocupado: saltar la entrada dejaría el ZIP `extracted` sin
            # ella, y ninguna pasada volvería a leerla.
            raise
        except DocumentFetchError as exc:
            # Un adjunto roto dentro del ZIP no invalida los demás: mismo
            # criterio fail-open que el lote diario.
            if isinstance(exc, PdfSinTextoError):
                escaneados += 1
            if isinstance(exc, LecturaCortadaError):
                corte = corte or exc
            log.info("document_zip_entry_skipped", entry=entrada.nombre, error=str(exc))
            sin_leer.append(f"{entrada.nombre} ({SIN_TURNO_DE_OCR if agotado else exc})")
            continue
        if entrada.para_ocr is not None and faltan_paginas([p.texto for p in de_la_entrada]):
            motivo = SIN_TURNO_DE_OCR if agotado else _CASI_TODO_SIN_TEXTO
            sin_leer.append(f"{entrada.nombre} ({motivo})")
        if de_la_entrada:
            primera = de_la_entrada[0]
            de_la_entrada[0] = PaginaExtraida(
                texto=f"{_separador_de_entrada(entrada.nombre)}\n{primera.texto}", ocr=primera.ocr
            )
        paginas.extend(de_la_entrada)
    # Delante, para que el recorte del ``error_detail`` no se los lleve.
    sin_leer.sort(key=lambda aviso: SIN_TURNO_DE_OCR not in aviso)

    if not paginas and corte:
        raise corte
    if not paginas and escaneados:
        # Lo único legible del ZIP eran escaneados: es el mismo caso que un
        # PDF escaneado suelto, no un formato que falte.
        raise PdfSinTextoError(
            f"{_MSG_PDF_SIN_TEXTO}: {escaneados} de {len(entradas)} entradas del ZIP"
            + (f", {sin_turno} {SIN_TURNO_DE_OCR}" if sin_turno else "")
        )
    if not paginas:
        raise UnsupportedDocumentError(
            f"ZIP sin documentos procesables ({len(entradas)} entradas candidatas)",
            content_type=CONTENT_TYPE_ZIP,
        )
    return paginas


def _paginas_de_entrada(
    leido: list[str] | DocumentFetchError, para_ocr: bytes | None
) -> list[PaginaExtraida]:
    """Lo leído de una entrada, con las páginas que añada el OCR."""
    if isinstance(leido, DocumentFetchError):
        por_ocr = None if para_ocr is None else _paginas_por_ocr(para_ocr)
        if por_ocr is None:
            raise leido
        return por_ocr
    paginas = _sin_ocr(leido)
    return paginas if para_ocr is None else _completar_escaneadas(para_ocr, paginas)


# ── Despacho ───────────────────────────────────────────────────────────────

_CASI_TODO_SIN_TEXTO = "más de la mitad de las páginas, sin texto"


def _aviso_de_lectura(sin_leer: list[str]) -> str | None:
    """El ``error_detail`` de un documento ``extracted`` del que falta algo."""
    return f"leído en parte: falta {'; '.join(sin_leer)}" if sin_leer else None


def _extraer_paginas_de_tipo(
    content: bytes, content_type: str, sin_leer: list[str]
) -> list[PaginaExtraida]:
    """Extrae páginas de un binario de ``content_type`` ya normalizado."""
    if content_type == CONTENT_TYPE_TEXT:
        texto = content.decode("utf-8", errors="replace").strip()
        if len(texto) > settings.MAX_DOCUMENT_TEXT_CHARS:
            raise DocumentFetchError("text/plain excede el máximo de texto permitido")
        if not texto:
            raise DocumentFetchError("text/plain vacío tras decodificar")
        return [PaginaExtraida(texto=texto)]
    if content_type == CONTENT_TYPE_PDF:
        paginas = _extract_pdf_paginas_con_ocr(content)
        if faltan_paginas([p.texto for p in paginas]):
            sin_leer.append(_CASI_TODO_SIN_TEXTO)
        return paginas
    if content_type in _TIPOS_DENTRO_DE_ZIP:
        return _sin_ocr(_leer_aislado(content, content_type))
    if content_type in _ZIP_ALIASES:
        return _extract_zip_paginas(content, sin_leer)
    raise UnsupportedDocumentError(
        f"content-type no soportado: {content_type!r}", content_type=content_type
    )


def _extract_paginas(
    content: bytes, content_type: str | None, sin_leer: list[str] | None = None
) -> list[PaginaExtraida]:
    """Despacha extracción preservando límites de página.

    ``None`` sigue significando PDF: hay servidores de PLACSP que no declaran
    content-type y el PDF es, con diferencia, el caso mayoritario. En ``sin_leer`` se
    apunta lo que falta de un documento que se lee en parte.
    """
    return _extraer_paginas_de_tipo(
        content, content_type or CONTENT_TYPE_PDF, [] if sin_leer is None else sin_leer
    )


def extraer_paginas(
    content: bytes, declarado: str | None, sin_leer: list[str] | None = None
) -> list[PaginaExtraida]:
    """Páginas de un binario que **ya se tiene**: ni descarga ni escribe.

    El mismo camino que los pliegos —formato por la firma del contenido, no por
    el tipo declarado; OCR si el PDF no trae texto— para quien indexa algo que
    no vive en ``documentos`` (los adjuntos propios de una oportunidad,
    ``scheduler/worker.py``). Lanza las mismas :class:`DocumentFetchError`, y
    apunta en ``sin_leer`` lo que falta de un ZIP que se lee en parte.
    """
    return _extract_paginas(content, _resolver_content_type(content, declarado), sin_leer)


# ── Almacén de objetos (S8.1) ──────────────────────────────────────────────


def _guardar_binario(
    source_hash: str | None,
    documento_id: int,
    content: bytes,
    content_type: str | None,
    sha256: str,
) -> str | None:
    """Guarda el binario y devuelve su clave, o ``None`` si no se guardó.

    Best-effort **a propósito**: un bucket caído o mal configurado no puede
    impedir que se extraiga el texto, que es lo que el producto necesita hoy.
    Lo que se pierde en ese caso es la posibilidad de re-extraer mañana sin
    volver a PLACSP, y eso queda en el log.
    """
    clave = document_blob_key(source_hash, fallback=sha256)
    if clave is None:
        return None
    try:
        almacen = get_object_store()
        if not almacen.enabled:
            return None
        almacen.put(clave, content, content_type=content_type)
    except (ObjectStoreError, OSError, RuntimeError) as exc:
        log.warning("document_blob_put_failed", documento_id=documento_id, error=str(exc))
        return None
    return clave


def _contenido_desde_blob(
    documento_id: int, fila: Mapping[str, Any] | None
) -> tuple[bytes, str | None] | None:
    """Recupera el binario guardado de un documento, si lo hay.

    Es lo que convierte «la fuente ya no responde» en un problema recuperable:
    con el binario en el bucket, la re-extracción no necesita a PLACSP.

    Lo guardado se comprueba con la huella de la fila (``sha256``) y, si no es ese
    fichero, se descarta. Una fila que aún no la tiene anota aquí la suya.
    """
    if not fila:
        return None
    clave = fila.get("blob_key")
    if not clave:
        return None
    try:
        almacen = get_object_store()
        if not almacen.enabled:
            return None
        datos = almacen.get(str(clave))
    except Exception as exc:
        log.warning("document_blob_get_failed", documento_id=documento_id, error=str(exc))
        return None
    if datos is None:
        return None
    huella = hashlib.sha256(datos).hexdigest()
    if not fila.get("sha256"):
        from db.repositories.documentos import DocumentosRepository

        DocumentosRepository().mark_blob(documento_id, blob_key=str(clave), sha256=huella)
    elif fila["sha256"] != huella:
        log.warning("document_blob_huella_distinta", documento_id=documento_id)
        return None
    log.info("document_fetch_desde_blob", documento_id=documento_id, bytes=len(datos))
    return datos, (str(fila["content_type"]) if fila.get("content_type") else None)


def _marcar_fallo_de_extraccion(
    repo: DocumentosRepository, documento_id: int, content_type: str | None, e: DocumentFetchError
) -> str:
    """Deja la fila en el estado que corresponde a *e* y lo devuelve."""
    detalle = str(e)
    if isinstance(e, UnsupportedDocumentError):
        content_type = e.content_type or content_type
        log.info("document_fetch_unsupported", documento_id=documento_id, content_type=content_type)
        repo.mark_unsupported(documento_id, content_type=content_type, error_detail=detalle)
        return "unsupported"
    if isinstance(e, PdfSinTextoError):
        log.info("document_fetch_sin_texto", documento_id=documento_id, error=detalle)
        repo.mark_sin_texto(documento_id, content_type=content_type, error_detail=detalle)
        return "sin_texto"
    log.warning("document_fetch_extract_failed", documento_id=documento_id, error=detalle)
    repo.mark_error(documento_id, error_detail=detalle)
    return "error"


_SEPARADOR_DE_ENTRADA = re.compile(rf"^{_separador_de_entrada('(.*)')}$", re.MULTILINE)


def _largo_por_entrada(texto: str) -> Iterator[tuple[str, int]]:
    """Nombre y caracteres de cada entrada del ZIP, en su orden."""
    trozos = _SEPARADOR_DE_ENTRADA.split(texto)
    for nombre, cuerpo in zip(trozos[1::2], trozos[2::2], strict=True):
        yield nombre, len(cuerpo.strip())


def _mejora_lo_leido(previo: str, nuevo: str) -> bool:
    """¿Trae *nuevo* más texto que *previo*, sin acortar ninguna entrada del ZIP?"""
    # Se avanza a la vez por las dos: el nombre de una hoja se repite entre libros.
    nuevas = _largo_por_entrada(nuevo)
    return len(nuevo) > len(previo) and all(
        any(nombre == leida and largo >= antes for nombre, largo in nuevas)
        for leida, antes in _largo_por_entrada(previo)
    )


def _releer_con_ocr(documento_id: int, uri: str) -> str:
    """Otra lectura de un documento cuyos escaneados se quedaron sin turno de OCR.

    Solo escribe si mejora lo que hay. Con cualquier otro final la fila conserva su
    texto y el motivo por el que se puede volver a pedir
    (``DocumentosRepository.reencolar_sin_texto``); si no se llegó a intentar, sigue
    además en la cola.
    """
    from db.repositories.documentos import DocumentoPagina, DocumentosRepository

    if ocr_binario() is None:
        return "skipped"
    repo = DocumentosRepository()
    try:
        fila = repo.get(documento_id) or {}
        content, content_type = _contenido_desde_blob(documento_id, fila) or _download_bytes(uri)
        content_type = _resolver_content_type(content, content_type)
        sin_leer: list[str] = []
        paginas = _extract_paginas(content, content_type, sin_leer)
        texto = "\n".join(p.texto for p in paginas).strip()
        if _mejora_lo_leido(str(fila.get("texto") or ""), texto):
            repo.mark_extracted(
                documento_id,
                texto=texto,
                sha256=hashlib.sha256(content).hexdigest(),
                pages=[DocumentoPagina(texto=p.texto, ocr=p.ocr) for p in paginas],
                content_type=content_type,
                size_bytes=len(content),
                error_detail=_aviso_de_lectura(sin_leer),
            )
            return "extracted"
        resultado = "sin_cambios"
    except (
        pybreaker.CircuitBreakerError,
        requests.ConnectionError,
        requests.Timeout,
        ExtractorAusenteError,
    ):
        # La plataforma no contesta ahora o el OCR está ocupado: nada que ver con él.
        # Un error HTTP sí es una respuesta, y no espera otra noche en la cola.
        return "skipped"
    except Exception as exc:
        log.warning("document_relectura_fallida", documento_id=documento_id, error=str(exc))
        resultado = "error"
    repo.cerrar_relectura(documento_id)
    return resultado


def fetch_and_extract(documento: Mapping[str, Any]) -> str:
    """Descarga ``documento['uri']``, extrae su texto y persiste el resultado
    vía ``DocumentosRepository``.

    ``documento`` es una fila de ``DocumentosRepository.list_pendientes()``
    (dict con al menos ``id``/``uri``). El binario se conserva en el almacén de
    objetos cuando hay uno configurado, y es de ahí de donde se re-extrae si la
    fuente deja de responder.

    Devuelve ``"extracted"``, ``"error"``, ``"unsupported"``, ``"sin_texto"``,
    ``"skipped"`` o ``"skipped_no_extra"`` — para que el llamador (job de embeddings, F8)
    instrumente métricas sin releer la fila. ``"skipped"`` significa que no se
    llegó a intentar nada (breaker abierto) y ``"skipped_no_extra"`` que el
    formato se sabe leer pero no en este proceso (:class:`ExtractorAusenteError`):
    en los dos casos la fila se queda en ``pending`` y entra en el lote siguiente.
    ``"unsupported"`` es cobertura que falta, no un fallo, y ``"sin_texto"``
    un PDF escaneado que el OCR de este proceso no pudo leer
    (:class:`PdfSinTextoError`).
    """
    from db.repositories.documentos import DocumentosRepository

    repo = DocumentosRepository()
    documento_id = int(documento["id"])
    uri = str(documento["uri"])
    if documento.get("releer"):
        return _releer_con_ocr(documento_id, uri)

    # ``list_pendientes`` trae ``source_hash`` y ``blob_key``; ``list_by_licitacion``
    # —el camino bajo demanda de la ficha— no, porque su forma la consume además
    # la UI. Cuando faltan se releen: sin ``source_hash`` el binario se guardaría
    # bajo una clave distinta a la canónica en cada pasada, y sin ``blob_key`` la
    # recuperación desde el bucket no se intentaría nunca.
    if "blob_key" not in documento or "source_hash" not in documento:
        documento = {**documento, **(repo.get(documento_id) or {})}

    if previo := documento.get("sha256_previo"):
        # No usar el blob como prueba de vigencia ni desactivar un documento
        # legible por una caída del portal o su página HTML de error.
        try:
            content, content_type = _download_bytes(uri)
        except Exception as exc:
            log.warning("documento_revalidacion_fallida", documento_id=documento_id, error=str(exc))
            return "skipped"
        if (
            not content
            or content_type == "text/html"
            or content[:512].lstrip().lower().startswith((b"<!doctype html", b"<html"))
        ):
            return "skipped"
        sha = hashlib.sha256(content).hexdigest()
        vigente = repo.comprobar_navarra(documento_id, previo, sha)
        if vigente is None:
            return "skipped"
        if vigente == documento_id:
            return "sin_cambios"
        # La versión nueva puede necesitar OCR: el proceso de ingesta sin OCR
        # la deja pendiente para el lote nocturno sin tocar el id retirado.
        resultado = _persistir_descarga(
            {**documento, "id": vigente, "blob_key": None}, content, content_type, desde_blob=False
        )
        if resultado == "sin_texto" and ocr_binario() is None:
            repo.reencolar_escaneado(vigente)
            return "sustituido"
        return resultado

    desde_blob = False
    try:
        content, content_type = _download_bytes(uri)
    except Exception as e:
        # Las filas del lote no traen la huella con la que se compara lo guardado.
        fila = repo.get(documento_id) if documento.get("blob_key") else None
        recuperado = _contenido_desde_blob(documento_id, fila)
        if recuperado is None:
            if isinstance(e, pybreaker.CircuitBreakerError):
                # El breaker abierto no dice nada de ESTE documento: dice que su
                # plataforma (PLACSP, TED o la catalana) está rechazando ahora
                # mismo. Marcarlo 'error' lo sacaría de ``list_pendientes`` para
                # siempre por una condición transitoria — así se perdieron 1.702
                # documentos (el 66% de los errores acumulados en producción a
                # 2026-08-18) antes de que existiera esta rama. La fila se queda
                # ``pending`` y el lote siguiente la reintenta.
                log.info(
                    "document_fetch_skipped_breaker_open", documento_id=documento_id, error=str(e)
                )
                return "skipped"
            # El prefijo distingue "falló la red" de "falló la extracción". Un 500
            # sin la firma con la que el servlet de PLACSP dice «este documento no
            # lo sirvo» lleva la etiqueta con la que se venían contando, aunque no
            # consta que sean por el token. ``RecursoNoServidoError`` (también un
            # ``HTTPError``) no: su mensaje ya trae la causa, y «token caducado»
            # mandaría a esperar un enlace nuevo que puede no llegar.
            sin_firma = (
                isinstance(e, requests.HTTPError)
                and not isinstance(e, RecursoNoServidoError)
                and status_de(e) == 500
            )
            causa = "token caducado (500): " if sin_firma else ""
            log.warning("document_fetch_download_failed", documento_id=documento_id, error=str(e))
            repo.mark_error(documento_id, error_detail=f"descarga fallida: {causa}{e}")
            return "error"
        content, content_type = recuperado
        desde_blob = True

    return _persistir_descarga(documento, content, content_type, desde_blob=desde_blob)


def _persistir_descarga(
    documento: Mapping[str, object], content: bytes, content_type: str | None, *, desde_blob: bool
) -> str:
    from db.repositories.documentos import PREFIJOS_HASH_SIN_CONTENIDO, DocumentosRepository

    repo = DocumentosRepository()
    documento_id = int(str(documento["id"]))
    filename = str(documento["filename"]) if documento.get("filename") else None
    source_hash = str(documento["source_hash"]) if documento.get("source_hash") else None
    content_type = _resolver_content_type(content, content_type)
    sha256 = hashlib.sha256(content).hexdigest()
    size_bytes = len(content)

    if not desde_blob:
        if source_hash and source_hash.startswith(PREFIJOS_HASH_SIN_CONTENIDO):
            source_hash = sha256
        clave = _guardar_binario(source_hash, documento_id, content, content_type, sha256)
        if clave is not None:
            repo.mark_blob(documento_id, blob_key=clave, sha256=sha256)

    sin_leer: list[str] = []
    try:
        paginas = _extract_paginas(content, content_type, sin_leer)
        texto = "\n".join(p.texto for p in paginas).strip()
    except ExtractorAusenteError as e:
        # Mismo trato que el breaker abierto: nada que decir de ESTE documento,
        # solo de este proceso. La fila sigue ``pending`` para el lote nocturno
        # (y el binario, si se guardó arriba, le ahorra la descarga).
        log.info(
            "document_fetch_skipped_extractor_ausente",
            documento_id=documento_id,
            content_type=e.content_type or content_type,
            error=str(e),
        )
        return "skipped_no_extra"
    except DocumentFetchError as e:
        # Persistimos lo que sí se supo (descarga OK) antes de marcar el fallo —
        # útil para diagnóstico (¿fue la red o el contenido lo que falló?).
        repo.mark_downloaded(
            documento_id,
            filename=filename,
            desde_origen=not desde_blob,
            content_type=content_type,
            size_bytes=size_bytes,
            sha256=sha256,
        )
        return _marcar_fallo_de_extraccion(repo, documento_id, content_type, e)

    from db.repositories.documentos import DocumentoPagina

    # El content-type viaja con el éxito, no solo con el fallo: el camino feliz
    # nunca pasa por ``mark_downloaded``, así que sin esto el desglose por
    # formato (S8.2) contaba los `unsupported` con su tipo y los `extracted`
    # como «desconocido» — el numerador de la cobertura era invisible.
    repo.mark_extracted(
        documento_id,
        texto=texto,
        sha256=sha256,
        pages=[DocumentoPagina(texto=p.texto, ocr=p.ocr) for p in paginas],
        content_type=content_type,
        size_bytes=size_bytes,
        filename=filename,
        desde_origen=not desde_blob,
        error_detail=_aviso_de_lectura(sin_leer),
    )
    log.info(
        "document_fetch_extracted",
        documento_id=documento_id,
        size_bytes=size_bytes,
        texto_len=len(texto),
        desde_blob=desde_blob,
        ocr=any(p.ocr for p in paginas),
        sin_leer=len(sin_leer),
    )
    return "extracted"


def reextract_from_blob(documento_id: int) -> str:
    """Re-extrae un documento **sin tocar la fuente**, leyendo el binario guardado.

    Es lo que S8.1 hace posible: cambiar de parser, añadir OCR o cambiar la
    convención de página lógica ya no obliga a volver a PLACSP con enlaces que
    han caducado. Devuelve el mismo vocabulario que :func:`fetch_and_extract`
    más ``"missing"`` cuando no hay binario conservado para esa fila.
    """
    from db.repositories.documentos import DocumentoPagina, DocumentosRepository

    repo = DocumentosRepository()
    fila = repo.get(documento_id)
    recuperado = _contenido_desde_blob(documento_id, fila)
    if recuperado is None or fila is None:
        return "missing"
    content, content_type = recuperado
    content_type = _resolver_content_type(content, content_type)

    sin_leer: list[str] = []
    try:
        paginas = _extract_paginas(content, content_type, sin_leer)
        texto = "\n".join(p.texto for p in paginas).strip()
    except DocumentFetchError as e:
        return _marcar_fallo_de_extraccion(repo, documento_id, content_type, e)

    repo.mark_extracted(
        documento_id,
        texto=texto,
        sha256=hashlib.sha256(content).hexdigest(),
        pages=[DocumentoPagina(texto=p.texto, ocr=p.ocr) for p in paginas],
        # Re-extraer una fila que estaba en ``unsupported`` la devuelve a
        # ``extracted``: el desglose por formato tiene que moverse con ella.
        content_type=content_type,
        size_bytes=len(content),
        error_detail=_aviso_de_lectura(sin_leer),
    )
    return "extracted"
