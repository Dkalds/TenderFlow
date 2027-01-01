"""Texto de las primeras páginas de un PDF ajeno, leído en un proceso aparte.

PDFium es código nativo sobre un fichero que sube cualquiera: si se cuelga o se
cae, se lleva por delante este proceso y no la API. Los pliegos tienen el suyo
(``scraper/document_fetcher.py``), con OCR y lotes; aquí basta con leer un
certificado de dos páginas.
"""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

from shared.memoria import acotar_memoria

#: Un certificado dice qué es y hasta cuándo vale en las primeras.
MAX_PAGINAS = 4
#: Una página llena no pasa de unos miles.
MAX_CARACTERES_POR_PAGINA = 20_000
#: Un fichero pequeño puede pedir gigas al abrirse, y la API comparte memoria con él.
_MAX_MEMORIA_BYTES = 256 * 1024 * 1024
_ESPERA_SEGUNDOS = 15
_RAIZ = Path(__file__).resolve().parents[1]


def primeras_paginas(datos: bytes) -> list[str]:
    """Una cadena por página; vacía si no se pudo leer (escaneado, cifrado, roto)."""
    try:
        proceso = subprocess.run(
            [sys.executable, "-m", "shared.texto_pdf"],
            input=datos,
            capture_output=True,
            timeout=_ESPERA_SEGUNDOS,
            cwd=_RAIZ,
            check=True,
        )
    except (subprocess.TimeoutExpired, subprocess.CalledProcessError):
        return []
    return [str(pagina) for pagina in json.loads(proceso.stdout)]


def _leer(datos: bytes) -> list[str]:
    import pypdfium2 as pdfium

    pdf = pdfium.PdfDocument(datos)
    return [
        pdf[i].get_textpage().get_text_bounded().replace("\r\n", "\n")[:MAX_CARACTERES_POR_PAGINA]
        for i in range(min(len(pdf), MAX_PAGINAS))
    ]


if __name__ == "__main__":
    acotar_memoria(_MAX_MEMORIA_BYTES)
    json.dump(_leer(sys.stdin.buffer.read()), sys.stdout)
