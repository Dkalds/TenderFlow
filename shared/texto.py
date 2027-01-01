"""Limpieza de texto y plegado para comparar sin tildes.

Había nueve copias de «NFKD y quitar los diacríticos», y una (la de las
menciones) usaba NFD, que no pliega los caracteres de compatibilidad («º»,
«ﬁ»). ``sin_tildes`` es la única; ``config.keywords.plegar`` queda como gemela porque
``config`` está por debajo de ``shared`` y no puede importarla (AGENTS.md §2).
"""

from __future__ import annotations

import re
import unicodedata

_NO_XML_RE = re.compile("[^\t\n\r\x20-\ud7ff\ue000-\ufffd\U00010000-\U0010ffff]+")


def sin_controles(texto: str) -> str:
    """Cambia por un espacio lo que XML 1.0 no admite ni escapado.

    Un Excel, un DOCX o un feed no se pueden escribir con esos caracteres. El
    espacio evita pegar dos palabras: el U+000B es el salto manual de Word.
    """
    return _NO_XML_RE.sub(" ", texto)


def sin_tildes(texto: str) -> str:
    """Quita los diacríticos sin tocar mayúsculas: «Administración» → «Administracion»."""
    descompuesto = unicodedata.normalize("NFKD", texto)
    return "".join(c for c in descompuesto if not unicodedata.combining(c))
