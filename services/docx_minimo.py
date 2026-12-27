"""Un ``.docx`` editable compuesto con ``zipfile``, sin dependencias.

Son seis ficheros XML de forma fija y no justifican una librería. Lo usan la
plantilla de la memoria técnica (``services/rag/memoria_docx.py``) y los
documentos administrativos del kit (``services/documentos_kit.py``).

Dos marcas para que quien edite sepa qué es suyo: el estilo «Guía», que en Word
se selecciona y se borra de una vez, y :func:`hueco`, resaltado en amarillo.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Iterable, Sequence
from html import escape

__all__ = ["CONTENT_TYPE_DOCX", "componer_docx", "hueco", "parrafo", "tabla"]

CONTENT_TYPE_DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

#: Lo que XML 1.0 no admite ni escapado. El texto de un PDF lo trae a veces.
_NO_XML = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")
_HUECO = re.compile(r"(\[Completar: [^\]]*\])")

_NS_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"
_NS_REL = "http://schemas.openxmlformats.org/package/2006/relationships"
_NS_DOC = "http://schemas.openxmlformats.org/officeDocument/2006/relationships"
_CABECERA = '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'

_TIPOS = (
    f'{_CABECERA}<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" '
    'ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    f'<Override PartName="/word/document.xml" ContentType="{CONTENT_TYPE_DOCX}.main+xml"/>'
    '<Override PartName="/word/styles.xml" ContentType="application/vnd.openxmlformats-'
    'officedocument.wordprocessingml.styles+xml"/>'
    '<Override PartName="/word/footer1.xml" ContentType="application/vnd.openxmlformats-'
    'officedocument.wordprocessingml.footer+xml"/>'
    '<Override PartName="/docProps/core.xml" '
    'ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
    "</Types>"
)
_RELS = (
    f'{_CABECERA}<Relationships xmlns="{_NS_REL}">'
    f'<Relationship Id="rId1" Type="{_NS_DOC}/officeDocument" Target="word/document.xml"/>'
    '<Relationship Id="rId2" Type="http://schemas.openxmlformats.org/package/2006/'
    'relationships/metadata/core-properties" Target="docProps/core.xml"/>'
    "</Relationships>"
)
_RELS_DOCUMENTO = (
    f'{_CABECERA}<Relationships xmlns="{_NS_REL}">'
    f'<Relationship Id="rId1" Type="{_NS_DOC}/styles" Target="styles.xml"/>'
    f'<Relationship Id="rId2" Type="{_NS_DOC}/footer" Target="footer1.xml"/>'
    "</Relationships>"
)
_PIE = (
    f'{_CABECERA}<w:ftr xmlns:w="{_NS_W}"><w:p><w:pPr><w:jc w:val="right"/></w:pPr>'
    '<w:fldSimple w:instr="PAGE"><w:r><w:t>1</w:t></w:r></w:fldSimple></w:p></w:ftr>'
)


def _estilo(identificador: str, nombre: str, formato: str, letra: str, extra: str = "") -> str:
    """Un estilo de párrafo basado en Normal."""
    return (
        f'<w:style w:type="paragraph" w:styleId="{identificador}"><w:name w:val="{nombre}"/>'
        f'<w:basedOn w:val="Normal"/>{extra}<w:qFormat/>'
        f"<w:pPr>{formato}</w:pPr><w:rPr>{letra}</w:rPr></w:style>"
    )


_SIGUE_NORMAL = '<w:next w:val="Normal"/>'
_ESTILOS = (
    f'{_CABECERA}<w:styles xmlns:w="{_NS_W}"><w:docDefaults><w:rPrDefault><w:rPr>'
    '<w:rFonts w:ascii="Calibri" w:hAnsi="Calibri" w:cs="Calibri"/><w:sz w:val="22"/>'
    '<w:lang w:val="es-ES"/></w:rPr></w:rPrDefault><w:pPrDefault><w:pPr>'
    '<w:spacing w:after="120" w:line="276" w:lineRule="auto"/></w:pPr></w:pPrDefault>'
    "</w:docDefaults>"
    '<w:style w:type="paragraph" w:default="1" w:styleId="Normal"><w:name w:val="Normal"/>'
    "<w:qFormat/></w:style>"
    + _estilo("Title", "Title", '<w:spacing w:after="80"/>', '<w:b/><w:sz w:val="44"/>')
    + _estilo("Subtitle", "Subtitle", '<w:spacing w:after="240"/>', '<w:sz w:val="26"/>')
    + _estilo(
        "Heading1",
        "heading 1",
        '<w:keepNext/><w:spacing w:before="360" w:after="120"/><w:outlineLvl w:val="0"/>',
        '<w:b/><w:sz w:val="30"/>',
        _SIGUE_NORMAL,
    )
    + _estilo(
        "Heading2",
        "heading 2",
        '<w:keepNext/><w:spacing w:before="240" w:after="80"/><w:outlineLvl w:val="1"/>',
        '<w:b/><w:sz w:val="24"/>',
        _SIGUE_NORMAL,
    )
    + _estilo(
        "Guia",
        "Guía",
        '<w:pBdr><w:left w:val="single" w:sz="12" w:space="8" w:color="A6A6A6"/></w:pBdr>'
        '<w:shd w:val="clear" w:color="auto" w:fill="F2F2F2"/>'
        '<w:spacing w:before="60" w:after="60"/><w:ind w:left="200"/>',
        '<w:i/><w:color w:val="595959"/><w:sz w:val="19"/>',
        _SIGUE_NORMAL,
    )
    + "</w:styles>"
)


def _limpio(texto: str) -> str:
    """El texto en una línea, sin lo que XML no admite y con ``&<>`` escapados."""
    return escape(" ".join(_NO_XML.sub("", texto).split()), quote=False)


def hueco(que: str) -> str:
    """La marca de un dato que falta; :func:`parrafo` la resalta."""
    return f"[Completar: {que}]"


def _tramo(texto: str) -> str:
    # Se limpia el párrafo entero antes de partirlo: por trozos se comería el
    # espacio que separa el hueco de su frase.
    formato = '<w:rPr><w:highlight w:val="yellow"/></w:rPr>' if _HUECO.fullmatch(texto) else ""
    return f'<w:r>{formato}<w:t xml:space="preserve">{texto}</w:t></w:r>'


def parrafo(texto: str = "", estilo: str = "Normal") -> str:
    tramos = "".join(_tramo(trozo) for trozo in _HUECO.split(_limpio(texto)) if trozo)
    return f'<w:p><w:pPr><w:pStyle w:val="{estilo}"/></w:pPr>{tramos}</w:p>'


def tabla(filas: Iterable[Sequence[str]], anchos: Sequence[int]) -> str:
    """Una tabla con bordes. ``anchos`` en vigésimas de punto; suman 9072 en A4."""
    bordes = "".join(
        f'<w:{lado} w:val="single" w:sz="4" w:space="0" w:color="A6A6A6"/>'
        for lado in ("top", "left", "bottom", "right", "insideH", "insideV")
    )
    cuerpo = "".join(
        "<w:tr>"
        + "".join(
            f'<w:tc><w:tcPr><w:tcW w:w="{ancho}" w:type="dxa"/></w:tcPr>{parrafo(celda)}</w:tc>'
            for celda, ancho in zip(fila, anchos, strict=True)
        )
        + "</w:tr>"
        for fila in filas
    )
    rejilla = "".join(f'<w:gridCol w:w="{ancho}"/>' for ancho in anchos)
    # El párrafo de cierre separa la tabla de lo siguiente: dos seguidas se funden en una.
    return (
        f'<w:tbl><w:tblPr><w:tblW w:w="{sum(anchos)}" w:type="dxa"/>'
        f"<w:tblBorders>{bordes}</w:tblBorders></w:tblPr>"
        f"<w:tblGrid>{rejilla}</w:tblGrid>{cuerpo}</w:tbl>{parrafo()}"
    )


def componer_docx(cuerpo: Iterable[str], *, titulo: str) -> bytes:
    """El fichero con los bloques de ``cuerpo`` (:func:`parrafo`, :func:`tabla`)."""
    documento = (
        f'{_CABECERA}<w:document xmlns:w="{_NS_W}" xmlns:r="{_NS_DOC}"><w:body>'
        + "".join(cuerpo)
        + '<w:sectPr><w:footerReference w:type="default" r:id="rId2"/>'
        '<w:pgSz w:w="11906" w:h="16838"/><w:pgMar w:top="1417" w:right="1417" '
        'w:bottom="1417" w:left="1417" w:header="708" w:footer="708" w:gutter="0"/></w:sectPr>'
        "</w:body></w:document>"
    )
    propiedades = (
        f"{_CABECERA}<cp:coreProperties "
        'xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
        'xmlns:dc="http://purl.org/dc/elements/1.1/">'
        f"<dc:title>{_limpio(titulo)}</dc:title>"
        "<dc:language>es-ES</dc:language></cp:coreProperties>"
    )
    salida = io.BytesIO()
    with zipfile.ZipFile(salida, "w", zipfile.ZIP_DEFLATED) as archivo:
        archivo.writestr("[Content_Types].xml", _TIPOS)
        archivo.writestr("_rels/.rels", _RELS)
        archivo.writestr("word/document.xml", documento)
        archivo.writestr("word/_rels/document.xml.rels", _RELS_DOCUMENTO)
        archivo.writestr("word/styles.xml", _ESTILOS)
        archivo.writestr("word/footer1.xml", _PIE)
        archivo.writestr("docProps/core.xml", propiedades)
    return salida.getvalue()
