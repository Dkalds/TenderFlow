"""Texto de un PDF, página a página, con pypdfium2.

Aparte de ``scraper/document_fetcher.py`` por el proceso aislado: cada PDF de
producción tiene el suyo, que importa el módulo de su función (con ``spawn``,
entero en cada PDF; con ``forkserver``, una vez por lote), y este no arrastra ni
``requests`` ni los circuitos ni el almacén de objetos.
"""

from __future__ import annotations

import threading
from contextlib import closing
from typing import TYPE_CHECKING

from observability.logging import get_logger
from scraper._document_extractors import DocumentFetchError, PdfSinTextoError
from shared.letras_cambiadas import reparar_paginas

if TYPE_CHECKING:
    from multiprocessing.connection import Connection

    import pypdfium2

log = get_logger(__name__)

#: Marca del fallo «este PDF no tiene texto». Se compara por texto y no por
#: tipo de excepción porque el parser aislado (:func:`_pdf_extraction_worker`)
#: devuelve el error por un ``Pipe`` como cadena: el tipo no sobrevive al
#: cruce de procesos, y es justo en producción donde ese camino se usa.
_MSG_PDF_SIN_TEXTO = "PDF sin texto extraíble (posible escaneado sin OCR)"

#: Letras mínimas para dar un PDF por «con capa de texto» (ver
#: :func:`_tiene_texto`).
_MIN_LETRAS_CON_TEXTO = 8

#: Tope para cualquier PDF: cada página acaba siendo una fila de
#: ``documento_pages``, y uno de 18 MB puede traer 200.000 en blanco.
_MAX_PAGINAS = 5_000

#: PDFium no admite dos hilos a la vez, tampoco con documentos distintos. Solo
#: cuenta donde se extrae en el propio proceso (fuera de prod y staging).
_PDFIUM_LOCK = threading.Lock()


def _extract_pdf_pages_local(content: bytes, *, max_pages: int, max_text_chars: int) -> list[str]:
    """Extrae texto por página. Import diferido: pdfium solo se carga al extraer.

    ``max_pages`` solo limita los escaneados, que van al OCR y cuestan segundos
    por página. A un PDF con texto lo acotan ``max_text_chars`` y el tope de
    reloj del proceso: uno de 758 páginas se lee en 2,3 s.
    """
    try:
        import pypdfium2 as pdfium
        import pypdfium2.raw as pdfium_c
    except ImportError as e:
        raise DocumentFetchError("pypdfium2 no está instalado") from e

    pages_text: list[str] = []
    ilegibles = 0
    with _PDFIUM_LOCK:
        try:
            # Sin contraseña abre también los cifrados solo con la de propietario,
            # que cualquier lector muestra: son casi todos los de los pliegos.
            pdf = pdfium.PdfDocument(content)
        except Exception as e:
            if getattr(e, "err_code", None) == pdfium_c.FPDF_ERR_PASSWORD:
                raise DocumentFetchError("PDF cifrado: pide una contraseña para abrirlo") from e
            raise DocumentFetchError(f"PDF corrupto o ilegible: {e}") from e
        with closing(pdf):
            if len(pdf) > _MAX_PAGINAS:
                raise DocumentFetchError(f"PDF excede el máximo de {_MAX_PAGINAS} páginas")
            total_chars = 0
            for indice in range(len(pdf)):
                try:
                    page_text = _texto_de_pagina(pdf, indice)
                except Exception:
                    # Una página dañada no tira las demás: queda vacía, en su sitio.
                    ilegibles += 1
                    page_text = ""
                total_chars += len(page_text)
                if total_chars > max_text_chars:
                    raise DocumentFetchError("PDF excede el máximo de texto extraíble permitido")
                pages_text.append(page_text)

    if ilegibles == len(pages_text):
        raise DocumentFetchError("PDF corrupto o ilegible: PDFium no pudo leer ninguna página")
    if ilegibles:
        log.warning("document_pdf_paginas_ilegibles", ilegibles=ilegibles, paginas=len(pages_text))
    if not _tiene_texto(pages_text):
        if len(pages_text) > max_pages:
            raise DocumentFetchError(f"PDF escaneado: excede el máximo de {max_pages} páginas")
        raise PdfSinTextoError(_MSG_PDF_SIN_TEXTO)
    # Fuentes con la tabla de caracteres equivocada («ClÆusula»): ver el módulo.
    return reparar_paginas(pages_text)


def _texto_de_pagina(pdf: pypdfium2.PdfDocument, indice: int) -> str:
    """El texto de una página, con los saltos de línea como en el resto del corpus.

    PDFium separa las líneas con ``\\r\\n`` y une las que acaban en guion con un
    ``\\x02``: se devuelven a ``\\n`` y ``-\\n``, que es lo que esperan el
    troceado y la comparación de citas.
    """
    with closing(pdf[indice]) as pagina, closing(pagina.get_textpage()) as texto:
        crudo = str(texto.get_text_bounded())
    return crudo.replace("\r\n", "\n").replace("\x02", "-\n").strip()


def _tiene_texto(paginas: list[str]) -> bool:
    """¿El PDF tiene capa de texto? Detección de escaneado.

    No basta con «la cadena no está vacía»: un escaneado sale a menudo con
    restos sin contenido —saltos de página, guiones o puntos de la máquina que
    lo digitalizó, un número de página suelto en una cabecera estampada—. Se
    exigen al menos :data:`_MIN_LETRAS_CON_TEXTO` **letras** en el
    documento entero (las cifras no cuentan: la paginación estampada de un
    escaneo de cien páginas son doscientas cifras y ninguna palabra).
    """
    letras = 0
    for texto in paginas:
        letras += sum(1 for letra in texto if letra.isalpha())
        if letras >= _MIN_LETRAS_CON_TEXTO:
            return True
    return False


def _pdf_extraction_worker(
    content: bytes,
    max_pages: int,
    max_text_chars: int,
    result_connection: Connection[object, object],
) -> None:
    """Ejecuta el parser en un proceso aislado y devuelve solo texto o error.

    PDFium es código nativo que procesa estructuras controladas por terceros.
    Aislarlo permite terminar un parser bloqueado o excesivamente costoso, o que
    se caiga entero, sin comprometer al worker que procesa el lote completo.
    """
    try:
        result_connection.send(
            (
                "ok",
                _extract_pdf_pages_local(
                    content, max_pages=max_pages, max_text_chars=max_text_chars
                ),
            )
        )
    except Exception as exc:  # El padre convierte el error en DocumentFetchError.
        result_connection.send(("error", str(exc)))
    finally:
        result_connection.close()
