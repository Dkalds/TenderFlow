"""Date helpers shared across services and analytics."""

from __future__ import annotations

import re
from calendar import monthrange
from datetime import UTC, date, datetime, timedelta
from typing import NamedTuple
from zoneinfo import ZoneInfo

from observability.logging import get_logger

_log = get_logger(__name__)

# Regex para detectar fechas DD/MM/YYYY o DD-MM-YYYY (formato español)
_DATE_DMY_RE = re.compile(r"^(\d{2})[/\-](\d{2})[/\-](\d{4})$")

# Detecta si una hora CODICE (cbc:EndTime) ya trae offset explícito (Z o ±HH:MM/±HHMM).
_TIME_OFFSET_RE = re.compile(r"(Z|[+-]\d{2}:?\d{2})$")

_MADRID_TZ = ZoneInfo("Europe/Madrid")


def to_iso_date(raw: str | None) -> str | None:
    """Normaliza una fecha a ISO 8601 (YYYY-MM-DD), o ``None`` si no existe.

    Idempotente: una fecha ISO entra y sale sin cambio (primeros 10 chars).
    Convierte DD/MM/YYYY y DD-MM-YYYY al formato canónico. Ni un formato no
    reconocido ni un 31 de febrero salen de aquí: lo que devuelve se puede
    convertir siempre a fecha.
    """
    raw = (raw or "").strip()
    if not raw:
        return None
    if len(raw) >= 10 and raw[4] == "-" and raw[7] == "-":
        iso = raw[:10]
    elif m := _DATE_DMY_RE.match(raw):
        day, month, year = m.groups()
        iso = f"{year}-{month}-{day}"
    else:
        _log.debug("date_unrecognized_format", raw=raw)
        return None
    try:
        return date.fromisoformat(iso).isoformat()
    except ValueError:
        _log.debug("date_not_in_calendar", raw=raw)
        return None


def a_fecha(valor: object) -> date | None:
    """Un ``date`` a partir de lo que sea que traiga la fila, o ``None``.

    Las columnas de fecha son TEXT y llegan de varias capas: a veces ya
    parseadas por el driver (``datetime``/``date``), a veces como el string
    crudo con hora, y a veces en el DD/MM/YYYY que publican algunos
    conectores. Se resuelven aquí, junto a :func:`to_iso_date`, porque cuatro
    módulos escribieron su propia versión de estas cinco líneas y ya no
    coincidían: una rechazaba los strings de menos de diez caracteres, otra
    troceaba a ciegas y ninguna salvo ésta entendía el formato español, así
    que el mismo contrato entraba en una pantalla y desaparecía de otra.

    ``None`` significa «no se entiende», nunca una fecha inventada: quien
    llama enseña «sin estimación», que es lo correcto.
    """
    if valor is None:
        return None
    if isinstance(valor, datetime):
        return valor.date()
    if isinstance(valor, date):
        return valor
    iso = to_iso_date(str(valor))
    return date.fromisoformat(iso[:10]) if iso else None


def to_iso_datetime(raw_date: str | None, raw_time: str | None = None) -> str | None:
    """Combina ``EndDate``/``EndTime`` de CODICE en un datetime ISO 8601 UTC.

    CODICE publica la hora del plazo de presentación en hora local de España
    salvo que el propio valor lleve offset explícito. Sin normalizar a UTC,
    un plazo a las 23:59 CEST (verano, UTC+2) se guardaría como si venciera
    2h más tarde — suficiente para que un recordatorio T-1 avise después de
    que el plazo real ya haya pasado.

    Si falta ``raw_time`` o no es parseable, devuelve solo la fecha (mismo
    comportamiento que ``to_iso_date``) en vez de asumir una hora que la
    fuente no publicó. También si en UTC se sale del calendario.
    """
    date_part = to_iso_date(raw_date)
    if not date_part:
        return None
    time_part = (raw_time or "").strip()
    if not time_part:
        return date_part
    try:
        if _TIME_OFFSET_RE.search(time_part):
            dt = datetime.fromisoformat(f"{date_part}T{time_part.replace('Z', '+00:00')}")
            dt = dt.astimezone(UTC)
        else:
            dt = datetime.fromisoformat(f"{date_part}T{time_part}").replace(tzinfo=_MADRID_TZ)
            dt = dt.astimezone(UTC)
    except (ValueError, OverflowError):
        _log.debug("tender_deadline_time_unparseable", raw_date=raw_date, raw_time=raw_time)
        return date_part
    return dt.isoformat()


def instante_utc(valor: object) -> datetime | None:
    """``valor`` (ISO-8601 o ``datetime``) como instante UTC, o ``None``.

    Las columnas de fecha son TEXT (ADR-016/021) y pueden venir sin offset, con
    ``Z`` o con el ``+00`` corto de ``now()::text``; sin offset vale UTC, no la
    hora local. Una fecha sola vale su medianoche UTC.
    """
    if isinstance(valor, datetime):
        momento = valor
    elif isinstance(valor, str) and valor.strip():
        try:
            momento = datetime.fromisoformat(valor.strip())
        except ValueError:
            return None
    else:
        return None
    if momento.tzinfo is None:
        return momento.replace(tzinfo=UTC)
    try:
        return momento.astimezone(UTC)
    except OverflowError:
        return None


def instante_de_plazo(valor: object) -> datetime | None:
    """Solo horas con zona explícita. Una fecha que pasó por un DTO puede traer 00:00 sin zona.

    ``None`` si en UTC o en la península se sale del calendario: queda el día,
    y quien recibe un instante puede pasarlo a la hora peninsular sin mirar más.
    """
    if isinstance(valor, datetime):
        momento = valor
    elif isinstance(valor, str) and len(valor.strip()) > 10:
        try:
            momento = datetime.fromisoformat(valor.strip())
        except ValueError:
            return None
    else:
        return None
    if momento.tzinfo is None:
        return None
    try:
        momento.astimezone(_MADRID_TZ)
        return momento.astimezone(UTC)
    except OverflowError:
        return None


class PlazoPresentacion(NamedTuple):
    fecha: date | None
    hora: str | None
    vencido: bool


def fecha_de_plazo(valor: object) -> date | None:
    """Día peninsular del cierre, incluso si en UTC todavía era el día anterior."""
    instante = instante_de_plazo(valor)
    return instante.astimezone(_MADRID_TZ).date() if instante else a_fecha(valor)


def inicio_de_dia_de_plazo(dia: str | None, *, mas_dias: int = 0) -> str | None:
    """La medianoche peninsular de ``YYYY-MM-DD`` en UTC, para acotar ``fecha_limite``.

    ``None`` si no es una fecha que exista. Mover la cota y no la columna deja
    entrar por su índice, y sirve también para los plazos sin hora: como texto,
    ``2026-09-20`` va detrás de cualquier hora del 19 y delante de las del 20.
    """
    try:
        inicio = date.fromisoformat(dia or "") + timedelta(days=mas_dias)
        medianoche = datetime(inicio.year, inicio.month, inicio.day, tzinfo=_MADRID_TZ)
        return medianoche.astimezone(UTC).isoformat()
    except (ValueError, OverflowError):
        return None


def plazo_presentacion(
    valor: object, *, hoy: date, ahora: datetime | None = None
) -> PlazoPresentacion:
    """Día y hora peninsulares; si solo consta el día, vence cuando este pasa."""
    instante = instante_de_plazo(valor)
    local = instante.astimezone(_MADRID_TZ) if instante else None
    fecha = local.date() if local else a_fecha(valor)
    vencido = fecha is not None and fecha < hoy
    if fecha == hoy and instante is not None:
        vencido = instante <= (ahora or datetime.now(UTC))
    return PlazoPresentacion(fecha, local.strftime("%H:%M") if local else None, vencido)


def hora_local_de_plazo(valor: object) -> str | None:
    """Hora peninsular (``HH:MM``) de un plazo guardado por :func:`to_iso_datetime`.

    Es su inversa: el plazo se guarda en UTC y quien lo lee quiere la hora que
    publicó el órgano. ``None`` cuando el valor no trae hora —una fecha sola no
    tiene medianoche que enseñar— o no se entiende.

    También ``None`` si la hora peninsular cae en **otro día** que el del
    texto: el resto del producto lee la fecha de sus diez primeros caracteres,
    y una hora que no va con ese día sería un dato falso, no uno más preciso.
    """
    if not isinstance(valor, str):
        return None
    texto = valor.strip()
    if len(texto) <= 10:
        return None
    try:
        momento = datetime.fromisoformat(texto.replace("Z", "+00:00"))
    except ValueError:
        return None
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=UTC)
    try:
        local = momento.astimezone(_MADRID_TZ)
    except OverflowError:
        return None
    if local.date().isoformat() != texto[:10]:
        return None
    return local.strftime("%H:%M")


def hoy_peninsular(ahora: datetime | None = None) -> date:
    """El día de hoy en la península, que es en el que se cuenta un plazo.

    Los plazos de presentación son fechas peninsulares —las publica el órgano
    en su hora— y «faltan 3 días» se lee contra el calendario de quien los
    mira. Con ``datetime.now(UTC).date()`` el día cambiaba a las 02:00 de
    verano (01:00 en invierno): hasta entonces el plazo de hoy salía como «1 d».

    ``ahora`` existe para poder fijar el reloj en un test; sin tz se toma como
    UTC, igual que el resto de este módulo.
    """
    return ahora_peninsular(ahora).date()


def ahora_peninsular(ahora: datetime | None = None) -> datetime:
    """Este instante en hora peninsular. ``ahora`` sin tz se toma como UTC."""
    momento = ahora if ahora is not None else datetime.now(UTC)
    if momento.tzinfo is None:
        momento = momento.replace(tzinfo=UTC)
    return momento.astimezone(_MADRID_TZ)


def hace_meses(meses: int, *, ahora: datetime | None = None) -> datetime:
    """Instante de hace ``meses`` meses de calendario.

    Aritmética de calendario y no ``timedelta(days=meses * 30)``: con 30 días
    por mes, una ventana de «24 meses» dura 720 días y se come casi un mes de
    historia sin que nada lo diga.

    ``ahora`` se inyecta en los tests para no depender del reloj.
    """
    momento = ahora if ahora is not None else datetime.now(tz=UTC)
    year, month = divmod(momento.year * 12 + (momento.month - 1) - meses, 12)
    month += 1
    day = min(momento.day, monthrange(year, month)[1])
    return momento.replace(year=year, month=month, day=day)


#: Año mínimo plausible para una fecha de contratación pública española (C4.4).
#:
#: **Es una afirmación sobre los datos, no sobre el formato.** El
#: `_ANIO_MINIMO = 1000` de `services/ml/features.py` es otra cosa: nace de la
#: asimetría de `%Y` entre `strptime` y `strftime`, un hecho del parser que no
#: admite discusión. Este umbral sí la admite, y por eso vive aparte y con su
#: propio nombre.
#:
#: 1990 no es arbitrario: la contratación pública española no tiene expedientes
#: electrónicos anteriores, y las fechas por debajo son basura reconocible. La
#: mayoritaria es `1899-12-30` —el cero de la epoch de Excel, o sea como PSCP
#: exporta una celda vacía— que pasa cualquier validación de formato porque
#: tiene cuatro cifras y parsea bien.
#:
#: Lo que costaba dejarlas pasar: el ancla del dataset de ML es
#: `LEAST(fecha_publicacion, fecha_adjudicacion)`, así que una fila con
#: `1899-12-30` gana el mínimo, entra en el train de **todos** los folds con los
#: acumuladores históricos vacíos y alimenta el histórico como si precediera a
#: todo lo demás.
ANIO_MINIMO_PLAUSIBLE = 1990


def es_fecha_plausible(iso: str | None) -> bool:
    """¿La fecha ISO cae en el rango plausible de la contratación pública?

    Devuelve ``False`` para ``None`` y para cualquier cadena que no empiece por
    un año de cuatro cifras: si no se puede leer el año, no se puede afirmar que
    sea plausible.
    """
    if not iso or len(iso) < 4:
        return False
    try:
        anio = int(iso[:4])
    except ValueError:
        return False
    return anio >= ANIO_MINIMO_PLAUSIBLE
