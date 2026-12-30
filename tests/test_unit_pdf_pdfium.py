"""Extracción de PDF con pypdfium2: lo que pypdf no leía."""

from __future__ import annotations

import io
from typing import Any

import pytest
from pypdf import PdfReader, PdfWriter
from reportlab.pdfgen import canvas

from scraper import _pdf
from scraper._document_extractors import DocumentFetchError, PdfSinTextoError
from scraper._pdf import _extract_pdf_pages_local

TEXTO = "Clausula numero"


def _pdf_de(n: int, *, con_texto: bool = True) -> bytes:
    buffer = io.BytesIO()
    lienzo = canvas.Canvas(buffer)
    for i in range(1, n + 1):
        if con_texto:
            lienzo.drawString(72, 720, f"{TEXTO} {i}")
            lienzo.drawString(72, 700, "Segunda linea")
        else:
            lienzo.rect(72, 72, 100, 100)
        lienzo.showPage()
    lienzo.save()
    return buffer.getvalue()


def _cifrado(*, usuario: str) -> bytes:
    escritor = PdfWriter(clone_from=PdfReader(io.BytesIO(_pdf_de(1))))
    escritor.encrypt(usuario, "propietario", algorithm="RC4-128")
    salida = io.BytesIO()
    escritor.write(salida)
    return salida.getvalue()


def _extraer(contenido: bytes, *, max_pages: int = 250, max_chars: int = 100_000) -> list[str]:
    return _extract_pdf_pages_local(contenido, max_pages=max_pages, max_text_chars=max_chars)


def test_separa_las_lineas_como_el_resto_del_corpus():
    assert _extraer(_pdf_de(1)) == [f"{TEXTO} 1\nSegunda linea"]


def test_el_guion_de_corte_vuelve_a_ser_guion_y_salto():
    class _Texto:
        def get_text_bounded(self) -> str:
            return "adjudi\x02cacion\r\nfin"

        def close(self) -> None: ...

    class _Pagina:
        def get_textpage(self) -> _Texto:
            return _Texto()

        def close(self) -> None: ...

    assert _pdf._texto_de_pagina([_Pagina()], 0) == "adjudi-\ncacion\nfin"


def test_un_cifrado_que_cualquier_lector_abre_se_lee():
    """Solo lleva contraseña de propietario."""
    assert TEXTO in _extraer(_cifrado(usuario=""))[0]


def test_un_pliego_largo_con_texto_no_tiene_tope_de_paginas():
    assert len(_extraer(_pdf_de(6), max_pages=5)) == 6


@pytest.mark.parametrize(
    ("contenido", "limites", "motivo"),
    [
        (_cifrado(usuario="secreta"), {}, "pide una contraseña"),
        (
            _pdf_de(6, con_texto=False),
            {"max_pages": 5},
            "PDF escaneado: excede el máximo de 5",
        ),
        (_pdf_de(3), {"max_chars": 20}, "máximo de texto"),
    ],
    ids=["contrasena", "escaneado_largo", "demasiado_texto"],
)
def test_lo_que_no_se_puede_leer_lo_dice_y_no_va_al_ocr(contenido, limites, motivo):
    with pytest.raises(DocumentFetchError, match=motivo) as exc:
        _extraer(contenido, **limites)
    assert not isinstance(exc.value, PdfSinTextoError)


def test_un_escaneado_corto_si_va():
    with pytest.raises(PdfSinTextoError):
        _extraer(_pdf_de(2, con_texto=False), max_pages=5)


def _danar(monkeypatch, *danadas: int) -> None:
    original = _pdf._texto_de_pagina

    def _texto_de_pagina(pdf: Any, indice: int) -> str:
        if indice in danadas:
            raise RuntimeError("Failed to load page.")
        return original(pdf, indice)

    monkeypatch.setattr(_pdf, "_texto_de_pagina", _texto_de_pagina)


def test_una_pagina_danada_queda_vacia_en_su_sitio(monkeypatch):
    _danar(monkeypatch, 1)
    paginas = _extraer(_pdf_de(3))
    assert [bool(p) for p in paginas] == [True, False, True]
    assert paginas[2].startswith(f"{TEXTO} 3")


def test_todas_danadas_es_un_error_y_no_un_escaneado(monkeypatch):
    _danar(monkeypatch, 0, 1)
    with pytest.raises(DocumentFetchError, match="ninguna página") as exc:
        _extraer(_pdf_de(2))
    assert not isinstance(exc.value, PdfSinTextoError)


def test_hay_un_tope_de_paginas_tambien_con_texto(monkeypatch):
    monkeypatch.setattr(_pdf, "_MAX_PAGINAS", 2)
    with pytest.raises(DocumentFetchError, match="máximo de 2 páginas"):
        _extraer(_pdf_de(3))
