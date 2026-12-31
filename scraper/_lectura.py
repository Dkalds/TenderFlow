"""Leer un documento en un proceso desechable, con un tope de memoria.

Aparte de ``scraper/document_fetcher.py`` por ese proceso: cada documento de
producción tiene el suyo, que importa el módulo de su función (con ``spawn``,
entero en cada documento; con ``forkserver``, una vez por lote), y este no
arrastra ni ``requests`` ni los circuitos ni el almacén de objetos.

Aquí no hay OCR: ``ocrmypdf`` es otro programa, con su plazo y su memoria, y lo
lanza quien pidió la lectura.
"""

from __future__ import annotations

import io
import os
import sys
import zipfile
from collections.abc import Callable, Iterator
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from config import settings
from observability.logging import get_logger
from scraper._document_extractors import (
    _TIPOS_DENTRO_DE_ZIP,
    _ZIP_EXTENSIONES,
    _ZIP_MAX_BYTES_POR_ENTRADA,
    _ZIP_MAX_ENTRADAS,
    CONTENT_TYPE_DOCX,
    CONTENT_TYPE_PDF,
    CONTENT_TYPE_XLSX,
    DocumentFetchError,
    ExtractorAusenteError,
    LecturaCortadaError,
    PdfSinTextoError,
    _extract_docx_paginas,
    _extract_odf_paginas,
    _extract_xlsx_paginas,
    _leer_entrada_acotada,
    _nombre_de_entrada,
    _resolver_content_type,
    _ruta_segura,
)
from scraper._pdf import _extract_pdf_pages_local, faltan_paginas

if TYPE_CHECKING:
    from multiprocessing.connection import Connection

log = get_logger(__name__)

#: Memoria virtual del proceso que lee un documento. La API comparte 2 GB con él.
#: El doble de lo que pide el más pesado de los medidos, un plano con un millón de
#: trazos (345 MiB, con ``spawn`` y con ``forkserver``).
MAX_MEMORIA_BYTES = 768 * 1024 * 1024


@dataclass(frozen=True)
class EntradaZip:
    """Un documento de dentro de un ZIP y lo que se leyó de él, o por qué no se pudo."""

    nombre: str
    leido: list[str] | DocumentFetchError
    #: El PDF, si le faltan páginas que podría leer el OCR.
    para_ocr: bytes | None = None


def leer(content: bytes, content_type: str) -> list[str]:
    """Texto por página de un documento que no es un ZIP."""
    if content_type == CONTENT_TYPE_PDF:
        return _extract_pdf_pages_local(
            content,
            max_pages=settings.MAX_DOCUMENT_PAGES,
            max_text_chars=settings.MAX_DOCUMENT_TEXT_CHARS,
        )
    if content_type == CONTENT_TYPE_DOCX:
        return _extract_docx_paginas(content)
    if content_type == CONTENT_TYPE_XLSX:
        return _extract_xlsx_paginas(content)
    return _extract_odf_paginas(content, content_type)


def leer_zip(content: bytes, desde: int = 0) -> Iterator[tuple[str, int] | EntradaZip]:
    """Lee los documentos de dentro de un ZIP, en orden alfabético y uno a uno.

    De cada uno da antes su nombre y cuántos quedan detrás: si el proceso se corta,
    quien lo lanzó sabe en cuál, y pide los siguientes con ``desde``.

    El orden hace que el resultado sea reproducible entre corridas: los offsets de
    ``documento_pages`` —y por tanto las citas ya persistidas— dependen de él.

    Límites (todos lanzan :class:`DocumentFetchError`, que deja la fila en
    ``error`` y no ``unsupported``: un ZIP hostil no es cobertura que falte):
    número de entradas (:data:`_ZIP_MAX_ENTRADAS`), tamaño descomprimido por
    entrada (:data:`_ZIP_MAX_BYTES_POR_ENTRADA`) y total
    (``MAX_DOCUMENT_SIZE_BYTES``) y ratio de compresión
    (:data:`scraper._document_extractors._ZIP_RATIO_MAX`). Profundidad 1: un ZIP
    dentro se ignora. Las rutas con ``..``, absolutas o de unidad se ignoran
    (:func:`_ruta_segura`).
    """
    try:
        archivo = zipfile.ZipFile(io.BytesIO(content))
    except MemoryError:
        raise
    except Exception as exc:
        raise DocumentFetchError(f"ZIP corrupto o ilegible: {exc}") from exc

    with archivo:
        entradas = [info for info in archivo.infolist() if not info.is_dir()]
        if len(entradas) > _ZIP_MAX_ENTRADAS:
            raise DocumentFetchError(
                f"ZIP con {len(entradas)} entradas supera el máximo de {_ZIP_MAX_ENTRADAS}"
            )

        documentos: list[tuple[zipfile.ZipInfo, str, str]] = []
        for info in sorted(entradas, key=lambda i: i.filename):
            nombre = _nombre_de_entrada(info)
            if not _ruta_segura(nombre):
                log.info("document_zip_entry_ruta_insegura", entry=nombre)
                continue
            tipo_por_extension = _ZIP_EXTENSIONES.get(PurePosixPath(nombre).suffix.lower())
            if tipo_por_extension is not None:
                documentos.append((info, nombre, tipo_por_extension))

        # Lo que leyó un proceso anterior sigue contando para el total.
        presupuesto = int(settings.MAX_DOCUMENT_SIZE_BYTES)
        presupuesto -= sum(info.file_size for info, _, _ in documentos[:desde])
        for numero, (info, nombre, tipo_por_extension) in enumerate(documentos[desde:], desde + 1):
            yield nombre, len(documentos) - numero
            if presupuesto <= 0:
                raise DocumentFetchError(
                    "El contenido descomprimido del ZIP supera "
                    f"{settings.MAX_DOCUMENT_SIZE_BYTES:,} bytes"
                )
            datos = _leer_entrada_acotada(
                archivo,
                info,
                tope=min(_ZIP_MAX_BYTES_POR_ENTRADA, presupuesto),
                que=f"Entrada {nombre!r} del ZIP",
            )
            presupuesto -= len(datos)
            # La firma decide, como en una descarga directa: un «.docx» que en
            # realidad es un ZIP cualquiera no se abre (eso sería recursión).
            tipo_interno = _resolver_content_type(datos, tipo_por_extension)
            if tipo_interno not in _TIPOS_DENTRO_DE_ZIP:
                yield EntradaZip(nombre, DocumentFetchError("no es un documento que se lea"))
                continue
            try:
                paginas = leer(datos, tipo_interno)
            except ExtractorAusenteError:
                # No es un adjunto roto: saltarlo dejaría el ZIP `extracted`
                # sin esa entrada, y ninguna pasada volvería a por ella. Hoy
                # ningún formato de dentro lo lanza (DOCX y OpenDocument se leen
                # con la biblioteca estándar); queda para el que lo necesite.
                raise
            except DocumentFetchError as exc:
                escaneado = isinstance(exc, PdfSinTextoError)
                yield EntradaZip(nombre, exc, datos if escaneado else None)
                continue
            incompleto = tipo_interno == CONTENT_TYPE_PDF and faltan_paginas(paginas)
            yield EntradaZip(nombre, paginas, datos if incompleto else None)


def por_piezas(funcion: Callable[..., object], argumentos: tuple[object, ...]) -> Iterator[object]:
    """Lo que da *funcion*, según lo va dando si es un generador."""
    resultado = funcion(*argumentos)
    if isinstance(resultado, Iterator):
        yield from resultado
    else:
        yield resultado


def _acotar_memoria() -> None:
    """Lo que pase del tope falla en este proceso, no en el contenedor."""
    # OpenBLAS (``openpyxl`` importa ``numpy``) reserva memoria por cada núcleo.
    os.environ["OPENBLAS_NUM_THREADS"] = "1"
    if sys.platform == "win32":
        return
    import resource

    _, duro = resource.getrlimit(resource.RLIMIT_AS)
    tope = MAX_MEMORIA_BYTES if duro == resource.RLIM_INFINITY else min(MAX_MEMORIA_BYTES, duro)
    resource.setrlimit(resource.RLIMIT_AS, (tope, tope))


def proceso_de_lectura(
    funcion: Callable[..., object],
    argumentos: tuple[object, ...],
    conexion: Connection[object, object],
) -> None:
    """Ejecuta *funcion* con la memoria acotada y manda lo que da, y al final ``fin`` o su error.

    Un documento es una estructura que controla un tercero. Leerlo aparte permite
    terminar un parser bloqueado o excesivamente costoso, o que se caiga entero,
    sin comprometer al worker que procesa el lote completo.
    """
    try:
        _acotar_memoria()
        for pieza in por_piezas(funcion, argumentos):
            conexion.send(("ok", pieza))
        conexion.send(("fin", None))
    except DocumentFetchError as exc:
        conexion.send(("error", exc))
    except MemoryError:
        conexion.send(
            ("error", LecturaCortadaError("Leer el documento pide más memoria de la permitida"))
        )
    except Exception as exc:  # El tipo puede no poder cruzar el ``Pipe``.
        conexion.send(("error", DocumentFetchError(str(exc))))
    finally:
        conexion.close()
