"""Cómo se lee la hoja de ofertas de una empresa: cabeceras, fechas, importes y palabras.

Reglas puras, sin base de datos. Lo que puede significar dos cosas no se interpreta: o lo
elige la persona, o la fila sale con su motivo.
"""

from __future__ import annotations

import re
from collections.abc import Sequence
from datetime import date
from typing import Final, NamedTuple, get_args
from urllib.parse import parse_qsl, unquote, urlsplit

from services.dedupe import id_evl_de_url, normalize_organo, uuid_ficha_de_url
from shared.dates import es_fecha_plausible
from shared.dto import (
    CampoHistorico,
    PursuitOutcomeReasonCode,
    PursuitStatus,
    PursuitWithdrawalReasonCode,
    ResultadoHistorico,
)
from shared.hoja_calculo import MARGEN_TITULOS, FilaDeHoja, Pestana
from shared.identidad_placsp import tramos_expediente
from shared.normalization import fold_text
from shared.public_ref import decodificar_ref


class DatoIlegibleError(ValueError):
    """Una celda que no se entiende. Su mensaje es para la persona."""


# ── Cabeceras ───────────────────────────────────────────────────────────────

#: Ya plegadas y sin las palabras de :data:`_SOBRAN`.
_CABECERAS: Final[dict[CampoHistorico, frozenset[str]]] = {
    "enlace": frozenset(
        {"enlace", "link", "url", "enlace licitacion", "enlace expediente", "url licitacion"}
        | {"url expediente", "link licitacion", "enlace plataforma"}
    ),
    "expediente": frozenset(
        {"expediente", "exp", "expte", "codigo expediente", "referencia", "ref"}
        | {"referencia expediente", "ref expediente", "id expediente", "expediente licitacion"}
        | {"codigo licitacion", "referencia licitacion"}
    ),
    "organo": frozenset(
        {"organo", "organo contratacion", "organismo", "cliente", "entidad", "administracion"}
        | {"entidad contratante", "entidad adjudicadora", "poder adjudicador", "comprador"}
        | {"organismo contratante", "administracion contratante"}
    ),
    "lote": frozenset({"lote", "lotes"}),
    "fecha_presentacion": frozenset(
        {"fecha presentacion", "presentacion", "fecha oferta", "fecha presentacion oferta"}
        | {"fecha envio", "fecha entrega"}
    ),
    "fecha_resultado": frozenset(
        {"fecha resultado", "fecha adjudicacion", "fecha resolucion", "fecha cierre"}
    ),
    "precio_ofertado": frozenset(
        {"precio ofertado", "importe ofertado", "oferta", "importe oferta", "precio oferta"}
        | {"oferta economica", "nuestra oferta", "precio presentado", "importe presentado"}
    ),
    "importe_adjudicado": frozenset(
        {"importe adjudicado", "importe adjudicacion", "precio adjudicacion", "precio adjudicado"}
    ),
    "resultado": frozenset(
        {"resultado", "estado", "situacion", "status", "resultado final", "estado oferta"}
    ),
    "motivo": frozenset({"motivo", "motivo perdida", "causa", "causa perdida", "razon"}),
}
_SOBRAN = frozenset(
    ["de", "del", "la", "el", "n", "o", "no", "num", "numero", "eur", "euros", "sin", "iva"]
)


def _clave_de_cabecera(texto: str) -> str:
    plegado = fold_text(texto)
    if re.search(r"con iva|iva incluido", plegado):
        # Los importes de Outvey van sin IVA: esa columna solo entra si alguien la elige.
        return ""
    return " ".join(p for p in re.findall(r"[a-z]+", plegado) if p not in _SOBRAN)


def columnas_de(cabeceras: Sequence[str]) -> dict[CampoHistorico, int]:
    """Qué columna es cada dato, por su nombre. De dos con el mismo, la primera."""
    claves = [_clave_de_cabecera(texto) for texto in cabeceras]
    columnas: dict[CampoHistorico, int] = {}
    for campo, nombres in _CABECERAS.items():
        posicion = next((i for i, clave in enumerate(claves) if clave in nombres), None)
        if posicion is not None:
            columnas[campo] = posicion
    return columnas


class Tabla(NamedTuple):
    """Las ofertas del libro, juntas aunque haya una pestaña por año."""

    cabeceras: list[str]
    columnas: dict[CampoHistorico, int]
    #: Cada fila, con el nombre de su pestaña.
    filas: list[tuple[str, FilaDeHoja]]
    leidas: list[str]
    sin_leer: list[str]


def _titulos(celdas: Sequence[str]) -> list[str]:
    """Para comparar cabeceras: «  EXPTE.» y «Expte.» son la misma."""
    return [" ".join(fold_text(celda).split()) for celda in celdas]


def cabecera_y_filas(hojas: Sequence[Pestana]) -> Tabla:
    """La fila de títulos, sus columnas reconocidas y lo que hay debajo.

    Es la que más columnas reconoce entre las primeras de cada hoja: encima suele ir un
    título, y el libro puede empezar por una portada. Sin ninguna, la primera fila escrita.
    Las demás hojas se suman si tienen esos mismos títulos; las que no, en ``sin_leer``.
    """
    posibles = [
        (len(columnas_de(fila.celdas)), -h, -i)
        for h, hoja in enumerate(hojas)
        for i, fila in enumerate(hoja.filas[: MARGEN_TITULOS + 1])
    ]
    _, h, i = max(posibles)
    titulos = hojas[-h].filas[-i].celdas
    filas: list[tuple[str, FilaDeHoja]] = []
    leidas, sin_leer = [], []
    for nombre, suyas in hojas:
        primeras = [_titulos(fila.celdas) for fila in suyas[: MARGEN_TITULOS + 1]]
        if _titulos(titulos) not in primeras:
            sin_leer.append(nombre)
            continue
        leidas.append(nombre)
        filas += [(nombre, fila) for fila in suyas[primeras.index(_titulos(titulos)) + 1 :]]
    ancho = max([len(titulos), *(len(fila.celdas) for _, fila in filas)])
    nombres = titulos + [""] * (ancho - len(titulos))
    cabeceras = [nombre or f"Columna {n}" for n, nombre in enumerate(nombres, start=1)]
    return Tabla(cabeceras, columnas_de(nombres), filas, leidas, sin_leer)


# ── Celdas ──────────────────────────────────────────────────────────────────

_VACIAS = frozenset({"", "-", "--", "—", "n/a", "na", "n/d", "nd", "s/d", "?"})
_FECHA_RE = re.compile(r"(\d{1,2})[/.-](\d{1,2})[/.-](\d{4}|\d{2})(?:[ T,].*)?")
_FECHA_ISO_RE = re.compile(r"(\d{4})-(\d{1,2})-(\d{1,2})(?:[ T].*)?")


def vacia(texto: str) -> bool:
    return texto.strip().lower() in _VACIAS


def leer_fecha(texto: str, que: str, hoy: date) -> date | None:
    """``dd/mm/aaaa`` o ISO. Una fecha que no ha llegado no es de una oferta pasada."""
    if vacia(texto):
        return None
    if suelta := _FECHA_RE.fullmatch(texto.strip()):
        dia, mes, anio = (int(parte) for parte in suelta.groups())
        anio += 2000 if len(suelta[3]) == 2 else 0
    elif iso := _FECHA_ISO_RE.fullmatch(texto.strip()):
        anio, mes, dia = (int(parte) for parte in iso.groups())
    else:
        raise DatoIlegibleError(f"{que}: «{texto}» no es una fecha (dd/mm/aaaa).")
    try:
        fecha = date(anio, mes, dia)
    except ValueError:
        raise DatoIlegibleError(f"{que}: «{texto}» no existe en el calendario.") from None
    if fecha > hoy:
        raise DatoIlegibleError(f"{que}: el {fecha:%d/%m/%Y} todavía no ha llegado.")
    if not es_fecha_plausible(fecha.isoformat()):
        raise DatoIlegibleError(f"{que}: el año de «{texto}» no puede ser.")
    return fecha


def leer_euros(texto: str, que: str) -> float | None:
    """Un importe escrito a la española, con o sin puntos de millar; también ``12345.67``."""
    if vacia(texto):
        return None
    cifra = re.sub(r"\s|€|euros?|eur\b", "", texto, flags=re.IGNORECASE)
    if re.fullmatch(r"\d{1,3}(\.\d{3})+(,\d+)?|\d+,\d+", cifra):
        if re.fullmatch(r"[1-9]\d{0,2},\d{3}", cifra):
            raise DatoIlegibleError(f"{que}: «{texto}» puede ser miles o decimales.")
        cifra = cifra.replace(".", "").replace(",", ".")
    elif re.fullmatch(r"\d{1,3}(,\d{3})+\.\d+", cifra):
        cifra = cifra.replace(",", "")
    elif not re.fullmatch(r"\d+(\.\d+)?", cifra):
        raise DatoIlegibleError(f"{que}: «{texto}» no es un importe en euros.")
    euros = float(cifra)
    if euros > 1e11:
        raise DatoIlegibleError(f"{que}: «{texto}» es demasiado para una oferta.")
    return round(euros, 2)


def leer_lote(texto: str) -> str | None:
    """El número del lote, sin ceros delante; ``None`` si la oferta era al expediente entero."""
    if vacia(texto) or re.search(r"sin lotes?|unico|no hay", fold_text(texto)):
        return None
    numeros = re.findall(r"\d+", texto)
    if len(numeros) != 1:
        raise DatoIlegibleError(f"Lote: «{texto}» no es un solo lote. Pon una fila por lote.")
    return str(int(numeros[0]))


# ── Resultado y motivo ──────────────────────────────────────────────────────

#: «Adjudicada» no está a propósito: no dice a quién.
_RESULTADOS: Final[dict[ResultadoHistorico, frozenset[str]]] = {
    "ganada": frozenset(
        {"ganada", "ganado", "ganadora", "won", "adjudicada a nosotros", "adjudicado a nosotros"}
    ),
    "perdida": frozenset(
        {"perdida", "perdido", "lost", "no ganada", "no ganado", "no adjudicada", "no adjudicado"}
    ),
    "desierta": frozenset(
        {"desierta", "desierto", "anulada", "anulado", "desierta o anulada", "cancelada"}
        | {"cancelado", "desistimiento", "desistida", "desistido"}
    ),
    "presentada": frozenset(
        {"presentada", "presentado", "pendiente", "en curso", "submitted", "en evaluacion"}
        | {"en valoracion", "pendiente de resolucion", "pendiente de adjudicacion"}
    ),
    "no_presentada": frozenset(
        {"no presentada", "no presentado", "retirada", "retirado", "descartada", "descartado"}
        | {"withdrawn", "no go"}
    ),
    "en_preparacion": frozenset({"en preparacion", "preparando", "preparando oferta", "preparing"}),
}


def resultado_de(texto: str) -> ResultadoHistorico | None:
    """En qué quedó la oferta; ``None`` si la palabra no lo dice sin lugar a dudas."""
    plegado = " ".join(re.findall(r"[a-z]+", fold_text(texto)))
    return next((r for r, palabras in _RESULTADOS.items() if plegado in palabras), None)


#: Un trozo del motivo → su código. Los de retirada solo valen si no se presentó.
_MOTIVOS: Final[dict[str, str]] = {
    "precio": r"\bprecio|economic|mas barat|\bbaja\b|temerari",
    "tecnica": r"tecnica|tecnico|puntuacion|memoria|criterios de juicio|juicio de valor",
    "solvencia": r"solvencia|clasificacion|certificad",
    "plazo": r"\bplazo|\btarde\b|falta de tiempo",
    "desierto_o_anulado": r"desiert|anulad|desisti|cancelad",
    "no_presentada": r"no (?:se )?present",
    "sin_capacidad": r"capacidad|recursos|equipo|personal",
    "sin_rentabilidad": r"rentab|margen",
    "sin_socio": r"\bsocio|\bute\b",
    "rival_instalado": r"incumbente|\bactual (?:proveedor|contratista|adjudicatari)|instalad",
    "no_encaja": r"encaj|estrateg",
}


def codigo_de_motivo(
    texto: str, status: PursuitStatus
) -> PursuitOutcomeReasonCode | PursuitWithdrawalReasonCode | None:
    """El motivo de la lista cerrada que dice el texto; «otro» si no apunta a uno solo.

    Sin texto, ``None``: que falte el motivo es un dato, e inventarlo ensuciaría por qué
    se pierde.
    """
    if vacia(texto):
        return None
    codigos: tuple[PursuitOutcomeReasonCode | PursuitWithdrawalReasonCode, ...] = (
        get_args(PursuitOutcomeReasonCode)
        if status == "lost"
        else get_args(PursuitWithdrawalReasonCode)
    )
    plegado = fold_text(texto)
    dichos = [codigo for codigo in codigos if (r := _MOTIVOS.get(codigo)) and re.search(r, plegado)]
    return dichos[0] if len(dichos) == 1 else "otro"


# ── Con qué expediente casa ─────────────────────────────────────────────────


class Pistas(NamedTuple):
    """Lo que un enlace dice del expediente, en las cuatro formas en que se puede buscar."""

    ids: frozenset[str] = frozenset()
    id_evl: str | None = None
    ficha: str | None = None


def pistas_de_enlace(texto: str) -> Pistas:
    """De un enlace de Outvey, de PLACSP, de la plataforma catalana o de TED, o de un id."""
    if vacia(texto):
        return Pistas()
    ids = {texto}
    try:
        partes = urlsplit(texto)
    except ValueError:
        return Pistas(frozenset(ids))
    if partes.scheme in ("http", "https"):
        ids |= {valor for clave, valor in parse_qsl(partes.query) if clave in ("lic", "ficha")}
        if ref := decodificar_ref(unquote(partes.path.rstrip("/").rpartition("/")[2])):
            ids.add(ref)
        if (partes.hostname or "").endswith("ted.europa.eu") and (
            aviso := re.search(r"\d{1,8}-\d{4}", partes.path)
        ):
            ids.add(f"ted:{aviso[0]}")
    return Pistas(frozenset(ids), id_evl_de_url(texto), uuid_ficha_de_url(f"{texto}/"))


_PREFIJO_EXPEDIENTE_RE = re.compile(
    r"^\s*(?:n[.º°o]*\s*)?(?:de\s+)?exp(?:te|ediente)?\b[.:\s]*(?:n[.º°o]+\s*)?", re.IGNORECASE
)


def claves_de_expediente(texto: str) -> set[str]:
    """El número tal cual y sin el «Exp.» de delante, con sus tramos unidos con puntos."""
    if vacia(texto):
        return set()
    variantes = {texto, _PREFIJO_EXPEDIENTE_RE.sub("", texto)}
    return {".".join(tramos) for v in variantes if (tramos := tramos_expediente(v))}


#: La hoja abrevia, y la plataforma catalana publica en catalán.
_ABREVIATURAS = {
    "ayto": "ayuntamiento",
    "ajuntament": "ayuntamiento",
    "excmo": "",
    "dip": "diputacion",
    "diputacio": "diputacion",
    "univ": "universidad",
    "universitat": "universidad",
    "consorci": "consorcio",
}
_VACIAS_ORGANO = frozenset(
    ["de", "del", "la", "las", "el", "los", "y", "e", "i", "en", "para", "por", "a", "d", "l"]
)


#: Las que llevan detrás el nombre que las distingue. «Junta» no: hay una de gobierno en cada sitio.
_ENTIDADES = frozenset(
    {"ayuntamiento", "diputacion", "universidad", "comunidad", "gobierno", "generalitat"}
    | {"ministerio", "cabildo", "consorcio", "mancomunidad", "hospital"}
)


def _palabras(organo: str | None) -> list[str]:
    nombre = (normalize_organo(organo) or "").replace("diputacion provincial", "diputacion")
    palabras = [_ABREVIATURAS.get(p, p) for p in re.findall(r"[a-z0-9]+", nombre)]
    return [p for p in palabras if p and p not in _VACIAS_ORGANO]


def parecido_de_organo(hoja: str, publicado: str | None) -> float:
    """De 0 a 1, cuánto se parecen los dos nombres: para ordenar, no para decidir."""
    unas, otras = set(_palabras(hoja)), set(_palabras(publicado))
    return len(unas & otras) / len(unas | otras) if unas and otras else 0.0


def es_el_mismo_organo(hoja: str, publicado: str | None) -> bool:
    """El mismo nombre, o con una unidad suya delante («Junta de Gobierno del Ayto. de X»).

    Con el número de expediente ya igual. Lo que sobra detrás o en medio es otro órgano:
    Santiago no es Santiago del Teide, ni la Universidad de Madrid la Politécnica.
    """
    corta, larga = sorted((_palabras(hoja), _palabras(publicado)), key=len)
    if not corta:
        return False
    return set(corta) == set(larga) or (
        len(corta) >= 2 and corta[0] in _ENTIDADES and larga[-len(corta) :] == corta
    )
