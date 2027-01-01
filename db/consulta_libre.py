"""Ejecutor de SQL libre del MCP interno: un ``SELECT`` escrito por un LLM.

La frontera de seguridad **no** está en este módulo sino en el rol de Postgres
``tenderflow_mcp`` (``mcp_server/catalogo.py``): solo ``SELECT`` por tabla y
columna visibles, ``default_transaction_read_only = on``, ``statement_timeout``,
``NOBYPASSRLS`` y ``CONNECTION LIMIT 8``. Aquí no se intenta «validar» el SQL
(un parser casero sería una falsa garantía); solo se acota lo que vuelve y se
vetan unas pocas funciones (defensa en profundidad, no frontera):

* un único statement: el SQL se envuelve en ``SELECT * FROM (…) AS q LIMIT %s``
  y se ejecuta **con un parámetro enlazado**, lo que obliga a psycopg a usar el
  protocolo extendido, que rechaza varios comandos (``42601``). Sin parámetros
  usaría el protocolo simple y un ``SELECT 1) AS x; DROP …; SELECT (1`` se
  saldría del envoltorio. Por eso cada ``%`` del SQL del usuario se duplica;
* a lo sumo ``MAX_FILAS`` filas (se pide una de más para detectar truncado),
  leídas por lotes con un cursor de servidor que deja de pedir en cuanto la
  respuesta ya no cabe;
* celdas recortadas a ``MAX_CHARS_CELDA`` ya en el servidor, salvo las de tipos de
  tamaño fijo (:func:`envolver_con_recorte`, que también convierte en texto
  recortado un ``json``/``jsonb``/array desmedido) y respuesta serializada de
  como mucho ``MAX_CHARS_RESPUESTA`` caracteres (se quitan filas del final);
* ninguna llamada a las funciones vetadas (cerrojos de aviso, ``pg_notify``,
  ``set_config``, las que ejecutan SQL en texto…): ver :func:`normalizar_sql`.

El pool es propio y perezoso (la conexión es otro usuario, con otra URL) y no
reutiliza los pools de la aplicación. Los límites de tiempo los fija el rol; por
eso se retiran de las opciones de arranque los ``statement_timeout`` e
``idle_in_transaction_session_timeout`` que ``_pg_connect_kwargs`` añade para
los pools de la app: una opción de arranque gana al ``ALTER ROLE … SET`` y
pisaría los 15 s del rol con los 30 s de la aplicación.
"""

from __future__ import annotations

import json
import math
import re
import threading
import time
from collections.abc import Iterator, Mapping, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from datetime import time as hora
from decimal import Decimal
from types import MappingProxyType
from typing import TypeAlias, TypeGuard
from uuid import UUID

import psycopg
from psycopg.postgres import types as tipos_nativos
from psycopg_pool import ConnectionPool

from config.settings import mcp_database_url
from db.connection import EXTRA_FLOAT_DIGITS, _pg_connect_kwargs
from db.mcp_rol import SUFIJO_CLIENTES
from observability.logging import get_logger

log = get_logger(__name__)

__all__ = [
    "MAX_CHARS_CELDA",
    "MAX_CHARS_ESTRUCTURA",
    "MAX_CHARS_RESPUESTA",
    "MAX_CHARS_SQL",
    "MAX_FILAS",
    "OIDS_JSON",
    "OIDS_TAMANO_FIJO",
    "OID_BYTEA",
    "OID_NUMERIC",
    "PISTAS",
    "TOPE_SENTENCIA_POR_DEFECTO_MS",
    "ErrorConsulta",
    "JSONValue",
    "ResultadoConsulta",
    "cerrar_pool_mcp",
    "comprobar_pool_mcp",
    "ejecutar_select",
    "ejemplo_de",
    "envolver",
    "envolver_con_recorte",
    "es_estructurada",
    "explicar_select",
    "filas_aproximadas",
    "inspeccionar_tabla",
    "normalizar_sql",
    "pool_stats_mcp",
    "serializar_valor",
]

JSONValue: TypeAlias = bool | int | float | str | list["JSONValue"] | dict[str, "JSONValue"] | None

MAX_FILAS = 500
MAX_CHARS_CELDA = 1_000
#: Tope del mensaje de un error de Postgres.
MAX_CHARS_ERROR = 300
MAX_CHARS_SQL = 20_000
MAX_CHARS_RESPUESTA = 100_000

#: Tamaño máximo del pool. Dos instancias (la vieja y la nueva de un deploy) tienen
#: que caber en el ``CONNECTION LIMIT 8`` del rol y dejar hueco a lo que el pooler
#: tarde en soltar.
_POOL_MAX = 3
#: Segundos que se espera una conexión libre antes de rendirse, y que el pool insiste
#: en abrir una. De serie insiste 5 min con esperas que se doblan, y mientras tanto
#: ninguna consulta nueva lo adelanta.
_POOL_TIMEOUT = 10.0

PISTAS: Mapping[str, str] = MappingProxyType(
    {
        "42P01": "La tabla no existe o no es visible. Usa describir_esquema para ver las disponibles.",
        "42703": "La columna no existe. Usa describir_tabla para ver las columnas de la tabla.",
        "57014": (
            "La consulta superó el tiempo máximo. Acótala con WHERE/LIMIT, "
            "evita productos cartesianos y filtra primero por fechas o claves."
        ),
        "42501": (
            "Permiso denegado. Si es una tabla de clientes, usuarios o auditoría "
            "(de_cliente en describir_esquema), solo la lee consultar_sql_clientes. Si no, "
            "es una credencial, un secreto o un dato privado, que nadie ve: pide columnas concretas, "
            "SELECT * no funciona en tablas con columnas ocultas."
        ),
        "25006": "Solo se permiten consultas de lectura (SELECT / WITH … SELECT).",
        "42601": (
            "Error de sintaxis o varias sentencias. Envía una sola sentencia SELECT, "
            "sin punto y coma intermedios."
        ),
        "42883": (
            "Función u operador inexistente para esos tipos: round() exige ::numeric "
            "(round(x::numeric, 2)) y las fechas en text no admiten date_trunc sin convertir. "
            "Revisa el glosario (§2, §7, §8)."
        ),
        "22007": (
            "Formato de fecha o valor no válido (hay fechas en text con filas antiguas mal "
            "formadas). Compara texto ISO ('2026-01-01') o usa substr(col, 1, 7) en vez de ::date."
        ),
        "22008": (
            "Fecha o valor numérico fuera de rango (existen filas antiguas con años anómalos). "
            "Acota antes por texto ISO o usa las columnas *_ts cuando no sean NULL."
        ),
        "22P02": (
            "Sintaxis de entrada no válida para el tipo (p. ej. texto convertido a integer, "
            "numeric o uuid). Comprueba los tipos de columna con describir_tabla."
        ),
    }
)


class ErrorConsulta(Exception):
    """Error al ejecutar la consulta, con un mensaje apto para devolver al LLM."""

    def __init__(self, sqlstate: str | None, mensaje: str, pista: str | None = None) -> None:
        super().__init__(mensaje)
        self.sqlstate = sqlstate
        self.mensaje = mensaje
        self.pista = pista


@dataclass(frozen=True)
class ResultadoConsulta:
    columnas: list[str]
    filas: list[list[JSONValue]]
    n_filas: int
    truncado: bool
    duracion_ms: int

    def como_dict(self) -> dict[str, JSONValue]:
        columnas: list[JSONValue] = list(self.columnas)
        filas: list[JSONValue] = list(self.filas)
        return {
            "columnas": columnas,
            "filas": filas,
            "n_filas": self.n_filas,
            "truncado": self.truncado,
            "duracion_ms": self.duracion_ms,
        }


# ── Normalización y envoltorio ─────────────────────────────────────────────


#: Espacios para el léxico de Postgres (``space`` de ``scan.l``). Un espacio
#: Unicode (U+00A0) no lo es: Postgres lo lee como parte de un identificador.
_ESPACIOS = " \t\n\r\f\v"
_SALTOS = "\n\r"
_ESPACIOS_HORIZONTALES = " \t\f\v"


def _inicio_ident(c: str) -> bool:
    """``ident_start`` de Postgres: letra ASCII, ``_`` o cualquier carácter no ASCII."""
    return ("a" <= c <= "z") or ("A" <= c <= "Z") or c == "_" or ord(c) >= 0x80


def _es_ident(c: str) -> bool:
    """``ident_cont`` de Postgres: ``ident_start``, dígitos y ``$``."""
    return _inicio_ident(c) or ("0" <= c <= "9") or c == "$"


def _etiqueta_dolar(sql: str, i: int) -> str | None:
    """Devuelve ``$tag$`` si en ``sql[i]`` empieza una cadena entre dólares.

    La etiqueta sigue ``dolqdelim`` de Postgres: vacía o un ``ident_start``
    seguido de ``ident_start``/dígitos (sin ``$``).
    """
    n = len(sql)
    j = i + 1
    if j < n and _inicio_ident(sql[j]):
        j += 1
        while j < n and (_inicio_ident(sql[j]) or "0" <= sql[j] <= "9"):
            j += 1
    if j < n and sql[j] == "$":
        return sql[i : j + 1]
    return None


def _continua_literal(sql: str, j: int) -> int | None:
    """Si tras un literal cerrado en ``j`` viene su continuación, el índice de su ``'``.

    Postgres une ``'a'`` y ``'b'`` separados por espacios con **al menos un
    salto de línea** (y comentarios ``--``) en un único literal, en el mismo
    modo que el primero (``quotecontinue`` de ``scan.l``). Un ``/* */`` corta.
    """
    n = len(sql)
    salto = False
    while j < n:
        c = sql[j]
        if c in _SALTOS:
            salto = True
            j += 1
        elif c in _ESPACIOS_HORIZONTALES:
            j += 1
        elif sql.startswith("--", j):
            while j < n and sql[j] not in _SALTOS:
                j += 1
        else:
            break
    return j if salto and j < n and sql[j] == "'" else None


def _fin_literal(sql: str, i: int, escapes: bool) -> int | None:
    """Índice tras el literal ``'…'`` que abre ``sql[i]``; ``None`` si no se cierra.

    ``''`` es una comilla dentro del literal; con ``escapes`` (``E'…'``) la
    barra invertida escapa el carácter siguiente. Sigue en las continuaciones.
    """
    n = len(sql)
    j = i + 1
    while j < n:
        c = sql[j]
        if escapes and c == "\\":
            j += 2
        elif c == "'":
            if j + 1 < n and sql[j + 1] == "'":
                j += 2
                continue
            siguiente = _continua_literal(sql, j + 1)
            if siguiente is None:
                return j + 1
            j = siguiente + 1
        else:
            j += 1
    return None


@dataclass(frozen=True)
class _Lexico:
    """Lo que :func:`_analizar` sabe del SQL tras un recorrido."""

    #: ``False`` si un literal, identificador o comentario de bloque no se cierra
    #: (lo que viene detrás no se analizó; Postgres lo rechazará igualmente).
    completo: bool
    #: Índice donde empieza la cola ``; …`` final (``;``, espacios y comentarios).
    corte: int | None
    #: Identificadores en posición de código, en minúsculas (los ``"…"`` sin comillas).
    nombres: tuple[str, ...]
    #: Hay algún identificador ``U&"…"`` (con escapes Unicode que no se descifran).
    unicode: bool
    #: Hay un ``)`` sin su ``(``.
    cierra_de_mas: bool


def _analizar(sql: str) -> _Lexico:
    """Un recorrido lineal con los estados léxicos de Postgres (``scan.l``).

    Reconoce cadenas ``'…'`` (``E'…'`` con ``\\``, ``''`` doblada y la
    continuación en otra línea), identificadores ``"…"`` y ``U&"…"``, cadenas
    entre dólares ``$tag$…$tag$``, parámetros ``$1``, números, comentarios
    ``-- …`` (hasta ``\\n`` o ``\\r``) y ``/* … */`` anidados. Así distingue un
    ``;`` o un nombre de función en código de uno que vive en un literal o un
    comentario. Coste lineal y sin retroceso.
    """
    n = len(sql)
    i = 0
    corte: int | None = None
    nombres: list[str] = []
    unicode = False
    abiertos = 0
    cierra_de_mas = False

    def incompleto() -> _Lexico:
        return _Lexico(False, None, tuple(nombres), unicode, cierra_de_mas)

    while i < n:
        c = sql[i]
        if c in _ESPACIOS:
            i += 1
        elif c == ";":
            if corte is None:
                corte = i
            i += 1
        elif sql.startswith("--", i):
            while i < n and sql[i] not in _SALTOS:
                i += 1
        elif sql.startswith("/*", i):
            profundidad = 1
            i += 2
            while i < n and profundidad:
                if sql.startswith("/*", i):
                    profundidad += 1
                    i += 2
                elif sql.startswith("*/", i):
                    profundidad -= 1
                    i += 2
                else:
                    i += 1
            if profundidad:
                return incompleto()
        else:
            corte = None
            if c in "eE" and sql.startswith("'", i + 1):
                fin = _fin_literal(sql, i + 1, escapes=True)
            elif c in "uU" and sql.startswith("&'", i + 1):
                fin = _fin_literal(sql, i + 2, escapes=False)
            elif c == "'":
                fin = _fin_literal(sql, i, escapes=False)
            elif c == '"' or (c in "uU" and sql.startswith('&"', i + 1)):
                if c != '"':
                    unicode = True
                    i += 2
                partes: list[str] = []
                j = i + 1
                while True:
                    k = sql.find('"', j)
                    if k < 0:
                        return incompleto()
                    partes.append(sql[j:k])
                    if sql.startswith('"', k + 1):  # ``""`` es una comilla del nombre
                        partes.append('"')
                        j = k + 2
                        continue
                    break
                nombres.append("".join(partes).lower())
                fin = k + 1
            elif _inicio_ident(c):
                j = i + 1
                while j < n and _es_ident(sql[j]):
                    j += 1
                nombres.append(sql[i:j].lower())
                fin = j
            elif "0" <= c <= "9" or (c == "." and i + 1 < n and "0" <= sql[i + 1] <= "9"):
                # Número: dígitos, ``.`` y ``_``; lo que siga (``e5``, ``x1F``,
                # ``abc``) se analiza como identificador aparte, que es lo prudente.
                j = i + 1
                while j < n and (("0" <= sql[j] <= "9") or sql[j] in "._"):
                    j += 1
                fin = j
            elif c == "$" and (tag := _etiqueta_dolar(sql, i)):
                k = sql.find(tag, i + len(tag))
                if k < 0:
                    return incompleto()
                fin = k + len(tag)
            elif c == "$":
                j = i + 1
                while j < n and "0" <= sql[j] <= "9":  # parámetro ``$1``
                    j += 1
                fin = j
            else:
                abiertos += (c == "(") - (c == ")")
                cierra_de_mas = cierra_de_mas or abiertos < 0
                fin = i + 1
            if fin is None:
                return incompleto()
            i = fin
    return _Lexico(True, corte, tuple(nombres), unicode, cierra_de_mas)


# ── Funciones vetadas ──────────────────────────────────────────────────────
#
# El rol es la frontera, pero hay funciones de ``pg_catalog`` que ``PUBLIC``
# puede ejecutar y que en Supabase no se pueden retirar sin romper a otros
# roles: los cerrojos de aviso son compartidos entre roles (con
# ``pg_advisory_lock`` el SQL del LLM bloquearía la cadena de ``audit_log`` o
# las familias OAuth), ``pg_notify`` y las señales llegan a otros procesos,
# ``pg_logical_emit_message`` escribe WAL aun en solo lectura, y
# ``query_to_xml``, ``ts_stat``, ``ts_rewrite`` o ``dblink`` ejecutan SQL
# escrito en texto, que este veto no vería. ``net.*`` (la extensión ``pg_net``
# de Supabase, ejecutable por ``PUBLIC``) y ``http*`` (``pgsql-http``) hacen
# peticiones HTTP salientes: sacarían datos de la base a una URL cualquiera. Hoy
# el modo de solo lectura las frena (``net.http_get`` encola con un INSERT y
# falla con 25006, comprobado en producción el 2026-10-16), pero un cambio de
# versión podría no escribir antes de salir. Es defensa en profundidad (ADR-036):
# el motor del riesgo es la inyección de instrucciones desde el texto de los
# pliegos, que el LLM lee y podría obedecer.

_VETADAS = frozenset(
    {
        "query_to_xml",
        "query_to_xmlschema",
        "query_to_xml_and_xmlschema",
        "cursor_to_xml",
        "cursor_to_xmlschema",
        "pg_notify",
        "pg_terminate_backend",
        "pg_cancel_backend",
        "set_config",
        "ts_stat",
        "ts_rewrite",
        # Asignan un xid aunque la transacción sea de solo lectura: su commit
        # escribe WAL y consume identificadores de transacción.
        "pg_current_xact_id",
        "txid_current",
        "pg_drop_replication_slot",
        # Esquema de ``pg_net``: el nombre ``net`` de ``net.http_post(...)``.
        "net",
    }
)
_VETADAS_PREFIJO = (
    "pg_advisory_",
    "pg_try_advisory_",
    "dblink",
    # ``pg_logical_emit_message`` escribe WAL en una transacción de solo lectura
    # (gigabytes en 15 s llenarían el disco); ``pg_logical_slot_*`` y las de
    # ranuras de replicación retendrían WAL. Hoy las ranuras las frena
    # ``NOREPLICATION``; se vetan igual.
    "pg_logical_",
    "pg_create_",
    "pg_copy_",
    "pg_replication_",
    # ``pgsql-http`` (``http``, ``http_get``, ``http_post``…) y las funciones de
    # ``pg_net`` llamadas sin esquema si algún día entra en el ``search_path``.
    "http",
)
_PISTA_VETADA = (
    "En el MCP no se admiten cerrojos de aviso (pg_advisory_*), pg_notify, señales "
    "a otros procesos, set_config, las funciones que escriben WAL o asignan "
    "transacción (pg_logical_*, ranuras de replicación, pg_current_xact_id, "
    "txid_current) ni las que ejecutan SQL escrito en texto (query_to_xml, "
    "cursor_to_xml, ts_stat, ts_rewrite, dblink) ni las que hacen peticiones HTTP "
    "(net.*, http*). Escribe la consulta directamente "
    "con SELECT."
)
_VETADA_EN_TEXTO = re.compile(
    "|".join([re.escape(v) for v in sorted(_VETADAS)] + [re.escape(p) for p in _VETADAS_PREFIJO]),
    re.IGNORECASE,
)


def _vetada(nombre: str) -> bool:
    return nombre in _VETADAS or nombre.startswith(_VETADAS_PREFIJO)


def _rechazar_vetadas(sql: str, lexico: _Lexico) -> None:
    """``ErrorConsulta`` si el SQL nombra en código una función vetada.

    Se compara el identificador (sin comillas y en minúsculas) haya o no un
    ``(`` detrás: entre el nombre y el paréntesis cabe un comentario. Si el
    recorrido no terminó (literal sin cerrar), se mira el texto entero: Postgres
    rechazará la sentencia, pero por si el léxico se quedara corto.
    """
    if lexico.unicode:
        raise ErrorConsulta(
            None,
            'Los identificadores U&"…" no se admiten en el MCP.',
            'Escribe el nombre tal cual, sin U&"…" ni escapes Unicode.',
        )
    for nombre in lexico.nombres:
        if _vetada(nombre):
            raise ErrorConsulta(
                None, f"La función {nombre} no está permitida en el MCP.", _PISTA_VETADA
            )
    if not lexico.completo and (hallada := _VETADA_EN_TEXTO.search(sql)):
        raise ErrorConsulta(
            None,
            f"La función {hallada.group(0).lower()} no está permitida en el MCP.",
            _PISTA_VETADA,
        )


def normalizar_sql(sql: str) -> str:
    """Quita espacios y la cola ``; …`` y veta funciones; rechaza lo vacío o largo.

    Las funciones vetadas (:data:`_VETADAS`) se rechazan aquí, antes de tocar la
    base, con ``ErrorConsulta(sqlstate=None)``. Un ``)`` sin su ``(`` se
    rechaza con el error de sintaxis de Postgres.
    """
    if len(sql) > 2 * MAX_CHARS_SQL:  # tope barato antes de recorrer el texto
        raise ErrorConsulta(
            None,
            f"La consulta tiene {len(sql)} caracteres; el máximo es {MAX_CHARS_SQL}.",
            "Simplifica la consulta o divídela en varias.",
        )
    limpio = sql.strip()
    lexico = _analizar(limpio)
    if lexico.corte is not None:
        limpio = limpio[: lexico.corte].rstrip()
    if not limpio:
        raise ErrorConsulta(None, "La consulta está vacía.", None)
    if len(limpio) > MAX_CHARS_SQL:
        raise ErrorConsulta(
            None,
            f"La consulta tiene {len(limpio)} caracteres; el máximo es {MAX_CHARS_SQL}.",
            "Simplifica la consulta o divídela en varias.",
        )
    _rechazar_vetadas(limpio, lexico)
    if lexico.cierra_de_mas:
        raise ErrorConsulta("42601", 'syntax error at or near ")"', PISTAS["42601"])
    return limpio


def envolver(sql: str, max_filas: int) -> str:
    """Envuelve ``sql`` para acotar las filas; el ``LIMIT`` va como parámetro ``%s``.

    Los saltos de línea evitan que un ``-- comentario`` final se coma el
    paréntesis de cierre. Los ``%`` del usuario se duplican porque la sentencia
    se ejecuta con parámetros (protocolo extendido); ``max_filas`` no se
    interpola: lo enlaza ``ejecutar_select`` como ``max_filas + 1``.
    """
    # No es el escapado de comodines LIKE de ``db/sql_fragments.py``: duplica
    # ``%`` para el formato de psycopg. ``split/join`` evita que el ratchet de
    # ``test_escape_like`` lo confunda con una segunda copia de ese escapado.
    literal = "%%".join(sql.split("%"))
    return f"SELECT * FROM (\n{literal}\n) AS q LIMIT %s"


#: Los únicos tipos que llegan sin recortar: un valor suyo ocupa siempre unos pocos
#: bytes. Uno que falte aquí llega como texto recortado, que es el lado seguro.
OIDS_TAMANO_FIJO = frozenset(
    tipos_nativos[tipo].oid
    for tipo in (
        *("bool", "int2", "int4", "int8", "oid", "float4", "float8", "uuid", "inet", "cidr"),
        *("date", "time", "timetz", "timestamp", "timestamptz", "interval"),
    )
)
#: OID de ``numeric``: no tiene un tamaño fijo, así que viaja como texto recortado y
#: :func:`_numero` lo vuelve a leer como número.
OID_NUMERIC = 1700
#: OID de ``bytea``: ``serializar_valor`` lo descarta (``None``), así que ni se transfiere.
OID_BYTEA = 17
#: OIDs de ``json`` y ``jsonb``: junto con los arrays nativos, las celdas con estructura.
OIDS_JSON = frozenset({114, 3802})
#: Una celda con estructura más larga que esto no cabría ni sola en la respuesta:
#: llega del servidor ya convertida en texto recortado.
MAX_CHARS_ESTRUCTURA = MAX_CHARS_RESPUESTA
#: Una celda con estructura que el servidor ya recortó (texto con la marca de :func:`_recortar`).
_YA_RECORTADA = re.compile(rf"(?s).{{{MAX_CHARS_CELDA}}}…\[\+\d+\]")


#: OIDs de arrays de tipos propios (enums, compuestos) descubiertos en ``pg_type``
#: al abrir la conexión del pool, para que también se recorten en Postgres.
_oids_arrays_propios: frozenset[int] = frozenset()


def es_estructurada(oid: int) -> bool:
    """``json``/``jsonb`` o un array de Postgres (nativo o de un tipo propio)."""
    if oid in OIDS_JSON or oid in _oids_arrays_propios:
        return True
    info = tipos_nativos.get(oid)
    return info is not None and info.array_oid == oid


def _recorte_sql(columna: str) -> str:
    """La celda de ``columna`` ya recortada en el servidor, con la marca de :func:`_recortar`."""
    texto = f"{columna}::text"
    tope = MAX_CHARS_CELDA
    return (
        f"CASE WHEN length({texto}) > {tope} "
        f"THEN left({texto}, {tope}) || '…[+' || (length({texto}) - {tope}) || ']' "
        f"ELSE {texto} END"
    )


def _recorte_estructura_sql(columna: str) -> str:
    """La celda de ``columna`` como ``jsonb``, o como texto recortado si es desmedida."""
    texto = f"{columna}::text"
    tope = MAX_CHARS_CELDA
    return (
        f"CASE WHEN length({texto}) > {MAX_CHARS_ESTRUCTURA} "
        f"THEN to_jsonb(left({texto}, {tope}) || '…[+' || (length({texto}) - {tope}) || ']') "
        f"ELSE to_jsonb({columna}) END"
    )


def envolver_con_recorte(sql: str, tipos: Sequence[int]) -> tuple[str, frozenset[int]]:
    """Como :func:`envolver`, pero lo que no es de tamaño fijo llega ya recortado.

    El recorte a :data:`MAX_CHARS_CELDA` lo hace el servidor, antes de transferir la
    celda. Solo :data:`OIDS_TAMANO_FIJO` pasa tal cual. Las celdas con estructura
    (:func:`es_estructurada`) llegan como ``jsonb``; si pasan de
    :data:`MAX_CHARS_ESTRUCTURA`, como texto recortado. Los ``bytea``, que
    ``serializar_valor`` descarta, como ``NULL`` sin transferirse. Todo lo demás
    (texto, ``numeric``, ``record``, la fila de una tabla, ``tsvector``, un tipo que
    este módulo no conoce…) llega como texto recortado. ``tipos`` son los OID de
    las columnas del resultado (``cursor.description``); las columnas se
    renombran por posición (``q(c0, c1, …)``) para que nombres repetidos o raros
    no estorben. Devuelve la sentencia y las posiciones de las columnas que llegan
    como texto ya recortado.
    """
    estructuradas = frozenset(i for i, oid in enumerate(tipos) if es_estructurada(oid))
    binarias = frozenset(i for i, oid in enumerate(tipos) if oid == OID_BYTEA)
    recortadas = (
        frozenset(i for i, oid in enumerate(tipos) if oid not in OIDS_TAMANO_FIJO)
        - estructuradas
        - binarias
    )
    if not recortadas and not estructuradas and not binarias:
        return envolver(sql, 0), recortadas

    def columna(i: int) -> str:
        if i in binarias:
            return "NULL"
        if i in recortadas:
            return _recorte_sql(f"q.c{i}")
        if i in estructuradas:
            return _recorte_estructura_sql(f"q.c{i}")
        return f"q.c{i}"

    literal = "%%".join(sql.split("%"))
    alias = ", ".join(f"c{i}" for i in range(len(tipos)))
    columnas = ", ".join(columna(i) for i in range(len(tipos)))
    return f"SELECT {columnas} FROM (\n{literal}\n) AS q({alias}) LIMIT %s", recortadas


# ── Serialización ──────────────────────────────────────────────────────────


def _recortar(texto: str, maximo: int = MAX_CHARS_CELDA) -> str:
    if len(texto) <= maximo:
        return texto
    return f"{texto[:maximo]}…[+{len(texto) - maximo}]"


def _iso_intervalo(td: timedelta) -> str:
    signo = "-" if td < timedelta(0) else ""
    td = abs(td)
    horas, resto = divmod(td.seconds, 3600)
    minutos, segundos = divmod(resto, 60)
    partes_fecha = f"{td.days}D" if td.days else ""
    partes_hora = ""
    if horas:
        partes_hora += f"{horas}H"
    if minutos:
        partes_hora += f"{minutos}M"
    if segundos or td.microseconds:
        frac = f"{td.microseconds:06d}".rstrip("0")
        partes_hora += f"{segundos}.{frac}S" if frac else f"{segundos}S"
    if not partes_fecha and not partes_hora:
        partes_hora = "0S"
    return f"{signo}P{partes_fecha}" + (f"T{partes_hora}" if partes_hora else "")


def serializar_valor(v: object) -> JSONValue:
    """Convierte un valor devuelto por psycopg en JSON sin tumbar la tool.

    ``NaN``/``Infinity`` y los binarios (``bytea``) pasan a ``None``; fechas,
    ``uuid``, un ``numeric`` que no cabe en ``float`` y el resto de tipos sin
    representación JSON caen a texto.
    """
    if v is None or isinstance(v, bool):
        return v
    if isinstance(v, int):
        return v
    if isinstance(v, float):
        return v if math.isfinite(v) else None
    if isinstance(v, Decimal):
        if not v.is_finite():
            return None
        convertido = float(v)
        # Un ``numeric`` finito pero fuera del rango de ``float`` (``1e400``) da
        # ``inf``, que ``json.dumps`` escribiría como ``Infinity`` (JSON no válido):
        # se devuelve su texto.
        return convertido if math.isfinite(convertido) else _recortar(str(v))
    if isinstance(v, str):
        return _recortar(v)
    if isinstance(v, bytes | bytearray | memoryview):
        return None
    if isinstance(v, datetime | date | hora):
        return v.isoformat()
    if isinstance(v, timedelta):
        return _iso_intervalo(v)
    if isinstance(v, UUID):
        return str(v)
    if isinstance(v, list | tuple):
        return [serializar_valor(x) for x in v]
    if isinstance(v, dict):
        return {_recortar(str(k)): serializar_valor(x) for k, x in v.items()}
    return _recortar(str(v))


def _numero(texto: str) -> JSONValue:
    """El ``numeric`` que :func:`envolver_con_recorte` pidió como texto, serializado como número.

    A uno recortado le quedan :data:`MAX_CHARS_CELDA` cifras, más de las que distingue un
    ``float``. Si no cabe en ``float`` se devuelve el texto con su marca ``…[+N]``.
    """
    valor = serializar_valor(Decimal(texto.partition("…")[0]))
    return texto if isinstance(valor, str) else valor


def _acotar_respuesta(
    columnas: list[str], filas: list[list[JSONValue]], truncado: bool, duracion_ms: int
) -> ResultadoConsulta:
    """Quita filas del final hasta que la respuesta serializada cabe en el tope."""

    def construir(n: int, trunc: bool) -> ResultadoConsulta:
        return ResultadoConsulta(columnas, filas[:n], n, trunc, duracion_ms)

    n = len(filas)
    base = len(json.dumps(construir(0, True).como_dict()))
    if base > MAX_CHARS_RESPUESTA:
        # Sólo ocurriría con cientos de columnas de nombre enorme: sin filas no
        # hay nada que quitar, así que se devuelve lo que hay.
        return construir(0, True)
    acumulado = base
    cabe = 0
    for fila in filas:
        acumulado += len(json.dumps(fila)) + 2  # separador ", "
        if acumulado > MAX_CHARS_RESPUESTA:
            break
        cabe += 1
    if cabe < n:
        n, truncado = cabe, True
    # Verificación final con la medida real (los cálculos de arriba son una
    # cota; si se quedara corta se sigue quitando).
    while n > 0 and len(json.dumps(construir(n, truncado).como_dict())) > MAX_CHARS_RESPUESTA:
        n -= 1
        truncado = True
    return construir(n, truncado)


# ── Pool ───────────────────────────────────────────────────────────────────

_pool: ConnectionPool | None = None
_pool_url = ""
_pool_lock = threading.Lock()

_TIMEOUTS_DE_LA_APP = re.compile(
    r"-c\s*(?:statement_timeout|idle_in_transaction_session_timeout)=\S+\s*"
)


def _conn_kwargs(url: str) -> dict[str, object]:
    kwargs: dict[str, object] = dict(_pg_connect_kwargs(url, read_only=True))
    opciones = kwargs.get("options")
    if isinstance(opciones, str):
        sin_timeouts = _TIMEOUTS_DE_LA_APP.sub("", opciones).strip()
        if sin_timeouts:
            kwargs["options"] = sin_timeouts
        else:
            kwargs.pop("options")
    return kwargs


#: Atributo en cada conexión del pool con el ``statement_timeout`` (ms) del rol,
#: leído una vez al abrirla para evitar una consulta a ``pg_settings`` por query.
_ATRIBUTO_TIMEOUT_MS = "_outvey_mcp_timeout_ms"


def _reiniciar_sesion(conn: psycopg.Connection[tuple[object, ...]]) -> None:
    """Deja la conexión como recién abierta antes de devolverla al pool, en 1 viaje.

    ``default_transaction_read_only``, ``statement_timeout``,
    ``idle_in_transaction_session_timeout`` y ``work_mem`` son modificables por
    el usuario de la sesión: ``SELECT set_config('statement_timeout', '0', false)``
    es un SELECT legal y sin reinicio el cambio persistiría para el siguiente
    que use la conexión. ``RESET ALL`` devuelve cada parámetro a su valor de
    arranque (el ``ALTER ROLE … SET`` del rol más las opciones de conexión) y los
    bloqueos de aviso de sesión se sueltan aparte. No se usa ``DISCARD ALL``:
    borraría los statements preparados que psycopg cree tener. Si esto falla,
    el pool descarta la conexión.

    ``RESET ALL`` también devuelve ``extra_float_digits`` al valor por defecto,
    que en Supabase es ``0``: se vuelve a subir en la misma sentencia (protocolo
    simple sin parámetros → un único round-trip).
    """
    digitos = int(EXTRA_FLOAT_DIGITS)
    conn.execute(
        "RESET ALL; "
        f"SELECT pg_advisory_unlock_all(), set_config('extra_float_digits', '{digitos}', false)"
    )


def _configure_conexion(conn: psycopg.Connection[tuple[object, ...]]) -> None:
    """Configura una conexión nueva del pool en 1 viaje: precisión, timeout y OIDs de arrays propios.

    La precisión es ``extra_float_digits``: Supabase fija ``0`` en su
    configuración y, con ``0``, los ``real`` llegan con 6 cifras significativas
    (11 782 155 como 11 782 200). Se fija aquí y tras cada ``RESET ALL``
    (:func:`_reiniciar_sesion`) para no depender de que el rol tenga su
    ``ALTER ROLE … SET`` ni de que el pooler deje pasar los ``options`` de
    arranque. El SQL del LLM no puede deshacerlo para la siguiente consulta:
    ``set_config`` está vetado y el reinicio lo restaura. El pool es
    *autocommit*: el ajuste de sesión no espera commit.
    """
    global _oids_arrays_propios
    fila = conn.execute(
        "SELECT set_config('extra_float_digits', %s, false), "
        "(SELECT setting::bigint FROM pg_catalog.pg_settings WHERE name = 'statement_timeout'), "
        "COALESCE(("
        "  SELECT array_agg(oid::bigint) FROM pg_catalog.pg_type "
        "  WHERE typelem <> 0 AND typlen = -1 AND typcategory = 'A' "
        "    AND typnamespace <> 'pg_catalog'::regnamespace"
        "), ARRAY[]::bigint[])",
        (EXTRA_FLOAT_DIGITS,),
    ).fetchone()
    tope_ms = int(str(fila[1])) if fila is not None and fila[1] is not None else 0
    if fila is not None and isinstance(fila[2], list):
        _oids_arrays_propios = frozenset(int(x) for x in fila[2])
    try:
        setattr(conn, _ATRIBUTO_TIMEOUT_MS, tope_ms)
    except (AttributeError, TypeError):
        pass


def _get_pool(url: str) -> ConnectionPool:
    """Pool perezoso por ``MCP_DATABASE_URL``; si la URL cambia se reconstruye."""
    global _pool, _pool_url
    with _pool_lock:
        if _pool is not None and _pool_url == url:
            return _pool
        if _pool is not None:
            _pool.close()
            _pool = None
        try:
            _pool = ConnectionPool(
                conninfo=url,
                min_size=min(1, _POOL_MAX),
                max_size=_POOL_MAX,
                kwargs=_conn_kwargs(url),
                configure=_configure_conexion,
                reset=_reiniciar_sesion,
                timeout=_POOL_TIMEOUT,
                reconnect_timeout=_POOL_TIMEOUT,
                check=ConnectionPool.check_connection,
                open=True,
                name="outvey-mcp",
            )
        except Exception as exc:
            from observability.logging import redact_dsn

            raise ErrorConsulta(
                None, f"No se pudo abrir el pool del MCP: {redact_dsn(str(exc))}", None
            ) from None
        _pool_url = url
        return _pool


def cerrar_pool_mcp() -> None:
    """Cierra el pool del MCP si está abierto (tests y apagado del servidor)."""
    global _pool, _pool_url
    with _pool_lock:
        pool, _pool, _pool_url = _pool, None, ""
    if pool is not None:
        pool.close()


def pool_stats_mcp() -> dict[str, int] | None:
    """Estadísticas del pool del rol ``tenderflow_mcp`` si está abierto, o ``None``."""
    pool = _pool
    if pool is None:
        return None
    try:
        return dict(pool.get_stats())
    except Exception:
        log.debug("mcp_pool_stats_unavailable", exc_info=True)
        return None


def comprobar_pool_mcp() -> bool:
    """Sonda rápida de conectividad del rol ``tenderflow_mcp`` (para ``/readyz``)."""
    url = mcp_database_url()
    if not url:
        return False
    try:
        pool = _get_pool(url)
        with pool.connection(timeout=3.0) as conn:
            conn.execute("SELECT 1").fetchone()
        return True
    except Exception:
        log.warning("mcp_pool_readiness_failed", exc_info=True)
        return False


# ── Ejecución ──────────────────────────────────────────────────────────────


def _traducir(exc: psycopg.Error) -> ErrorConsulta:
    sqlstate = exc.sqlstate
    primario = exc.diag.message_primary or str(exc)
    primera_linea = primario.strip().splitlines()[0] if primario.strip() else type(exc).__name__
    return ErrorConsulta(
        sqlstate,
        _recortar(primera_linea, MAX_CHARS_ERROR),
        PISTAS.get(sqlstate) if sqlstate else None,
    )


#: Filas por ``FETCH`` del cursor de servidor de :func:`ejecutar_select`.
_FILAS_POR_LOTE = 50

_SQL_STATEMENT_TIMEOUT = (
    "SELECT setting::bigint FROM pg_catalog.pg_settings WHERE name = 'statement_timeout'"
)
#: Techo (ms) que se impone si el rol llega sin ``statement_timeout`` (0 = sin límite):
#: el mismo que el ``ALTER ROLE`` de ``scripts/setup_pg_role_mcp.sql``.
TOPE_SENTENCIA_POR_DEFECTO_MS = 15_000


def _error_de_tiempo() -> ErrorConsulta:
    return ErrorConsulta("57014", "canceling statement due to statement timeout", PISTAS["57014"])


def _ya_recortada(
    v: object, i: int, recortadas: frozenset[int], estructuradas: frozenset[int]
) -> TypeGuard[str]:
    """¿La celda ``i`` ya viene recortada del servidor? Recortarla otra vez falsearía la marca."""
    if not isinstance(v, str):
        return False
    return i in recortadas or (i in estructuradas and _YA_RECORTADA.fullmatch(v) is not None)


def _asegurar_timeout(conn: psycopg.Connection[tuple[object, ...]]) -> int:
    """Devuelve el ``statement_timeout`` (ms) efectivo e impone el techo por defecto si llegó a 0."""
    cacheado = getattr(conn, _ATRIBUTO_TIMEOUT_MS, None)
    if isinstance(cacheado, int):
        tope_ms = cacheado
    else:
        fila_tope = conn.execute(_SQL_STATEMENT_TIMEOUT).fetchone()
        tope_ms = int(str(fila_tope[0])) if fila_tope is not None else 0
    if tope_ms <= 0:
        # El `ALTER ROLE … SET statement_timeout` se perdió (o el pooler ignora
        # las opciones de la sesión): sin esto `pg_sleep(1e6)` o un producto
        # cartesiano no tendrían corte. Falla cerrado, con el techo documentado.
        log.warning(
            "consulta_libre_sin_statement_timeout", impuesto_ms=TOPE_SENTENCIA_POR_DEFECTO_MS
        )
        tope_ms = TOPE_SENTENCIA_POR_DEFECTO_MS
        conn.execute("SELECT set_config('statement_timeout', %s, true)", (f"{tope_ms}ms",))
    return tope_ms


def _leer_por_lotes(
    conn: psycopg.Connection[tuple[object, ...]], sql: str, max_filas: int
) -> tuple[list[str], list[list[JSONValue]]]:
    """Lee el resultado con un cursor de servidor, lote a lote, y para en cuanto sobra.

    ``fetchall`` traería hasta ``max_filas + 1`` filas enteras a memoria antes de
    recortar (``documentos.texto`` es el texto completo de un PDF). Aquí cada
    lote se serializa (celdas ya recortadas) y se deja de pedir en cuanto hay
    ``max_filas + 1`` filas o la respuesta ya pasa de ``MAX_CHARS_RESPUESTA``:
    :func:`_acotar_respuesta` quitará filas y marcará ``truncado`` igual que antes.
    Antes, una sonda con ``LIMIT 0`` da los nombres y tipos de las columnas, y
    las de texto se piden ya recortadas (:func:`envolver_con_recorte`).

    Con cursor, ``statement_timeout`` vale por sentencia (el ``DECLARE`` y cada
    ``FETCH``); para que el tope del rol siga siendo de la consulta entera, antes
    de cada ``FETCH`` se le deja como ``statement_timeout`` local lo que queda.
    """
    inicio = time.monotonic()
    tope_ms = _asegurar_timeout(conn)
    # Con parámetro enlazado, como la consulta real: protocolo extendido, una sola sentencia.
    descripcion = conn.execute(envolver(sql, 0), (0,)).description or []
    columnas = [str(d.name) for d in descripcion]
    tipos = [d.type_code for d in descripcion]
    envuelta, recortadas = envolver_con_recorte(sql, tipos)
    estructuradas = frozenset(i for i, oid in enumerate(tipos) if es_estructurada(oid))
    ultimo_techo_ms = tope_ms
    with conn.cursor(name="mcp_consulta") as cur:
        cur.execute(envuelta, (max_filas + 1,))
        filas: list[list[JSONValue]] = []
        tamano = 0
        while len(filas) <= max_filas and tamano <= MAX_CHARS_RESPUESTA:
            if tope_ms > 0:
                queda_ms = tope_ms - int((time.monotonic() - inicio) * 1000)
                if queda_ms <= 0:
                    raise _error_de_tiempo()
                # Si apenas pasó tiempo desde el techo activo (< 50 ms), ahorra un viaje
                # en el primer FETCH; en lotes siguientes o tras un DECLARE lento sí recorta.
                if queda_ms < ultimo_techo_ms - 50:
                    conn.execute(
                        "SELECT set_config('statement_timeout', %s, true)", (f"{queda_ms}ms",)
                    )
                    ultimo_techo_ms = queda_ms
            lote = cur.fetchmany(min(_FILAS_POR_LOTE, max_filas + 1 - len(filas)))
            if not lote:
                break
            for cruda in lote:
                # Las recortadas ya traen la marca `…[+N]`: recortarlas otra vez la falsearía.
                fila = [
                    _numero(v)
                    if tipos[i] == OID_NUMERIC and isinstance(v, str)
                    else v
                    if _ya_recortada(v, i, recortadas, estructuradas)
                    else serializar_valor(v)
                    for i, v in enumerate(cruda)
                ]
                filas.append(fila)
                tamano += len(json.dumps(fila)) + 2
    return columnas, filas


@contextmanager
def _transaccion(
    conn: psycopg.Connection[tuple[object, ...]], *, clientes: bool = False
) -> Iterator[None]:
    """Transacción de solo lectura que siempre se deshace.

    Con ``clientes`` asume ``<rol>_clientes`` (``db/mcp_rol.py``) solo dentro de ella:
    el ``ROLLBACK`` devuelve el rol de mercado, también si la consulta falla.
    """
    # Un solo viaje para abrir la transacción en solo lectura (en vez de BEGIN + SET TRANSACTION).
    conn.execute("BEGIN READ ONLY")
    try:
        if clientes:
            conn.execute("SELECT set_config('role', session_user || %s, true)", (SUFIJO_CLIENTES,))
        yield
    finally:
        try:
            conn.rollback()
        except psycopg.Error:
            log.debug("mcp_consulta_rollback_failed", exc_info=True)


def _ejecutar_en_conexion(
    conn: psycopg.Connection[tuple[object, ...]],
    limpio: str,
    max_filas: int,
    *,
    clientes: bool = False,
) -> ResultadoConsulta:
    inicio = time.perf_counter()
    with _transaccion(conn, clientes=clientes):
        columnas, filas = _leer_por_lotes(conn, limpio, max_filas)
    duracion_ms = int((time.perf_counter() - inicio) * 1000)
    truncado = len(filas) > max_filas
    return _acotar_respuesta(columnas, filas[:max_filas], truncado, duracion_ms)


def ejecutar_select(
    sql: str, *, max_filas: int = MAX_FILAS, clientes: bool = False
) -> ResultadoConsulta:
    """Ejecuta ``sql`` con el rol MCP y devuelve filas serializadas y acotadas.

    El rol solo lee el mercado; con ``clientes`` lee también los datos de cliente.

    En una transacción de solo lectura (el pool es *autocommit*; al devolver la
    conexión, :func:`_reiniciar_sesion` hace ``RESET ALL`` igual) y con un cursor
    de servidor leído por lotes (:func:`_leer_por_lotes`).
    """
    url = mcp_database_url()
    if not url:
        raise ErrorConsulta(None, "MCP_DATABASE_URL no configurada", None)
    limpio = normalizar_sql(sql)
    pool = _get_pool(url)
    try:
        with pool.connection() as conn:
            return _ejecutar_en_conexion(conn, limpio, max_filas, clientes=clientes)
    except psycopg.Error as exc:
        raise _con_columnas_reales(_traducir(exc), limpio, clientes=clientes) from None


def explicar_select(sql: str, *, clientes: bool = False) -> ResultadoConsulta:
    """Devuelve el plan estimado ``EXPLAIN (FORMAT TEXT)`` de ``sql`` sin ejecutarla.

    Nunca usa ``ANALYZE`` (no ejecuta la consulta) y envuelve igual que
    :func:`ejecutar_select` con parámetro enlazado (protocolo extendido, una
    sola sentencia, transacción ``READ ONLY`` y rol ``tenderflow_mcp``).

    El plan se lee línea a línea y de cada una se guarda solo lo recortado. shortcut:
    se recorta aquí y no en el servidor, moverlo cuando un ``EXPLAIN`` se pueda envolver.
    """
    url = mcp_database_url()
    if not url:
        raise ErrorConsulta(None, "MCP_DATABASE_URL no configurada", None)
    limpio = normalizar_sql(sql)
    plan_sql = "EXPLAIN (FORMAT TEXT) " + envolver(limpio, MAX_FILAS)
    pool = _get_pool(url)
    inicio = time.perf_counter()
    filas: list[list[JSONValue]] = []
    try:
        with pool.connection() as conn, _transaccion(conn, clientes=clientes):
            _asegurar_timeout(conn)
            with conn.cursor() as cur:
                for (linea,) in cur.stream(plan_sql, (MAX_FILAS + 1,)):
                    if len(filas) <= MAX_FILAS:
                        filas.append([serializar_valor(linea)])
    except psycopg.Error as exc:
        raise _con_columnas_reales(_traducir(exc), limpio, clientes=clientes) from None
    duracion_ms = int((time.perf_counter() - inicio) * 1000)
    return _acotar_respuesta(["plan"], filas[:MAX_FILAS], len(filas) > MAX_FILAS, duracion_ms)


# ── Introspección ──────────────────────────────────────────────────────────
#
# Para ``describir_esquema`` / ``describir_tabla``. Tres reglas:
#
# * El nombre de la tabla **siempre** viaja como parámetro enlazado y se
#   resuelve en el servidor con ``to_regclass(quote_ident(%s))``: honra el
#   ``search_path`` de la conexión igual que lo haría el SQL del LLM (en
#   producción ``pg_catalog, public``; en los tests, el schema de cada test) y
#   un nombre hostil no es más que un nombre que no existe. ``current_schema()``
#   no sirve de ancla: con ``search_path = pg_catalog, public`` devuelve
#   ``pg_catalog``.
# * Solo se listan columnas con ``SELECT`` para el rol
#   (``has_column_privilege``): lo que el catálogo oculta, aquí ni aparece.
# * Quien llama (``mcp_server/tools/esquema.py``) valida el nombre contra el
#   catálogo antes de llegar aquí; estas funciones no son la frontera, el rol sí.

_IDENT_SEGURO = re.compile(r"^[a-z_][a-z0-9_]*$")

_SQL_COLUMNAS = """
SELECT a.attname::text,
       format_type(a.atttypid, a.atttypmod),
       NOT a.attnotnull
  FROM pg_catalog.pg_attribute a
 WHERE a.attrelid = to_regclass(quote_ident(%s))
   AND a.attnum > 0
   AND NOT a.attisdropped
   AND has_column_privilege(a.attrelid, a.attnum, 'SELECT')
 ORDER BY a.attnum
"""

_SQL_CLAVES_FORANEAS = """
SELECT o.attname::text, d.relname::text, r.attname::text
  FROM pg_catalog.pg_constraint c
 CROSS JOIN LATERAL unnest(c.conkey, c.confkey) WITH ORDINALITY AS k(origen, destino, orden)
  JOIN pg_catalog.pg_attribute o ON o.attrelid = c.conrelid AND o.attnum = k.origen
  JOIN pg_catalog.pg_attribute r ON r.attrelid = c.confrelid AND r.attnum = k.destino
  JOIN pg_catalog.pg_class d ON d.oid = c.confrelid
 WHERE c.contype = 'f'
   AND c.conrelid = to_regclass(quote_ident(%s))
 ORDER BY c.conname, k.orden
"""

_SQL_FILAS_APROXIMADAS = """
SELECT t.nombre,
       CASE WHEN c.relkind <> 'v' AND c.reltuples >= 0 THEN c.reltuples::bigint END
  FROM unnest(%s::text[]) AS t(nombre)
  LEFT JOIN pg_catalog.pg_class c ON c.oid = to_regclass(quote_ident(t.nombre))
"""

_SQL_COLUMNAS_POR_TABLA = """
SELECT t.nombre, string_agg(a.attname::text, ', ' ORDER BY a.attnum)
  FROM unnest(%s::text[]) AS t(nombre)
  JOIN pg_catalog.pg_class c ON c.oid = to_regclass(quote_ident(t.nombre))
  JOIN pg_catalog.pg_attribute a ON a.attrelid = c.oid
 WHERE c.relkind IN ('r', 'p', 'v', 'm')
   AND c.relnamespace <> 'pg_catalog'::regnamespace
   AND a.attnum > 0
   AND NOT a.attisdropped
   AND has_column_privilege(a.attrelid, a.attnum, 'SELECT')
 GROUP BY t.nombre
 ORDER BY t.nombre
"""

_SQL_INDICES = """
SELECT ic.relname::text AS nombre,
       am.amname::text AS metodo,
       ix.indisunique AS unico,
       ix.indisprimary AS primaria,
       COALESCE(
           array_agg(a.attname::text ORDER BY k.ord) FILTER (WHERE a.attname IS NOT NULL),
           ARRAY[]::text[]
       ) AS columnas,
       pg_catalog.pg_get_indexdef(ix.indexrelid) AS definicion
  FROM pg_catalog.pg_index ix
  JOIN pg_catalog.pg_class ic ON ic.oid = ix.indexrelid
  JOIN pg_catalog.pg_am am ON am.oid = ic.relam
  LEFT JOIN LATERAL unnest(ix.indkey) WITH ORDINALITY AS k(attnum, ord) ON k.attnum > 0
  LEFT JOIN pg_catalog.pg_attribute a
    ON a.attrelid = ix.indrelid AND a.attnum = k.attnum AND NOT a.attisdropped
 WHERE ix.indrelid = to_regclass(quote_ident(%s))
   AND ix.indisvalid
 GROUP BY ic.relname, am.amname, ix.indisunique, ix.indisprimary, ix.indexrelid
 ORDER BY ix.indisprimary DESC, ic.relname
"""


def _filtrar_indices(
    filas: Sequence[tuple[object, ...]],
    *,
    columnas_visibles: set[str],
    columnas_excluidas: Sequence[str] = (),
) -> list[dict[str, object]]:
    """Convierte filas de :data:`_SQL_INDICES` ocultando índices sobre columnas excluidas."""
    excluidas = tuple(columnas_excluidas)
    salida: list[dict[str, object]] = []
    for nombre, metodo, unico, primaria, cols_raw, definicion in filas:
        cols = [str(c) for c in (cols_raw if isinstance(cols_raw, list | tuple) else ())]
        if any(c not in columnas_visibles for c in cols):
            continue
        def_txt = str(definicion)
        if excluidas and any(re.search(rf"\b{re.escape(e)}\b", def_txt) for e in excluidas):
            continue
        salida.append(
            {
                "nombre": str(nombre),
                "metodo": str(metodo),
                "unico": bool(unico),
                "primaria": bool(primaria),
                "columnas": cols,
                "definicion": def_txt,
            }
        )
    return salida


def _leer(
    sql: str, params: Sequence[object], *, clientes: bool = False
) -> list[tuple[object, ...]]:
    """Ejecuta una consulta de catálogo con el rol MCP y devuelve las filas crudas."""
    url = mcp_database_url()
    if not url:
        raise ErrorConsulta(None, "MCP_DATABASE_URL no configurada", None)
    pool = _get_pool(url)
    try:
        with pool.connection() as conn, _transaccion(conn, clientes=clientes):
            return conn.execute(sql, params).fetchall()
    except psycopg.Error as exc:
        raise _traducir(exc) from None


def _con_columnas_reales(error: ErrorConsulta, sql: str, *, clientes: bool) -> ErrorConsulta:
    """A un ``42703`` le añade las columnas legibles de las tablas que nombra el SQL.

    Sin ellas, el LLM prueba otro nombre a ciegas o gasta una llamada más en
    ``describir_tabla``: era la mitad de los errores de ``consultar_sql``.
    """
    if error.sqlstate != "42703":
        return error
    try:
        nombradas = sorted(set(_analizar(sql).nombres))
        filas = _leer(_SQL_COLUMNAS_POR_TABLA, (nombradas,), clientes=clientes)
    except ErrorConsulta:
        return error  # el error original vale más que el de la ayuda
    if not filas:
        return error
    columnas = " ".join(f"{tabla}: {nombres}." for tabla, nombres in filas)
    return ErrorConsulta(
        error.sqlstate, error.mensaje, f"La columna no existe. Columnas reales → {columnas}"
    )


def filas_aproximadas(tablas: Sequence[str]) -> dict[str, int | None]:
    """Filas estimadas (``pg_class.reltuples``); ``None`` si no se saben.

    No se saben en una vista, en una tabla sin ``ANALYZE`` (``-1``) o ausente. Un
    ``0`` ahí diría que la tabla está vacía.
    """
    if not tablas:
        return {}
    filas = _leer(_SQL_FILAS_APROXIMADAS, (list(tablas),))
    return {str(n): None if v is None else int(str(v)) for n, v in filas}


def ejemplo_de(tabla: str, columnas: Sequence[str], *, n: int = 3) -> ResultadoConsulta:
    """``SELECT <columnas> FROM <tabla> LIMIT n`` con los identificadores validados.

    Solo admite identificadores ``[a-z_][a-z0-9_]*`` (los del catálogo y de las
    columnas reales del esquema), que se citan con comillas dobles: ningún
    carácter de usuario llega al SQL. ``n`` es un entero fijado por el código.
    """
    if not columnas or not all(_IDENT_SEGURO.fullmatch(i) for i in (tabla, *columnas)):
        raise ErrorConsulta(None, "Identificador no válido para el ejemplo.", None)
    lista = ", ".join(f'"{c}"' for c in columnas)
    sql = f'SELECT {lista} FROM "{tabla}" LIMIT {int(n)}'
    return ejecutar_select(sql, max_filas=int(n))


def inspeccionar_tabla(
    tabla: str,
    *,
    columnas_permitidas: Sequence[str] | None = None,
    columnas_excluidas: Sequence[str] = (),
    incluir_ejemplo: bool = True,
    n_ejemplo: int = 3,
    clientes: bool = False,
) -> tuple[
    list[dict[str, str | bool]],
    list[dict[str, str]],
    list[dict[str, object]],
    ResultadoConsulta | None,
]:
    """Columnas, claves foráneas, índices y (opcional) ejemplo en una sola conexión del pool MCP."""
    url = mcp_database_url()
    if not url:
        raise ErrorConsulta(None, "MCP_DATABASE_URL no configurada", None)
    pool = _get_pool(url)
    try:
        with pool.connection() as conn:
            with _transaccion(conn, clientes=clientes):
                columnas: list[dict[str, str | bool]] = [
                    {"nombre": str(n), "tipo": str(t), "nulo": bool(nulo)}
                    for n, t, nulo in conn.execute(_SQL_COLUMNAS, (tabla,)).fetchall()
                ]
                claves: list[dict[str, str]] = [
                    {"columna": str(c), "tabla_destino": str(d), "columna_destino": str(r)}
                    for c, d, r in conn.execute(_SQL_CLAVES_FORANEAS, (tabla,)).fetchall()
                ]
                indices_crudos = conn.execute(_SQL_INDICES, (tabla,)).fetchall()
            if columnas_permitidas is not None:
                permitidas = set(columnas_permitidas)
                columnas = [c for c in columnas if c["nombre"] in permitidas]
            nombres = [str(c["nombre"]) for c in columnas]
            indices = _filtrar_indices(
                indices_crudos,
                columnas_visibles=set(nombres),
                columnas_excluidas=columnas_excluidas,
            )
            ejemplo: ResultadoConsulta | None = None
            if incluir_ejemplo:
                if not nombres:
                    ejemplo = ResultadoConsulta(
                        columnas=[], filas=[], n_filas=0, truncado=False, duracion_ms=0
                    )
                else:
                    if not all(_IDENT_SEGURO.fullmatch(i) for i in (tabla, *nombres)):
                        raise ErrorConsulta(None, "Identificador no válido para el ejemplo.", None)
                    lista = ", ".join(f'"{c}"' for c in nombres)
                    sql = normalizar_sql(f'SELECT {lista} FROM "{tabla}" LIMIT {int(n_ejemplo)}')
                    ejemplo = _ejecutar_en_conexion(conn, sql, int(n_ejemplo), clientes=clientes)
            return columnas, claves, indices, ejemplo
    except psycopg.Error as exc:
        raise _traducir(exc) from None
