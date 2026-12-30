"""Relee de la fuente lo que ninguna regla puede arreglar con lo ya guardado.

Un campo que el lector no guardaba (el sistema de contratación, el historial de
modificaciones) solo llega volviendo a leer el anuncio. Son trozos de
``scheduler.reprocesos``, sin diario: escribe el upsert de la ingesta, idempotente.

- **PLACSP**, un ZIP mensual por noche. Cada mes se mide antes y después
  (``db.repositories.verificacion_reingesta``): si aparecen defectos que no había, se
  para y avisa.
- **TED**, un mes por noche, por la API.
- **PSCP**, entera de una vez.

Corrigen lo guardado y no amplían el corpus: un expediente que la fuente publica y no
está en la base no entra ni avisa a nadie, se cuenta en ``Estado.ausentes``. Y escriben
al terminar de leer: si se cortan, la base se queda como estaba.

El intento se cuenta **antes** de empezar, porque el tope del job mata el proceso sin
avisar. Tras dos sin acabar, el mes se salta y sale en el informe mensual.
"""

from __future__ import annotations

import calendar
from collections.abc import Callable
from dataclasses import asdict, dataclass, field
from typing import TYPE_CHECKING, Final

from config import settings
from db.registros_mantenimiento import RELECTURA, leer, registrar
from observability.alerts import AlertLevel, notify
from observability.logging import get_logger
from scheduler.reprocesos import Avance, mes_actual, mes_mas

if TYPE_CHECKING:
    from scraper.connectors.base import ConnectorRunResult

log = get_logger(__name__)

PLACSP: Final = "relectura-placsp"
TED: Final = "relectura-ted"
PSCP: Final = "relectura-pscp"

#: Primer mes de PLACSP que hay en el corpus.
_PRIMER_MES_PLACSP: Final = "2025-01"
#: La base tiene TED desde el mes siguiente. De este y los anteriores se leen de una vez
#: solo los avisos de modificación (929), que se enlazan también con expedientes de PLACSP.
_PRIMER_MES_TED: Final = "2026-05"
#: Desde cuándo los publica TED con el formato que se lee.
_MODIFICACIONES_TED: Final = ("20241101", "20260531")
_DESDE_PSCP: Final = "2000-01-01"
_MAX_INTENTOS: Final = 2
_ENTERA: Final = "entera"


@dataclass
class Estado:
    #: Lo último que se empezó a leer, y cuántas veces.
    en_curso: str = ""
    intentos: int = 0
    #: Meses que agotaron sus intentos.
    saltados: list[str] = field(default_factory=list)
    descartada: bool = False
    #: Expedientes que la fuente publica y la base no tiene, por mes leído.
    ausentes: dict[str, int] = field(default_factory=dict)
    #: Los que se dejaron como estaban: varias filas sin lote y nada que diga cuál vale.
    repetidos: dict[str, int] = field(default_factory=dict)
    #: Avisos que no se entendieron y adjudicaciones que la base rechazó.
    fallos: dict[str, int] = field(default_factory=dict)


class RelecturaEmpeora(RuntimeError):
    """Un mes dejó defectos que la base no tenía."""


def estado(nombre: str) -> Estado | None:
    """Cómo va; ``None`` si no ha empezado."""
    registro = leer(RELECTURA, nombre)
    return Estado(**registro.datos) if registro else None


def _guardar(nombre: str, e: Estado) -> None:
    registrar(RELECTURA, nombre, ok=not e.descartada, datos=asdict(e))


def _empezar(nombre: str, e: Estado, que: str) -> bool:
    """Apunta el intento; ``False`` si ya no le quedan."""
    e.intentos = e.intentos + 1 if e.en_curso == que else 1
    e.en_curso = que
    if e.intentos > _MAX_INTENTOS:
        return False
    _guardar(nombre, e)
    return True


def _leido(nombre: str, e: Estado, resultado: ConnectorRunResult) -> bool:
    """¿Se leyó y se guardó entero? Si sí, apunta lo que no se corrigió."""
    # Sin una sola fila no se leyó: un ZIP que PLACSP no sirve llega vacío, no como error.
    if resultado.fetch_failed or resultado.modificaciones_perdidas or not resultado.fetched:
        return False
    for cuenta, n in (
        (e.ausentes, resultado.ausentes),
        (e.repetidos, resultado.repetidos),
        (e.fallos, resultado.errores),
    ):
        if n:
            cuenta[e.en_curso] = n
    _guardar(nombre, e)
    return True


def _descartar(nombre: str, e: Estado, motivo: str) -> None:
    e.descartada = True
    _guardar(nombre, e)
    notify(
        AlertLevel.WARN,
        "Relectura de la fuente descartada",
        f"«{nombre}» se paró en {e.en_curso}: {motivo}. Lo ya leído se queda. No sigue "
        "hasta que suba su versión o se lance con `rehacer`: docs/runbooks/reprocesos.md.",
        reproceso=nombre,
    )


def _por_meses(
    nombre: str,
    cursor: str,
    primer_mes: str,
    hay_filas: bool,
    releer: Callable[[str], ConnectorRunResult],
) -> Avance:
    """El mes siguiente a ``cursor``, y hasta la noche que viene."""
    e = estado(nombre)
    if not cursor or e is None:
        _guardar(nombre, Estado())
        # Releer es corregir lo que hay: una base que nunca ingirió la fuente no se llena así.
        return Avance(mes_mas(primer_mes, -1), terminado=not hay_filas)
    mes = mes_mas(cursor, 1)
    if e.descartada or mes > mes_actual():
        return Avance(cursor, terminado=True)
    if not _empezar(nombre, e, mes):
        log.warning("relectura_mes_saltado", reproceso=nombre, mes=mes)
        e.saltados.append(mes)
        _guardar(nombre, e)
        return Avance(mes, terminado=mes == mes_actual())
    try:
        leido = _leido(nombre, e, releer(mes))
    except RelecturaEmpeora as exc:
        _descartar(nombre, e, str(exc))
        return Avance(cursor, terminado=True)
    if not leido:
        return Avance(cursor, terminado=False, pausa=True)
    return Avance(mes, terminado=mes == mes_actual(), contadores={"meses": 1}, pausa=True)


# ── PLACSP ───────────────────────────────────────────────────────────────────


def _defectos_placsp() -> dict[str, int]:
    from db.repositories.verificacion_reingesta import ceros_en_hijas, licitaciones_placsp

    licitaciones = licitaciones_placsp()
    feed = next((g for g in ceros_en_hijas() if g["grupo"] == "placsp"), None)
    return {
        # En negativo: perder filas también es empeorar.
        "licitaciones que faltan": -licitaciones["filas"],
        "importes sin base conocida": licitaciones["importe_tipo_desconocido"],
        "provincias «España»": licitaciones["provincia_espana"],
        "fechas de publicación con hora": licitaciones["fecha_publicacion_con_hora"],
        "adjudicaciones a cero": feed["adjudicaciones_con_cero"] if feed else 0,
        "garantías a cero": feed["garantias_con_cero"] if feed else 0,
    }


def _releer_mes_placsp(mes: str) -> ConnectorRunResult:
    from scraper.connectors.base import run_connector
    from scraper.connectors.placsp import PlacspBulkConnector

    antes = _defectos_placsp()
    resultado = run_connector(PlacspBulkConnector(int(mes[:4]), int(mes[5:]), solo_existentes=True))
    # La fuente trae alguno suelto (9 en la reingesta de 2026-10): cuenta si son muchos.
    margen = max(10, resultado.parsed // 100)
    peor = [
        f"{n - antes[clave]} {clave} más"
        for clave, n in _defectos_placsp().items()
        if n - antes[clave] > margen
    ]
    if peor:
        raise RelecturaEmpeora("; ".join(peor))
    return resultado


def releer_placsp(cursor: str) -> Avance:
    from db.repositories.verificacion_reingesta import licitaciones_placsp

    hay_filas = bool(cursor) or licitaciones_placsp()["filas"] > 0
    return _por_meses(PLACSP, cursor, _PRIMER_MES_PLACSP, hay_filas, _releer_mes_placsp)


# ── TED ──────────────────────────────────────────────────────────────────────


def _releer_mes_ted(mes: str) -> ConnectorRunResult:
    from scraper.connectors.base import run_connector
    from scraper.connectors.ted import TedConnector

    if mes == _PRIMER_MES_TED:
        return run_connector(TedConnector(ventana=_MODIFICACIONES_TED, solo_modificaciones=True))
    anio, n = int(mes[:4]), int(mes[5:])
    ultimo_dia = calendar.monthrange(anio, n)[1]
    ventana = (f"{anio}{n:02d}01", f"{anio}{n:02d}{ultimo_dia}")
    return run_connector(TedConnector(ventana=ventana))


def releer_ted(cursor: str) -> Avance:
    from db.reparaciones_datos import hay_licitaciones_de

    hay_filas = bool(cursor) or hay_licitaciones_de("ted")
    return _por_meses(TED, cursor, _PRIMER_MES_TED, hay_filas, _releer_mes_ted)


# ── PSCP ─────────────────────────────────────────────────────────────────────


def releer_pscp(cursor: str) -> Avance:
    from db.reparaciones_datos import hay_licitaciones_de
    from scraper.connectors.pscp import ejecutar

    e = estado(PSCP)
    if not cursor or e is None:
        _guardar(PSCP, Estado())
        return Avance(_ENTERA, terminado=not hay_licitaciones_de("pscp"))
    if e.descartada:
        return Avance(cursor, terminado=True)
    if not settings.PSCP_DATASET_ID:
        log.warning("relectura_fuente_apagada", reproceso=PSCP)
        return Avance(cursor, terminado=False, pausa=True)
    if not _empezar(PSCP, e, _ENTERA):
        _descartar(PSCP, e, f"no acabó en {_MAX_INTENTOS} intentos")
        return Avance(cursor, terminado=True)
    resultado = ejecutar(desde=_DESDE_PSCP, solo_existentes=True)
    if resultado is None or not _leido(PSCP, e, resultado):
        return Avance(cursor, terminado=False, pausa=True)
    return Avance(cursor, terminado=True, contadores={"licitaciones": resultado.parsed})
