"""La plantilla de la memoria técnica en Word, a partir del guion ya generado.

D33 sigue mandando: **no lleva una sola frase redactada**. Lleva la estructura
—un apartado por criterio— y, en el estilo «Guía», qué hay que cubrir, dónde lo
pide el pliego y los extractos literales de los documentos de la organización.
Debajo de cada punto queda un párrafo en blanco para el equipo.

Todo lo que no escribe el equipo va en ese único estilo a propósito: en Word se
selecciona entero («Seleccionar texto con formato similar») y se borra de una
vez antes de presentar.

El ``.docx`` se compone con ``zipfile``: son seis ficheros XML de forma fija y
no justifican una dependencia.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Mapping
from html import escape

from services.rag.guion_oferta import (
    CITAS_FALLIDAS,
    DE_TUS_DOCUMENTOS,
    SIN_BASE,
    GuionOferta,
    PuntoGuion,
    guion_para_descargar,
    origen_de_cita,
    referencias,
)

__all__ = ["CONTENT_TYPE_DOCX", "componer_memoria", "memoria_docx"]

CONTENT_TYPE_DOCX = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"

_AVISO = (
    "Lo que va en este formato es guía: bórralo antes de presentar. Los puntos salen del "
    "pliego y los propone la IA; contrasta cada uno con la página que cita."
)
_AVISO_SOBRES = (
    "Comprueba en el pliego qué va en cada sobre: adelantar aquí el precio u otro dato que se "
    "valora con fórmula puede dejar fuera la oferta."
)

#: Lo que XML 1.0 no admite ni escapado. El texto de un PDF lo trae a veces.
_NO_XML = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]")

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


def _estilo(identificador: str, nombre: str, parrafo: str, letra: str, extra: str = "") -> str:
    """Un estilo de párrafo basado en Normal."""
    return (
        f'<w:style w:type="paragraph" w:styleId="{identificador}"><w:name w:val="{nombre}"/>'
        f'<w:basedOn w:val="Normal"/>{extra}<w:qFormat/>'
        f"<w:pPr>{parrafo}</w:pPr><w:rPr>{letra}</w:rPr></w:style>"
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


def _parrafo(texto: str = "", estilo: str = "Normal") -> str:
    tramo = f'<w:r><w:t xml:space="preserve">{_limpio(texto)}</w:t></w:r>' if texto else ""
    return f'<w:p><w:pPr><w:pStyle w:val="{estilo}"/></w:pPr>{tramo}</w:p>'


def _guia_del_punto(punto: PuntoGuion, nombres: Mapping[int, str]) -> str:
    refs = SIN_BASE if punto.sin_base else referencias(punto, nombres)
    return f"{punto.texto} [{refs}]" if refs else punto.texto


def componer_memoria(
    guion: GuionOferta,
    nombres: Mapping[int, str] | None = None,
    *,
    titulo: str | None = None,
) -> bytes:
    """El ``.docx`` con un apartado por criterio y hueco para redactar cada punto.

    ``nombres`` traduce ``documento_id`` a nombre de fichero y ``titulo`` es el
    objeto del contrato; sin ellos salen el id y el número de expediente.
    """
    nombres = nombres or {}
    cuerpo = [
        _parrafo("Memoria técnica", "Title"),
        _parrafo(titulo or f"Expediente {guion.licitacion_id}", "Subtitle"),
        _parrafo(_AVISO, "Guia"),
        _parrafo(_AVISO_SOBRES, "Guia"),
    ]
    if guion.citas_organizacion_fallidas:
        cuerpo.append(_parrafo(CITAS_FALLIDAS, "Guia"))
    for numero, criterio in enumerate(guion.criterios, start=1):
        cuerpo.append(_parrafo(f"{numero}. {criterio.criterio}", "Heading1"))
        if criterio.peso_pct is not None:
            cuerpo.append(_parrafo(f"Vale {criterio.peso_pct:g} puntos.", "Guia"))
        if criterio.citas_organizacion:
            cuerpo.append(_parrafo(f"{DE_TUS_DOCUMENTOS}:", "Guia"))
            cuerpo.extend(
                _parrafo(f"«{cita.cita}» [{origen_de_cita(cita)}]", "Guia")
                for cita in criterio.citas_organizacion
            )
            # Sin él, los extractos y el primer punto se leen como un bloque.
            cuerpo.append(_parrafo())
        for punto in criterio.puntos:
            cuerpo.append(_parrafo(_guia_del_punto(punto, nombres), "Guia"))
            cuerpo.append(_parrafo())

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
        f"<dc:title>{_limpio(f'Memoria técnica — {guion.licitacion_id}')}</dc:title>"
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


def memoria_docx(licitacion_id: str, organization_id: int | None = None) -> bytes | None:
    """La plantilla del guion ya generado, o ``None`` si no lo hay. Nunca llama al LLM."""
    from db.repositories.licitaciones import LicitacionRepository

    descarga = guion_para_descargar(licitacion_id, organization_id)
    if descarga is None:
        return None
    guion, nombres = descarga
    filas = LicitacionRepository().get_by_ids([licitacion_id])
    return componer_memoria(guion, nombres, titulo=filas[0]["titulo"] if filas else None)
