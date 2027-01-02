"""Reglas puras de las puntuaciones del acta de la mesa (sin BD ni red).

Lo comparten el job que lee el acta (``services/puntuaciones_acta.py``) y la
lectura que arma la ficha de adjudicación: aquí viven el contrato del JSON que
devuelve el modelo, la validación de cada fila contra su cita, y las reglas que
dicen cuál es la fila ganadora, cuál es la nuestra, en qué se perdió y qué
motivo proponer. Spec: ``docs/superpowers/specs/2026-11-01-puntuaciones-acta-design.md``
§5 (``es_precio``) y §6.2-§6.4.

Sin cita verificable no hay dato (ADR-014): una fila cuya cita no está
literalmente en el texto del acta, o no nombra al licitador, se tira, y una cifra que
la cita no trae queda vacía. Que la cita exista lo comprueba la validación de la ficha del pliego
(``_validated_evidence``); aquí no se copia.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, ConfigDict, Field, ValidationError

from db.repositories.documentos import PaginaConCita
from db.repositories.puntuaciones_acta import LoteDelExpediente, PuntuacionNueva
from services.normalization import fold_text, normalize_company
from services.rag._fact_sheet_parsing import (
    _ELIPSIS_RE,
    _normalize_quote,
    _validated_evidence,
    cita_literal_en_texto,
)
from shared.dto.pursuits import PursuitOutcomeReasonCode
from shared.normalization import NIF_PERSONAL_RE, sin_nif
from shared.numeric import sin_apostrofos
from shared.tender_facts import EvidenceRef

# --- El JSON del modelo --------------------------------------------------------


def _a_numero(valor: object) -> float | None:
    """«18,50» -> 18.5. Lo ilegible («n/d», «excluida», «—») es ``None``, no un error."""
    if valor is None or isinstance(valor, bool):
        return None
    if isinstance(valor, int | float):
        numero = float(valor)
    elif isinstance(valor, str):
        try:
            numero = float(sin_apostrofos(valor.strip()).replace(",", "."))
        except ValueError:
            return None
    else:
        return None
    return numero if math.isfinite(numero) else None


def _a_importe(valor: object) -> float | None:
    """«71.500,00 €» -> 71500.0. En un importe, «71.500» son miles y no 71,5."""
    if not isinstance(valor, str):
        return _a_numero(valor)
    importes = _importes_de(valor)
    return importes.pop() if len(importes) == 1 else None


def _a_texto(valor: object) -> object:
    """El modelo a veces devuelve el número del lote como entero."""
    if isinstance(valor, int) and not isinstance(valor, bool):
        return str(valor)
    return valor


def _a_bool(valor: object) -> object:
    """Un ``null`` del modelo es «no»: no puede invalidar la respuesta entera."""
    return False if valor is None else valor


Puntos = Annotated[float | None, BeforeValidator(_a_numero)]


class CriterioActa(BaseModel):
    """Lo que el acta puntúa en un criterio a un licitador."""

    model_config = ConfigDict(extra="ignore")

    nombre: str
    puntos: Puntos = None
    maximo: Puntos = None


class FilaActa(BaseModel):
    """Una fila de la tabla de puntuaciones, con la cita de la que sale."""

    model_config = ConfigDict(extra="ignore")

    licitador: str
    criterios: list[CriterioActa] = Field(default_factory=list)
    total: Puntos = None
    #: Importe ofertado, sin IVA; ``None`` si el acta no lo da así.
    oferta: Annotated[float | None, BeforeValidator(_a_importe)] = None
    excluida: Annotated[bool, BeforeValidator(_a_bool)] = False
    cita: str
    pagina: int
    documento_id: int


class LoteActa(BaseModel):
    """Las filas de un lote (``lote`` ``None``: el acta no distingue lotes)."""

    model_config = ConfigDict(extra="ignore")

    lote: Annotated[str | None, BeforeValidator(_a_texto)] = None
    filas: list[FilaActa] = Field(default_factory=list)


class RespuestaActa(BaseModel):
    """Lo que el modelo devuelve al leer las páginas del acta."""

    model_config = ConfigDict(extra="ignore")

    lotes: list[LoteActa] = Field(default_factory=list)


# --- Lote y precio -------------------------------------------------------------

#: «lote 1», «lote nº 1», «lote n.º 2», «1», sobre texto ya plegado (``fold_text``:
#: «º» llega como «o»). Un solo número entero, solo o tras «lote», y detrás nada o un
#: descriptor que lo separa con «:», «-», el guión medio o largo, «(» o un punto final («LOTE 1: Servicio
#: de limpieza»). «lote 1 y 2», «1-2» y «lote 1.5» no son el lote 1.
_LOTE_RE = re.compile(
    r"(?:lote\s*)?(?:(?:num(?:ero)?|n)\.?[º°o]?\.?\s*)?(\d+)"
    r"(?=\s*(?:[:(]|[-\u2013\u2014.]\s*(?!\d)|$))"
)


def normalizar_lote(raw: str | None) -> str | None:
    """«Lote Nº 1: Servicio» -> ``"1"``; «Lote 01» -> ``"1"`` como lo guarda el pliego.

    Sin un único número que reconocer (o sin lote) -> ``None``.
    """
    if not raw:
        return None
    casado = _LOTE_RE.match(fold_text(raw).strip())
    return (casado.group(1).lstrip("0") or "0") if casado else None


#: Un nombre de criterio más corto casa en cualquier página (``seleccionar_paginas``)
#: y está contenido en casi cualquier descripción (``es_precio_de``).
_MIN_NOMBRE_CRITERIO = 6
#: Nombre de criterio que delata el precio cuando el pliego no lo dice (spec §5).
_PRECIO_EN_NOMBRE_RE = re.compile(r"oferta econ|precio|baja")


def es_precio_de(
    nombre: str,
    criterios_pliego: Sequence[Mapping[str, object]],
    lote_numero: str | None,
) -> bool | None:
    """¿Es de precio el criterio ``nombre`` del acta? ``None`` si no se sabe.

    Primero se casa con los criterios del pliego del mismo lote y, después, con
    los del expediente (``lote_numero`` ``None``): la descripción de uno
    contiene a la del otro, sin tildes ni mayúsculas, y manda su ``es_precio``.
    Para contener, los dos textos tienen que llegar a ``_MIN_NOMBRE_CRITERIO``
    caracteres: «de» está en casi toda descripción y no identifica ningún
    criterio. Si no casa, por el nombre (``oferta económica``, ``precio``,
    ``baja``). Si tampoco, ``None``: no se adivina que lo demás sea técnico.
    """
    buscado = fold_text(nombre).strip()
    candidatos = [c for c in criterios_pliego if c.get("lote_numero") == lote_numero]
    if lote_numero is not None:
        candidatos += [c for c in criterios_pliego if c.get("lote_numero") is None]
    for criterio in candidatos:
        descripcion = criterio.get("descripcion")
        es_precio = criterio.get("es_precio")
        if not isinstance(descripcion, str) or not isinstance(es_precio, bool):
            continue
        propuesto = fold_text(descripcion).strip()
        # Con alguno vacío «'' in x» sería cierto para todo, y con uno de dos letras casi.
        if (
            len(buscado) >= _MIN_NOMBRE_CRITERIO
            and len(propuesto) >= _MIN_NOMBRE_CRITERIO
            and (buscado in propuesto or propuesto in buscado)
        ):
            return es_precio
    return True if _PRECIO_EN_NOMBRE_RE.search(buscado) else None


# --- Qué actas se descargan primero --------------------------------------------

#: El nombre de un documento que puntúa a los licitadores: «Acta del órgano de
#: asistencia» (código 12 del CODICE), «Informe de valoración», «Informe de criterios
#: automáticos». «acta» no puede ir tras una letra («exactas»); sí pegada a lo
#: que sigue («ActaMesa»).
_NOMBRE_CON_PUNTUACIONES_RE = re.compile(r"(?<![a-z])acta|valoraci|criterios autom")


#: PLACSP sirve así la ficha del anuncio, y su cortafuegos no la deja descargar: no puede
#: quitarle el turno a un acta que sí se sirve.
_RUTA_QUE_NO_SE_SIRVE = "contrataciondelestado.es/wps/wcm/"


def prioridad_de_acta(documento: Mapping[str, object]) -> int:
    """``0`` si el documento parece traer las puntuaciones, ``1`` si es otra resolución.

    ``2``, lo último, si PLACSP no lo deja descargar (:data:`_RUTA_QUE_NO_SE_SIRVE`).

    Orden para :func:`services.rag.fact_sheet.ensure_documents_ready`, que descarga
    como mucho ``_MAX_ACTAS`` por lectura: un expediente puede referenciar seis
    (tres actas, el informe de valoración y las adjudicaciones provisional y
    definitiva) y las adjudicaciones, que dicen a quién y no cuántos puntos, no
    pueden quitarle el turno al acta. El CODICE distingue el acta (código 12) de
    los «otros» (ZZZ), pero el parser no guarda el código: solo queda el nombre del
    fichero, así que un acta con un nombre opaco ni sube ni baja.
    """
    if _RUTA_QUE_NO_SE_SIRVE in str(documento.get("uri") or ""):
        return 2
    nombre = fold_text(str(documento.get("filename") or ""))
    return 0 if _NOMBRE_CON_PUNTUACIONES_RE.search(nombre) else 1


# --- Qué páginas se le dan al modelo -------------------------------------------

_MAX_PAGINAS = 12
_MAX_CHARS = 40_000
#: «(sobre 30 puntos)», la cabecera de las columnas de una tabla de puntuaciones.
_SOBRE_PUNTOS_RE = re.compile(r"sobre \d+(?:[.,]\d+)? puntos")
#: La forma jurídica con que acaba el nombre de una empresa, sobre texto plegado. Dos en
#: una página son una lista de licitadores, aunque no haya puntos.
_FORMA_JURIDICA_RE = re.compile(
    r"(?<![a-z.])(?:s\. ?(?:l|a)\.?(?: ?(?:u|l|p|n|e)\b)?|s(?:l|a|ll|lu|au|lp|coop)\b|ute\b"
    r"|sociedad (?:limitada|anonima)|societat (?:limitada|anonima))"
)


def _clave_de_pagina(pagina: Mapping[str, object]) -> tuple[int, int]:
    """Orden de documento: ``(documento_id, page_number)``."""
    documento, numero = pagina.get("documento_id"), pagina.get("page_number")
    return (
        documento if isinstance(documento, int) else 0,
        numero if isinstance(numero, int) else 0,
    )


def _texto_plegado(pagina: Mapping[str, object]) -> str:
    """Texto sin tildes ni mayúsculas y con los blancos colapsados.

    Colapsar los blancos importa: el PDF parte «(sobre 30 puntos)» en dos líneas
    dentro de la celda de la cabecera.
    """
    return " ".join(fold_text(str(pagina.get("texto") or "")).split())


def seleccionar_paginas(
    paginas: Sequence[PaginaConCita],
    nombres_criterio: Sequence[str],
) -> list[PaginaConCita]:
    """Las páginas del acta que parecen decir quién se presentó o con cuántos puntos.

    Puntúa cada página: +2 por «puntuaci», +1 por «total», +2 por una cabecera
    «sobre N puntos», +2 si nombra dos empresas y +1 por cada nombre de criterio (≥ 6 caracteres) que
    aparezca. Se queda con las de más de 1 punto, las mejores primero hasta
    ``_MAX_PAGINAS`` páginas y ``_MAX_CHARS`` caracteres, y las devuelve en
    orden de documento y página.
    """
    nombres = {
        plegado
        for plegado in (" ".join(fold_text(n).split()) for n in nombres_criterio)
        if len(plegado) >= _MIN_NOMBRE_CRITERIO
    }
    puntuadas: list[tuple[int, PaginaConCita]] = []
    for pagina in paginas:
        texto = _texto_plegado(pagina)
        puntuacion = (
            (2 if "puntuaci" in texto else 0)
            + (1 if "total" in texto else 0)
            + (2 if _SOBRE_PUNTOS_RE.search(texto) else 0)
            + (2 if len(_FORMA_JURIDICA_RE.findall(texto)) > 1 else 0)
            + sum(1 for n in nombres if n in texto)
        )
        if puntuacion > 1:
            puntuadas.append((puntuacion, pagina))

    elegidas: list[PaginaConCita] = []
    caracteres = 0
    for _, pagina in sorted(puntuadas, key=lambda p: (-p[0], _clave_de_pagina(p[1]))):
        if len(elegidas) == _MAX_PAGINAS:
            break
        largo = len(str(pagina.get("texto") or ""))
        if caracteres + largo > _MAX_CHARS:
            continue
        elegidas.append(pagina)
        caracteres += largo
    return [p.copy() for p in sorted(elegidas, key=_clave_de_pagina)]


# --- De la respuesta del modelo a las filas que se guardan ---------------------

_CIFRA_RE = re.compile(r"\d+(?:[.,]\d+)*")
_CON_MILLARES_RE = re.compile(r"\d{1,3}(?:[.,]\d{3})+")
#: Un nombre más corto está dentro de otras palabras («ICA», en «informática»).
_MIN_NOMBRE_PARTIDO = 6
#: «No», con hasta dos auxiliares: «no ha sido», «no se ha», «non foi», «no resulta».
_NO = (
    r"\bnon? (?:s['\u2019])?(?:(?:se|es?|hi|habiendo|han?|esta[nt]?|estad[oa]s?|sido|son|ser|va|van|fue|fueron"
    r"|foi|foron|result\w*|qued\w*) ){0,2}"
)
#: Cómo dice un acta que alguien quedó fuera, en castellano, catalán, gallego y euskera,
#: sobre texto plegado. «Exclusivas» es el nombre de muchas empresas y no cuenta.
_EXCLUSION_RE = re.compile(
    r"(?<!\bno )(?<!\bnon )(?<!\bno ha sido )(?<!\bno queda )(?<!\bno resulta )\b(?:"
    r"exclu(?:id|ir|ye|sio)|exclo(?:s|u)|rechaz|rebutj|rexeit|inadm|descart|desestim|retirad"
    r"|des[cq]u?alifica(?:d[ao]|t\b)|desist|renunci|eliminad)(?!\w*: no\b)"
    r"|(?<!\bno )(?<!\bnon )(?<!\bno ha )(?<!\bno han )"
    r"\bqued(?:a[nrt]?|ad[oa]s?|o|ou|aron) f(?:uer|or)a\b"
    r"|\binferior (?:al?|a l[ao]) (?:(?:umbral|puntuacion|nota) )?minim"
    rf"|{_NO}(?:adm[ei]t|admes|apt[oa]\b|continu|segu|sigue"
    r"|(?:pas(?:[ao]|ad[oa]|an|sat?)|acced\w*) (?:(?:a|de) (?:l?a )?(?:fase|siguiente|seguent"
    r"|seguinte|segunda|segona|apertura|obertura)|(?:el|al|o) (?:corte|tall|umbral|llindar)\b)"
    # Ni «no alcanza la puntuación máxima» ni «no cumple el plazo» dejan fuera a nadie; con
    # una cifra detrás o sin artículo, «máxima» es de la columna de al lado.
    r"|(?:super[ao]|alcan[zc]|acad|arriba|assol|lleg|cheg)"
    r"(?!\w* (?:a )?(?:el|al|la|o|a|els|l[eo]s|[ao]s) (?:\w+ )?maxim\w*\b(?!\W{0,3}\d))"
    # Tampoco no superar el presupuesto, que es lo que se pide, ni el umbral de la baja.
    r"(?!\w* (?:el|la|o) (?:\w+ de (?:la )?(?:baja|temer|anormalidad)|presupuesto|pressupost)))"
    rf"|{_NO}(?:cumpl|comple(?:ix|rt)|cumpr|obt|reun)\w* "
    r"(?:(?:con|co[as]{0,2}|amb|las?|els?|les|l?os?|as?) ){0,2}"
    r"(?:[\d.,]+ punt(?:o?s)? |(?:(?:umbral|llindar|limiar) de )?"
    r"(?:puntuaci|nota|umbral|llindar|limiar|requis|condici|criteri)\w* (?:\w+ )?)?minim"
    r"|\bbazter|\bkanpo(?:an|ra\w*)?\b|\bez (?:d[aiu]\w* )?(?:onar|gaindi)"
    r"|\bez d\w+ (?:lor|iri)\w* gutxienek"
    r"|\bez d\w+ gutxienek\w* (?:\w+ )?(?:lor|bete|iri|gaindi)"
    r"|\bgutxienek\w* (?:\w+ )?ez d\w+ (?:lor|bete|iri)"
)


def _cifras_de(cita: str) -> set[float]:
    """Las cifras de la fila, cada una por separado: en una tabla «5 100» son dos."""
    cifras: set[float] = set()
    for texto in _CIFRA_RE.findall(sin_apostrofos(cita)):
        entero, coma, decimales = texto.replace(",", ".").rpartition(".")
        cifras.add(float(entero.replace(".", "") + coma + decimales))
        if _CON_MILLARES_RE.fullmatch(texto):
            cifras.add(float(re.sub(r"[.,]", "", texto)))
    return cifras


def _importes_de(texto: str) -> set[float]:
    """Como :func:`_cifras_de`, pero «71.500» solo puede ser 71.500 €."""
    importes: set[float] = set()
    for cifra in _CIFRA_RE.findall(sin_apostrofos(texto)):
        if _CON_MILLARES_RE.fullmatch(cifra):
            importes.add(float(re.sub(r"[.,]", "", cifra)))
        else:
            importes |= _cifras_de(cifra)
    return importes


def _nombra(cita: str, normalizado: str) -> bool:
    """¿Está el licitador en la cita? El PDF parte los nombres, así que cuenta sin blancos."""
    en_cita = normalize_company(cita) or ""
    if f" {normalizado} " in f" {en_cita} ":
        return True
    junto = normalizado.replace(" ", "")
    return len(junto) >= _MIN_NOMBRE_PARTIDO and junto in en_cita.replace(" ", "")


def _cita_por_trozos(
    ref: EvidenceRef, indice: Mapping[tuple[int, int], PaginaConCita], normalizado: str
) -> EvidenceRef | None:
    """La cita con solo los trozos («a ... b») que están en la página, en cualquier orden.

    El extractor no lee una tabla en el orden en que se ve: los trozos son literales, pero
    salen cambiados de sitio. Lo que no está en la página se quita, y con ello sus cifras.
    """
    for clave in _paginas_cercanas(ref, indice):
        texto = _normalize_quote(str(indice[clave].get("texto") or ""))
        trozos = [t for t in _ELIPSIS_RE.split(ref.quote) if cita_literal_en_texto(t, texto)]
        quote = " ... ".join(trozos)[:600]
        if quote and (_nombra(quote, normalizado) or _nombra_a_trozos(quote, normalizado)):
            return EvidenceRef(documento_id=clave[0], page_number=clave[1], quote=quote)
    return None


def _cita_del_nombre(
    ref: EvidenceRef, indice: Mapping[tuple[int, int], PaginaConCita], normalizado: str
) -> EvidenceRef | None:
    """La línea del documento que nombra al licitador (o dos o tres, si el nombre se parte).

    Para quien se presentó y cuya cita no se sostiene: consta que está en el acta, y los
    puntos que esas líneas no traigan quedan en ``None``.
    """
    for clave in _paginas_cercanas(ref, indice):
        lineas = [
            limpia
            for linea in str(indice[clave].get("texto") or "").splitlines()
            if (limpia := " ".join(linea.split()))
        ]
        for largo in (1, 2, 3):
            for i in range(len(lineas) - largo + 1):
                quote = " ".join(lineas[i : i + largo])
                if len(quote) <= 600 and _nombra(quote, normalizado):
                    return EvidenceRef(documento_id=clave[0], page_number=clave[1], quote=quote)
    return None


def _paginas_cercanas(
    ref: EvidenceRef, indice: Mapping[tuple[int, int], PaginaConCita]
) -> list[tuple[int, int]]:
    """Las páginas del documento citado, primero la citada."""
    del_documento = (c for c in indice if c[0] == ref.documento_id)
    return sorted(del_documento, key=lambda c: abs(c[1] - ref.page_number))


def _nombra_a_trozos(cita: str, normalizado: str) -> bool:
    """¿Están todas las palabras del nombre, en su orden? Una celda estrecha lo parte."""
    en_cita = iter((normalize_company(cita) or "").split())
    palabras = normalizado.split()
    return len(palabras) > 1 and all(p in en_cita for p in palabras)


#: A qué distancia del nombre tiene que estar «excluir» para hablar de ese licitador.
_VENTANA_EXCLUSION = 250


def dice_exclusion(texto: str) -> bool:
    """¿Dice *texto* que alguien quedó fuera?"""
    return bool(_EXCLUSION_RE.search(" ".join(fold_text(texto).split())))


def _consta_excluida(cita: str, normalizado: str, paginas: Iterable[PaginaConCita]) -> bool:
    """¿Dice el acta que quedó fuera? En su cita o, nombrándolo cerca, en cualquier página.

    La tabla de puntos y el acuerdo que excluye suelen ir en páginas distintas. Una cifra
    entre «excluir» y el nombre dice que son dos filas de una tabla, no una frase.
    """
    if dice_exclusion(cita):
        return True
    for pagina in paginas:
        texto = _texto_plegado(pagina)
        for m in _EXCLUSION_RE.finditer(texto):
            antes = texto[max(0, m.start() - _VENTANA_EXCLUSION) : m.start()]
            despues = texto[m.end() : m.end() + _VENTANA_EXCLUSION]
            if any(
                _nombra(trozo, normalizado)
                for trozo in (re.split(r"\d", antes)[-1], re.split(r"\d", despues)[0])
            ):
                return True
    return False


def _filas_de(
    fila: FilaActa,
    lote_numero: str | None,
    indice: Mapping[tuple[int, int], PaginaConCita],
    criterios_pliego: Sequence[Mapping[str, object]],
) -> list[PuntuacionNueva]:
    """Las filas que salen de una fila del acta; ninguna si su cita no se sostiene."""
    licitador = sin_nif(" ".join(fila.licitador.split()))
    normalizado = normalize_company(licitador)
    if not normalizado:
        return []
    try:
        ref = EvidenceRef(
            documento_id=fila.documento_id, page_number=fila.pagina, quote=fila.cita[:600]
        )
    except ValidationError:
        return []  # documento o página no positivos, o cita vacía
    cita = _validated_evidence(ref, indice)
    if cita is None or not _nombra(cita.quote, normalizado):
        cita = _cita_por_trozos(ref, indice, normalizado) or _cita_del_nombre(
            ref, indice, normalizado
        )
    if cita is None:
        return []
    cifras = _cifras_de(cita.quote)
    total = fila.total if fila.total in cifras else None
    if fila.excluida and not _consta_excluida(cita.quote, normalizado, indice.values()):
        return []  # sin confirmar no consta excluida, pero tampoco puede salir ganadora
    oferta = fila.oferta if fila.oferta and fila.oferta in _importes_de(cita.quote) else None

    def nueva(
        criterio: str | None, puntos: float | None, maximo: float | None, es_precio: bool | None
    ) -> PuntuacionNueva:
        return {
            "lote_numero": lote_numero,
            "licitador_nombre": licitador,
            "licitador_normalizado": normalizado,
            "criterio": criterio,
            "puntos": puntos if puntos in cifras else None,
            "puntos_max": maximo,
            "es_precio": es_precio,
            # Solo en la fila del total: es del licitador, no de un criterio.
            "oferta": oferta if criterio is None else None,
            "excluida": fila.excluida,
            "documento_id": cita.documento_id,
            "pagina": cita.page_number,
            # Se valida contra el acta entera, pero el DNI de una persona no se guarda.
            "cita": NIF_PERSONAL_RE.sub("***", cita.quote),
        }

    por_criterio = [
        nueva(nombre, c.puntos, c.maximo, es_precio_de(nombre, criterios_pliego, lote_numero))
        for c in fila.criterios
        if (nombre := " ".join(c.nombre.split()))
    ]
    return [*por_criterio, nueva(None, total, None, None)]


def filas_validadas(
    respuesta: RespuestaActa,
    paginas: Sequence[PaginaConCita],
    criterios_pliego: Sequence[Mapping[str, object]],
) -> list[PuntuacionNueva]:
    """Las filas de la respuesta cuya cita está literalmente en el acta.

    Por licitador sale una fila por criterio y una de total (``criterio`` y
    ``puntos_max`` ``None``). Se tira el licitador entero si el documento citado no lo
    nombra, si el modelo lo da por excluido y el acta no lo dice, o si su nombre no se
    puede normalizar. Si su cita no es literal se queda con los trozos que sí lo son
    (``_cita_por_trozos``) o con la línea que lo nombra (``_cita_del_nombre``): consta que
    se presentó. El total, los puntos y la oferta que la cita no trae quedan en ``None``.

    Sin duplicados por ``(lote, licitador normalizado, criterio)``: la
    escritura es una transacción contra un índice único y un solo duplicado la
    deshace entera. Se queda la primera aparición.

    Si la respuesta trae varios lotes, solo sobreviven los cuya etiqueta da un
    número de lote: sin lote que se pueda verificar no hay dato (ADR-014), y dos
    lotes distintos bajo el mismo ``None`` se fundirían y la deduplicación
    tiraría las filas del segundo. Con un solo lote, ``None`` es legítimo
    («Único», o sin etiqueta).
    """
    indice = {_clave_de_pagina(p): p.copy() for p in paginas}
    filas: list[PuntuacionNueva] = []
    vistas: set[tuple[str, str, str]] = set()
    varios_lotes = sum(1 for lote in respuesta.lotes if lote.filas) > 1
    for lote in respuesta.lotes:
        lote_numero = normalizar_lote(lote.lote)
        if varios_lotes and lote_numero is None:
            continue
        for fila in lote.filas:
            for nueva in _filas_de(fila, lote_numero, indice, criterios_pliego):
                clave = (lote_numero or "", nueva["licitador_normalizado"], nueva["criterio"] or "")
                if clave not in vistas:
                    vistas.add(clave)
                    filas.append(nueva)
    return filas


#: Lo que se admite entre la oferta publicada y lo adjudicado sin IVA: redondeos.
_MARGEN_OFERTA = 0.005


def ofertas_sin_iva(
    ofertas: Iterable[float | None], lote_numero: str | None, lotes: Sequence[LoteDelExpediente]
) -> bool:
    """¿Es alguna oferta del lote lo que se adjudicó en él, sin IVA?

    El portal y el acta dan a veces el importe con IVA, o los puntos, sin decirlo. Si
    ninguna cuadra con lo adjudicado, o no se sabe cuánto fue, no vale la de nadie.
    """
    adjudicado: dict[str | None, list[float]] = {}
    for lote in lotes:
        if lote["adjudicado"]:
            adjudicado.setdefault(normalizar_lote(lote["numero"]), []).append(lote["adjudicado"])
    importes = (
        adjudicado.get(lote_numero) or adjudicado.get(None) or []
        if lote_numero
        else [importe for todos in adjudicado.values() for importe in todos]
    )
    return any(
        abs(oferta - importe) <= importe * _MARGEN_OFERTA
        for oferta in ofertas
        if oferta
        for importe in importes
    )


# --- Fila ganadora, fila propia, diferencia y motivo ---------------------------


@dataclass(frozen=True)
class CriterioCalculo:
    """Un criterio de una fila, tal como se lee de la BD."""

    nombre: str
    puntos: float | None
    maximo: float | None
    es_precio: bool | None
    documento_id: int
    pagina: int
    cita: str


@dataclass(frozen=True)
class FilaCalculo:
    """Un licitador de un lote con sus criterios y su total."""

    licitador: str
    licitador_normalizado: str
    total: float | None
    excluida: bool
    criterios: tuple[CriterioCalculo, ...]


@dataclass(frozen=True)
class DiferenciaCalculo:
    """Puntos de la propia menos puntos de la ganadora; ``criterio`` ``None`` es el total."""

    criterio: str | None
    diferencia: float
    maximo: float | None
    es_precio: bool | None


def _total_o_menos_inf(fila: FilaCalculo) -> float:
    return -math.inf if fila.total is None else fila.total


def fila_ganadora(
    filas: Sequence[FilaCalculo], adjudicatarios_normalizados: set[str]
) -> tuple[int | None, bool]:
    """``(índice, es_mayor_puntuacion)`` de la fila ganadora del lote (spec §6.2).

    La que casa con el adjudicatario publicado. Si ninguna casa, la de mayor
    total entre las no excluidas, y la interfaz la rotula «mayor puntuación» y
    no «ganadora» (``True``). Si a alguna no excluida le falta el total no se sabe cuál
    es la mayor: ``(None, False)``.
    """
    casan = [
        i for i, f in enumerate(filas) if f.licitador_normalizado in adjudicatarios_normalizados
    ]
    if casan:
        # Varias filas pueden casar (una UTE y una de sus socias): manda la de más puntos.
        return max(casan, key=lambda i: _total_o_menos_inf(filas[i])), False
    mejor: tuple[int, float] | None = None
    for i, fila in enumerate(filas):
        if fila.excluida:
            continue
        if fila.total is None:
            return None, False
        if mejor is None or fila.total > mejor[1]:
            mejor = (i, fila.total)
    return (mejor[0], True) if mejor else (None, False)


def fila_propia(filas: Sequence[FilaCalculo], nombres_org_normalizados: set[str]) -> int | None:
    """La fila que es de la organización, o ``None`` (spec §6.3).

    Casamiento exacto tras normalizar. Con dos filas candidatas o con ninguna no
    se propone nada: proponer la de otra empresa es peor que no proponer, porque
    la persona siempre puede marcarla. Una UTE que la contiene no casa.
    """
    casan = [i for i, f in enumerate(filas) if f.licitador_normalizado in nombres_org_normalizados]
    return casan[0] if len(casan) == 1 else None


def _redondeado(valor: float) -> float:
    """Sin el ruido de la coma flotante (``43,13 - 50,91`` no es ``-7,779999…``)."""
    return round(valor, 4)


def diferencia(propia: FilaCalculo, ganadora: FilaCalculo) -> list[DiferenciaCalculo]:
    """Por criterio y en total, ``puntos_propios - puntos_ganadora`` (spec §6.4).

    Solo los criterios que están, con puntos, en las dos filas (se casan por el
    nombre sin tildes ni mayúsculas); el total, si las dos lo tienen.
    """
    de_la_ganadora = {fold_text(c.nombre): c for c in ganadora.criterios}
    resultado: list[DiferenciaCalculo] = []
    for propio in propia.criterios:
        ajeno = de_la_ganadora.get(fold_text(propio.nombre))
        if ajeno is None or propio.puntos is None or ajeno.puntos is None:
            continue
        resultado.append(
            DiferenciaCalculo(
                criterio=propio.nombre,
                diferencia=_redondeado(propio.puntos - ajeno.puntos),
                maximo=propio.maximo if propio.maximo is not None else ajeno.maximo,
                es_precio=propio.es_precio if propio.es_precio is not None else ajeno.es_precio,
            )
        )
    if propia.total is not None and ganadora.total is not None:
        resultado.append(
            DiferenciaCalculo(
                criterio=None,
                diferencia=_redondeado(propia.total - ganadora.total),
                maximo=None,
                es_precio=None,
            )
        )
    return resultado


def motivo_sugerido(
    propia: FilaCalculo, ganadora: FilaCalculo, *, propia_es_ganadora: bool
) -> PursuitOutcomeReasonCode | None:
    """El motivo de pérdida que proponen los puntos, o ``None`` (spec §6.4).

    Se suman las pérdidas (solo las diferencias negativas) en criterios de
    precio y en el resto. Si la de precio es mayor, ``precio``; si la del resto
    es mayor o igual y no es cero, ``tecnica``. Con la propia ganadora o
    excluida, sin pérdidas o sin ningún ``es_precio`` conocido, ``None``.
    """
    if propia_es_ganadora or propia.excluida:
        return None
    criterios = [d for d in diferencia(propia, ganadora) if d.criterio is not None]
    if all(d.es_precio is None for d in criterios):
        return None
    perdida_precio = _redondeado(
        sum(-d.diferencia for d in criterios if d.es_precio is True and d.diferencia < 0)
    )
    perdida_resto = _redondeado(
        sum(-d.diferencia for d in criterios if d.es_precio is not True and d.diferencia < 0)
    )
    if perdida_precio > perdida_resto:
        return "precio"
    if perdida_resto > 0:
        return "tecnica"
    return None
