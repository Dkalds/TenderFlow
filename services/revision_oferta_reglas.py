"""Qué puede dejar fuera una oferta, o costarle puntos, mirando su documento (CU-64).

Dominio puro: recibe las páginas del documento propio y las del pliego, y devuelve
hallazgos con la frase literal de cada lado. No usa modelo de lenguaje, no lee la base
y no da nada por correcto: lo que no encuentra lo dice.

Se busca sobre una copia plegada **carácter a carácter** (:func:`plano`), así que las
posiciones valen en el texto original y la cita sale de él.

El documento lo sube cualquiera y estas expresiones corren en el proceso de la API: dos
repeticiones seguidas que puedan repartirse el mismo texto van con cuantificador posesivo
(``*+``) o con tope, para que buscar cueste lo que mide la página.
"""

from __future__ import annotations

import math
import re
import unicodedata
from bisect import bisect_left
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import ROUND_HALF_UP, Decimal
from functools import cache
from itertools import islice
from typing import Final, NamedTuple

from db.repositories.documentos import PaginaConCita
from services.documentos_kit import _ENTRADA_DE_INDICE
from services.plazos_pliego import _NUMEROS, fechas_escritas
from shared.dto import (
    CitaDocumento,
    CriterioDocumento,
    GravedadHallazgo,
    HallazgoDocumento,
    SobreDocumento,
)
from shared.normalization import normalize_company
from shared.numeric import formatear_numero, importes_con_posicion, importes_en_texto
from shared.tender_facts import EvidenceRef

_MAX_CITAS: Final = 4
_MAX_CITA_CHARS: Final = 260
ORDEN_GRAVEDAD: Final[tuple[GravedadHallazgo, ...]] = ("exclusion", "puntos", "revisar", "dato")

#: El tipográfico y el acento suelto, que Word y algún conversor ponen por «'».
_APOSTROFOS: Final = r"\u2019\u00b4"

Regla = tuple[list[HallazgoDocumento], list[str]]


@dataclass(frozen=True)
class Criterio:
    """Un criterio de adjudicación, del anuncio oficial o de la ficha del pliego."""

    nombre: str
    texto: str = ""
    cita: EvidenceRef | None = None


@dataclass(frozen=True)
class Material:
    """Lo que se compara: el documento propio, el pliego y la oportunidad."""

    paginas: Sequence[str]
    #: Falso en los formatos sin páginas fijas, donde ``paginas`` son bloques.
    paginado: bool = True
    pliego: Sequence[PaginaConCita] = ()
    criterios_valor: Sequence[Criterio] = ()
    criterios_formula: Sequence[Criterio] = ()
    precio: Decimal | None = None
    #: Importes del anuncio (presupuesto, valor estimado): citarlos no delata nada.
    importes_oficiales: Sequence[float] = ()
    organo: str | None = None
    #: El número del anuncio: hay pliegos que no lo escriben.
    expediente: str | None = None
    organizacion: str | None = None
    hoy: date = field(default_factory=date.today)
    sobre: SobreDocumento = "juicio_valor"


class _Marca(NamedTuple):
    """Un trozo del documento propio: página (desde 0) y posiciones."""

    pagina: int
    desde: int
    hasta: int


def plano(texto: str) -> str:
    """En minúsculas y sin tildes, con la misma longitud que el original."""
    return "".join(
        c.lower() if c.isascii() else unicodedata.normalize("NFKD", c)[0].lower()[0] for c in texto
    )


def _junto(texto: str) -> str:
    return " ".join(plano(texto).split())


def _ventana(texto: str, desde: int, hasta: int, antes: int, despues: int) -> tuple[int, int]:
    """Posiciones ampliadas hasta una palabra entera por cada lado."""
    ini, fin = max(0, desde - antes), min(len(texto), hasta + despues)
    while 0 < ini < desde and not texto[ini - 1].isspace():
        ini += 1
    while hasta < fin < len(texto) and not texto[fin].isspace():
        fin -= 1
    return ini, fin


def _cita(m: Material, marca: _Marca) -> CitaDocumento:
    texto = m.paginas[marca.pagina]
    ini, fin = _ventana(texto, marca.desde, marca.hasta, 90, 110)
    literal = " ".join(texto[ini:fin].split())[:_MAX_CITA_CHARS]
    return CitaDocumento(pagina=marca.pagina + 1 if m.paginado else None, cita=literal)


def _citas(m: Material, marcas: Sequence[_Marca]) -> tuple[list[CitaDocumento], int]:
    """Las primeras citas, una por página, y en cuántas páginas más está."""
    por_pagina: dict[int, _Marca] = {}
    for marca in marcas:
        por_pagina.setdefault(marca.pagina, marca)
    elegidas = list(por_pagina.values())[:_MAX_CITAS]
    return [_cita(m, marca) for marca in elegidas], len(por_pagina) - len(elegidas)


def _del_pliego(pagina: PaginaConCita, desde: int, hasta: int) -> EvidenceRef:
    texto = pagina["texto"]
    ini, fin = _ventana(texto, desde, hasta, 80, 160)
    fin = min(fin, ini + 600)
    base = pagina["start_offset"] or 0
    return EvidenceRef(
        documento_id=pagina["documento_id"],
        page_number=pagina["page_number"],
        quote=texto[ini:fin],
        start_offset=base + ini,
        end_offset=base + fin,
        ocr=pagina["ocr"],
    )


def _hallar(patron: re.Pattern[str], planos: Sequence[str]) -> Iterator[tuple[int, re.Match[str]]]:
    for i, texto in enumerate(planos):
        for casa in patron.finditer(texto):
            yield i, casa


# ── 1. Extensión y formato ───────────────────────────────────────────────────

_LETRAS: Final = "|".join(
    n.replace(" ", r"\s+") for n in sorted(_NUMEROS, key=len, reverse=True) if len(n) > 2
)
_CANTIDAD: Final = (
    rf"(?:\b(?:{_LETRAS})\s*\(\s*(?P<par>\d{{1,3}})\s*\)|\b(?P<num>\d{{1,3}})(?:\s*\([a-z\s]+\))?"
    rf"|\b(?P<letra>{_LETRAS}))"
)
#: En castellano, catalán y gallego.
_UNIDAD: Final = (
    r"(?P<unidad>paginas?|pagines?|paxinas?|folios?|fulls?|hojas?|follas?|caras?|cares)\b"
)
_LIMITE: Final = re.compile(
    r"(?:\bmaxim\w*|\bsuper[ae]\w*|\bexced\w*|\bsuperior(?:es)?\s+a|\brebas\w+|\bsobrepas\w+"
    r"|\bextensi\w+|\bextensao|\blimite\w*|\blongitud|\bhasta|\bno\s+mas\s+de)"
    rf"(?P<medio>[^.;\d]{{0,70}}?){_CANTIDAD}\s*{_UNIDAD}"
)
_LIMITE_DETRAS: Final = re.compile(
    rf"{_CANTIDAD}\s*{_UNIDAD}\s+(?:como\s+|de\s+)?(?:maxim\w*|a\s+lo\s+sumo)"
)
_DE_LA_OFERTA: Final = re.compile(
    r"\b(?:memoria|oferta|propuesta|proposicion|proposta|proxecto|sobre|archivo|arquivo|arxiu"
    r"|licitador|licitante|empresa\s+licitadora|proyecto\s+tecnico|plan\s+de\s+trabajo"
    r"|juicio\s+de\s+valor)"
)
_DE_UNA_PARTE: Final = re.compile(
    r"\bcada\s+(?:apartado|epigrafe|criterio|subcriterio|seccion|capitulo|uno|una)"
    r"|\bresumen\s+ejecutivo|\bcurricul|\bcvs?\b"
    r"|\bpor\s+(?:cada|perfil|proyecto|apartado|criterio|nueva|nuevo)"
)
_RECOMENDADO: Final = re.compile(r"\brecom(?:iend|end)|\borientativ|\baconsej")
_NO_CUENTA: Final = re.compile(
    r"\bsin\s+(?:contar|incluir|que\s+cuent|computar)|\bexcluyend|\bno\s+(?:se\s+)?(?:cont|comput)"
    r"|\bexcluid[oa]s?\s+(?:la\s+|el\s+)?(?:portada|indice|anexo)|\bsense\s+(?:comptar|incloure)"
)
#: La exclusión por pasarse, no la de la frase de al lado por otro motivo.
_LLEVA_A_EXCLUSION: Final = re.compile(
    r"\b(?:extension|exce[ds]|super[ae]|sobrepas|rebas|limite|pagin|folio|incumpl)"
    r"[^.;]{0,120}?\b(?:sera|siendo|motivo\s+de|causa\s+de|lugar\s+a|supon|implic|determina)"
    r"[^.;]{0,60}?(?:exclu|rechaz|inadmi)"
)
_UNA_CARA: Final = re.compile(r"\buna\s+(?:sola\s+)?cara")
_DOS_CARAS: Final = re.compile(r"\b(?:ambas|dos|doble)\s+caras?|\banverso")


class _Limite(NamedTuple):
    dicho: str
    #: Con la lectura estricta y con la generosa: un folio tiene dos caras.
    minimo: int
    maximo: int
    recomendado: bool
    descuenta: bool
    excluye: bool
    cita: EvidenceRef


def _cantidad(casa: re.Match[str]) -> int:
    cifra = casa["par"] or casa["num"]
    return int(cifra) if cifra else _NUMEROS[" ".join(casa["letra"].split())]


def _limites(m: Material) -> tuple[list[_Limite], list[EvidenceRef]]:
    """Los límites de la oferta entera y las citas de los que son solo de una parte."""
    generales: dict[tuple[int, int], _Limite] = {}
    de_parte: dict[str, EvidenceRef] = {}
    for pagina in m.pliego:
        texto = plano(pagina["texto"])
        casos = [*_LIMITE.finditer(texto), *_LIMITE_DETRAS.finditer(texto)]
        for casa in sorted(casos, key=lambda c: c.start()):
            ini, fin = casa.span()
            if "minim" in casa.group() and "maxim" not in casa.group():
                continue
            if not _DE_LA_OFERTA.search(texto, max(0, ini - 400), fin + 200):
                continue
            n = _cantidad(casa)
            if n == 0:
                continue
            cita = _del_pliego(pagina, ini, fin)
            if _DE_UNA_PARTE.search(texto, max(0, ini - 120), fin + 25):
                de_parte.setdefault(_junto(casa.group()), cita)
                continue
            alrededor = texto[max(0, ini - 60) : fin + 60]
            en_hojas = casa["unidad"].startswith(("folio", "full", "hoja", "foll"))
            if _UNA_CARA.search(alrededor) or casa["unidad"].startswith("car"):
                minimo = maximo = n
            elif _DOS_CARAS.search(alrededor):
                minimo, maximo = (2 * n, 2 * n) if en_hojas else (n, 2 * n)
            else:
                minimo, maximo = (n, 2 * n) if en_hojas else (n, n)
            generales.setdefault(
                (minimo, maximo),
                _Limite(
                    dicho=f"{n} {' '.join(pagina['texto'][slice(*casa.span('unidad'))].split())}",
                    minimo=minimo,
                    maximo=maximo,
                    recomendado=bool(_RECOMENDADO.search(texto, max(0, ini - 150), fin + 40)),
                    descuenta=bool(_NO_CUENTA.search(texto, fin, fin + 160)),
                    excluye=bool(_LLEVA_A_EXCLUSION.search(texto, ini, fin + 300)),
                    cita=cita,
                ),
            )
    return list(generales.values()), list(de_parte.values())


def extension(m: Material) -> Regla:
    """El límite de páginas del pliego contra las páginas del fichero."""
    limites, de_parte = _limites(m)
    hallazgos: list[HallazgoDocumento] = []
    sin_mirar: list[str] = []
    if de_parte:
        hallazgos.append(
            HallazgoDocumento(
                comprobacion="extension",
                gravedad="revisar",
                titulo="El pliego limita la extensión de algunas partes",
                detalle="No contamos las páginas de cada apartado. Compruébalas a mano.",
                pliego=de_parte[:_MAX_CITAS],
            )
        )
    if not limites:
        if not de_parte:
            sin_mirar.append(
                "No encontramos en el pliego un límite de páginas. Puede estar escrito de otra "
                "forma: búscalo antes de dar la extensión por buena."
            )
        return hallazgos, sin_mirar

    citas = [limite.cita for limite in limites[:_MAX_CITAS]]
    dichos = " · ".join(dict.fromkeys(limite.dicho for limite in limites))
    if not m.paginado:
        hallazgos.append(
            HallazgoDocumento(
                comprobacion="extension",
                gravedad="revisar",
                titulo=f"El pliego limita la extensión: {dichos}",
                detalle=(
                    "Este formato no tiene páginas fijas y no se pueden contar. Expórtalo a PDF, "
                    "súbelo y revisa ese fichero."
                ),
                pliego=citas,
            )
        )
        return hallazgos, sin_mirar

    total = len(m.paginas)
    matices: list[str] = []
    if any(limite.descuenta for limite in limites):
        matices.append("El pliego no cuenta algunas partes, como la portada o el índice.")
    if len(limites) > 1:
        matices.append("Hay más de un límite: mira cuál es el de este documento.")
    if any(limite.minimo != limite.maximo and total > limite.minimo for limite in limites):
        matices.append("Depende de si cada hoja cuenta por una cara o por las dos.")
    if any(limite.recomendado for limite in limites):
        matices.append("El pliego lo recomienda, no lo exige.")

    gravedad: GravedadHallazgo
    if all(total > limite.maximo for limite in limites):
        if all(limite.recomendado for limite in limites):
            gravedad = "revisar"
        else:
            gravedad = "exclusion" if any(limite.excluye for limite in limites) else "puntos"
        titulo = f"El documento tiene {total} páginas y el pliego pone el límite en {dichos}"
        consecuencia = "Lo que pasa del límite suele quedar sin valorar."
    elif any(total > limite.minimo for limite in limites):
        gravedad = "revisar"
        titulo = f"El documento tiene {total} páginas y puede pasarse del límite: {dichos}"
        consecuencia = ""
    else:
        gravedad = "dato"
        titulo = f"El documento tiene {total} páginas y el límite que encontramos es {dichos}"
        consecuencia = ""
    hallazgos.append(
        HallazgoDocumento(
            comprobacion="extension",
            gravedad=gravedad,
            titulo=titulo,
            detalle=" ".join([consecuencia, *matices]).strip()
            or "Comprueba que el límite es el de este documento.",
            pliego=citas,
        )
    )
    return hallazgos, sin_mirar


_DE_FORMATO: Final = re.compile(
    r"(?P<letra>\b(?:arial|calibri|times\s+new\s+roman|verdana|roboto|garamond|tahoma|helvetica)\b"
    r"|\b(?:tipo|cuerpo|tamano|mida|tipografia|fuente)\s+(?:minim\w+\s+)?(?:de\s+)?(?:la\s+)?"
    r"(?:letra|fuente|lletra))"
    r"|(?P<linea>\binterline\w+|\binterlin\w+|\bespaciado\s+(?:simple|sencillo|de\s+\d))"
    r"|(?P<margen>\bmargenes?\s+(?:minim\w+|no\s+inferior\w*|de\s+\d|superior))"
)


def formato(m: Material) -> Regla:
    """Letra, interlineado y márgenes que fija el pliego: se citan, no se miden."""
    citas: dict[str, EvidenceRef] = {}
    for pagina in m.pliego:
        texto = plano(pagina["texto"])
        casos = list(_DE_FORMATO.finditer(texto))
        for casa in casos:
            cerca = {c.lastgroup for c in casos if abs(c.start() - casa.start()) <= 250}
            # Una sola mención suelta es prosa («con un tipo de letra distinto»).
            if len(cerca) < 2 or not _DE_LA_OFERTA.search(
                texto, max(0, casa.start() - 800), casa.end() + 300
            ):
                continue
            cita = _del_pliego(pagina, casa.start(), casa.end() + 60)
            citas.setdefault(_junto(cita.quote), cita)
            break
    if not citas:
        return [], ["No encontramos en el pliego qué letra, interlineado o márgenes pide."]
    return [
        HallazgoDocumento(
            comprobacion="formato",
            gravedad="revisar",
            titulo="El pliego fija la letra, el interlineado o los márgenes",
            detalle="No los medimos en tu fichero. Compruébalos contra la cita.",
            pliego=list(citas.values())[:_MAX_CITAS],
        )
    ], []


# ── 2. Lo que va en el sobre de fórmulas ─────────────────────────────────────

#: Con la barra que separa las celdas de una tabla.
_EURO_DETRAS: Final = re.compile(r"[\s|]{0,5}(?:€|&euro;|eur(?:os)?\b)")
#: En «500 € 300 usuarios» el símbolo es de la cifra anterior.
_SIMBOLO_DELANTE: Final = r"(?<!\d)(?<!\d\s)(?:€|\beur(?:os)?\b)"
_EURO_DELANTE: Final = re.compile(rf"{_SIMBOLO_DELANTE}[\s|]{{0,5}}$")
_CON_CENTIMOS: Final = re.compile(rf"[.,'{_APOSTROFOS}](?:00?|-)$")
_IMPORTE_DELANTE: Final = re.compile(
    rf"{_SIMBOLO_DELANTE}[ \t|]{{0,5}}"
    r"(?P<cifra>\d{1,3}(?:\.\d{3})+(?:,\d{1,2})?|\d+(?:[.,]\d{1,2})?)(?![.,]?\d)"
)
#: «Importe (€)»: la tabla dice la moneda una vez, y las cifras de debajo van sin ella.
_COLUMNA_EN_EUROS: Final = re.compile(r"\(\s{0,3}(?:€|eur(?:os)?)\s{0,3}\)|\ben\s+euros\b")
_CON_DOS_DECIMALES: Final = re.compile(
    r"(?<![\d.,])(?P<cifra>\d{1,3}(?:\.\d{3})+,\d{2}|\d+,\d{2})(?![.,]?\d|\s{0,2}%)"
)
#: Desde mil, con o sin separador: «12.345,67», «12 345», «12345.67».
_CIFRA_GRANDE: Final = re.compile(
    rf"(?<![\d.,])(?P<entero>\d{{1,3}}(?:[.,'{_APOSTROFOS}\s]\d{{3}})+|\d{{4,}})"
    r"(?:[.,](?P<decimales>\d{1,2}))?(?!\d)"
)
_DE_PRECIO: Final = re.compile(
    r"\bprecios?\b|\boferta\s+economica|\bproposicion\s+economica|\btarifas?\b|\bhonorarios?\b"
    r"|\bimporte\s+(?:total|ofertado|de\s+la\s+oferta)|\bofert(?:amos|ado|a\s+de)\b|\biva\b"
    r"|\bcoste\s+(?:total|hora|por\s+hora|del\s+(?:servicio|proyecto|contrato))"
)
_DE_DINERO: Final = re.compile(
    rf"{_DE_PRECIO.pattern}|€|&euro;|\beur(?:os)?\b|\bimportes?\b|\bpresupuestos?\b"
)
_POR_UNIDAD: Final = re.compile(
    r"\s*(?:/|por|la|al|a\s+la)\s*(?:hora|h\b|jornada|dia|mes|ano|usuario|licencia|perfil|puesto)"
)
_DE_REFERENCIAS: Final = re.compile(
    r"\breferencias?\b|\bexperiencias?\b|\bclientes?\b|\bproyectos?\s+(?:similar|realizad|anterior)"
    r"|\btrabajos?\s+(?:similar|realizad)|\bcasos?\s+de\s+exito|\bhemos\s+(?:realizad|ejecutad)"
    r"|\badjudicatari\w+\s+de|\bcifra\s+de\s+negocio|\bvolumen\s+(?:anual\s+)?de\s+negocio"
    r"|\bfacturacion\b|\bcapital\s+social|\bpoliza|\bseguro\s+de"
)
_PCT: Final = r"\b\d{1,2}(?:[.,]\d{1,3})?\s*(?:%|por\s+ciento)"
#: «Baja» a secas no vale: «baja laboral», «prioridad baja».
_REBAJA: Final = (
    r"\b(?:baja\s+(?:lineal|economica|unica|porcentual|ofertada|media|del?\b|sobre\b)"
    r"|descuentos?\b|rebajas?\b|rappel\b"
    r"|reduccion\s+(?:del?|en|sobre)\s+(?:el\s+|la\s+|los\s+|las\s+)?"
    r"(?:precio|presupuesto|tarifa|importe)\w*)"
)
_BAJA: Final = re.compile(rf"{_REBAJA}[^.;%]{{0,60}}?{_PCT}|{_PCT}[^.;%]{{0,25}}?{_REBAJA}")

_SECRETO: Final = "Adelantarlo en este sobre puede ser causa de exclusión (art. 139 de la LCSP)."
_SOLO_EN_CIFRAS: Final = (
    "Buscamos el precio total en cifras. Escrito en letras, dentro de una imagen o repartido por "
    "lotes o por años no lo vemos."
)


def _patron_del_importe(valor: Decimal) -> re.Pattern[str]:
    """Ese importe con cualquier separador: «123.456,78», «123 456.78», «123456,78»."""
    entero, _, centimos = f"{valor:.2f}".partition(".")
    grupos: list[str] = []
    while entero:
        grupos.insert(0, entero[-3:])
        entero = entero[:-3]
    decimales = rf"[.,'{_APOSTROFOS}]" + centimos
    if centimos == "00":
        decimales = rf"(?:[.,'{_APOSTROFOS}](?:00?|-))?"
    millares = rf"[.,'{_APOSTROFOS}\s]?"
    return re.compile(r"(?<![\d.,])" + millares.join(grupos) + decimales + r"(?![.,]?\d)")


def _del_precio(
    m: Material, planos: Sequence[str], gravedad: GravedadHallazgo
) -> tuple[list[HallazgoDocumento], list[_Marca], list[str]]:
    """Las apariciones del precio de la oportunidad, con o sin IVA y redondeado.

    Una cifra redonda puede ser cualquier cosa. Con céntimos o con el símbolo al lado es
    el precio; cerca de palabras de dinero, hay que mirarla; suelta, no acusa pero se dice.
    """
    if m.precio is None:
        return [], [], []
    exacto = m.precio.quantize(Decimal("0.01"), ROUND_HALF_UP)
    redondo = exacto.quantize(Decimal("1"), ROUND_HALF_UP)
    formas: dict[Decimal, str] = {exacto: "el precio de tu oferta"}
    formas.setdefault(redondo, "el precio de tu oferta, redondeado")
    for tipo in (21, 10):
        con_iva = (exacto * (100 + tipo) / 100).quantize(Decimal("0.01"), ROUND_HALF_UP)
        formas.setdefault(con_iva, f"el precio de tu oferta con el {tipo} % de IVA")

    hallazgos: list[HallazgoDocumento] = []
    vistas: list[_Marca] = []
    sin_mirar: list[str] = []
    for valor, que in formas.items():
        patron = _patron_del_importe(valor)
        redonda = valor == valor.to_integral() and len(f"{valor:.0f}".rstrip("0")) < 4
        claras: list[_Marca] = []
        dudosas: list[_Marca] = []
        sueltas: list[_Marca] = []
        for i, casa in _hallar(patron, planos):
            ini, fin = casa.span()
            if (
                not redonda
                or _CON_CENTIMOS.search(casa.group())
                or _EURO_DETRAS.match(planos[i], fin)
                or _EURO_DELANTE.search(planos[i], max(0, ini - 10), ini)
            ):
                claras.append(_Marca(i, ini, fin))
            elif _DE_DINERO.search(planos[i], max(0, ini - 300), fin + 60):
                dudosas.append(_Marca(i, ini, fin))
            else:
                sueltas.append(_Marca(i, ini, fin))
        marcas = sorted(claras + dudosas)
        if sueltas and not marcas:
            paginas = list(dict.fromkeys(suelta.pagina + 1 for suelta in sueltas))
            donde = f" en la página {paginas[0]}" if m.paginado else ""
            resto = f" y en {len(paginas) - 1} más" if m.paginado and len(paginas) > 1 else ""
            sin_mirar.append(
                f"La cifra {formatear_numero(float(valor), decimales=0)}, que es {que}, aparece"
                f"{donde}{resto} sin nada que diga que es dinero. Compruébala."
            )
        if not marcas:
            continue
        vistas += marcas
        en_pliego = next(
            (
                _del_pliego(pagina, *publicada.span())
                for pagina in m.pliego
                if (publicada := patron.search(plano(pagina["texto"])))
            ),
            None,
        )
        publico = en_pliego is not None or any(
            math.isclose(float(valor), oficial, abs_tol=0.01) for oficial in m.importes_oficiales
        )
        citas, mas = _citas(m, marcas)
        hallazgos.append(
            HallazgoDocumento(
                comprobacion="sobre",
                gravedad="revisar" if publico or not claras else gravedad,
                titulo=f"{'Aparece' if claras else 'Puede que aparezca'} {que}: "
                f"{formatear_numero(float(valor), decimales=2)} €",
                detalle=(
                    "Esa cifra también es del anuncio o del pliego. Comprueba que se lee como el "
                    "presupuesto del contrato y no como tu oferta."
                    if publico
                    else f"{_SECRETO} Quítalo antes de presentar."
                    if claras
                    else f"{_SECRETO} Va sin el símbolo del euro: comprueba si es tu oferta."
                ),
                citas=citas,
                mas=mas,
                pliego=[en_pliego] if en_pliego else [],
            )
        )
    return hallazgos, vistas, sin_mirar


def _importes_de(texto: str) -> list[tuple[float, int, int]]:
    """Los importes en euros, también con el símbolo delante o solo en la cabecera de la tabla."""
    leidos = {ini: (valor, ini, fin) for valor, ini, fin in importes_con_posicion(texto)}
    sin_simbolo_detras = list(_IMPORTE_DELANTE.finditer(texto))
    if cabecera := _COLUMNA_EN_EUROS.search(texto):
        sin_simbolo_detras += _CON_DOS_DECIMALES.finditer(texto, cabecera.end())
    for casa in sin_simbolo_detras:
        ini, fin = casa.span("cifra")
        for valor in importes_en_texto(f"{casa['cifra']} €"):
            leidos.setdefault(ini, (valor, ini, fin))
    return [leidos[ini] for ini in sorted(leidos)]


def _importes(
    m: Material, planos: Sequence[str], gravedad: GravedadHallazgo, del_precio: Sequence[_Marca]
) -> list[HallazgoDocumento]:
    """Los importes en euros que no salen ni del pliego ni del anuncio."""
    publicos = {round(v, 2) for v in m.importes_oficiales}
    for pagina in m.pliego:
        texto = plano(pagina["texto"])
        publicos |= {round(v, 2) for v, _, _ in _importes_de(texto)}
        # En sus cuadros el símbolo va en la cabecera: desde mil cuentan también sin él.
        for casa in _CIFRA_GRANDE.finditer(texto):
            entero = re.sub(r"\D", "", casa["entero"])
            publicos.add(float(f"{entero}.{casa['decimales'] or 0}"))
    ya_dichas = sorted(del_precio)

    def es_del_precio(marca: _Marca) -> bool:
        # La última que empieza antes de que este importe acabe: no se pisan entre ellas.
        n = bisect_left(ya_dichas, _Marca(marca.pagina, marca.hasta, 0))
        return (
            n > 0
            and ya_dichas[n - 1].pagina == marca.pagina
            and marca.desde < ya_dichas[n - 1].hasta
        )

    precios: list[_Marca] = []
    otros: list[_Marca] = []
    for i, texto in enumerate(planos):
        for valor, ini, fin in _importes_de(texto):
            marca = _Marca(i, ini, fin)
            if round(valor, 2) in publicos or es_del_precio(marca):
                continue
            de_otro = _DE_REFERENCIAS.search(texto, max(0, ini - 250), fin + 60)
            de_precio = _DE_PRECIO.search(texto, max(0, ini - 90), fin + 40)
            if _POR_UNIDAD.match(texto, fin) or (de_precio and not de_otro):
                precios.append(marca)
            else:
                otros.append(marca)
    if not m.pliego and (precios or otros):
        # Sin el pliego no se sabe de quién es un importe: se enseñan todos, sin acusar.
        citas, mas = _citas(m, sorted(precios + otros))
        return [
            HallazgoDocumento(
                comprobacion="sobre",
                gravedad="revisar",
                titulo="Hay importes en euros que no hemos podido contrastar",
                detalle="No tenemos el texto del pliego. Comprueba que ninguno es de tu oferta.",
                citas=citas,
                mas=mas,
            )
        ]
    hallazgos = []
    if precios:
        citas, mas = _citas(m, precios)
        hallazgos.append(
            HallazgoDocumento(
                comprobacion="sobre",
                gravedad=gravedad,
                titulo="Hay precios o tarifas que no salen del pliego",
                detalle=f"{_SECRETO} Comprueba si son tuyos.",
                citas=citas,
                mas=mas,
            )
        )
    if otros:
        citas, mas = _citas(m, otros)
        hallazgos.append(
            HallazgoDocumento(
                comprobacion="sobre",
                gravedad="revisar",
                titulo="Hay importes en euros que no salen del pliego",
                detalle=(
                    "Pueden ser de una referencia o de otro contrato. Comprueba que ninguno deja "
                    "deducir tu oferta."
                ),
                citas=citas,
                mas=mas,
            )
        )
    return hallazgos


class _Tema(NamedTuple):
    """Un compromiso que los pliegos puntúan con fórmula."""

    que: str
    #: Cómo lo nombra el criterio.
    criterio: re.Pattern[str]
    #: Cómo se compromete una cifra; cada forma con ``n`` y ``u``.
    compromiso: tuple[re.Pattern[str], ...]


_N: Final = rf"\b(?P<n>\d{{1,4}}|{_LETRAS})(?:\s*+\([a-z\d\s]{{1,40}}\))?\s*+"


def _tema(que: str, criterio: str, palabras: str, unidades: str, hueco: int = 70) -> _Tema:
    u = rf"(?P<u>{unidades})\b"
    return _Tema(
        que,
        re.compile(criterio),
        (
            re.compile(rf"\b(?:{palabras})[^.;]{{0,{hueco}}}?{_N}{u}"),
            re.compile(rf"{_N}{u}[^.;]{{0,35}}?\b(?:{palabras})"),
        ),
    )


_TEMAS: Final = (
    _tema("el plazo de garantía", r"\bgarantia", r"garantia", r"mes(?:es)?|anos?"),
    _tema(
        "la bolsa de horas",
        r"\bbolsa\s+de\s+horas|\bhoras\s+(?:adicional|gratuit|sin\s+coste|extra)",
        r"bolsa|adicional\w*|gratuit\w*|sin\s+coste",
        r"horas?",
    ),
    _tema("las horas de formación", r"\bformacion", r"formacion", r"horas?|jornadas?|sesiones"),
    _tema(
        "los tiempos de respuesta",
        r"\btiempos?\s+(?:maximo\s+)?de\s+(?:respuesta|resolucion|atencion)|\bsla\b|\bans\b",
        r"respuesta|resolucion|atencion",
        r"minutos?|min|horas?|h|dias?",
    ),
    _tema(
        "la reducción de plazos",
        r"\b(?:reduccion|mejora|disminucion)\s+(?:del?|en\s+el|en\s+los)\s+plazos?"
        r"|\bplazo\s+de\s+(?:entrega|ejecucion|implantacion)",
        r"plazo|entrega|reduccion|implantacion",
        r"dias?|semanas?|mes(?:es)?",
    ),
    _tema(
        "los años de experiencia del equipo",
        r"\bexperiencia",
        r"experiencia",
        r"anos?",
        hueco=40,
    ),
)


def _cifra(casa: re.Match[str]) -> tuple[int, str]:
    crudo = " ".join(casa["n"].split())
    return int(crudo) if crudo.isdigit() else _NUMEROS[crudo], casa["u"][:3]


def _compromisos(
    m: Material, planos: Sequence[str], gravedad: GravedadHallazgo
) -> list[HallazgoDocumento]:
    """Cifras de lo que el pliego puntúa con fórmula y no es el precio."""
    hallazgos = []
    pliego = [plano(p["texto"]) for p in m.pliego]
    for tema in _TEMAS:
        criterio = next(
            (
                c
                for c in m.criterios_formula
                if tema.criterio.search(plano(f"{c.nombre} {c.texto}"))
            ),
            None,
        )
        if criterio is None:
            continue
        del_pliego = {_cifra(c) for p in tema.compromiso for _, c in _hallar(p, pliego)}
        propias: list[_Marca] = []
        minimas: list[_Marca] = []
        for patron in tema.compromiso:
            for i, casa in _hallar(patron, planos):
                marca = _Marca(i, *casa.span())
                (minimas if _cifra(casa) in del_pliego else propias).append(marca)
        if not propias and not minimas:
            continue
        citas, mas = _citas(m, sorted(propias or minimas))
        hallazgos.append(
            HallazgoDocumento(
                comprobacion="sobre",
                gravedad=gravedad if propias else "revisar",
                titulo=f"Adelantas {tema.que}, que el pliego valora con fórmula"
                if propias
                else f"Citas {tema.que}, que el pliego valora con fórmula",
                detalle=(
                    f"El criterio es «{criterio.nombre}». "
                    + (
                        f"{_SECRETO} Comprueba si la cifra es tu compromiso."
                        if propias
                        else "La cifra también está en el pliego: comprueba que es el mínimo que "
                        "exige y no lo que ofreces."
                    )
                ),
                citas=citas,
                mas=mas,
                pliego=[criterio.cita] if criterio.cita else [],
            )
        )
    return hallazgos


def sobre_de_formulas(m: Material) -> Regla:
    """El precio, la baja y los compromisos con fórmula, en un documento que no los admite."""
    if m.sobre == "formulas":
        return [], [
            "Va en el sobre de precio o fórmulas: no buscamos en él el precio ni otras cifras."
        ]
    planos = [plano(p) for p in m.paginas]
    sin_mirar: list[str] = []
    gravedad: GravedadHallazgo = "exclusion"
    if m.criterios_formula and not m.criterios_valor:
        # Sin juicio de valor no hay un sobre que abrir antes que el precio.
        gravedad = "revisar"
        sin_mirar.append(
            "No nos consta ningún criterio de juicio de valor: si todo va en el mismo sobre, el "
            "precio puede aparecer. Compruébalo en el pliego."
        )
    sin_mirar.append(
        "La oportunidad no tiene precio de oferta: no pudimos buscarlo en el documento."
        if m.precio is None
        else _SOLO_EN_CIFRAS
    )
    if not m.criterios_formula:
        sin_mirar.append(
            "No nos constan los criterios con fórmula: no buscamos garantías, bolsas de horas ni "
            "plazos que no deban ir en este sobre."
        )
    hallazgos, del_precio, avisos = _del_precio(m, planos, gravedad)
    sin_mirar += avisos
    hallazgos += _importes(m, planos, gravedad, del_precio)
    rebajas = [
        _Marca(i, *casa.span())
        for i, casa in _hallar(_BAJA, planos)
        if not re.search(
            r"anormal|temerari|desproporcion",
            planos[i][max(0, casa.start() - 150) : casa.end() + 80],
        )
    ]
    if rebajas:
        citas, mas = _citas(m, rebajas)
        hallazgos.append(
            HallazgoDocumento(
                comprobacion="sobre",
                gravedad=gravedad,
                titulo="Hay un porcentaje de baja o de descuento",
                detalle=f"{_SECRETO} Comprueba si habla de tu oferta.",
                citas=citas,
                mas=mas,
            )
        )
    hallazgos += _compromisos(m, planos, gravedad)
    return hallazgos, sin_mirar


# ── 3. Criterios de juicio de valor ──────────────────────────────────────────

#: Palabras que están en cualquier criterio y no dicen de qué trata.
_VACIAS: Final = (
    "las los del por para segun sus una uno unos unas que como con sin entre ante hasta "
    "criterio criterios subcriterio valoracion valorara valoraran evaluacion adjudicacion juicio "
    "valor subjetivo subjetivos tecnica tecnico tecnicas tecnicos oferta ofertas propuesta "
    "propuestas memoria calidad adecuacion descripcion descriptiva presentada presentado "
    "puntos punto maximo maxima apartado licitador licitadora servicio servicios contrato objeto "
    "mejor grado nivel general evaluable evaluables mediante cuya depende cuantificable "
    "cuantificables formula formulas pliego documentacion documento sobre archivo requerido "
    "proposta"
)


def _terminos(criterio: Criterio) -> list[str]:
    """Las raíces que distinguen un criterio de los demás."""
    nombre = re.sub(r"\([^)]*\)", " ", plano(criterio.nombre))
    vacias = set(_VACIAS.split())
    raices = []
    for palabra in re.findall(r"[a-z]{3,}", nombre):
        if palabra not in vacias:
            raices.append(palabra[:6] if len(palabra) > 6 else palabra.rstrip("s"))
    return list(dict.fromkeys(raices))[:6]


def _aciertos(raices: Sequence[str], texto: str) -> int:
    return sum(1 for raiz in raices if re.search(rf"\b{raiz}", texto))


def _renglones(texto: str) -> Iterator[tuple[int, int]]:
    inicio = 0
    for renglon in texto.split("\n"):
        yield inicio, inicio + len(renglon)
        inicio += len(renglon) + 1


_ENTRADAS_DE_UN_INDICE: Final = 3
#: Renglones entre el rótulo «Índice» y el número de su primera entrada.
_CABECERA_DE_INDICE: Final = 4
#: Puntos, un tabulador o un hueco ancho delante del número de página.
_GUIA: Final = re.compile(r"(?:[.…_\t] ?| {3})\d{1,4}$")
_ROTULO_DE_INDICE: Final = re.compile(
    r"(?:\d{1,2}\.?\s)?(?:indice|index|sumario|sumari|continguts"
    r"|(?:(?:tabla|taula|taboa)\sde\s)?(?:contenidos?|contidos))(?:\s\w{1,20}){0,4}:?"
)


def _pagina_citada(renglon: str) -> int | None:
    """El número con que acaba un renglón que además lleva texto, como en un índice."""
    titulo, _, numero = renglon.strip().replace("\t", " ").rpartition(" ")
    if numero.isascii() and numero.isdigit() and len(numero) <= 3 and re.search(r"\w", titulo):
        return int(numero)
    if entrada := _ENTRADA_DE_INDICE.search(renglon):
        return int(re.sub(r"\D", "", entrada.group()))
    return None


def _sin_indice(texto: str) -> tuple[str, bool]:
    """El texto con las entradas del índice en blanco, sin mover ninguna posición.

    Son tres renglones que acaban en un número de página que no baja. Si algo más dice que
    es un índice (se titula así, o lleva puntos guía o tabuladores), entre dos entradas cabe
    un renglón, porque un título largo ocupa dos, y el de delante de la primera también es
    suyo. Si no, van seguidos: pueden ser una tabla con su título encima.

    El segundo valor dice si hay un índice cuyas entradas no se han podido separar.

    shortcut: el título de dos renglones de un índice sin rótulo ni guías cuenta como
    apartado; mirar si se repite más adelante, si sale en documentos reales.
    """
    renglones = [(ini, fin) for ini, fin in _renglones(texto) if texto[ini:fin].strip()]
    rotulo = next(
        (
            n
            for n, (ini, fin) in enumerate(renglones)
            if fin - ini <= 80 and _ROTULO_DE_INDICE.fullmatch(_junto(texto[ini:fin]))
        ),
        None,
    )
    paginas = [_pagina_citada(texto[ini:fin]) for ini, fin in renglones]
    con_guia = sum(
        1
        for pagina, (ini, fin) in zip(paginas, renglones, strict=True)
        if pagina is not None and _GUIA.search(texto[ini:fin].rstrip())
    )
    seguro = rotulo is not None or con_guia >= _ENTRADAS_DE_UN_INDICE
    salto = 2 if seguro else 1
    cadenas: list[list[int]] = [[]]
    for n, pagina in enumerate(paginas):
        if pagina is None:
            continue
        if cadenas[-1]:
            anterior = cadenas[-1][-1]
            if n - anterior > salto or pagina < (paginas[anterior] or 0):
                cadenas.append([])
        cadenas[-1].append(n)

    tapados: set[int] = set()
    for cadena in cadenas:
        if len(cadena) < _ENTRADAS_DE_UN_INDICE:
            continue
        desde = cadena[0]
        if rotulo is not None and rotulo < desde <= rotulo + _CABECERA_DE_INDICE:
            desde = rotulo
        elif seguro:
            desde = max(0, desde - 1)
        tapados.update(range(desde, cadena[-1] + 1))
    salida: list[str] = []
    hasta = 0
    for n in sorted(tapados):
        ini, fin = renglones[n]
        salida += [texto[hasta:ini], " " * (fin - ini)]
        hasta = fin
    return "".join([*salida, texto[hasta:]]), rotulo is not None and not tapados


def _titulos(paginas: Sequence[tuple[str, bool]]) -> Iterator[_Marca]:
    """Los renglones del documento que parecen el título de un apartado."""
    for i, (texto, con_indice) in enumerate(paginas):
        if con_indice:
            continue
        for ini, fin in _renglones(texto):
            renglon = texto[ini:fin].strip()
            primera = next((c for c in renglon if c.isalnum()), "")
            if (
                3 <= len(renglon) <= 120
                and not renglon.endswith((".", ",", ";"))
                and (primera.isdigit() or primera.isupper())
                and not _ENTRADA_DE_INDICE.search(renglon)
            ):
                yield _Marca(i, ini, fin)


def criterios(m: Material) -> tuple[list[CriterioDocumento], list[str]]:
    """Cada criterio de juicio de valor y dónde lo trata el documento."""
    if m.sobre == "formulas":
        return [], []
    if not m.criterios_valor:
        return [], [
            "No nos constan los criterios de juicio de valor de este pliego: no comprobamos si "
            "el documento los responde todos."
        ]
    paginas = [_sin_indice(p) for p in m.paginas]
    planos = [plano(texto) for texto, _ in paginas]
    titulos = [
        (marca, planos[marca.pagina][marca.desde : marca.hasta]) for marca in _titulos(paginas)
    ]
    revisados: list[CriterioDocumento] = []
    genericos: list[str] = []
    for criterio in m.criterios_valor:
        raices = _terminos(criterio)
        if not raices:
            genericos.append(criterio.nombre)
            continue
        en_titulo = math.ceil(0.75 * len(raices))
        marca = next((t for t, texto in titulos if _aciertos(raices, texto) >= en_titulo), None)
        if marca is not None:
            revisados.append(
                CriterioDocumento(
                    nombre=criterio.nombre,
                    estado="tratado",
                    cita=_cita(m, marca),
                    pliego=criterio.cita,
                )
            )
            continue
        en_pagina = math.ceil(0.6 * len(raices))
        mencion = next(
            (
                _Marca(i, *casa.span())
                for i, texto in enumerate(planos)
                if _aciertos(raices, texto) >= en_pagina
                for casa in [re.search("|".join(rf"\b{r}\w*" for r in raices), texto)]
                if casa
            ),
            None,
        )
        revisados.append(
            CriterioDocumento(
                nombre=criterio.nombre,
                estado="dudoso" if mencion else "no_encontrado",
                cita=_cita(m, mencion) if mencion else None,
                pliego=criterio.cita,
            )
        )
    sin_mirar = (
        [
            f"El pliego no detalla qué valora en {', '.join(f'«{g}»' for g in genericos[:3])}: no "
            "pudimos buscarlo en el documento."
        ]
        if genericos
        else []
    )
    return revisados, sin_mirar


def sin_responder(revisados: Sequence[CriterioDocumento]) -> list[HallazgoDocumento]:
    """El aviso de los criterios que no aparecen en el documento."""
    faltan = [c for c in revisados if c.estado == "no_encontrado"]
    if not faltan:
        return []
    nombres = ", ".join(f"«{c.nombre}»" for c in faltan[:_MAX_CITAS])
    resto = f" y {len(faltan) - _MAX_CITAS} más" if len(faltan) > _MAX_CITAS else ""
    return [
        HallazgoDocumento(
            comprobacion="criterios",
            gravedad="puntos",
            titulo="Hay criterios de juicio de valor que no encontramos en el documento"
            if len(faltan) > 1
            else "Hay un criterio de juicio de valor que no encontramos en el documento",
            detalle=(
                f"{nombres}{resto}. Puede estar con otras palabras: comprueba que cada uno tiene "
                "su respuesta."
            ),
            pliego=[c.pliego for c in faltan if c.pliego][:_MAX_CITAS],
        )
    ]


# ── 4. Restos de otra oferta ─────────────────────────────────────────────────

_EXPEDIENTE: Final = re.compile(
    r"\b(?:expedientes?|expte|expdte|exp)\b\.?\s*+(?:n\s?[.ºo°]{1,2}|num(?:ero)?\b\.?)?\s*+:?\s*+"
    r"(?P<codigo>[a-z0-9][a-z0-9./_-]{3,}[a-z0-9])"
)
_MAYUSCULA: Final = "A-ZÁÉÍÓÚÜÑÇÀÈÒ"


def _o_en_mayusculas(nombres: str) -> str:
    """Esas palabras, o las mismas enteras en mayúsculas, como van en una portada."""
    return f"(?:{nombres}|{nombres.upper()})".replace(" ", r"\s+")


#: Los que se reconocen por cómo empiezan: «Ayuntamiento de…».
_TIPO_DE_ORGANO: Final = _o_en_mayusculas(
    "Ayuntamiento|Ajuntament|Concello|Diputaci[oó]n?|Universidad|Universitat|Consejer[ií]a"
    "|Conselleria|Conseller[ií]a|Cabildo|Hospital|Mancomunidad|Consorcio|Ministerio"
)
#: Los que solo valen enteros: «Gobierno del Servicio» y «Junta de Gobierno» no son otro órgano.
_ORGANO_CON_NOMBRE: Final = _o_en_mayusculas(
    "Junta de Andaluc[ií]a|Junta de Castilla y Le[oó]n|Junta de Extremadura"
    "|Junta de Comunidades de Castilla|Xunta de Galicia"
    "|Generalitat de Catalunya|Generalitat de Catalu[nñ]a|Generalitat Valenciana"
    "|Gobierno de Arag[oó]n|Gobierno de Canarias|Gobierno de Cantabria|Gobierno de La Rioja"
    "|Gobierno de Navarra|Gobierno Vasco|Govern de les Illes Balears"
    "|Servicio (?:Andaluz|Aragon[eé]s|Canario|C[aá]ntabro|Extreme[nñ]o|Gallego|Madrile[nñ]o"
    "|Murciano|Navarro|Riojano) de Salud"
)
_ORGANO: Final = re.compile(
    rf"\b(?:{_ORGANO_CON_NOMBRE}\b|{_TIPO_DE_ORGANO}\s+"
    rf"(?:{_o_en_mayusculas('Provincial|Foral|General|Universitario')}\s+)?"
    rf"(?:{_o_en_mayusculas('d[eo]l?|d[eo] l[ao]s?')}\s+|[dD]['{_APOSTROFOS}])?"
    rf"[{_MAYUSCULA}][\w'{_APOSTROFOS}·-]+"
    rf"(?:[ \t]+(?:{_o_en_mayusculas('de|del|la|las|los|el|i|y')}\s+){{0,2}}[{_MAYUSCULA}]"
    rf"[\w'{_APOSTROFOS}·-]+){{0,3}})"
)
_OTROS_ORGANISMOS: Final = (
    "Reconocemos otro organismo por cómo empieza su nombre («Ayuntamiento de…», «Ministerio "
    "de…»). Si el documento lo nombra solo por sus siglas, o es una empresa pública, no lo vemos."
)
#: El mismo organismo, nombrado en otra lengua oficial que el pliego.
_EN_CASTELLANO: Final = (
    ("ajuntament", "ayuntamiento"),
    ("concello", "ayuntamiento"),
    ("universitat", "universidad"),
    ("conselleria", "consejeria"),
    ("diputacio ", "diputacion "),
    ("xunta", "junta"),
    ("catalunya", "cataluna"),
)
_EMPRESA: Final = re.compile(
    rf"(?<!\w)(?P<nombre>[{_MAYUSCULA}][\w&'{_APOSTROFOS}·.-]{{0,40}}+"
    rf"(?:\s+(?:[{_MAYUSCULA}&][\w&'{_APOSTROFOS}·.-]{{0,40}}+|de|del|la|y|e)){{0,5}}?)"
    r",?\s+S\.?\s?[LA]\.?(?:\s?[LU]\.?)?(?!\w)"
)
_VIGENCIA: Final = re.compile(
    r"\b(?:valid[oa]s?|vigentes?|vigencia|caduca\w*|caducidad|vence|vencimiento|expira\w*)\b"
    r"[^.;\n]{0,50}"
)
_FIRMADO: Final = re.compile(r"\ben\s+[a-z]\w+(?:\s+\w+){0,3},\s+a\s+\d{1,2}\s+de\s+[^.;\n]{4,30}")
_SIN_RELLENAR: Final = re.compile(
    r"\berror!?\s+(?:marcador\s+no\s+definido|bookmark\s+not|no\s+se\s+encuentra\s+el\s+origen"
    r"|reference\s+source)|\blorem\s+ipsum|\bx{4,}\b"
    r"|[\[<](?:completar|rellenar|insertar|indicar|pendiente|nombre|fecha|empresa)[^\]>\n]{0,40}[\]>]"
)
#: Cada nombre se busca en el pliego entero: con tantos ajenos, el aviso ya está dado.
_MAX_AJENOS: Final = 1_000
#: Una oferta se firma dentro de su plazo de presentación, que no llega a medio año.
_DIAS_DE_FIRMA: Final = 180


def _codigo(texto: str) -> str:
    return re.sub(r"[^a-z0-9]", "", plano(texto))


def _escrito_entero(codigo: str) -> re.Pattern[str]:
    """Ese expediente con cualquier separador, y no un trozo de otro número.

    Un «12/2024» tampoco vale dentro de una fecha, «10/12/2024».
    """
    grupos = re.findall(r"\d+|[a-z]+", codigo)
    parece_mes = len(grupos) == 2 and re.fullmatch(r"(?:0?\d|1[0-2])[^a-z\d]+\d{4}", codigo)
    return re.compile(
        (r"(?<!\d[/.-])" if parece_mes else "")
        + r"(?<!\d)"
        + r"[^a-z0-9]{0,3}".join(grupos)
        + r"(?!\d)"
    )


def _organismo(texto: str) -> str:
    """El texto plegado, con los organismos en castellano."""
    plegado = _junto(texto)
    for otra, castellano in _EN_CASTELLANO:
        plegado = plegado.replace(otra, castellano)
    return plegado


def _lo_nombra(organismo: str, textos: str) -> bool:
    """Si *textos* dice ese organismo, aunque el documento le pegue otras palabras detrás."""
    palabras = organismo.split()
    return any(
        len(palabras[n - 1]) > 3 and palabras[n - 1] != "santa" and " ".join(palabras[:n]) in textos
        for n in range(len(palabras), 1, -1)
    )


def _nombres_ajenos(
    m: Material, patron: re.Pattern[str], propio: Callable[[str], bool]
) -> dict[str, list[_Marca]]:
    """Los nombres que casan fuera de un apartado de referencias y no son *propio*."""
    vistos: dict[str, list[_Marca]] = {}
    # Buscar un nombre en el pliego lo recorre entero, y el mismo sale en cada página.
    propio = cache(propio)
    for i, texto in enumerate(m.paginas):
        seguido = plano(texto)
        for casa in patron.finditer(texto):
            if propio(casa.group()):
                continue
            if _DE_REFERENCIAS.search(seguido, max(0, casa.start() - 250), casa.end() + 100):
                continue
            vistos.setdefault(" ".join(casa.group().split()), []).append(_Marca(i, *casa.span()))
            if len(vistos) >= _MAX_AJENOS:
                return vistos
    return vistos


def _resto(
    m: Material,
    titulo: str,
    detalle: str,
    marcas: Sequence[_Marca],
    gravedad: GravedadHallazgo = "revisar",
) -> HallazgoDocumento:
    citas, mas = _citas(m, marcas)
    return HallazgoDocumento(
        comprobacion="restos",
        gravedad=gravedad,
        titulo=titulo,
        detalle=detalle,
        citas=citas,
        mas=mas,
    )


def restos(m: Material) -> Regla:
    """Nombres, expedientes y fechas de otra oferta, y huecos de la plantilla."""
    planos = [plano(p) for p in m.paginas]
    hallazgos: list[HallazgoDocumento] = []
    sin_mirar: list[str] = []
    if m.pliego:
        pliego = " ".join(_junto(p["texto"]) for p in m.pliego)
        con_el_del_anuncio = f"{_junto(m.expediente or '')} | {pliego}"
        pegado = _codigo(con_el_del_anuncio)

        @cache
        def es_de_aqui(codigo: str) -> bool:
            # Pegado descarta casi todos sin recorrer el pliego con una expresión.
            return _codigo(codigo) in pegado and bool(
                _escrito_entero(codigo).search(con_el_del_anuncio)
            )

        de_otro_expediente = (
            _Marca(i, *casa.span())
            for i, casa in _hallar(_EXPEDIENTE, planos)
            if re.search(r"\d", casa["codigo"])
            and not es_de_aqui(casa["codigo"])
            and not _DE_REFERENCIAS.search(planos[i], max(0, casa.start() - 250), casa.end() + 100)
        )
        ajenos = list(islice(de_otro_expediente, _MAX_AJENOS))
        if ajenos:
            hallazgos.append(
                _resto(
                    m,
                    "Citas un expediente que no es el de este pliego",
                    "El número no aparece en el pliego: puede venir de una oferta anterior.",
                    ajenos,
                    "puntos",
                )
            )
        conocidos = _organismo(f"{m.organo or ''} | {pliego}")
        organos = _nombres_ajenos(m, _ORGANO, lambda n: _lo_nombra(_organismo(n), conocidos))
        if organos:
            hallazgos.append(
                _resto(
                    m,
                    f"Nombras a otro organismo: {', '.join(list(organos)[:3])}",
                    "No aparece en el pliego. Comprueba que no viene de una oferta anterior.",
                    [marca for marcas in organos.values() for marca in marcas],
                )
            )
        empresas = _empresas_ajenas(m, pliego)
        if empresas:
            hallazgos.append(
                _resto(
                    m,
                    f"Nombras a otras empresas: {', '.join(list(empresas)[:3])}",
                    "Comprueba que son proveedores o socios de esta oferta.",
                    [marca for marcas in empresas.values() for marca in marcas],
                )
            )
        sin_mirar.append(_OTROS_ORGANISMOS)
    else:
        sin_mirar.append(
            "Sin el texto del pliego no podemos saber si el documento nombra otro expediente, "
            "otro organismo u otra empresa."
        )

    vencidas, antiguas = [], []
    for i, casa in _hallar(_VIGENCIA, planos):
        fechas = fechas_escritas(casa.group())
        if fechas and max(fechas) < m.hoy:
            vencidas.append(_Marca(i, *casa.span()))
    for i, casa in _hallar(_FIRMADO, planos):
        if any((m.hoy - f).days > _DIAS_DE_FIRMA for f in fechas_escritas(casa.group())):
            antiguas.append(_Marca(i, *casa.span()))
    if vencidas:
        hallazgos.append(
            _resto(
                m,
                "Hay una vigencia que ya ha vencido",
                "Actualiza el certificado o la fecha.",
                vencidas,
                "puntos",
            )
        )
    if antiguas:
        hallazgos.append(
            _resto(
                m,
                "La fecha de la firma es de hace más de seis meses",
                "Puede venir de una oferta anterior.",
                antiguas,
            )
        )
    huecos = [_Marca(i, *casa.span()) for i, casa in _hallar(_SIN_RELLENAR, planos)]
    if huecos:
        hallazgos.append(
            _resto(
                m,
                "Quedan huecos o errores de la plantilla",
                "Complétalos antes de presentar.",
                huecos,
                "puntos",
            )
        )
    return hallazgos, sin_mirar


def _empresas_ajenas(m: Material, pliego: str) -> dict[str, list[_Marca]]:
    """Las empresas del documento que no son la propia ni salen en el pliego."""
    propia = normalize_company(m.organizacion) or ""
    todas: Counter[str] = Counter(
        nombre
        for texto in m.paginas
        for casa in _EMPRESA.finditer(texto)
        if (nombre := normalize_company(casa["nombre"]))
    )
    suyas = {n for n in todas if propia and (n in propia or propia in n)}
    if not suyas and todas:
        # La organización puede llamarse aquí de otra forma: la más nombrada es la suya.
        suyas = {todas.most_common(1)[0][0]}

    def es_propia(casa: str) -> bool:
        leida = _EMPRESA.match(casa)
        nombre = normalize_company(leida["nombre"]) if leida else None
        return not nombre or nombre in suyas or _junto(nombre) in pliego

    return _nombres_ajenos(m, _EMPRESA, es_propia)
