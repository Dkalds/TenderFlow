"""Los plazos que fija el pliego: qué pide cada uno y, si se puede, qué día vence.

La ficha extraída (``TenderFactSheet.critical_deadlines``) trae los hitos como
los escribe el pliego: unos con fecha y la mayoría relativos («10 días hábiles
desde el requerimiento»). Este módulo los clasifica y les pone fecha solo cuando
sale de datos: la escrita en el pliego, o la que da un plazo relativo con las
cuatro piezas a la vista —cantidad, unidad (naturales o hábiles), sentido y un
ancla cuya fecha consta—. Con cualquier duda no hay fecha: se enseña el texto.

Es dominio puro, sin base de datos: quien lo llama trae la ficha y las anclas
(``services/plazos_pursuits.py`` las lee en lote para la agenda, los
recordatorios y el calendario).
"""

from __future__ import annotations

import contextlib
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from hashlib import sha256
from typing import Literal, NamedTuple

from services.condiciones_oficiales import sumar_dias_habiles
from shared.dates import es_fecha_plausible
from shared.dto import TipoHitoPliego
from shared.normalization import fold_text
from shared.tender_facts import DeadlineFact, EvidenceRef

Unidad = Literal["naturales", "habiles"]
Sentido = Literal["antes", "despues"]
NombreAncla = Literal["presentacion", "publicacion", "adjudicacion"]


@dataclass(frozen=True)
class Anclas:
    """Las fechas del expediente desde las que se puede contar un plazo."""

    #: Fin del plazo de presentación de ofertas.
    presentacion: date | None = None
    #: Publicación del anuncio de licitación.
    publicacion: date | None = None
    adjudicacion: date | None = None


class ReglaRelativa(NamedTuple):
    """Un plazo relativo leído entero: «10 días hábiles desde la publicación»."""

    dias: int
    unidad: Unidad
    sentido: Sentido
    ancla: NombreAncla


@dataclass(frozen=True)
class HitoPliego:
    """Un hito clasificado. ``fecha`` es ``None`` si no se puede saber."""

    clave: str
    tipo: TipoHitoPliego
    nombre: str
    texto: str
    fecha: date | None
    origen_fecha: Literal["leida", "calculada"] | None
    #: De qué sale la fecha calculada, o por qué no hay fecha.
    explicacion: str | None
    cita: EvidenceRef | None


# ── Clasificación ───────────────────────────────────────────────────────────

_ROTULOS: dict[TipoHitoPliego, str] = {
    "consultas": "Fin de consultas",
    "visita": "Visita",
    "muestras": "Muestras o demostración",
    "presentacion": "Presentación de ofertas",
    "apertura": "Apertura de ofertas",
    "subsanacion": "Subsanación",
    "documentacion": "Documentación del adjudicatario",
    "garantia": "Garantía definitiva",
    "formalizacion": "Formalización del contrato",
}

#: En orden: gana el primero que case con el **nombre** del hito. La descripción
#: no se mira porque nombra otros trámites («15 días desde la formalización»
#: no es la formalización); lo que el nombre no dice se queda en ``otro``, con
#: el nombre del pliego.
_PATRONES_TIPO: tuple[tuple[TipoHitoPliego, re.Pattern[str]], ...] = (
    ("subsanacion", re.compile(r"subsan")),
    ("ejecucion", re.compile(r"(plazo|periodo) de garantia")),
    ("garantia", re.compile(r"garantia definitiva|constitucion de (la )?garantia(?! provisional)")),
    (
        "documentacion",
        re.compile(
            r"documentacion (justificativa|previa|acreditativa|del? (propuesto )?adjudicatario)"
            r"|propuesto (como )?adjudicatario|adjudicatario propuesto|mejor oferta"
            r"|requerimiento de documentacion|documentacion requerida"
        ),
    ),
    ("formalizacion", re.compile(r"formaliza|firma del contrato")),
    # Cuándo contesta el órgano, que vence después de que se pueda preguntar.
    (
        "otro",
        re.compile(
            r"(respuesta|contesta|respond|facilit|suministr)\w*\b.*"
            r"(consulta|pregunta|informacion|aclaracion)"
            r"|plazo (de|para) (la )?(respuesta|contesta|respond)"
        ),
    ),
    (
        "consultas",
        re.compile(
            r"consulta|pregunta|informacion adicional|solicitud de informacion"
            r"|aclaracion(?!.*(oferta|proposicion|baja))"
        ),
    ),
    ("visita", re.compile(r"visita")),
    ("muestras", re.compile(r"muestra|demostracion|prueba de concepto")),
    ("apertura", re.compile(r"apertura")),
    (
        "presentacion",
        re.compile(
            r"(presentacion|recepcion|entrega) de (las )?(ofertas?|proposicion(es)?|solicitudes)"
            r"|(plazo|limite|fin) (de )?(la )?presentacion|plazo de licitacion"
        ),
    ),
    (
        "ejecucion",
        re.compile(
            r"duracion|ejecucion|vigencia|prorroga|validez de la oferta|mantenimiento de la oferta"
            r"|inicio del (contrato|servicio)|inicio de la (prestacion|actividad)|\bpago|factura"
        ),
    ),
)

#: Lo que se pide a quien va a ser, o ya es, el adjudicatario.
_DEL_ADJUDICATARIO: frozenset[TipoHitoPliego] = frozenset(
    {"documentacion", "garantia", "formalizacion"}
)
_TRAS_OFERTAR = _DEL_ADJUDICATARIO | {"apertura", "subsanacion"}
#: Los que no fija el pliego sino la ley (``services/recurso_adjudicacion.py`` y
#: ``services/preaviso_prorroga.py``): van con los demás, pero no se citan como suyos.
PLAZOS_LEGALES: frozenset[TipoHitoPliego] = frozenset({"recurso", "preaviso_prorroga"})


def _plegar(texto: str) -> str:
    return re.sub(r"\s+", " ", fold_text(texto)).strip()


def clasificar(nombre: str) -> TipoHitoPliego:
    """Qué pide un hito, por el nombre que le da el pliego."""
    plegado = _plegar(nombre)
    for tipo, patron in _PATRONES_TIPO:
        if patron.search(plegado):
            return tipo
    return "otro"


# ── Plazos relativos ────────────────────────────────────────────────────────


def _numeros_en_letra() -> dict[str, int]:
    """Del uno al ciento noventa y nueve, como quedan tras :func:`_plegar`."""
    hasta_29 = [
        "un",
        "dos",
        "tres",
        "cuatro",
        "cinco",
        "seis",
        "siete",
        "ocho",
        "nueve",
        "diez",
        "once",
        "doce",
        "trece",
        "catorce",
        "quince",
        "dieciseis",
        "diecisiete",
        "dieciocho",
        "diecinueve",
        "veinte",
        "veintiun",
        "veintidos",
        "veintitres",
        "veinticuatro",
        "veinticinco",
        "veintiseis",
        "veintisiete",
        "veintiocho",
        "veintinueve",
    ]
    numeros = {nombre: n for n, nombre in enumerate(hasta_29, start=1)}
    decenas = ("treinta", "cuarenta", "cincuenta", "sesenta", "setenta", "ochenta", "noventa")
    for decena, nombre in enumerate(decenas, start=3):
        numeros[nombre] = decena * 10
        for unidad, suelta in enumerate(hasta_29[:9], start=1):
            numeros[f"{nombre} y {suelta}"] = decena * 10 + unidad
    numeros |= {f"{nombre}o": n for nombre, n in numeros.items() if nombre.endswith("un")}
    return numeros | {"cien": 100} | {f"ciento {nombre}": 100 + n for nombre, n in numeros.items()}


_NUMEROS = _numeros_en_letra()
_EN_LETRA = "|".join(sorted(_NUMEROS, key=len, reverse=True))
_N = rf"(?:\d{{1,3}}|{_EN_LETRA})"
#: «10 días hábiles», «diez (10) días naturales», «10 días» (sin unidad). Una
#: cantidad mayor de la que se sabe leer («doscientos veinte», «1.200») no casa:
#: leída a medias daría otro plazo.
_CANTIDAD = re.compile(
    rf"(?<![\d.,])(?<!cientos )(?<!mil )\b(?P<n>{_N})\b\s*(?:\(\s*(?P<n2>{_N})\s*\)\s*)?dias?\b"
    r"(?:\s+(?P<unidad>habil|natural)(?:es)?\b)?"
)

_ANTES = re.compile(r"^,?\s*(antes|anterior|previo|con (una )?(anterioridad|antelacion)|de ante)")
#: «con una antelación mínima de 10 días hábiles a la fecha límite…».
_ANTES_DELANTE = re.compile(r"(antelacion|anterioridad|anticipacion)[^.;]{0,30}$")
_DESPUES = re.compile(r"^,?\s*(contad|a contar|siguiente|posterior|a partir|desde|despues|tras)")

#: Trámites cuya fecha no consta: si el plazo los nombra, no se calcula aunque
#: también nombre uno conocido.
_ANCLA_DESCONOCIDA = re.compile(
    r"requerimiento|requerid|notifica|recepcion|recib|comunicacion|formalizacion|firma"
    r"|apertura|propuesta|solicitud de|peticion|inicio|correccion|rectificacion|modificacion"
    r"|diario oficial|\bdoue\b|\bboe\b|boletin"
)
_ANCLA_PRESENTACION = re.compile(
    r"(fin|finaliza\w*|finalice|vencimiento|venza|expira\w*|expire|conclu\w*|termin\w*|cierre"
    r"|limite|ultimo dia)\b[^.;]{0,50}\bpresentacion"
)
_ANCLA_PUBLICACION = re.compile(r"publicacion")
_ANCLA_ADJUDICACION = re.compile(r"adjudicacion")


def _numero(texto: str) -> int:
    return _NUMEROS[texto] if texto in _NUMEROS else int(texto)


def _ancla(tramo: str) -> NombreAncla | None:
    if _ANCLA_DESCONOCIDA.search(tramo):
        return None
    presentacion = bool(_ANCLA_PRESENTACION.search(tramo))
    publicacion = bool(_ANCLA_PUBLICACION.search(tramo))
    adjudicacion = bool(_ANCLA_ADJUDICACION.search(tramo))
    # «La publicación de la adjudicación» nombra dos: no consta cuándo se publicó.
    if presentacion + publicacion + adjudicacion != 1:
        return None
    if presentacion:
        return "presentacion"
    return "publicacion" if publicacion else "adjudicacion"


def leer_regla(texto: str) -> ReglaRelativa | None:
    """El plazo relativo de un texto, o ``None`` si falta o sobra alguna pieza.

    Con dos plazos distintos en la misma frase no se elige: es ambiguo. Un
    «10 días» sin decir naturales o hábiles tampoco se calcula, aunque la ley
    traiga un criterio por defecto: el pliego puede fijar otro.
    """
    plegado = _plegar(texto)
    halladas: set[ReglaRelativa | None] = set()
    for hallazgo in _CANTIDAD.finditer(plegado):
        halladas.add(_regla_de(plegado, hallazgo))
    return halladas.pop() if len(halladas) == 1 else None


def _regla_de(plegado: str, hallazgo: re.Match[str]) -> ReglaRelativa | None:
    if hallazgo["unidad"] is None:
        return None
    dias = _numero(hallazgo["n"])
    if dias < 1 or (hallazgo["n2"] and _numero(hallazgo["n2"]) != dias):
        return None
    detras = re.split(r"[.;]", plegado[hallazgo.end() :], maxsplit=1)[0][:200]
    delante = plegado[: hallazgo.start()]
    sentido: Sentido
    if _ANTES.search(detras) or _ANTES_DELANTE.search(delante):
        sentido = "antes"
    elif _DESPUES.search(detras):
        sentido = "despues"
    else:
        return None
    ancla = _ancla(detras)
    # Antes de publicarse el anuncio no hay nada que cumplir: la frase dice otra cosa.
    if ancla is None or (sentido == "antes" and ancla == "publicacion"):
        return None
    unidad: Unidad = "habiles" if hallazgo["unidad"] == "habil" else "naturales"
    return ReglaRelativa(dias, unidad, sentido, ancla)


def _regla_del_hecho(hecho: DeadlineFact) -> ReglaRelativa | None:
    """La regla que cuentan la descripción y la cita, si no se contradicen.

    La descripción la redacta el extractor y la cita es literal: si las dos dan
    un plazo y no es el mismo, no se elige.
    """
    textos = [hecho.description, *(ref.quote for ref in hecho.evidence)]
    con_plazo = [t for t in textos if _CANTIDAD.search(_plegar(t))]
    reglas = {leer_regla(t) for t in con_plazo}
    return reglas.pop() if len(reglas) == 1 else None


_NOMBRE_ANCLA: dict[NombreAncla, tuple[str, str]] = {
    "presentacion": ("del fin del plazo de presentación", "el fin del plazo de presentación"),
    "publicacion": ("de la publicación del anuncio", "la publicación del anuncio"),
    "adjudicacion": ("de la adjudicación", "la adjudicación"),
}
_UNIDADES: dict[Unidad, tuple[str, str]] = {
    "habiles": ("hábil", "hábiles"),
    "naturales": ("natural", "naturales"),
}


def calcular(regla: ReglaRelativa, anclas: Anclas) -> tuple[date, str] | None:
    """``(fecha, explicación)`` de un plazo relativo.

    ``None`` sin ancla o si la cuenta se sale del calendario.
    """
    desde: date | None = getattr(anclas, regla.ancla)
    if desde is None:
        return None
    dias = -regla.dias if regla.sentido == "antes" else regla.dias
    try:
        if regla.unidad == "habiles":
            fecha = sumar_dias_habiles(desde, dias)
        else:
            fecha = desde + timedelta(days=dias)
    except OverflowError:
        return None
    uno, varios = _UNIDADES[regla.unidad]
    cuantos = f"1 día {uno}" if regla.dias == 1 else f"{regla.dias} días {varios}"
    de, desde_texto = _NOMBRE_ANCLA[regla.ancla]
    nexo = f"antes {de}" if regla.sentido == "antes" else f"desde {desde_texto}"
    explicacion = f"Calculada: {cuantos} {nexo} ({desde:%d/%m/%Y})."
    if regla.unidad == "habiles":
        # Hacia atrás, un festivo sin contar deja la fecha más tarde de la real.
        explicacion += (
            " Orientativa: puede vencer antes si hay festivos autonómicos o locales."
            if regla.sentido == "antes"
            else " Orientativa: no tiene en cuenta los festivos autonómicos ni locales."
        )
    return fecha, explicacion


# ── Fechas escritas ─────────────────────────────────────────────────────────

#: Cada mes en castellano, catalán y gallego, y abreviado, sin tildes.
#: shortcut: sin euskera («urtarrilaren 20a»), que no se toma por fecha escrita;
#: subirlo cuando haya fichas de pliegos solo en euskera.
_MESES: dict[str, int] = {
    nombre: mes
    for mes, nombres in enumerate(
        (
            "enero gener xaneiro ene",
            "febrero febrer febreiro feb",
            "marzo marc mar",
            "abril abr",
            "mayo maig maio may",
            "junio juny xuno jun",
            "julio juliol xullo jul",
            "agosto agost ago",
            "septiembre setiembre setembre setembro sept sep",
            "octubre outubro oct",
            "noviembre novembre novembro nov",
            "diciembre desembre decembro dic",
        ),
        start=1,
    )
    for nombre in nombres.split()
}
_MES = "|".join(sorted(_MESES, key=len, reverse=True))
#: «20», «1º», «primero», «veinte».
_DIA = rf"(?:\d{{1,2}}(?:\.?o\b)?|\b(?:primero|{_EN_LETRA}))"
#: Entre los días de una lista o de un rango: «19 y 20», «del 20 al 23».
_Y = r"\s*(?:,|\b(?:y|e|i|o|u|al?)\b)\s*(?:el )?"
#: «19 y 20 de enero de 2026», «20 enero», «20-ene-2026», «1 d'abril»,
#: «veinte (20) de enero».
_FECHA_EN_LETRA = re.compile(
    rf"(?<!\d)(?<!\d[.,/])(?P<dias>{_DIA}(?:{_Y}{_DIA}){{0,6}})"
    rf"\s*\)?\s*(?:del?\s(?:mes de )?|d['\u2019]\s?|[/.\-]\s*)?(?P<mes>{_MES})\b\.?"
    r"(?:(?:\s*(?:,|del?(?: ano)?\b|[/.\-])\s*|\s+)(?P<anio>(?:19|20)\d\d)\b)?"
)
#: «20/01/2026», «20-1-26», «20.01.2026», «19 y 20/01/2026» y, solo con barra,
#: «20/01».
_FECHA_EN_CIFRA = re.compile(
    rf"(?<!\d)(?<!\d[.,/:\-])(?P<dias>\d{{1,2}}(?:{_Y}\d{{1,2}}){{0,6}})"
    r"\s*(?P<sep>[/.\-])\s*(?P<mes>\d{1,2})"
    r"(?:\s*(?P=sep)\s*(?P<anio>\d{4}|\d{2}))?(?!\d)"
)
_FECHA_ISO = re.compile(r"(?<!\d)(\d{4})[/\-](\d{1,2})[/\-](\d{1,2})(?!\d)")


def _fechas_de(texto: str) -> Iterable[tuple[int, int, int | None]]:
    """``(día, mes, año)`` de cada fecha escrita, en orden; el año es ``None`` si no lo pone."""
    plegado = _plegar(texto)
    escritas: list[tuple[int, tuple[int, int, int | None]]] = [
        (iso.start(), (int(iso[3]), int(iso[2]), int(iso[1])))
        for iso in _FECHA_ISO.finditer(plegado)
    ]
    for cifra in _FECHA_EN_CIFRA.finditer(plegado):
        anio = int(cifra["anio"]) if cifra["anio"] else None
        if anio is None and cifra["sep"] != "/":
            continue
        if anio is not None and anio < 100:
            anio += 2000
        for dia in re.findall(r"\d+", cifra["dias"]):
            escritas.append((cifra.start(), (int(dia), int(cifra["mes"]), anio)))
    for letra in _FECHA_EN_LETRA.finditer(plegado):
        escrito = int(letra["anio"]) if letra["anio"] else None
        for dia in re.findall(_DIA, letra["dias"]):
            numero = 1 if dia == "primero" else _NUMEROS.get(dia) or int(dia.rstrip(".o"))
            escritas.append((letra.start(), (numero, _MESES[letra["mes"]], escrito)))
    return [fecha for _, fecha in sorted(escritas, key=lambda escrita: escrita[0])]


def fechas_escritas(texto: str) -> list[date]:
    """Las fechas que ``texto`` escribe enteras, con su año y en su orden. Una imposible no sale."""
    fechas: list[date] = []
    for dia, mes, anio in _fechas_de(texto):
        with contextlib.suppress(ValueError):
            fechas.append(date(anio or 0, mes, dia))
    return fechas


def fecha_en_texto(fecha: date, texto: str, *, exigir_anio: bool = False) -> bool:
    """Si ``texto`` escribe esa fecha: si no, la calculó el extractor.

    El año tiene que cuadrar si el texto lo pone. Con ``exigir_anio`` tiene que
    ponerlo: es la vara de quien va a afirmar una contradicción con ella.
    """
    return any(
        (dia, mes) == (fecha.day, fecha.month)
        and (anio == fecha.year or (anio is None and not exigir_anio))
        for dia, mes, anio in _fechas_de(texto)
    )


# ── Hitos ───────────────────────────────────────────────────────────────────

_SIN_FECHA = "Sin fecha: el pliego no la fija y no se puede calcular con los datos publicados."


def _fecha_escrita(hecho: DeadlineFact) -> date | None:
    """La fecha del hito, si alguna de sus citas la escribe.

    Si no está («en el plazo de un mes», «72 horas antes») la puso el modelo sin
    decir desde dónde contaba: esa no se toma por leída.
    """
    valor = hecho.date_value
    if valor is None or not es_fecha_plausible(valor.isoformat()):
        return None
    return valor if any(fecha_en_texto(valor, ref.quote) for ref in hecho.evidence) else None


def _hito(hecho: DeadlineFact, anclas: Anclas) -> HitoPliego:
    tipo = clasificar(hecho.name)
    fecha = _fecha_escrita(hecho)
    origen: Literal["leida", "calculada"] | None = "leida" if fecha else None
    explicacion: str | None = None
    if fecha is None:
        regla = _regla_del_hecho(hecho)
        calculada = calcular(regla, anclas) if regla else None
        if calculada:
            fecha, explicacion = calculada
            origen = "calculada"
        else:
            explicacion = _SIN_FECHA
    huella = sha256(_plegar(f"{hecho.name}|{hecho.description}").encode()).hexdigest()[:8]
    return HitoPliego(
        clave=f"{tipo}-{fecha.isoformat() if fecha else 'sin-fecha'}-{huella}",
        tipo=tipo,
        nombre=_ROTULOS.get(tipo, hecho.name),
        texto=hecho.description,
        fecha=fecha,
        origen_fecha=origen,
        explicacion=explicacion,
        cita=hecho.evidence[0] if hecho.evidence else None,
    )


def _repite_la_presentacion(hito: HitoPliego, anclas: Anclas) -> bool:
    """El plazo de ofertas ya lo da el anuncio, que además recoge sus prórrogas."""
    if anclas.presentacion is None:
        return False
    return hito.tipo == "presentacion" or (
        hito.tipo == "otro" and hito.fecha == anclas.presentacion
    )


def hitos_del_pliego(
    hechos: Iterable[DeadlineFact],
    anclas: Anclas,
    *,
    documentos_retirados: frozenset[int] = frozenset(),
) -> list[HitoPliego]:
    """Los hitos de una ficha, clasificados, fechados cuando se puede y sin repetir.

    Se cae el que solo repite la fecha límite de presentación y el que solo se
    apoya en documentos que el órgano retiró. Cada uno sale una vez aunque el
    extractor lo haya leído en dos documentos.
    """
    hitos: dict[tuple[str, date | None, str], HitoPliego] = {}
    for hecho in hechos:
        vigentes = [r for r in hecho.evidence if r.documento_id not in documentos_retirados]
        if hecho.evidence and not vigentes:
            continue
        hito = _hito(hecho.model_copy(update={"evidence": vigentes}), anclas)
        if _repite_la_presentacion(hito, anclas):
            continue
        # Con fecha, el mismo tipo el mismo día es el mismo hito salvo que el
        # pliego le dé otro nombre (dos visitas); sin fecha, manda el texto.
        distinto = _plegar(hecho.name if hito.fecha else hecho.description)
        hitos.setdefault((hito.tipo, hito.fecha, distinto), hito)
    return list(hitos.values())


def pendientes(
    hitos: Iterable[HitoPliego],
    *,
    hoy: date,
    estado: str,
    presentable: bool,
) -> list[HitoPliego]:
    """Los hitos que todavía piden algo a una oportunidad en ``estado``.

    ``presentable`` es si aún se puede ofertar. Lo que va después de la oferta
    sin fecha solo sale con la oferta presentada: antes no hay nada que hacer y
    llenaría la agenda de plazos de contratos que quizá no se piden. Lo pasado
    no sale: sigue en la ficha del pliego.
    """

    def procede(hito: HitoPliego) -> bool:
        if hito.tipo == "ejecucion" or (hito.fecha is not None and hito.fecha < hoy):
            return False
        if estado in ("lost", "withdrawn"):
            return False
        if estado == "won":
            return hito.tipo in _DEL_ADJUDICATARIO
        if estado == "submitted":
            return hito.tipo in _TRAS_OFERTAR or (hito.tipo == "otro" and hito.fecha is not None)
        return presentable and (hito.tipo not in _TRAS_OFERTAR or hito.fecha is not None)

    return [hito for hito in hitos if procede(hito)]


def plazo_de_consultas(
    hechos: Sequence[DeadlineFact],
    anclas: Anclas,
    *,
    hoy: date,
    documentos_retirados: frozenset[int] = frozenset(),
) -> HitoPliego | None:
    """Hasta cuándo se puede preguntar al órgano, según el pliego.

    Con fecha si el pliego la da o se puede calcular (``origen_fecha`` dice cuál
    de las dos); si solo está el texto, el hito sin fecha; ``None`` si el pliego
    no habla de consultas. Con varias fechas, la primera que no ha vencido, como
    la agenda, y si han vencido todas, la última.
    """
    consultas = [
        hito
        for hito in hitos_del_pliego(hechos, anclas, documentos_retirados=documentos_retirados)
        if hito.tipo == "consultas"
    ]
    con_fecha = sorted(
        ((h.fecha, h) for h in consultas if h.fecha is not None), key=lambda par: par[0]
    )
    if con_fecha:
        return next((h for fecha, h in con_fecha if fecha >= hoy), con_fecha[-1][1])
    return consultas[0] if consultas else None
