"""La ficha de oportunidad en PDF.

La regla del papel: **un bloque sin datos se omite con nota, no se rellena**. Un
one-pager con guiones se lee como que el producto no sabe nada; una nota que
dice qué falta y por qué se lee como trazabilidad (ADR-014 llevado al PDF).
"""

from __future__ import annotations

import io

import pytest
from pypdf import PdfReader

from services.ficha_pdf import BloqueFicha, FichaOportunidad, construir_pdf


def _pdf(*bloques: BloqueFicha, titulo: str = "Servicios SAP") -> bytes:
    return construir_pdf(
        FichaOportunidad(titulo=titulo, subtitulo="Oportunidad #1", bloques=list(bloques))
    )


def _texto(pdf: bytes) -> str:
    """El texto que ve un lector: los bytes crudos llevan el contenido comprimido."""
    return "\n".join(page.extract_text() or "" for page in PdfReader(io.BytesIO(pdf)).pages)


def test_sin_bloques_sigue_siendo_un_pdf_con_su_titulo() -> None:
    """Una oportunidad recién creada no tiene casi nada que contar."""
    pdf = _pdf(titulo="Mantenimiento SAP")
    assert pdf.startswith(b"%PDF-")
    assert pdf.rstrip().endswith(b"%%EOF")
    assert "Mantenimiento SAP" in _texto(pdf)


@pytest.mark.parametrize(
    ("bloque", "impreso"),
    [
        (BloqueFicha(titulo="Fecha", nota_vacio="Sin estimación: faltan datos."), "Sin estimación"),
        # Nunca un bloque en blanco: el hueco silencioso se lee como un cero.
        (BloqueFicha(titulo="Oferta"), "Sin datos suficientes"),
        (
            BloqueFicha(
                titulo="Fecha prevista",
                filas=[("Estimación", "2026-11-30")],
                procedencia="Sobre 12 adjudicaciones de los últimos 24 meses.",
            ),
            "24 meses",
        ),
        (BloqueFicha(titulo="Oferta", filas=[("Precio", "   ")]), "—"),
        # Las celdas se pintan tal cual: escaparlas imprimiría `&amp;`.
        (
            BloqueFicha(titulo="Expediente", filas=[("Órgano", "Obras & Servicios <S.A.>")]),
            "Obras & Servicios <S.A.>",
        ),
    ],
    ids=["nota", "sin_nota", "procedencia", "cadena_vacia", "signos_de_marcado"],
)
def test_lo_que_imprime_cada_bloque(bloque: BloqueFicha, impreso: str) -> None:
    assert impreso in _texto(_pdf(bloque))


def test_none_se_pinta_como_raya_y_no_como_none() -> None:
    texto = _texto(_pdf(BloqueFicha(titulo="Oferta", filas=[("Precio", None)])))  # type: ignore[list-item]  # es justo lo que se prueba
    assert "None" not in texto
    assert "—" in texto


def test_un_valor_larguisimo_se_recorta() -> None:
    pdf = _pdf(BloqueFicha(titulo="Expediente", filas=[("Título", "x" * 400)]))
    assert "x" * 300 not in _texto(pdf)


@pytest.mark.parametrize(
    "titulo",
    [
        "Suministro <b>urgente",
        'Obras <img src="/etc/passwd"/>',
        '<a href="https://x.example">pliego</a>',
        "Luz & gas",
    ],
)
def test_el_titulo_se_imprime_tal_cual_y_sin_enlaces_activos(titulo: str) -> None:
    """Seguridad: el título lo escribe quien publica el expediente, no el equipo."""
    pdf = _pdf(titulo=titulo)
    assert titulo in _texto(pdf)
    assert [a for p in PdfReader(io.BytesIO(pdf)).pages for a in p.get("/Annots") or []] == []
