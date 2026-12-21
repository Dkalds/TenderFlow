"""La copia de los nombres de tecnología de la web es la de ``config/keywords.py``."""

from __future__ import annotations

import re
from pathlib import Path

from config.keywords import TECH_CATEGORIAS

_FICHERO = Path(__file__).resolve().parent.parent / "web" / "src" / "lib" / "tecnologias.ts"


def test_la_web_nombra_las_tecnologias_como_el_backend() -> None:
    copia = dict(re.findall(r'^  (\w+): "([^"]+)",$', _FICHERO.read_text("utf-8"), re.M))
    assert copia == TECH_CATEGORIAS
