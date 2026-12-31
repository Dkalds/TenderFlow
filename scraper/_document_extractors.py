"""Extractores puros por formato (ODF, DOCX, XLSX, ZIP acotado y detección por firma)."""

from __future__ import annotations

import io
import zipfile
import zlib
from contextlib import closing
from dataclasses import dataclass
from datetime import datetime, time
from pathlib import PurePosixPath
from typing import NoReturn
from xml.parsers import expat  # nosemgrep -- se rechaza el DOCTYPE, ver «OpenDocument»

from config import settings

CONTENT_TYPE_PDF = "application/pdf"
CONTENT_TYPE_TEXT = "text/plain"
CONTENT_TYPE_DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
CONTENT_TYPE_XLSX = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
CONTENT_TYPE_ODT = "application/vnd.oasis.opendocument.text"
CONTENT_TYPE_ODS = "application/vnd.oasis.opendocument.spreadsheet"
CONTENT_TYPE_ODP = "application/vnd.oasis.opendocument.presentation"
CONTENT_TYPE_ZIP = "application/zip"

#: OpenDocument que se lee de ``content.xml`` con la biblioteca estándar. Los
#: tres comparten estructura (párrafos ``text:p``/``text:h`` y tablas), así que
#: los lee el mismo código: lo que cambia es dónde vive el texto, no cómo.
_ODF_TIPOS = frozenset({CONTENT_TYPE_ODT, CONTENT_TYPE_ODS, CONTENT_TYPE_ODP})

#: Los servidores de PLACSP no son consistentes con el content-type del ZIP;
#: estos tres son la misma cosa.
_ZIP_ALIASES = frozenset({CONTENT_TYPE_ZIP, "application/x-zip-compressed", "multipart/x-zip"})

_SUPPORTED_CONTENT_TYPES = frozenset(
    {
        CONTENT_TYPE_PDF,
        CONTENT_TYPE_TEXT,
        CONTENT_TYPE_DOCX,
        CONTENT_TYPE_XLSX,
        *_ODF_TIPOS,
        *_ZIP_ALIASES,
    }
)

#: Formatos que se extraen de dentro de un ZIP. Sin ZIP (profundidad 1) ni
#: ``text/plain`` (un ``léeme.txt`` no es un pliego).
_TIPOS_DENTRO_DE_ZIP = frozenset(
    {CONTENT_TYPE_PDF, CONTENT_TYPE_DOCX, CONTENT_TYPE_XLSX, *_ODF_TIPOS}
)


def supported_content_types() -> frozenset[str]:
    """Content-types que este módulo sabe extraer.

    Se expone para que el despacho de :func:`_extraer_paginas_de_tipo` y la
    lista declarada no puedan divergir sin que un test lo note: hasta S8 la
    lista era una constante que nadie comparaba con el código que la
    implementaba.
    """
    return _SUPPORTED_CONTENT_TYPES


#: Párrafos por página lógica en DOCX/OpenDocument.
_PARRAFOS_POR_PAGINA_LOGICA = 40


def _max_parrafos() -> int:
    """Los párrafos que caben en ``MAX_DOCUMENT_PAGES``: los siguientes no se leen."""
    return settings.MAX_DOCUMENT_PAGES * _PARRAFOS_POR_PAGINA_LOGICA


def _acotar_lo_leido(caracteres: int) -> None:
    """Corta por lo leído, espacios incluidos: cuesta lo mismo aunque luego se recorte.

    Diez veces el tope del texto que queda: un listado exportado a ancho fijo es
    casi todo relleno y se tiene que poder leer.
    """
    if caracteres > 10 * settings.MAX_DOCUMENT_TEXT_CHARS:
        raise DocumentFetchError("El documento excede el máximo de texto extraíble permitido")


#: Entradas máximas de un ZIP.
_ZIP_MAX_ENTRADAS = 50

#: Entradas del directorio central, de cualquier ZIP, con las que aún se abre para
#: saber su formato: ``zipfile`` lo carga entero.
_ZIP_MAX_DIRECTORIO = 10_000

#: Lo que lanza ``zipfile`` con un ZIP roto, cifrado o de una versión que no lee.
_ZIP_ILEGIBLE = (zipfile.BadZipFile, zlib.error, EOFError, OSError, ValueError, RuntimeError)

#: Bytes descomprimidos máximos de UNA entrada (y del ``content.xml`` / ``word/document.xml``).
_ZIP_MAX_BYTES_POR_ENTRADA = 25 * 1024 * 1024

#: Texto de todas las entradas de un ZIP juntas: cinco veces el máximo de un
#: documento, unas 3.500 páginas densas. Vuelve entero al proceso que lo pidió.
_ZIP_MAX_CARACTERES = 10_000_000

#: Ratio máximo descomprimido/comprimido de una entrada.
_ZIP_RATIO_MAX = 100

#: Por debajo de este tamaño descomprimido el ratio no se mira.
_ZIP_RATIO_UMBRAL_BYTES = 1024 * 1024

#: Tamaño de cada lectura al descomprimir una entrada.
_ZIP_BLOQUE_LECTURA = 1024 * 1024

#: Extensiones que se procesan dentro de un ZIP. Sin recursión.
_ZIP_EXTENSIONES = {
    ".pdf": CONTENT_TYPE_PDF,
    ".docx": CONTENT_TYPE_DOCX,
    ".xlsx": CONTENT_TYPE_XLSX,
    ".xlsm": CONTENT_TYPE_XLSX,
    ".odt": CONTENT_TYPE_ODT,
    ".ods": CONTENT_TYPE_ODS,
    ".odp": CONTENT_TYPE_ODP,
}

#: Bandera de la cabecera ZIP que declara el nombre en UTF-8 (bit 11).
_ZIP_FLAG_UTF8 = 0x800

#: Firma de un contenedor ZIP (``.zip``, ``.docx``, ``.odt``, ``.xlsx``…).
_FIRMA_ZIP = b"PK\x03\x04"
_FIRMA_ENTRADA_DE_DIRECTORIO = b"PK\x01\x02"
_FIRMA_PDF = b"%PDF-"

#: Formatos sin extractor que llegan declarados como PDF: sin mirar la firma se
#: contaban como «PDF corrupto». OLE es el contenedor de ``.doc`` y ``.xls``.
_FIRMAS_SIN_EXTRACTOR = (
    (b"Rar!\x1a\x07", "application/x-rar-compressed"),
    (b"7z\xbc\xaf\x27\x1c", "application/x-7z-compressed"),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1", "application/x-ole-storage"),
)


@dataclass(frozen=True)
class PaginaExtraida:
    """Una página lógica y si su texto lo produjo el OCR.

    Gemela de ``db.repositories.documentos.DocumentoPagina``, que es el tipo
    que persiste el repositorio. Se duplica el par de campos —y no se importa
    aquel— para no meter un import de ``db/`` en el árbol de módulos de
    ``scraper/`` en tiempo de carga.
    """

    texto: str
    ocr: bool = False


class DocumentFetchError(RuntimeError):
    """Fallo recuperable de extracción (PDF corrupto, PDF sin texto ni OCR,
    ZIP que excede los límites). Distinto de fallos de descarga (red/SSRF/
    tamaño), que se propagan como la excepción original del transporte."""


class LecturaCortadaError(DocumentFetchError):
    """El documento agotó el tiempo o la memoria del proceso que lo leía."""


class PdfSinTextoError(DocumentFetchError):
    """PDF sin capa de texto (escaneado) que el OCR no pudo leer."""


class UnsupportedDocumentError(DocumentFetchError):
    """El formato no se sabe leer: no es un fallo, es cobertura que falta."""

    # Con valor por defecto para que cruce el ``Pipe`` del proceso que lee: ``pickle``
    # la reconstruye solo con el mensaje y después repone el atributo.
    def __init__(self, mensaje: str, *, content_type: str | None = None) -> None:
        super().__init__(mensaje)
        self.content_type = content_type


class ExtractorAusenteError(UnsupportedDocumentError):
    """El formato se sabe leer, pero no en este proceso: falta su dependencia."""


# ── Páginas lógicas (DOCX y OpenDocument) ─────────────────────────────────


def _agrupar_en_paginas_logicas(parrafos: list[str]) -> list[str]:
    """Agrupa párrafos en páginas lógicas."""
    utiles = [p.strip() for p in parrafos if p and p.strip()]
    if not utiles:
        return []
    paginas: list[str] = []
    for inicio in range(0, len(utiles), _PARRAFOS_POR_PAGINA_LOGICA):
        paginas.append("\n".join(utiles[inicio : inicio + _PARRAFOS_POR_PAGINA_LOGICA]))
        if len(paginas) >= settings.MAX_DOCUMENT_PAGES:
            break
    total = sum(len(p) for p in paginas)
    if total > settings.MAX_DOCUMENT_TEXT_CHARS:
        raise DocumentFetchError("El documento excede el máximo de texto extraíble permitido")
    return paginas


# ── Lectura segura de entradas ZIP ─────────────────────────────────────────


def _leer_entrada_acotada(
    archivo: zipfile.ZipFile,
    info: zipfile.ZipInfo,
    *,
    tope: int,
    que: str,
    ratio_umbral_bytes: int | None = None,
) -> bytes:
    """Descomprime una entrada sin fiarse de lo que declara su cabecera.

    ``file_size`` lo escribe quien construyó el ZIP: si ya confiesa el exceso
    se rechaza sin descomprimir, pero si miente la lectura misma va acotada
    (se pide un byte más que el tope, para detectar el exceso sin
    materializarlo). El ratio se mide contra ``compress_size``.
    """
    if info.file_size > tope:
        raise DocumentFetchError(
            f"{que}: el tamaño descomprimido declarado ({info.file_size:,} bytes) "
            f"supera {tope:,} bytes"
        )
    umbral_ratio = _ZIP_RATIO_UMBRAL_BYTES if ratio_umbral_bytes is None else ratio_umbral_bytes
    comprimido = max(int(info.compress_size), 1)
    bloques: list[bytes] = []
    leidos = 0
    try:
        with archivo.open(info) as fh:
            while True:
                bloque = fh.read(min(_ZIP_BLOQUE_LECTURA, tope + 1 - leidos))
                if not bloque:
                    break
                bloques.append(bloque)
                leidos += len(bloque)
                if leidos > tope:
                    raise DocumentFetchError(
                        f"{que}: el contenido descomprimido supera {tope:,} bytes"
                    )
                if leidos > umbral_ratio and leidos / comprimido > _ZIP_RATIO_MAX:
                    raise DocumentFetchError(
                        f"{que}: ratio de compresión superior a {_ZIP_RATIO_MAX}:1 "
                        "(posible zip bomb)"
                    )
    except DocumentFetchError:
        raise
    except _ZIP_ILEGIBLE as exc:
        raise DocumentFetchError(f"{que}: entrada ilegible: {exc}") from exc
    return b"".join(bloques)


def _nombre_de_entrada(info: zipfile.ZipInfo) -> str:
    """El nombre real de la entrada, también cuando el ZIP no declara UTF-8."""
    nombre = info.filename
    if info.flag_bits & _ZIP_FLAG_UTF8:
        return nombre
    try:
        return nombre.encode("cp437").decode("utf-8")
    except UnicodeError:
        return nombre


def _ruta_segura(nombre: str) -> bool:
    """¿Es una ruta relativa normal, sin ``..``, absoluta ni de unidad?"""
    nombre = nombre.replace("\\", "/")
    if not nombre or nombre.startswith("/"):
        return False
    partes = PurePosixPath(nombre).parts
    if not partes or ":" in partes[0]:
        return False
    if any(parte == ".." for parte in partes):
        return False
    return partes[0] != "__MACOSX" and not partes[-1].startswith("._")


def _separador_de_entrada(nombre: str) -> str:
    """Línea que abre las páginas de cada entrada del ZIP."""
    return f"── {nombre} ──"


# ── OpenDocument con la biblioteca estándar (ODT, ODS, ODP) ────────────────

_NS_TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
_NS_TABLE = "urn:oasis:names:tc:opendocument:xmlns:table:1.0"
_NS_OFFICE = "urn:oasis:names:tc:opendocument:xmlns:office:1.0"

_SEP_NS = " "

_ODF_PARRAFOS = frozenset({f"{_NS_TEXT} p", f"{_NS_TEXT} h"})
_ODF_FILA = f"{_NS_TABLE} table-row"
_ODF_CELDAS = frozenset({f"{_NS_TABLE} table-cell", f"{_NS_TABLE} covered-table-cell"})
_ODF_ESPACIO = f"{_NS_TEXT} s"
_ODF_TAB = f"{_NS_TEXT} tab"
_ODF_SALTO = f"{_NS_TEXT} line-break"
_ODF_ATRIBUTO_REPETICION = f"{_NS_TEXT} c"
_ODF_IGNORADOS = frozenset(
    {
        f"{_NS_TEXT} tracked-changes",
        f"{_NS_OFFICE} annotation",
        f"{_NS_OFFICE} annotation-end",
    }
)
_ODF_MAX_ESPACIOS = 1000


class _PaginasLlenas(Exception):
    """No es un fallo: ya hay :func:`_max_parrafos` párrafos y se deja de leer."""


class _LectorOdf:
    """Recorre ``content.xml`` y deja los párrafos en orden documental."""

    def __init__(self) -> None:
        self.parrafos: list[str] = []
        self._buffers: list[list[str]] = []
        self._filas: list[list[str]] = []
        self._celdas: list[list[str]] = []
        self._ignorando = 0
        self._caracteres = 0

    def _anotar(self, texto: str) -> None:
        """Añade texto al párrafo abierto. Cuenta aquí: después se recorta y se junta."""
        self._caracteres += len(texto)
        _acotar_lo_leido(self._caracteres)
        self._buffers[-1].append(texto)

    def _emitir(self, texto: str) -> None:
        texto = texto.strip()
        if not texto:
            return
        if self._celdas:
            self._celdas[-1].append(texto)
            return
        self.parrafos.append(texto)
        if len(self.parrafos) >= _max_parrafos():
            raise _PaginasLlenas

    def inicio(self, nombre: str, atributos: dict[str, str]) -> None:
        if self._ignorando or nombre in _ODF_IGNORADOS:
            self._ignorando += 1
            return
        if nombre in _ODF_PARRAFOS:
            self._buffers.append([])
        elif nombre == _ODF_FILA:
            self._filas.append([])
        elif nombre in _ODF_CELDAS:
            self._celdas.append([])
        elif self._buffers and nombre == _ODF_ESPACIO:
            try:
                repeticiones = int(atributos.get(_ODF_ATRIBUTO_REPETICION, "1"))
            except ValueError:
                repeticiones = 1
            self._anotar(" " * max(1, min(repeticiones, _ODF_MAX_ESPACIOS)))
        elif self._buffers and nombre == _ODF_TAB:
            self._anotar("\t")
        elif self._buffers and nombre == _ODF_SALTO:
            self._anotar("\n")

    def fin(self, nombre: str) -> None:
        if self._ignorando:
            self._ignorando -= 1
            return
        if nombre in _ODF_PARRAFOS and self._buffers:
            self._emitir("".join(self._buffers.pop()))
        elif nombre in _ODF_CELDAS and self._celdas:
            celda = " ".join(self._celdas.pop())
            if self._filas:
                self._filas[-1].append(celda)
        elif nombre == _ODF_FILA and self._filas:
            self._emitir(" | ".join(c for c in self._filas.pop() if c))

    def texto(self, datos: str) -> None:
        if not self._ignorando and self._buffers:
            self._anotar(datos)


def _rechazar_dtd(*_args: object) -> NoReturn:
    raise DocumentFetchError(
        "XML del documento con DOCTYPE: rechazado (ni OpenDocument ni Office Open "
        "XML declaran DTD; solo serviría para expandir entidades)"
    )


def _parrafos_de_xml(xml: bytes, lector: _LectorOdf, formato: str) -> list[str]:
    """Pasa ``xml`` por ``expat`` con el DOCTYPE rechazado y devuelve los párrafos."""
    parser = expat.ParserCreate(namespace_separator=_SEP_NS)
    parser.buffer_text = True
    parser.StartDoctypeDeclHandler = _rechazar_dtd
    parser.EntityDeclHandler = _rechazar_dtd
    parser.ExternalEntityRefHandler = _rechazar_dtd
    parser.StartElementHandler = lector.inicio
    parser.EndElementHandler = lector.fin
    parser.CharacterDataHandler = lector.texto
    try:
        parser.Parse(xml, True)
    except _PaginasLlenas:
        pass
    except expat.ExpatError as exc:
        raise DocumentFetchError(f"{formato} corrupto o ilegible: {exc}") from exc
    return lector.parrafos


def _parrafos_de_content_xml(xml: bytes) -> list[str]:
    """Párrafos de un ``content.xml`` (ver :class:`_LectorOdf`)."""
    return _parrafos_de_xml(xml, _LectorOdf(), "ODT")


def _extract_odf_paginas(content: bytes, content_type: str = CONTENT_TYPE_ODT) -> list[str]:
    """Párrafos de un OpenDocument, agrupados con la misma convención que el DOCX."""
    formato = {CONTENT_TYPE_ODS: "ODS", CONTENT_TYPE_ODP: "ODP"}.get(content_type, "ODT")
    try:
        archivo = zipfile.ZipFile(io.BytesIO(content))
    except _ZIP_ILEGIBLE as exc:
        raise DocumentFetchError(f"{formato} corrupto o ilegible: {exc}") from exc
    with archivo:
        try:
            info = archivo.getinfo("content.xml")
        except KeyError as exc:
            raise DocumentFetchError(f"{formato} sin content.xml") from exc
        xml = _leer_entrada_acotada(
            archivo,
            info,
            tope=min(_ZIP_MAX_BYTES_POR_ENTRADA, int(settings.MAX_DOCUMENT_SIZE_BYTES)),
            que=f"content.xml del {formato}",
        )

    paginas = _agrupar_en_paginas_logicas(_parrafos_de_content_xml(xml))
    if not paginas:
        raise DocumentFetchError(f"{formato} sin texto extraíble")
    return paginas


# ── DOCX con la biblioteca estándar ────────────────────────────────────────

_NS_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_NS_MC = "http://schemas.openxmlformats.org/markup-compatibility/2006"
_NS_MATH = "http://schemas.openxmlformats.org/officeDocument/2006/math"

#: Parte principal del documento. shortcut: no se resuelve por
#: ``_rels/.rels``; Word, LibreOffice y Google Docs la escriben siempre aquí.
#: Si aparece un DOCX que la nombre de otra forma, seguir la relación
#: ``officeDocument``.
_DOCX_PARTE_PRINCIPAL = "word/document.xml"

_DOCX_TEXTOS = frozenset({f"{_NS_W} t", f"{_NS_MATH} t"})
_DOCX_TABS = frozenset({f"{_NS_W} tab", f"{_NS_W} ptab"})
_DOCX_SALTOS = frozenset({f"{_NS_W} br", f"{_NS_W} cr"})
_DOCX_GUION = f"{_NS_W} noBreakHyphen"
_DOCX_IGNORADOS = frozenset(
    {
        f"{_NS_W} pPr",
        f"{_NS_W} del",
        f"{_NS_W} moveFrom",
        f"{_NS_MC} Fallback",
    }
)

_DOCX_SDT = f"{_NS_W} sdt"
_DOCX_SDT_CONTENIDO = f"{_NS_W} sdtContent"
_DOCX_SDT_MARCADOR = f"{_NS_W} showingPlcHdr"
_DOCX_SDT_GALERIA = f"{_NS_W} docPartGallery"
_DOCX_GALERIA_INDICE = "Table of Contents"


class _LectorDocx(_LectorOdf):
    """Recorre ``word/document.xml`` con las convenciones de :class:`_LectorOdf`."""

    def __init__(self) -> None:
        super().__init__()
        self._en_texto = 0
        self._sdt_saltar: list[bool] = []

    def inicio(self, nombre: str, atributos: dict[str, str]) -> None:
        if self._ignorando or nombre in _DOCX_IGNORADOS:
            self._ignorando += 1
            return
        if nombre == _DOCX_SDT:
            self._sdt_saltar.append(False)
        elif self._sdt_saltar and (
            nombre == _DOCX_SDT_MARCADOR
            or (
                nombre == _DOCX_SDT_GALERIA
                and atributos.get(f"{_NS_W} val") == _DOCX_GALERIA_INDICE
            )
        ):
            self._sdt_saltar[-1] = True
        elif nombre == _DOCX_SDT_CONTENIDO and self._sdt_saltar and self._sdt_saltar[-1]:
            self._ignorando += 1
        elif nombre == f"{_NS_W} p":
            self._buffers.append([])
        elif nombre == f"{_NS_W} tr":
            self._filas.append([])
        elif nombre == f"{_NS_W} tc":
            self._celdas.append([])
        elif nombre in _DOCX_TEXTOS:
            self._en_texto += 1
        elif self._buffers and nombre in _DOCX_TABS:
            self._anotar("\t")
        elif self._buffers and nombre in _DOCX_SALTOS:
            self._anotar("\n")
        elif self._buffers and nombre == _DOCX_GUION:
            self._anotar("-")

    def fin(self, nombre: str) -> None:
        if self._ignorando:
            self._ignorando -= 1
            return
        if nombre == _DOCX_SDT and self._sdt_saltar:
            self._sdt_saltar.pop()
        elif nombre in _DOCX_TEXTOS:
            self._en_texto = max(0, self._en_texto - 1)
        elif nombre == f"{_NS_W} p" and self._buffers:
            self._emitir("".join(self._buffers.pop()))
        elif nombre == f"{_NS_W} tc" and self._celdas:
            celda = " ".join(self._celdas.pop())
            if self._filas:
                self._filas[-1].append(celda)
        elif nombre == f"{_NS_W} tr" and self._filas:
            self._emitir(" | ".join(c for c in self._filas.pop() if c))

    def texto(self, datos: str) -> None:
        if not self._ignorando and self._en_texto and self._buffers:
            self._anotar(datos)


def _extract_docx_paginas(content: bytes) -> list[str]:
    """Párrafos y filas de tabla de un ``.docx``, en orden documental y agrupados en
    páginas lógicas.
    """
    try:
        archivo = zipfile.ZipFile(io.BytesIO(content))
    except _ZIP_ILEGIBLE as exc:
        raise DocumentFetchError(f"DOCX corrupto o ilegible: {exc}") from exc
    with archivo:
        try:
            info = archivo.getinfo(_DOCX_PARTE_PRINCIPAL)
        except KeyError as exc:
            raise DocumentFetchError(f"DOCX sin {_DOCX_PARTE_PRINCIPAL}") from exc
        xml = _leer_entrada_acotada(
            archivo,
            info,
            tope=min(_ZIP_MAX_BYTES_POR_ENTRADA, int(settings.MAX_DOCUMENT_SIZE_BYTES)),
            que=f"{_DOCX_PARTE_PRINCIPAL} del DOCX",
        )

    paginas = _agrupar_en_paginas_logicas(_parrafos_de_xml(xml, _LectorDocx(), "DOCX"))
    if not paginas:
        raise DocumentFetchError("DOCX sin texto extraíble")
    return paginas


# ── Excel (XLSX) ───────────────────────────────────────────────────────────

#: Columnas que se leen de cada fila. Sin tope, una sola celda en la última
#: columna de Excel obliga a recorrer 16.384 por fila.
_XLSX_MAX_COLUMNAS = 200

#: Filas que se recorren del libro entero, vacías incluidas: ``openpyxl`` rellena
#: las que faltan, y un libro de 5 KB puede declarar 100.000 en cada hoja.
_XLSX_MAX_FILAS = 100_000


def _texto_de_celda(valor: object) -> str:
    """El valor de una celda sin el ruido con el que Excel guarda números y fechas.

    Un texto sale tal cual, sin recortar: quien llama cuenta antes lo que ocupa.
    """
    if isinstance(valor, datetime):
        return valor.date().isoformat() if valor.time() == time() else valor.isoformat(" ")
    if isinstance(valor, float):
        return f"{valor:.6f}".rstrip("0").rstrip(".")
    return "" if valor is None else str(valor)


def _validar_partes_xlsx(content: bytes) -> None:
    """Acota lo que ``openpyxl`` va a descomprimir y rechaza el DOCTYPE.

    ``openpyxl`` abre el ZIP por su cuenta, así que los topes se comprueban antes
    con la misma lectura que usan los demás formatos. El ratio no se mira: una hoja
    con miles de celdas vacías con formato comprime legítimamente más de 100:1.
    Se miran todas las entradas: qué parte es una hoja lo dicen las relaciones del
    libro, no la extensión.
    """
    presupuesto = int(settings.MAX_DOCUMENT_SIZE_BYTES)
    with zipfile.ZipFile(io.BytesIO(content)) as archivo:
        for info in archivo.infolist():
            xml = _leer_entrada_acotada(
                archivo,
                info,
                tope=presupuesto,
                que=f"{info.filename} del XLSX",
                ratio_umbral_bytes=presupuesto,
            )
            presupuesto -= len(xml)
            if b"<!DOCTYPE" in xml or "<!DOCTYPE".encode("utf-16-le") in xml:
                _rechazar_dtd()


def _extract_xlsx_paginas(content: bytes) -> list[str]:
    """Filas de las hojas visibles, agrupadas en páginas lógicas como las del ODS.

    Cada hoja abre con una línea que dice su nombre. De una fórmula se lee el
    resultado que guardó Excel, no la fórmula.
    """
    import openpyxl

    parrafos: list[str] = []
    quedan_filas = _XLSX_MAX_FILAS
    caracteres = 0
    try:
        _validar_partes_xlsx(content)
        libro = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
        with closing(libro):
            for hoja in libro.worksheets:
                if hoja.sheet_state != "visible" or not quedan_filas:
                    continue
                if len(parrafos) >= _max_parrafos():
                    break
                filas = hoja.iter_rows(
                    max_row=quedan_filas, max_col=_XLSX_MAX_COLUMNAS, values_only=True
                )
                lineas: list[str] = []
                for fila in filas:
                    quedan_filas -= 1
                    crudas = [_texto_de_celda(valor) for valor in fila]
                    # Antes de recortarlas y unirlas: el tope cuenta lo que se recorre.
                    caracteres += sum(map(len, crudas))
                    _acotar_lo_leido(caracteres)
                    if celdas := [texto for cruda in crudas if (texto := cruda.strip())]:
                        lineas.append(" | ".join(celdas))
                        if len(parrafos) + len(lineas) >= _max_parrafos():
                            break
                if lineas:
                    parrafos += [_separador_de_entrada(hoja.title), *lineas]
    except (DocumentFetchError, MemoryError):
        raise
    except Exception as exc:
        # openpyxl lanza tipos variados ante un libro mal formado.
        raise DocumentFetchError(f"XLSX corrupto o ilegible: {exc}") from exc

    paginas = _agrupar_en_paginas_logicas(parrafos)
    if not paginas:
        raise DocumentFetchError("XLSX sin texto extraíble")
    return paginas


# ── Detección del formato por firma ────────────────────────────────────────


def _resolver_content_type(content: bytes, declarado: str | None) -> str | None:
    """El formato **real** del binario, no el que declara el servidor."""
    if content.startswith(_FIRMA_PDF):
        return CONTENT_TYPE_PDF
    if content.startswith(_FIRMA_ZIP):
        if content.count(_FIRMA_ENTRADA_DE_DIRECTORIO) > _ZIP_MAX_DIRECTORIO:
            return CONTENT_TYPE_ZIP  # Quien lo lea lo rechaza por número de entradas.
        try:
            with zipfile.ZipFile(io.BytesIO(content)) as archivo:
                nombres = set(archivo.namelist())
                if "word/document.xml" in nombres:
                    return CONTENT_TYPE_DOCX
                if "mimetype" in nombres:
                    with archivo.open("mimetype") as fh:
                        mimetype = fh.read(100).decode("ascii", errors="replace").strip()
                    if mimetype in _ODF_TIPOS:
                        return mimetype
                if "xl/workbook.xml" in nombres:
                    return CONTENT_TYPE_XLSX
                if any(nombre.startswith(("xl/", "ppt/")) for nombre in nombres):
                    return declarado
        except _ZIP_ILEGIBLE:
            return CONTENT_TYPE_ZIP  # Quien lo lea dice por qué no se puede.
        return CONTENT_TYPE_ZIP
    if declarado is None or declarado in _SUPPORTED_CONTENT_TYPES:
        for firma, tipo in _FIRMAS_SIN_EXTRACTOR:
            if content.startswith(firma):
                return tipo
    return declarado
