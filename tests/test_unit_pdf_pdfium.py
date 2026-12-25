"""Extracción de PDF con pypdfium2: lo que pypdf no leía (2026-12-25).

Los PDF se fabrican aquí con reportlab y, para cifrarlos o dañarlos, con pypdf,
que solo está en las dependencias de desarrollo.
"""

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
    """Solo lleva contraseña de propietario: 177 pliegos estaban así en ``error``."""
    assert TEXTO in _extraer(_cifrado(usuario=""))[0]


def test_un_cifrado_que_pide_contrasena_lo_dice():
    with pytest.raises(DocumentFetchError, match="pide una contraseña"):
        _extraer(_cifrado(usuario="secreta"))


def test_un_pliego_largo_con_texto_no_tiene_tope_de_paginas():
    assert len(_extraer(_pdf_de(6), max_pages=5)) == 6


def test_un_escaneado_largo_no_va_al_ocr():
    with pytest.raises(DocumentFetchError, match="PDF escaneado: excede el máximo de 5") as exc:
        _extraer(_pdf_de(6, con_texto=False), max_pages=5)
    assert not isinstance(exc.value, PdfSinTextoError)


def test_un_escaneado_corto_si_va():
    with pytest.raises(PdfSinTextoError):
        _extraer(_pdf_de(2, con_texto=False), max_pages=5)


def test_una_pagina_danada_queda_vacia_en_su_sitio(monkeypatch):
    original = _pdf._texto_de_pagina

    def _falla_la_segunda(pdf: Any, indice: int) -> str:
        if indice == 1:
            raise RuntimeError("Failed to load page.")
        return original(pdf, indice)

    monkeypatch.setattr(_pdf, "_texto_de_pagina", _falla_la_segunda)
    paginas = _extraer(_pdf_de(3))
    assert [bool(p) for p in paginas] == [True, False, True]
    assert paginas[2].startswith(f"{TEXTO} 3")


def test_todas_danadas_es_un_error_y_no_un_escaneado(monkeypatch):
    def _falla(_pdf: Any, _indice: int) -> str:
        raise RuntimeError("Failed to load page.")

    monkeypatch.setattr(_pdf, "_texto_de_pagina", _falla)
    with pytest.raises(DocumentFetchError, match="ninguna página") as exc:
        _extraer(_pdf_de(2))
    assert not isinstance(exc.value, PdfSinTextoError)


def test_hay_un_tope_de_paginas_tambien_con_texto(monkeypatch):
    monkeypatch.setattr(_pdf, "_MAX_PAGINAS", 2)
    with pytest.raises(DocumentFetchError, match="máximo de 2 páginas"):
        _extraer(_pdf_de(3))


def test_el_tope_de_texto_sigue_cortando():
    with pytest.raises(DocumentFetchError, match="máximo de texto"):
        _extraer(_pdf_de(3), max_chars=20)
