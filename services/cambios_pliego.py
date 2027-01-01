"""Qué cambió en el pliego cuando el órgano lo rectifica (CU-47).

Cuando la plataforma sustituye un documento, la versión anterior se queda en
``documentos`` con ``retirado_at`` y su texto por página. Aquí se empareja con la
que la sustituyó y se comparan cláusula a cláusula, sin LLM: cada cambio lleva el
texto de antes, el de después y la página de cada uno.

Dos reglas mandan sobre todo lo demás:

- **Ante la duda no se empareja.** Dos candidatas parecidas, o una que no se
  parece bastante, dan «retirado sin sustituto identificado», no un diff entre
  documentos distintos.
- **Una maquetación nueva no es un cambio.** Cabeceras, pies, números de página,
  guiones de corte, espacios, tildes y numeración de apartados no cuentan.

Una versión sin texto, o leída por OCR, se declara no comparable: el OCR se
equivoca en caracteres y cada error saldría como una modificación.
"""

from __future__ import annotations

import json
import math
import re
from bisect import bisect_right
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import timedelta
from difflib import SequenceMatcher
from itertools import pairwise
from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field

from db.repositories.documentos import DocumentosRepository, PaginaDocumento, VersionPliego
from db.repositories.licitaciones import LicitacionRepository
from db.repositories.licitaciones.filas import HistorialRow
from shared.dates import a_fecha, hora_local_de_plazo, instante_utc
from shared.numeric import FLOAT_REL_TOL_HISTORIAL, values_equal
from shared.tender_facts import EvidenceRef
from shared.texto import sin_tildes

_docs = DocumentosRepository()
_licitaciones = LicitacionRepository()

# ── Cotas ───────────────────────────────────────────────────────────────────

#: Cláusulas por versión que se comparan, quitado ya lo idéntico del principio y
#: del final. Un pliego de 300 páginas ronda las 6.000. Por encima se compara
#: hasta aquí y la respuesta dice hasta qué página (``comparado_hasta``).
MAX_CLAUSULAS: Final = 12_000
#: Cambios que se devuelven por documento; ``total_cambios`` dice cuántos hay.
MAX_CAMBIOS: Final = 200
#: Pares de cláusulas que se miden entre sí para decidir cuál modifica a cuál.
#: Agotado, lo que queda sale como quitado y añadido en vez de modificado.
_MAX_PARES: Final = 60_000
#: Caracteres de un tramo antes de recortarlo con «…».
_MAX_TRAMO: Final = 1_500
#: Contexto sin cambios que se deja a cada lado de lo que cambia.
_CONTEXTO: Final = 120

# ── Umbrales de emparejado (proporción de tres palabras seguidas en común) ──

_TEXTO_MISMO_DOCUMENTO: Final = 0.8
_TEXTO_CON_OTRO_INDICIO: Final = 0.5
_NOMBRE_PARECIDO: Final = 0.6
#: Diferencia mínima entre la mejor candidata y la segunda para elegir.
_MARGEN: Final = 0.1
_CLAUSULA_MODIFICADA: Final = 0.5

# ── DTOs ────────────────────────────────────────────────────────────────────

Familia = Literal[
    "plazo", "presupuesto", "solvencia", "criterios", "garantias", "penalidades", "otros"
]
#: El orden de :data:`Familia` es el de lectura: primero lo que obliga a actuar.
_ORDEN_FAMILIA: Final[tuple[Familia, ...]] = (
    "plazo",
    "presupuesto",
    "solvencia",
    "criterios",
    "garantias",
    "penalidades",
    "otros",
)

MotivoNoComparable = Literal["ocr", "sin_texto", "sin_leer", "no_legible"]


class TramoClausula(BaseModel):
    """Un trozo de cláusula; ``cambia`` marca lo que difiere de la otra versión."""

    model_config = ConfigDict(extra="forbid")

    texto: str
    cambia: bool


class CambioClausula(BaseModel):
    """Una cláusula añadida, quitada o modificada, con su página en cada versión."""

    model_config = ConfigDict(extra="forbid")

    tipo: Literal["anadida", "quitada", "modificada"]
    familia: Familia
    #: Último título leído antes de la cláusula, si lo hay.
    apartado: str | None = None
    #: Cambia alguna cifra o fecha, no solo la redacción.
    cambia_cifra: bool = False
    antes: list[TramoClausula] = Field(default_factory=list)
    despues: list[TramoClausula] = Field(default_factory=list)
    cita_antes: EvidenceRef | None = None
    cita_despues: EvidenceRef | None = None


class VersionDocumento(BaseModel):
    """Un documento del pliego, con cuándo lo vimos y cuándo se retiró."""

    model_config = ConfigDict(extra="forbid")

    id: int
    tipo: str
    filename: str | None = None
    uri: str
    #: Cuándo lo detectamos (ISO); la plataforma no publica la fecha del fichero.
    detectado_at: str
    retirado_at: str | None = None


class ComparacionDocumento(BaseModel):
    """Una versión retirada y la que la sustituyó."""

    model_config = ConfigDict(extra="forbid")

    anterior: VersionDocumento
    nueva: VersionDocumento
    estado: Literal["con_cambios", "sin_cambios", "no_comparable"]
    #: Por qué cada versión no se puede comparar; ``None`` si esa sí se puede.
    motivo_anterior: MotivoNoComparable | None = None
    motivo_nueva: MotivoNoComparable | None = None
    cambios: list[CambioClausula] = Field(default_factory=list)
    #: Todos los cambios encontrados, también los que no caben en ``cambios``.
    total_cambios: int = 0
    #: Última página de la versión nueva que se comparó, si se cortó por tamaño.
    comparado_hasta: int | None = None


class DocumentoSinSustituto(BaseModel):
    """Un documento retirado que no se ha podido emparejar con otro."""

    model_config = ConfigDict(extra="forbid")

    documento: VersionDocumento
    #: ``ambiguo``: hay más de una candidata y no se elige.
    motivo: Literal["ambiguo", "sin_candidato"]


class CambioAnuncio(BaseModel):
    """Un cambio de los datos del anuncio, según su historial."""

    model_config = ConfigDict(extra="forbid")

    campo: Literal["fecha_limite", "importe"]
    antes: str | float
    despues: str | float
    detectado_at: str


class CambiosPliego(BaseModel):
    """Todo lo que cambió en el pliego y en el anuncio de un expediente."""

    model_config = ConfigDict(extra="forbid")

    id_externo: str
    #: Hay documentos indexados: sin ellos, «sin cambios» no significa nada.
    con_documentos: bool
    comparaciones: list[ComparacionDocumento] = Field(default_factory=list)
    sin_sustituto: list[DocumentoSinSustituto] = Field(default_factory=list)
    #: Llegaron después del primer lote y no sustituyen a ninguno.
    documentos_nuevos: list[VersionDocumento] = Field(default_factory=list)
    cambios_anuncio: list[CambioAnuncio] = Field(default_factory=list)
    acciones: list[str] = Field(default_factory=list)


# ── Limpieza del texto ──────────────────────────────────────────────────────

_ZONA_DE_BORDE: Final = 5
_NUMERO_DE_PAGINA_RE = re.compile(
    r"^[-\u2013\u2014\s]*(?:p[aá]g(?:ina)?\.?\s*)?\d{1,4}(?:\s*(?:/|de)\s*\d{1,4})?[-\u2013\u2014\s]*$",
    re.IGNORECASE,
)
#: Línea de índice: «3. Presupuesto ........ 12». Cambia con cada repaginación. Cada
#: tira de puntos se recorre una sola vez, desde su principio.
_LINEA_DE_INDICE_RE = re.compile(r"(?<!\.)(?<!\.\s)(?:\.\s?+){4,}+\s*+\d{0,4}\s*$")
_SELLO_RE = re.compile(
    r"^(?:c[oó]digo seguro de verificaci[oó]n|csv)\s*:|"
    r"^(?:documento )?firmado (?:electr[oó]nicamente |digitalmente )?por\b",
    re.IGNORECASE,
)
#: Lo que cambia entre dos copias de la misma cabecera: «3 de 40» y los códigos de
#: verificación. Las demás cifras no se pliegan: «Perfil 1», «Perfil 2» al borde de
#: cada página son contenido, no un pie.
_VARIABLE_RE = re.compile(r"\b\d{1,4}\s*(?:/|de)\s*\d{1,4}\b|\b(?=\w*\d)\w{10,}\b")
_CIFRA_SUELTA_RE = re.compile(r"(?<![\d.,])\d{1,4}(?![\d.,])")
#: Diferencia admitida entre el número impreso y el de la página (portada, índice).
_DESFASE_DE_PAGINA: Final = 5


def _forma(texto: str, pagina: int) -> str:
    """La línea sin su número de página ni sus códigos, para ver si se repite."""

    def _plegar(m: re.Match[str]) -> str:
        return "#" if abs(int(m.group()) - pagina) <= _DESFASE_DE_PAGINA else m.group()

    # Solo la primera o la última cifra puede ser el número de página.
    cifras = list(_CIFRA_SUELTA_RE.finditer(texto))
    if cifras and (cifras[-1].end() == len(texto) or cifras[0].start() == 0):
        texto = _CIFRA_SUELTA_RE.sub(_plegar, texto)
    return _VARIABLE_RE.sub("#", texto.casefold())


def _es_numero_de_pagina(texto: str, pagina: int) -> bool:
    if not _NUMERO_DE_PAGINA_RE.match(texto):
        return False
    # Un número a solas puede ser la celda de una tabla: solo si es el de la página.
    return not texto.isdigit() or abs(int(texto) - pagina) <= _DESFASE_DE_PAGINA


_TITULO_RE = re.compile(
    r"^(?:(?i:cl[aá]usula|art[ií]culo|anexo|cap[ií]tulo|secci[oó]n|apartado)\s+\S+.*"
    r"|\d{1,2}(?:\.\d{1,2}){0,3}\s*[.)\-\u2013]*\s+[A-ZÁÉÍÓÚÑ].*)$"
)
_MAX_TITULO: Final = 110

#: Dónde empieza otra cláusula. Solo mira el texto y nunca el salto de línea: si
#: dependiera de él, la misma cláusula en otra caja de texto se partiría distinto.
#: Un número solo abre cláusula detrás de punto: en «hasta 60. Los licitadores» o
#: «máximo: 60. Los…» el 60 es un dato, y :data:`_NUMERACION_RE` lo borraría.
#: Un hueco se mira solo desde su primer espacio, mida lo que mida.
_CORTE_RE = re.compile(
    r"(?<=[.;])(?<![\s.]\d\.)(?<![\s.]\d\d\.)\s+(?=[A-ZÁÉÍÓÚÑ¿«\"0-9•●▪·\-\u2013])"
    r"|(?<=:)\s+(?=[A-ZÁÉÍÓÚÑ¿«\"•●▪·\-\u2013])"
    r"|(?<!\s)\s+(?=(?:[a-z]\)|[•●▪])\s+[A-ZÁÉÍÓÚÑ])"
)
#: Numeración que abre la cláusula. Exige mayúscula detrás para no comerse
#: «10 días» ni «1.5 puntos».
_NUMERACION_RE = re.compile(
    r"^\s*(?:(?:\d{1,2}(?:\.\d{1,2}){0,4}\s*[.)ªº\-\u2013]+"
    r"|\d{1,2}(?:\.\d{1,2}){1,4}|[IVX]{1,5}[.)])"
    r"\s*(?=[A-ZÁÉÍÓÚÑ¿«\"])|[a-zA-Z]\)\s*|[•●▪·\-\u2013]\s*)"
)
#: Lo que no cambia el sentido. El separador decimal y las comparaciones sí.
_RUIDO_RE = re.compile(r"(?<!\d)[.,]|[.,](?!\d)|[^\w.,%€<>≥≤=]|_")


def _clave(texto: str) -> str:
    """Texto reducido a lo que cuenta como contenido, para comparar igualdad."""
    return _RUIDO_RE.sub("", sin_tildes(_NUMERACION_RE.sub("", texto)).casefold())


@dataclass(frozen=True, slots=True)
class _Clausula:
    texto: str
    clave: str
    pagina: int
    apartado: str | None
    #: Offsets absolutos en el documento, para que el visor la resalte.
    inicio: int
    fin: int


@dataclass(frozen=True, slots=True)
class _Linea:
    texto: str
    pagina: int
    #: Offset absoluto de su primer carácter.
    offset: int
    #: Offset absoluto donde acaba el texto de su página.
    fin_pagina: int


def _lineas(paginas: Sequence[PaginaDocumento]) -> list[_Linea]:
    """Las líneas con contenido: sin cabeceras, pies, sellos ni índice."""
    por_pagina: list[list[_Linea]] = []
    for pagina in paginas:
        base = pagina["start_offset"] or 0
        fin_pagina = base + len(pagina["texto"])
        lineas: list[_Linea] = []
        posicion = 0
        for cruda in pagina["texto"].split("\n"):
            texto = cruda.strip()
            if texto:
                sangria = len(cruda) - len(cruda.lstrip())
                lineas.append(
                    _Linea(texto, pagina["page_number"], base + posicion + sangria, fin_pagina)
                )
            posicion += len(cruda) + 1
        por_pagina.append(lineas)

    def _borde(lineas: list[_Linea]) -> list[_Linea]:
        return (
            lineas
            if len(lineas) <= 2 * _ZONA_DE_BORDE
            else (lineas[:_ZONA_DE_BORDE] + lineas[-_ZONA_DE_BORDE:])
        )

    repetidas = Counter(
        forma
        for lineas in por_pagina
        for forma in {_forma(li.texto, li.pagina) for li in _borde(lineas)}
    )
    minimo = max(3, math.ceil(0.3 * len(paginas)))
    resultado: list[_Linea] = []
    for lineas in por_pagina:
        borde = {id(li) for li in _borde(lineas)}
        for linea in lineas:
            if id(linea) in borde and (
                repetidas[_forma(linea.texto, linea.pagina)] >= minimo
                or _es_numero_de_pagina(linea.texto, linea.pagina)
            ):
                continue
            if _LINEA_DE_INDICE_RE.search(linea.texto) or _SELLO_RE.match(linea.texto):
                continue
            resultado.append(linea)
    return resultado


def _es_titulo(texto: str) -> bool:
    if len(texto) > _MAX_TITULO or texto.endswith((",", ";")):
        return False
    letras = [c for c in texto if c.isalpha()]
    return bool(_TITULO_RE.match(texto)) or (len(letras) >= 6 and all(c.isupper() for c in letras))


def _clausulas(paginas: Sequence[PaginaDocumento]) -> list[_Clausula]:
    """El documento como lista de cláusulas, cada una con la página donde empieza."""
    trozos: list[str] = []
    inicios: list[int] = []
    lineas: list[_Linea] = []
    titulos: list[tuple[int, str]] = []
    largo = 0
    for linea in _lineas(paginas):
        texto = linea.texto
        if trozos:
            previo = trozos[-1]
            if (
                previo.endswith("-")
                and len(previo) > 1
                and previo[-2].isalpha()
                and texto[0].islower()
            ):
                # Palabra partida al final de la línea.
                trozos[-1] = previo[:-1]
                largo -= 1
            else:
                trozos.append(" ")
                largo += 1
        if _es_titulo(texto):
            titulos.append((largo, texto))
        inicios.append(largo)
        lineas.append(linea)
        trozos.append(texto)
        largo += len(texto)
    completo = "".join(trozos)
    posiciones_titulo = [posicion for posicion, _ in titulos]

    def _origen(posicion: int) -> tuple[_Linea, int]:
        indice = bisect_right(inicios, posicion) - 1
        linea = lineas[indice]
        return linea, linea.offset + posicion - inicios[indice]

    # El `> 3` deja «1. Objeto» entero al principio, donde no hay nada detrás que mirar.
    cortes = [0, *(m.end() for m in _CORTE_RE.finditer(completo) if m.start() > 3), len(completo)]
    clausulas: list[_Clausula] = []
    corrido = (-1, "")
    for desde, hasta in pairwise(cortes):
        texto = completo[desde:hasta].rstrip()
        clave = _clave(texto)
        if not clave:
            continue
        linea, inicio = _origen(desde)
        _, ultimo = _origen(desde + len(texto) - 1)
        if texto.endswith((".", ":")) and len(texto) <= _MAX_TITULO and _TITULO_RE.match(texto):
            # «3. Plazo. Las proposiciones…»: el título va en la línea de su texto.
            corrido = (desde, texto)
        titulo = bisect_right(posiciones_titulo, desde) - 1
        de_linea = titulos[titulo] if titulo >= 0 else None
        apartado = corrido if de_linea is None or corrido[0] >= de_linea[0] else de_linea
        clausulas.append(
            _Clausula(
                texto=texto,
                clave=clave,
                pagina=linea.pagina,
                apartado=apartado[1] or None,
                inicio=inicio,
                # Sin salir de la página donde empieza: el visor enseña una.
                fin=min(ultimo + 1, linea.fin_pagina),
            )
        )
    return clausulas


# ── Familias ────────────────────────────────────────────────────────────────

#: De lo específico a lo general: «plazo de garantía» es garantía y «penalidad
#: por cada 1.000 euros del precio» es penalidad.
_FAMILIAS_RE: Final[tuple[tuple[Familia, re.Pattern[str]], ...]] = (
    ("penalidades", re.compile(r"\bpenali(?:dad|zaci)")),
    ("garantias", re.compile(r"\bgarantia (?:definitiva|provisional|complementaria)|\bplazo de g")),
    ("solvencia", re.compile(r"\bsolvencia|\bclasificacion (?:empresarial|del contratista)")),
    (
        "criterios",
        re.compile(
            r"\bcriterios? (?:de adjudicacion|automatic|evaluable|cuantificable|sujet)"
            r"|\bjuicios? de valor|\bponderacion|\b(?:hasta|maximo de)? ?\d+(?:[.,]\d+)? puntos\b"
            r"|\bpuntuacion|\boferta (?:anormalmente|economica mas)"
        ),
    ),
    (
        "plazo",
        re.compile(
            r"\bfecha limite|\bplazo\b|\bprorroga|\bduracion del contrato"
            r"|\bdias (?:naturales|habiles|laborables)|\bfin(?:alizacion)? de presentacion"
        ),
    ),
    (
        "presupuesto",
        re.compile(
            r"\bpresupuesto|\bvalor estimado|\btipo (?:maximo )?de licitacion"
            r"|\bprecios? (?:del contrato|maxim|unitari)|\bimporte (?:maximo|total|del contrato)"
        ),
    ),
    ("garantias", re.compile(r"\bgarantia")),
)


def _familia(texto: str, apartado: str | None) -> Familia:
    """La familia por el propio texto; si no dice nada, por el título donde está."""
    for fuente in (texto, apartado or ""):
        plegado = sin_tildes(fuente).casefold()
        for familia, patron in _FAMILIAS_RE:
            if patron.search(plegado):
                return familia
    return "otros"


# ── Comparación ─────────────────────────────────────────────────────────────


def _parecido(a: Counter[str], b: Counter[str]) -> float:
    total = a.total() + b.total()
    return 2 * (a & b).total() / total if total else 0.0


def _palabras(texto: str) -> list[str]:
    return [clave for palabra in texto.split() if (clave := _clave(palabra))]


def _emparejar_clausulas(
    viejas: Sequence[_Clausula], nuevas: Sequence[_Clausula]
) -> list[tuple[int, int]]:
    """Qué cláusula nueva modifica a cada vieja, sin cruzarse (la de más parecido total)."""
    va = [Counter(_palabras(c.texto)) for c in viejas]
    vb = [Counter(_palabras(c.texto)) for c in nuevas]
    n, m = len(va), len(vb)
    mejor = [[0.0] * (m + 1) for _ in range(n + 1)]
    sim = [[0.0] * m for _ in range(n)]
    for i in range(n - 1, -1, -1):
        for j in range(m - 1, -1, -1):
            valor = _parecido(va[i], vb[j])
            sim[i][j] = valor if valor >= _CLAUSULA_MODIFICADA else 0.0
            mejor[i][j] = max(
                mejor[i + 1][j],
                mejor[i][j + 1],
                sim[i][j] + mejor[i + 1][j + 1] if sim[i][j] else 0.0,
            )
    pares: list[tuple[int, int]] = []
    i = j = 0
    while i < n and j < m:
        if sim[i][j] and math.isclose(mejor[i][j], sim[i][j] + mejor[i + 1][j + 1]):
            pares.append((i, j))
            i, j = i + 1, j + 1
        elif mejor[i + 1][j] >= mejor[i][j + 1]:
            i += 1
        else:
            j += 1
    return pares


def _recortar(texto: str) -> str:
    return texto if len(texto) <= _MAX_TRAMO else texto[:_MAX_TRAMO].rstrip() + "…"


def _resumir_igual(texto: str, *, primero: bool, ultimo: bool) -> str:
    """Deja solo el contexto pegado a lo que cambia."""
    if len(texto) <= 2 * _CONTEXTO:
        return texto
    cabeza = "" if primero else texto[:_CONTEXTO].rsplit(" ", 1)[0]
    cola = "" if ultimo else texto[-_CONTEXTO:].split(" ", 1)[-1]
    return f"{cabeza} … {cola}".strip()


def _tramos(palabras: list[str], marcas: list[bool]) -> list[TramoClausula]:
    grupos: list[tuple[bool, list[str]]] = []
    for palabra, cambia in zip(palabras, marcas, strict=True):
        if grupos and grupos[-1][0] == cambia:
            grupos[-1][1].append(palabra)
        else:
            grupos.append((cambia, [palabra]))
    return [
        TramoClausula(
            texto=_recortar(" ".join(trozo))
            if cambia
            else _resumir_igual(" ".join(trozo), primero=n == 0, ultimo=n == len(grupos) - 1),
            cambia=cambia,
        )
        for n, (cambia, trozo) in enumerate(grupos)
    ]


def _diff_palabras(antes: str, despues: str) -> tuple[list[TramoClausula], list[TramoClausula]]:
    a, b = antes.split(), despues.split()
    ka = [_clave(p) for p in a]
    kb = [_clave(p) for p in b]
    ma, mb = [True] * len(a), [True] * len(b)
    for bloque in SequenceMatcher(None, ka, kb).get_matching_blocks():
        for k in range(bloque.size):
            ma[bloque.a + k] = mb[bloque.b + k] = False
    # Un signo suelto no tiene clave: no cuenta como cambio.
    ma = [marca and bool(clave) for marca, clave in zip(ma, ka, strict=True)]
    mb = [marca and bool(clave) for marca, clave in zip(mb, kb, strict=True)]
    return _tramos(a, ma), _tramos(b, mb)


_CIFRA_RE = re.compile(r"\d+(?:[.,]\d+)*")


def _apartado(clausula: _Clausula) -> str | None:
    """El título bajo el que está, salvo que el propio texto ya empiece por él."""
    if clausula.apartado is None or clausula.texto.startswith(clausula.apartado):
        return None
    return clausula.apartado


def _cita(documento_id: int, clausula: _Clausula) -> EvidenceRef:
    return EvidenceRef(
        documento_id=documento_id,
        page_number=clausula.pagina,
        quote=clausula.texto[:600],
        start_offset=clausula.inicio,
        end_offset=clausula.fin if clausula.fin > clausula.inicio else None,
    )


def _agrupar(clausulas: list[tuple[int, _Clausula]]) -> list[_Clausula]:
    """Junta las cláusulas seguidas del mismo apartado: un artículo nuevo es un cambio."""
    grupos: list[list[tuple[int, _Clausula]]] = []
    for indice, clausula in clausulas:
        if grupos:
            anterior, ultima = grupos[-1][-1]
            largo = sum(len(c.texto) for _, c in grupos[-1])
            if (
                indice == anterior + 1
                and clausula.apartado == ultima.apartado
                and largo + len(clausula.texto) <= _MAX_TRAMO
            ):
                grupos[-1].append((indice, clausula))
                continue
        grupos.append([(indice, clausula)])
    return [
        _Clausula(
            texto=" ".join(c.texto for _, c in grupo),
            clave="",
            pagina=grupo[0][1].pagina,
            apartado=grupo[0][1].apartado,
            inicio=grupo[0][1].inicio,
            fin=max(c.fin for _, c in grupo if c.pagina == grupo[0][1].pagina),
        )
        for grupo in grupos
    ]


def comparar_textos(
    anterior_id: int,
    paginas_antes: Sequence[PaginaDocumento],
    nueva_id: int,
    paginas_despues: Sequence[PaginaDocumento],
) -> tuple[list[CambioClausula], int | None]:
    """Los cambios entre dos versiones, ordenados por importancia, y hasta dónde se comparó.

    El segundo valor es ``None`` si se comparó entero. ``SequenceMatcher`` es
    cuadrático en el peor caso: se llama desde ``run_cpu`` y con
    :data:`MAX_CLAUSULAS` de tope.
    """
    a, b = _clausulas(paginas_antes), _clausulas(paginas_despues)
    inicio = 0
    while inicio < min(len(a), len(b)) and a[inicio].clave == b[inicio].clave:
        inicio += 1
    fin_a, fin_b = len(a), len(b)
    while fin_a > inicio and fin_b > inicio and a[fin_a - 1].clave == b[fin_b - 1].clave:
        fin_a, fin_b = fin_a - 1, fin_b - 1
    a, b = a[inicio:fin_a], b[inicio:fin_b]
    cortado = len(a) > MAX_CLAUSULAS or len(b) > MAX_CLAUSULAS
    a, b = a[:MAX_CLAUSULAS], b[:MAX_CLAUSULAS]

    quitadas: list[tuple[int, _Clausula]] = []
    anadidas: list[tuple[int, _Clausula]] = []
    modificadas: list[tuple[_Clausula, _Clausula]] = []
    pares_libres = _MAX_PARES
    comparado_hasta = b[-1].pagina if cortado and b else None
    operaciones = SequenceMatcher(None, [c.clave for c in a], [c.clave for c in b]).get_opcodes()
    for op, i1, i2, j1, j2 in operaciones:
        if op == "equal":
            continue
        if cortado and (i2 == len(a) or j2 == len(b)):
            # El trozo que toca el corte no tiene con qué compararse al otro lado.
            if j1 < len(b):
                comparado_hasta = b[j1].pagina
            continue
        viejas, nuevas = a[i1:i2], b[j1:j2]
        if "".join(c.clave for c in viejas) == "".join(c.clave for c in nuevas):
            continue  # el mismo texto, partido de otra manera
        pares: list[tuple[int, int]] = []
        if len(viejas) * len(nuevas) <= pares_libres:
            pares_libres -= len(viejas) * len(nuevas)
            pares = _emparejar_clausulas(viejas, nuevas)
        modificadas.extend((viejas[i], nuevas[j]) for i, j in pares)
        con_par_a, con_par_b = {i for i, _ in pares}, {j for _, j in pares}
        quitadas.extend((i1 + i, c) for i, c in enumerate(viejas) if i not in con_par_a)
        anadidas.extend((j1 + j, c) for j, c in enumerate(nuevas) if j not in con_par_b)

    # Una cláusula que solo cambia de sitio sale quitada aquí y añadida allí.
    movidas = Counter(c.clave for _, c in quitadas) & Counter(c.clave for _, c in anadidas)
    quitadas = _sin_movidas(quitadas, movidas)
    anadidas = _sin_movidas(anadidas, movidas)

    cambios = [_modificada(anterior_id, vieja, nueva_id, nueva) for vieja, nueva in modificadas]
    cambios += [
        CambioClausula(
            tipo="quitada",
            familia=_familia(c.texto, c.apartado),
            apartado=_apartado(c),
            antes=[TramoClausula(texto=_recortar(c.texto), cambia=True)],
            cita_antes=_cita(anterior_id, c),
        )
        for c in _agrupar(quitadas)
    ]
    cambios += [
        CambioClausula(
            tipo="anadida",
            familia=_familia(c.texto, c.apartado),
            apartado=_apartado(c),
            despues=[TramoClausula(texto=_recortar(c.texto), cambia=True)],
            cita_despues=_cita(nueva_id, c),
        )
        for c in _agrupar(anadidas)
    ]
    cambios.sort(key=_importancia)
    return cambios, comparado_hasta


def _sin_movidas(
    clausulas: list[tuple[int, _Clausula]], movidas: Counter[str]
) -> list[tuple[int, _Clausula]]:
    pendientes = Counter(movidas)
    resto: list[tuple[int, _Clausula]] = []
    for indice, clausula in clausulas:
        if pendientes[clausula.clave] > 0:
            pendientes[clausula.clave] -= 1
        else:
            resto.append((indice, clausula))
    return resto


def _modificada(
    anterior_id: int, vieja: _Clausula, nueva_id: int, nueva: _Clausula
) -> CambioClausula:
    sin_numero_a = _NUMERACION_RE.sub("", vieja.texto)
    sin_numero_b = _NUMERACION_RE.sub("", nueva.texto)
    antes, despues = _diff_palabras(sin_numero_a, sin_numero_b)
    return CambioClausula(
        tipo="modificada",
        familia=_familia(f"{vieja.texto} {nueva.texto}", nueva.apartado),
        apartado=_apartado(nueva),
        cambia_cifra=Counter(_CIFRA_RE.findall(sin_numero_a))
        != Counter(_CIFRA_RE.findall(sin_numero_b)),
        antes=antes,
        despues=despues,
        cita_antes=_cita(anterior_id, vieja),
        cita_despues=_cita(nueva_id, nueva),
    )


def _importancia(cambio: CambioClausula) -> tuple[int, bool, int]:
    cita = cambio.cita_despues or cambio.cita_antes
    return (
        _ORDEN_FAMILIA.index(cambio.familia),
        not cambio.cambia_cifra,
        cita.page_number if cita else 0,
    )


# ── Emparejado de versiones ─────────────────────────────────────────────────

_RUIDO_DE_NOMBRE_RE = re.compile(
    r"\.[a-z0-9]{2,5}$|\b(?:rectificad[oa]s?|rectificacion|corregid[oa]s?|correccion|modificad[oa]s?"
    r"|nuev[oa]|definitiv[oa]|firmad[oa]|signed|version|rev|v)\b|\d+|[^a-z]+"
)


#: «Anexo II» no sustituye a «Anexo I» por mucho que se parezcan.
_ORDINAL_RE = re.compile(r"\b(anexo|lote)\s+(?:n\w*\W+)?([ivx]+|\d+)\b")


def _plano(filename: str | None) -> str:
    return re.sub(r"[_\-]+", " ", sin_tildes(filename or "").casefold()).strip()


def _es_otro_anexo(a: str | None, b: str | None) -> bool:
    de_a, de_b = set(_ORDINAL_RE.findall(_plano(a))), set(_ORDINAL_RE.findall(_plano(b)))
    return bool(de_a and de_b and de_a != de_b)


def _nombre(filename: str | None) -> Counter[str]:
    limpio = _RUIDO_DE_NOMBRE_RE.sub(" ", _plano(filename))
    # Pares de letras: «PCAP» y «Pliego PCAP» se parecen; «PCAP» y «PPT», no.
    return Counter(p[i : i + 2] for p in limpio.split() for i in range(len(p) - 1))


def _tresillos(paginas: Sequence[PaginaDocumento]) -> Counter[str]:
    palabras = [p for linea in _lineas(paginas) for p in _palabras(linea.texto)]
    return Counter({" ".join(t) for t in zip(palabras, palabras[1:], palabras[2:], strict=False)})


def _motivo(doc: VersionPliego, paginas: Sequence[PaginaDocumento]) -> MotivoNoComparable | None:
    if any(p["ocr"] for p in paginas):
        return "ocr"
    if any(p["texto"].strip() for p in paginas):
        return None
    if doc["status"] in ("pending", "downloaded"):
        return "sin_leer"
    return "no_legible" if doc["status"] in ("error", "unsupported") else "sin_texto"


@dataclass(frozen=True, slots=True)
class MaterialPliego:
    """Lo leído de la base para comparar; el cálculo ya no toca la conexión."""

    id_externo: str
    versiones: list[VersionPliego]
    paginas: dict[int, list[PaginaDocumento]]
    historial: list[HistorialRow]
    fecha_limite: object
    importe: object


def _candidatas(vieja: VersionPliego, versiones: Sequence[VersionPliego]) -> list[VersionPliego]:
    """Mismo tipo y misma pasada de ingesta, llegadas después."""
    llegada = instante_utc(vieja["created_at"])
    return [
        v
        for v in versiones
        if v["tipo"] == vieja["tipo"]
        and v["origen"] == vieja["origen"]
        and llegada is not None
        and (suya := instante_utc(v["created_at"])) is not None
        and suya > llegada
        and not _es_otro_anexo(vieja["filename"], v["filename"])
    ]


def _emparejar_versiones(
    material: MaterialPliego,
) -> tuple[list[tuple[VersionPliego, VersionPliego]], list[tuple[VersionPliego, bool]], set[int]]:
    """``(pares, sueltas, dudosas)``.

    De cada suelta, si lo es por ambigüedad; ``dudosas`` son las versiones que
    podrían sustituir a una de ellas.
    """
    huellas: dict[int, Counter[str]] = {}
    dudosas: set[int] = set()

    def _huella(doc: VersionPliego) -> Counter[str]:
        if doc["id"] not in huellas:
            huellas[doc["id"]] = _tresillos(material.paginas.get(doc["id"], []))
        return huellas[doc["id"]]

    def _fiable(doc: VersionPliego) -> bool:
        return bool(_huella(doc)) and _motivo(doc, material.paginas.get(doc["id"], [])) is None

    elegidas: dict[int, VersionPliego] = {}
    sueltas: list[tuple[VersionPliego, bool]] = []
    retiradas = [v for v in material.versiones if v["retirado_at"]]
    for vieja in retiradas:
        candidatas = _candidatas(vieja, material.versiones)
        # «El único PCAP antes y el único PCAP después» es un indicio; con los
        # anexos (`additional`) no lo es, porque suele haber muchos.
        unicas = (
            vieja["tipo"] != "additional"
            and len(candidatas) == 1
            and sum(v["tipo"] == vieja["tipo"] for v in retiradas) == 1
        )
        posibles: list[tuple[float, VersionPliego]] = []
        por_nombre: set[int] = set()
        for nueva in candidatas:
            nombre = _parecido(_nombre(vieja["filename"]), _nombre(nueva["filename"]))
            otro_indicio = unicas or nombre >= _NOMBRE_PARECIDO
            texto = _parecido(_huella(vieja), _huella(nueva))
            if texto >= _TEXTO_MISMO_DOCUMENTO or (
                texto >= _TEXTO_CON_OTRO_INDICIO and otro_indicio
            ):
                posibles.append((texto, nueva))
            elif otro_indicio and not (_fiable(vieja) and _fiable(nueva)):
                # Con un lado escaneado o sin texto, que se parezcan poco no dice nada.
                posibles.append((nombre, nueva))
                por_nombre.add(nueva["id"])
        # Rectificado dos veces: la sustituta de la v1 es la v2, no la v3, que
        # llegó cuando la v2 ya se había retirado.
        posibles = [
            (valor, nueva)
            for valor, nueva in posibles
            if not any(
                otra["retirado_at"] and _llego_despues_de_retirar(nueva, otra)
                for _, otra in posibles
                if otra["id"] != nueva["id"]
            )
        ]
        posibles.sort(key=lambda p: p[0], reverse=True)
        # El parecido del nombre y el del texto no se miden en la misma escala.
        mezcla = len({nueva["id"] in por_nombre for _, nueva in posibles}) > 1
        if (
            not posibles
            or mezcla
            or (len(posibles) > 1 and posibles[0][0] - posibles[1][0] < _MARGEN)
        ):
            sueltas.append((vieja, bool(posibles)))
            dudosas.update(nueva["id"] for _, nueva in posibles)
        else:
            elegidas[vieja["id"]] = posibles[0][1]

    pretendientes = Counter(nueva["id"] for nueva in elegidas.values())
    pares: list[tuple[VersionPliego, VersionPliego]] = []
    for vieja in retiradas:
        elegida = elegidas.get(vieja["id"])
        if elegida is None:
            continue
        if pretendientes[elegida["id"]] > 1:
            sueltas.append((vieja, True))
            dudosas.add(elegida["id"])
        else:
            pares.append((vieja, elegida))
    return pares, sueltas, dudosas


def _llego_despues_de_retirar(nueva: VersionPliego, otra: VersionPliego) -> bool:
    """``nueva`` llegó cuando ``otra`` ya no se listaba (o en la misma pasada)."""
    llegada, baja = instante_utc(nueva["created_at"]), instante_utc(otra["retirado_at"])
    return llegada is not None and baja is not None and llegada >= baja - _MISMA_PASADA


#: La baja y el alta van en la misma transacción, con relojes distintos (el de
#: Postgres y el del proceso).
_MISMA_PASADA: Final = timedelta(minutes=5)


def _version(doc: VersionPliego) -> VersionDocumento:
    return VersionDocumento(
        id=doc["id"],
        tipo=doc["tipo"],
        filename=doc["filename"],
        uri=doc["uri"],
        detectado_at=doc["created_at"],
        retirado_at=doc["retirado_at"],
    )


def _documentos_nuevos(
    versiones: Sequence[VersionPliego], sustitutas: set[int]
) -> list[VersionDocumento]:
    """Los vigentes llegados al menos un día después del primero y que no sustituyen a otro.

    ``sustitutas`` trae también las que podrían serlo sin que se sepa de cuál.

    El mismo criterio que la marca «Nuevo» de la lista de documentos
    (``web/src/lib/documento-nuevo.ts``), sin su ventana de siete días.
    """
    llegadas = {v["id"]: t for v in versiones if (t := instante_utc(v["created_at"])) is not None}
    if not llegadas:
        return []
    primero = min(llegadas.values())
    huellas: set[str] = set()
    nuevos: list[VersionDocumento] = []
    for doc in versiones:  # del más antiguo al más nuevo
        repetido = doc["sha256"] is not None and doc["sha256"] in huellas
        if doc["sha256"]:
            huellas.add(doc["sha256"])
        if (
            not repetido
            and doc["retirado_at"] is None
            and doc["id"] not in sustitutas
            and doc["id"] in llegadas
            and llegadas[doc["id"]] - primero >= timedelta(days=1)
        ):
            nuevos.append(_version(doc))
    return nuevos[::-1]


# ── Cambios del anuncio ─────────────────────────────────────────────────────


def _cambios_anuncio(material: MaterialPliego) -> list[CambioAnuncio]:
    """Plazo e importe del anuncio, comparando cada estado guardado con el siguiente.

    El historial guarda el estado **anterior** a cada cambio: el «después» es el
    de la fila siguiente y, en la última, la licitación como está hoy. Un campo
    que se rellena por primera vez no es un cambio.
    """
    estados: list[tuple[dict[str, object], str]] = []
    for fila in reversed(material.historial):  # vienen de la más nueva a la más vieja
        try:
            snapshot = json.loads(fila["snapshot_json"])
        except ValueError:
            continue
        if isinstance(snapshot, dict):
            estados.append((snapshot, fila["captured_at"]))
    cambios: list[CambioAnuncio] = []
    actual: dict[str, object] = {
        "fecha_limite": material.fecha_limite,
        "importe": material.importe,
    }
    for n, (antes, cuando) in enumerate(estados):
        despues = estados[n + 1][0] if n + 1 < len(estados) else actual
        plazo_antes, plazo_despues = antes.get("fecha_limite"), despues.get("fecha_limite")
        if (
            isinstance(plazo_antes, str)
            and isinstance(plazo_despues, str)
            and _plazo_distinto(plazo_antes, plazo_despues)
        ):
            cambios.append(
                CambioAnuncio(
                    campo="fecha_limite",
                    antes=plazo_antes,
                    despues=plazo_despues,
                    detectado_at=cuando,
                )
            )
        importe_antes, importe_despues = antes.get("importe"), despues.get("importe")
        if (
            isinstance(importe_antes, int | float)
            and isinstance(importe_despues, int | float)
            and not values_equal(importe_antes, importe_despues, rel_tol=FLOAT_REL_TOL_HISTORIAL)
        ):
            cambios.append(
                CambioAnuncio(
                    campo="importe",
                    antes=float(importe_antes),
                    despues=float(importe_despues),
                    detectado_at=cuando,
                )
            )
    return cambios[::-1]


def _plazo_distinto(antes: str, despues: str) -> bool:
    dia_antes, dia_despues = a_fecha(antes), a_fecha(despues)
    if dia_antes is None or dia_despues is None:
        return False
    if dia_antes != dia_despues:
        return True
    hora_antes, hora_despues = hora_local_de_plazo(antes), hora_local_de_plazo(despues)
    # Que se publique la hora de un día que ya se sabía no mueve el plazo.
    return hora_antes is not None and hora_despues is not None and hora_antes != hora_despues


# ── Entrada ─────────────────────────────────────────────────────────────────


def leer_material(id_externo: str) -> MaterialPliego:
    """Todo lo que hace falta de la base, en lecturas acotadas a este expediente.

    Un anuncio que republica a otro no tiene pliegos ni historial propios: se
    leen los de su expediente original, como en la lista de documentos.
    """
    from services.dedupe import expediente_del_pliego

    pliego = expediente_del_pliego(id_externo)
    versiones = _docs.versiones_del_pliego(pliego)
    retiradas = [v for v in versiones if v["retirado_at"]]
    # Solo el texto de lo que puede entrar en un par: casi ningún expediente
    # tiene versiones retiradas y no hay por qué bajar su pliego.
    con_texto = {v["id"] for v in retiradas} | {
        c["id"] for vieja in retiradas for c in _candidatas(vieja, versiones)
    }
    fila = _licitaciones.get_by_id(pliego) or {}
    return MaterialPliego(
        id_externo=id_externo,
        versiones=versiones,
        paginas=_docs.paginas_de(sorted(con_texto)) if con_texto else {},
        historial=_licitaciones.get_history(pliego, limit=200),
        fecha_limite=fila.get("fecha_limite"),
        importe=fila.get("importe"),
    )


def comparar_material(material: MaterialPliego) -> CambiosPliego:
    """El cálculo, sin base de datos: es lo que va a ``run_cpu``."""
    pares, sueltas, dudosas = _emparejar_versiones(material)
    comparaciones: list[ComparacionDocumento] = []
    for vieja, nueva in pares:
        antes = material.paginas.get(vieja["id"], [])
        despues = material.paginas.get(nueva["id"], [])
        comparacion = ComparacionDocumento(
            anterior=_version(vieja),
            nueva=_version(nueva),
            estado="no_comparable",
            motivo_anterior=_motivo(vieja, antes),
            motivo_nueva=_motivo(nueva, despues),
        )
        if comparacion.motivo_anterior is None and comparacion.motivo_nueva is None:
            cambios, hasta = comparar_textos(vieja["id"], antes, nueva["id"], despues)
            comparacion.estado = "con_cambios" if cambios else "sin_cambios"
            comparacion.cambios = cambios[:MAX_CAMBIOS]
            comparacion.total_cambios = len(cambios)
            comparacion.comparado_hasta = hasta
        comparaciones.append(comparacion)
    comparaciones.sort(key=lambda c: c.nueva.detectado_at, reverse=True)
    resultado = CambiosPliego(
        id_externo=material.id_externo,
        con_documentos=bool(material.versiones),
        comparaciones=comparaciones,
        sin_sustituto=[
            DocumentoSinSustituto(
                documento=_version(doc), motivo="ambiguo" if ambiguo else "sin_candidato"
            )
            for doc, ambiguo in sueltas
        ],
        documentos_nuevos=_documentos_nuevos(
            material.versiones, dudosas | {nueva["id"] for _, nueva in pares}
        ),
        cambios_anuncio=_cambios_anuncio(material),
    )
    acciones = {
        "plazo": "Ajusta los vencimientos de tareas y confirma el plazo del lote.",
        "presupuesto": "Recalcula el precio y el margen con la nueva base sin IVA.",
        "solvencia": "Repite el contraste de solvencia y revisa la decisión GO.",
        "criterios": "Revisa la puntuación prevista y la memoria técnica.",
        "garantias": "Comprueba la garantía exigida y su justificante en el kit.",
        "penalidades": "Reevalúa el riesgo de ejecución antes de mantener el GO.",
        "otros": "Contrasta los sobres y los documentos del kit con la última versión.",
    }
    familias = {c.familia for par in comparaciones for c in par.cambios}
    for anuncio in resultado.cambios_anuncio:
        familias.add("plazo" if anuncio.campo == "fecha_limite" else "presupuesto")
    if (
        resultado.sin_sustituto
        or resultado.documentos_nuevos
        or any(
            p.estado == "no_comparable" or p.comparado_hasta or p.total_cambios > len(p.cambios)
            for p in comparaciones
        )
    ):
        familias.add("otros")
    resultado.acciones = [acciones[f] for f in _ORDEN_FAMILIA if f in familias]
    return resultado
