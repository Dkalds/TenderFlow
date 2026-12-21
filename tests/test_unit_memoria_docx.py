"""La plantilla de Word de la memoria técnica (CU-39).

Se fija lo que la hace publicable: se abre como ``.docx`` válido aunque el
pliego traiga caracteres que XML no admite, no lleva ni una frase que el equipo
pueda confundir con texto propio fuera del estilo «Guía», y deja hueco debajo
de cada punto.
"""

from __future__ import annotations

import io
import xml.etree.ElementTree as ET
import zipfile

from scraper._document_extractors import _extract_docx_paginas
from services.memoria_organizacion import CitaOrganizacion
from services.rag.guion_oferta import GuionCriterio, GuionOferta, PuntoGuion
from services.rag.memoria_docx import componer_memoria
from shared.tender_facts import EvidenceRef

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _guion() -> GuionOferta:
    return GuionOferta(
        licitacion_id="EXP-1",
        criterios=[
            GuionCriterio(
                criterio="Metodología <y> plan & equipo",
                peso_pct=40,
                puntos=[
                    PuntoGuion(
                        # \x0b y \x00 salen de PDF reales y rompen el XML si pasan.
                        texto="Describir\x0b el\x00 plan.",
                        evidencia=[EvidenceRef(documento_id=7, page_number=3, quote="plan")],
                    ),
                    PuntoGuion(texto="Proponer un piloto.", sin_base=True),
                ],
                citas_organizacion=[
                    CitaOrganizacion(
                        attachment_id=11,
                        filename="Propuesta.pdf",
                        page_number=3,
                        cita="Migramos el ERP en nueve meses.",
                        pursuit_id=42,
                        licitacion_id="EXP-0",
                    )
                ],
            )
        ],
    )


def _parrafos(docx: bytes) -> list[tuple[str, str]]:
    """``(estilo, texto)`` de cada párrafo del cuerpo."""
    with zipfile.ZipFile(io.BytesIO(docx)) as archivo:
        raiz = ET.fromstring(archivo.read("word/document.xml"))  # noqa: S314 -- XML propio
    salida = []
    for p in raiz.iter(f"{_W}p"):
        estilo = p.find(f"{_W}pPr/{_W}pStyle")
        assert estilo is not None
        salida.append((estilo.attrib[f"{_W}val"], "".join(t.text or "" for t in p.iter(f"{_W}t"))))
    return salida


def test_lleva_criterio_puntos_citas_y_titulo() -> None:
    docx = componer_memoria(_guion(), {7: "ppt.pdf"}, titulo="Soporte del ERP")
    texto = "\n".join(_extract_docx_paginas(docx))
    assert "Soporte del ERP" in texto
    assert "1. Metodología <y> plan & equipo" in texto
    assert "Vale 40 puntos." in texto
    assert "Describir el plan. [ppt.pdf p. 3]" in texto
    assert "Proponer un piloto. [sin base en el pliego]" in texto
    assert "«Migramos el ERP en nueve meses.» [Propuesta.pdf p. 3]" in texto


def test_todas_las_partes_son_xml_valido() -> None:
    with zipfile.ZipFile(io.BytesIO(componer_memoria(_guion()))) as archivo:
        assert archivo.testzip() is None
        for nombre in archivo.namelist():
            ET.fromstring(archivo.read(nombre))  # noqa: S314 -- XML propio


def test_nada_redactado_fuera_de_la_guia_y_hueco_bajo_cada_punto() -> None:
    """D33: el cuerpo en estilo Normal sale vacío, y hay uno detrás de cada punto."""
    parrafos = _parrafos(componer_memoria(_guion()))
    assert all(texto == "" for estilo, texto in parrafos if estilo == "Normal")
    for punto in ("Describir el plan.", "Proponer un piloto."):
        indice = next(i for i, (_e, t) in enumerate(parrafos) if t.startswith(punto))
        assert parrafos[indice][0] == "Guia"
        assert parrafos[indice + 1] == ("Normal", "")


def test_sin_titulo_dice_el_expediente_y_un_fallo_de_citas_se_ve() -> None:
    fallido = _guion().model_copy(update={"citas_organizacion_fallidas": True})
    texto = "\n".join(_extract_docx_paginas(componer_memoria(fallido)))
    assert "Expediente EXP-1" in texto
    assert "No se pudieron consultar los documentos de tu organización" in texto
