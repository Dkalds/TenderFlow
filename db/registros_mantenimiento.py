"""Rastro del mantenimiento automático: tabla ``registros_mantenimiento`` (``v217``).

Una fila por ``(tipo, periodo)``; repetir el mismo periodo la reescribe, así que
relanzar un simulacro o un informe no duplica nada. ``datos`` son cifras
agregadas: nunca datos personales ni, salvo lo que dice ``CALIDAD_FICHAS``, filas de
producción.
"""

from __future__ import annotations

import json
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any, Final

from psycopg.rows import TupleRow

from db.database import connect, connect_read

if TYPE_CHECKING:
    from db.connection import _PgConnAdapter

SIMULACRO: Final = "simulacro_restauracion"
INFORME: Final = "informe_mensual"
VIGIA: Final = "vigia_turnos"
#: Estado de una reparación masiva (``scheduler.reparacion_protegida.Estado``);
#: el periodo es ``<nombre>:v<versión>``.
REPARACION: Final = "reparacion"
#: Estado de una relectura de la fuente (``scheduler.relecturas.Estado``); el periodo es
#: su nombre.
RELECTURA: Final = "relectura"
#: Lo último que ``scheduler/jobs/cambios_solos.py`` dejó en una flag; el periodo es
#: la flag.
CAMBIO: Final = "cambio_solo"
#: Recuentos de ``services/muestra_tecnologias.py``; el periodo es ``<lunes>|<lectores>``
#: y ``ok``, que la semana está entera.
MUESTRA_TECNOLOGIAS: Final = "muestra_tecnologias"
#: Lo medido y avisado de un umbral (``services.recalibracion_verdad.Estado``); el
#: periodo es su nombre.
UMBRAL: Final = "umbral_verdad"
#: El examen de una pregunta nueva para las fichas de pliego (``PREGUNTA_CANDIDATA`` en
#: ``services/rag/fact_sheet.py``); el periodo es su versión y ``ok``, si entra.
PREGUNTA_FICHAS: Final = "pregunta_fichas"
#: Cuántos pesos oficiales traen las fichas guardadas y, además de las cifras, qué hechos
#: contradicen al anuncio, con su expediente; el periodo es la semana ISO.
CALIDAD_FICHAS: Final = "calidad_fichas"
#: Lo que encontró el último healthcheck: estado y avisos vivos, cada uno con su clave
#: sin cifra, la cifra y desde cuándo. Solo se guarda el último (:data:`ULTIMA`).
CHEQUEO: Final = "chequeo"
#: Bytes de la base y de sus tablas mayores; el periodo es el día.
TAMANO_BASE: Final = "tamano_base"
#: El modelo de cada tarea en el último correo de ``scheduler/jobs/modelos_ia.py``, o
#: ``None`` si ninguno aprobaba. Solo se guarda el último (:data:`ULTIMA`).
MODELOS_AVISADOS: Final = "modelos_avisados"

#: Edad máxima del último simulacro bueno: el mensual más dos semanas de margen.
SIMULACRO_MAX_DIAS: Final = 45

#: Desde cuándo hay simulacro: sin ninguno bueno, los días se cuentan desde aquí.
SIMULACRO_DESDE: Final = datetime(2026, 12, 26, tzinfo=UTC)

#: Periodo de un tipo que solo guarda su última marca (el vigía de turnos, el chequeo).
ULTIMA: Final = "ultima"

#: Su última ronda fallida, aparte: no pisa la fecha de la última buena.
ULTIMO_FALLO: Final = "ultimo_fallo"


@dataclass(frozen=True)
class Registro:
    periodo: str
    registrado_at: datetime
    ok: bool
    duracion_s: float | None
    # Any: JSONB con la forma que decide cada tipo de registro.
    datos: dict[str, Any]


_COLUMNAS = "periodo, registrado_at, ok, duracion_s, datos"


def _a_registro(fila: TupleRow | None) -> Registro | None:
    if fila is None:
        return None
    return Registro(
        periodo=str(fila[0]),
        registrado_at=fila[1],
        ok=bool(fila[2]),
        duracion_s=float(fila[3]) if fila[3] is not None else None,
        datos=fila[4],
    )


def registrar(
    tipo: str,
    periodo: str,
    *,
    ok: bool,
    duracion_s: float | None = None,
    datos: Mapping[str, object] | None = None,
) -> None:
    """:func:`registrar_en` con transacción propia."""
    with connect() as conn:
        registrar_en(conn, tipo, periodo, ok=ok, duracion_s=duracion_s, datos=datos)


def registrar_en(
    c: _PgConnAdapter,
    tipo: str,
    periodo: str,
    *,
    ok: bool,
    duracion_s: float | None = None,
    datos: Mapping[str, object] | None = None,
) -> None:
    """Guarda el resultado, reescribiendo el que hubiera de ese periodo."""
    c.execute(
        "INSERT INTO registros_mantenimiento "
        "(tipo, periodo, registrado_at, ok, duracion_s, datos) "
        "VALUES (%s, %s, %s, %s, %s, %s::jsonb) "
        "ON CONFLICT (tipo, periodo) DO UPDATE SET "
        "registrado_at = excluded.registrado_at, ok = excluded.ok, "
        "duracion_s = excluded.duracion_s, datos = excluded.datos",
        (tipo, periodo, datetime.now(UTC), ok, duracion_s, json.dumps(dict(datos or {}))),
    )


def leer(tipo: str, periodo: str) -> Registro | None:
    """El registro de ese periodo."""
    with connect_read() as conn:
        return _a_registro(
            conn.execute(
                f"SELECT {_COLUMNAS} FROM registros_mantenimiento WHERE tipo = %s AND periodo = %s",
                (tipo, periodo),
            ).fetchone()
        )


def todos(tipo: str, *, desde: str = "") -> list[Registro]:
    """Todos los de ``tipo``, por periodo; con ``desde``, a partir de ese."""
    with connect_read() as conn:
        filas = conn.execute(
            f"SELECT {_COLUMNAS} FROM registros_mantenimiento "
            "WHERE tipo = %s AND periodo >= %s ORDER BY periodo",
            (tipo, desde),
        ).fetchall()
    return [r for fila in filas if (r := _a_registro(fila)) is not None]


def olvidar(tipo: str) -> None:
    """Borra las marcas de ``tipo``: lo que se apaga a propósito no está parado."""
    with connect() as conn:
        conn.execute("DELETE FROM registros_mantenimiento WHERE tipo = %s", (tipo,))


def ultimo_en(
    c: _PgConnAdapter, tipo: str, *, solo_ok: bool = False, antes_de: str | None = None
) -> Registro | None:
    """El registro más reciente de ``tipo``; con ``antes_de``, de un periodo anterior."""
    filtro = " AND ok" if solo_ok else ""
    parametros: tuple[object, ...] = (tipo,)
    if antes_de is not None:
        filtro += " AND periodo < %s"
        parametros += (antes_de,)
    return _a_registro(
        c.execute(
            f"SELECT {_COLUMNAS} FROM registros_mantenimiento WHERE tipo = %s{filtro} "
            "ORDER BY registrado_at DESC LIMIT 1",
            parametros,
        ).fetchone()
    )


def ultimo(tipo: str, *, solo_ok: bool = False, antes_de: str | None = None) -> Registro | None:
    """:func:`ultimo_en` con conexión de lectura propia."""
    with connect_read() as conn:
        return ultimo_en(conn, tipo, solo_ok=solo_ok, antes_de=antes_de)
