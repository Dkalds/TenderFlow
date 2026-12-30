"""Accesibilidad de los PDFs que genera el producto.

Se comprueba lo que no necesita un validador PDF/UA. Que la estructura sea *buena*
(orden de lectura, encabezados) lo impone Typst al compilar con ``ua-1``: si una
plantilla lo rompe, no hay PDF.
"""

from __future__ import annotations

import io
from collections.abc import Callable

import pytest
from pypdf import PdfReader

from services.ficha_pdf import BloqueFicha, FichaOportunidad, construir_pdf
from services.pdf_tabular import construir_pdf_secciones, construir_pdf_tabular
from services.rag.guion_oferta import GuionCriterio, GuionOferta, PuntoGuion, a_pdf


def _ficha(texto: str, *bloques: BloqueFicha) -> bytes:
    return construir_pdf(
        FichaOportunidad(titulo=texto, subtitulo="Oportunidad #1", bloques=list(bloques))
    )


def _guion(texto: str) -> bytes:
    criterio = GuionCriterio(criterio=texto, puntos=[PuntoGuion(texto=texto, sin_base=True)])
    return a_pdf(GuionOferta(licitacion_id="EXP-1", criterios=[criterio]))


GENERADORES: dict[str, Callable[[str], bytes]] = {
    "tabular": lambda texto: construir_pdf_tabular([{"Órgano": texto}], texto),
    "secciones": lambda texto: construir_pdf_secciones(
        texto, [(None, [{"Órgano": texto}])], subtitulo="Últimos 7 días", pie="Fin"
    ),
    "ficha": lambda texto: _ficha(texto, BloqueFicha(texto, [(texto, texto)])),
    "guion": _guion,
}


def _texto(pdf: bytes) -> str:
    return " ".join(p.extract_text() or "" for p in PdfReader(io.BytesIO(pdf)).pages)


@pytest.mark.parametrize("generador", GENERADORES)
def test_todos_los_documentos_son_accesibles(generador: str) -> None:
    lector = PdfReader(io.BytesIO(GENERADORES[generador]("Servicios SAP")))
    raiz = lector.trailer["/Root"]
    # Sin `/Lang` un lector de pantalla no sabe en qué idioma leer.
    assert raiz.get("/Lang") == "es-ES"
    # El visor muestra el título y no el nombre del fichero.
    assert bool(raiz["/ViewerPreferences"].get_object()["/DisplayDocTitle"])
    assert lector.metadata.title
    assert lector.metadata.author == "TenderFlow"
    # Sin árbol de estructura el lector de pantalla no tiene orden de lectura.
    assert "/StructTreeRoot" in raiz
    assert bool(raiz["/MarkInfo"]["/Marked"])
    xmp = raiz["/Metadata"].get_object().get_data().decode("utf-8")
    assert "pdfuaid:part" in xmp
    assert "1" in xmp.split("pdfuaid:part", 1)[1][:20]


@pytest.mark.parametrize(
    ("generador", "asunto"), [("secciones", "Últimos 7 días"), ("ficha", "Oportunidad #1")]
)
def test_los_metadatos_llevan_el_titulo_y_el_subtitulo(generador: str, asunto: str) -> None:
    metadatos = PdfReader(io.BytesIO(GENERADORES[generador]("Servicios SAP"))).metadata
    assert (metadatos.title, metadatos.subject) == ("Servicios SAP", asunto)


def test_el_texto_de_terceros_sale_literal() -> None:
    """Un título de la fuente con sintaxis de Typst o HTML no se interpreta."""
    texto = _texto(_ficha('Lote #1 *SAP* <img src="/etc/passwd"/> = x $y$'))
    assert "#1 *SAP*" in texto
    assert '<img src="/etc/passwd"/>' in texto


#: Lo que la fuente embebida no tiene y llega de verdad: emoji en un nombre de
#: organización, la viñeta de Word (U+F0B7) en el texto de un pliego, un
#: nombre de empresa en CJK y un carácter de control del extractor. El
#: tailandés no lo quita el prefiltro: ejercita el reintento por carácter.
SIN_GLIFO = "Acme 😀 \uf0b7 punto 北京 Ltd ctrl\x07x ไทย"


@pytest.mark.parametrize("generador", ["tabular", "ficha", "guion"])
def test_un_caracter_sin_glifo_no_tumba_el_pdf(generador: str) -> None:
    """PDF/UA-1 prohíbe `.notdef` y Typst no genera el PDF: se sustituye."""
    texto = _texto(GENERADORES[generador](SIN_GLIFO))
    assert "Acme" in texto and "Ltd" in texto
    assert "ctrlx" in texto  # el de control se quita, no se sustituye
    assert "?" in texto


def test_el_pdf_tabular_conserva_acentos_al_extraerlo() -> None:
    assert "Ayuntamiento de Cádiz" in _texto(GENERADORES["tabular"]("Ayuntamiento de Cádiz"))
