"""SAP sin que nadie lo nombre: la etiqueta es falsa y se quita, sin IA (ADR-045).

El clasificador la pone por parecido con otros contratos de informática. Si no aparece
ni en el anuncio ni en ninguna página del pliego, no hay de dónde sacarla.

En duda no se toca. Cuenta como duda no tener pliego técnico leído, que quede otro
documento del pliego sin leer, una página pasada por OCR, en blanco o que no se lee como
una lengua, un documento cortado por su tope de páginas y uno con poco texto para las
páginas que tiene o con varias que solo traen el mismo pie: son imágenes. Lo que confirmó
una persona se queda siempre.
"""

from __future__ import annotations

import re
import unicodedata
from collections import defaultdict
from collections.abc import Sequence
from typing import TYPE_CHECKING, Final

from config import settings
from config.keywords import patron_de_keywords
from db.repositories.documentos import DocumentosRepository
from db.repositories.licitaciones import LicitacionRepository
from db.repositories.tecnologia_pliego import TecnologiaPliegoRepository
from observability.logging import get_logger

if TYPE_CHECKING:
    from db.repositories.documentos import PaginaConCita

log = get_logger(__name__)

TECNOLOGIA: Final = "SAP"
#: Las que se miran al día de las que llevan la etiqueta, cada día otras.
_POR_PASADA: Final = 500
#: Con menos letras que una página y media no hay un pliego, hay una portada.
_MIN_LETRAS: Final = 3_000
#: De media en cada página: una escrita pasa de mil y un pie de firma no llega a doscientas.
_MIN_LETRAS_PAGINA: Final = 300
#: Una página con tantas palabras y menos de dos de estas está mal extraída.
_MIN_PALABRAS: Final = 40
_CORRIENTES: Final = frozenset(
    [
        *("de", "la", "el", "en", "que", "del", "los", "las", "se", "por", "para", "con", "un"),
        *("les", "els", "per", "amb", "dels", "do", "da", "dos", "das", "os", "as"),
        *("eta", "du", "dira", "ez", "edo", "izango", "den", "duen"),
    ]
)
_PALABRA: Final = re.compile(r"[^\W\d_]+")


def legible(paginas: Sequence[PaginaConCita]) -> bool:
    """Si el texto extraído es de verdad el de cada documento, y hay un técnico. Pura."""
    documentos: defaultdict[tuple[int, str], list[str]] = defaultdict(list)
    for p in paginas:
        documentos[p["documento_id"], p["tipo"]].append(p["texto"])
    return any(tipo == "technical" for _, tipo in documentos) and all(
        _documento_legible(textos, _MIN_LETRAS if tipo == "technical" else 0)
        for (_, tipo), textos in documentos.items()
    )


def _documento_legible(textos: Sequence[str], minimo: int) -> bool:
    letras = 0
    cortas: set[tuple[str, ...]] = set()
    for texto in textos:
        palabras = tuple(_PALABRA.findall(unicodedata.normalize("NFC", texto).lower()))
        letras += sum(map(len, palabras))
        if len(palabras) >= _MIN_PALABRAS:
            if len(_CORRIENTES.intersection(palabras)) < 2:
                return False
        elif palabras:
            # Dos páginas con las mismas pocas palabras: el pie de un escaneado.
            if palabras in cortas:
                return False
            cortas.add(palabras)
    return letras >= max(minimo, _MIN_LETRAS_PAGINA * len(textos))


def _mencion(palabras: Sequence[str]) -> str:
    """Regex de Postgres, más amplia que el diccionario: también «mySAP», «SAPGUI» y «S.A.P.»."""
    propias = "|".join(re.escape(p) for p in palabras if "sap" not in p)
    return rf"\m((my)?sap|s[.\s-]a[.\s-]p\M|({propias})\M)"


def sin_mencion(licitacion_ids: list[str] | None = None) -> list[str]:
    """Las que seguro que no nombran SAP; sin ids, de una parte de las que lo llevan."""
    from services.tecnologias_diccionario import con_apagados

    # También las palabras apagadas: que una falle mucho no quita que aquí sea verdad.
    palabras = con_apagados().get(TECNOLOGIA)
    if not palabras or licitacion_ids == []:
        return []
    posibles = TecnologiaPliegoRepository().posibles_sin_mencion(
        TECNOLOGIA,
        mencion=_mencion(palabras),
        max_paginas=settings.MAX_DOCUMENT_PAGES,
        limite=_POR_PASADA if licitacion_ids is None else len(licitacion_ids),
        licitacion_ids=licitacion_ids,
    )
    confirmadas = LicitacionRepository().familias_humanas(list(posibles))
    patron = patron_de_keywords(palabras)
    documentos = DocumentosRepository()
    falsas: list[str] = []
    for licitacion_id, anuncio in posibles.items():
        if TECNOLOGIA in confirmadas.get(licitacion_id, "").split(","):
            continue
        paginas = documentos.list_pages_by_licitacion(licitacion_id)
        textos = [anuncio, *(p["texto"] for p in paginas)]
        if legible(paginas) and not any(
            patron.search(unicodedata.normalize("NFC", t)) for t in textos
        ):
            falsas.append(licitacion_id)
    return falsas


def quitar() -> int:
    """Una pasada: quita la etiqueta donde sobra. Devuelve de cuántas licitaciones."""
    from observability.ops_events import record_event
    from services.tech_signal import rehacer_etiquetas

    falsas = sin_mencion()
    quitadas = 0
    if falsas:
        TecnologiaPliegoRepository().anular_senales_llm(TECNOLOGIA, falsas)
        quitadas = rehacer_etiquetas(falsas)
    record_event("sap_sin_mencion", value=float(quitadas))
    log.info("sap_sin_mencion", quitadas=quitadas, candidatas=len(falsas))
    return quitadas
