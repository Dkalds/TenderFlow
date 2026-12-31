"""Base helpers compartidos por todos los repositories."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import date, timedelta
from typing import TYPE_CHECKING, Any, NamedTuple, TypeVar, cast

if TYPE_CHECKING:
    from psycopg import Cursor

    from db.connection import _PgConnAdapter

#: La forma de una fila tipada (un ``TypedDict`` declarado junto a su SELECT).
RowT = TypeVar("RowT", bound=Mapping[str, object])

# Identificadores SQL que se pueden interpolar: los nombres de tabla y columna
# viajan concatenados (no admiten placeholder), así que se validan antes.
_SAFE_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")

_ALLOWED_TABLES = frozenset(
    {
        "licitaciones",
        "adjudicaciones",
        "ml_feedback",
        "webhooks",
        "api_keys",
        "audit_log",
        "users",
        "watchlist",
        "sessions",
        "webhook_deliveries",
        "idempotency_keys",
    }
)


class ColaDeCorreo(NamedTuple):
    """Lo que espera en una cola de correo, en recuentos."""

    pendientes: int
    #: De los pendientes, los que ya pasaron su plazo.
    atrasados: int
    #: Personas u organizaciones distintas; lo dice cada consulta.
    afectados: int
    #: El pendiente más antiguo, en texto ISO.
    desde: str | None


#: Con lo que empieza el ``resolved_by`` de una decisión que tomó una regla y no
#: una persona (``auto:<regla>``). Las colas de duplicados y de órganos lo usan
#: para no pisar nunca lo humano y dejar que un humano corrija lo automático.
PREFIJO_AUTO = "auto:"


def decision_automatica_sql(alias: str = "") -> str:
    """La decisión de la fila es de una regla (``resolved_by = 'auto:<regla>'``).

    Con ``left`` y no ``LIKE 'auto:%'``: un ``%`` literal rompe la consulta que
    lleve parámetros. ``coalesce`` para poder negarla sobre una fila sin decidir.
    """
    columna = f"{alias}.resolved_by" if alias else "resolved_by"
    return f"left(coalesce({columna}, ''), {len(PREFIJO_AUTO)}) = '{PREFIJO_AUTO}'"


def csv_values(value: str | None) -> list[str]:
    """Trocea un filtro multi-valor (``"Madrid,Cataluña"``) en sus valores.

    La barra de ámbito del frontend permite marcar varias CCAAs, estados o
    tecnologías y las manda unidas por comas (``web/src/lib/filters.ts``:
    ``ccaas.join(",")``). Vive aquí y no en un repository concreto porque es la
    misma codificación para los dos que la reciben —``aggregates`` (analytics) y
    ``licitaciones`` (el listado)—, y que ambos la lean igual es justo lo que
    evita que la tabla y los KPIs de al lado midan universos distintos.

    Un valor suelto devuelve una lista de uno, así que los llamadores que pasan
    un único valor no cambian de comportamiento.
    """
    return [item.strip() for item in (value or "").split(",") if item.strip()]


def ambito_agenda_sql(
    alias: str,
    *,
    tecnologias: Sequence[str] | None,
    ccaas: Sequence[str] | None,
) -> tuple[list[str], list[str]]:
    """Cláusulas de ámbito (tecnología, CCAA) de la agenda: ``(clauses, params)``.

    Tres consultas de la agenda —pursuits abiertos, tareas abiertas y
    señales— aplican el mismo ámbito sobre ``licitaciones`` (``alias``). Vive
    aquí para que las tres lo lean igual: si una explotara el CSV de
    tecnologías y otra comparara por igualdad, el mismo filtro daría universos
    distintos según el ``kind``.

    - ``tecnologias``: OR dentro de la lista, buscado en el CSV de la fila
      (:func:`db.sql_fragments.tecnologia_en_csv_sql`), nunca por igualdad.
    - ``ccaas``: OR dentro de la lista; con un solo valor se conserva la
      igualdad para no cambiar el plan de las consultas que ya existían.

    Listas vacías o ``None`` no añaden cláusula, y una lista que sólo trae
    blancos cuenta como vacía: los valores se recortan **aquí** y no sólo en
    :func:`csv_values`, porque un llamante que arme la lista a mano (un job,
    un test, otra ruta) no pasa por el parser del query string y un ``"  "``
    colado se convertiría en un filtro que no casa con nada — la agenda
    entera vacía, sin error.
    """
    from db.sql_fragments import tecnologia_en_csv_sql

    clauses: list[str] = []
    params: list[str] = []
    tecs = [t.strip() for t in (tecnologias or []) if t and t.strip()]
    if tecs:
        clauses.append(tecnologia_en_csv_sql(f"{alias}.tecnologia", n=len(tecs)))
        params.extend(tecs)
    regiones = [c.strip() for c in (ccaas or []) if c and c.strip()]
    if len(regiones) == 1:
        clauses.append(f"{alias}.ccaa = %s")
        params.extend(regiones)
    elif regiones:
        # Se interpolan marcadores, nunca valores: éstos van siempre por params.
        marcadores = ", ".join(["%s"] * len(regiones))
        clauses.append(f"{alias}.ccaa IN ({marcadores})")
        params.extend(regiones)
    return clauses, params


#: La guarda de ``fecha_desde``/``fecha_hasta``: ``fecha_publicacion`` es
#: texto ISO y se compara como texto, así que una fecha mal formada acotaría
#: cualquier cosa.
_FECHA_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _valores_filtro(value: str | Sequence[str] | None) -> list[str]:
    """Los valores de un filtro multi-valor, lleguen como CSV o como lista.

    El caso ``str`` va aparte a propósito: un ``str`` también es una
    ``Sequence[str]``, y sin él ``"Madrid"`` filtraría letra a letra.
    """
    if isinstance(value, str):
        return csv_values(value)
    return [v.strip() for v in value or () if v and v.strip()]


def ambito_busqueda_sql(
    alias: str,
    *,
    ccaa: str | Sequence[str] | None = None,
    tecnologia: str | Sequence[str] | None = None,
    fecha_desde: str | None = None,
    fecha_hasta: str | None = None,
    importe_min: float | None = None,
    importe_max: float | None = None,
    solo_abiertas: bool = False,
    cierre_desde: str | None = None,
    cierre_hasta: str | None = None,
    procedimiento: Sequence[str] | None = None,
    organo: Sequence[str] | None = None,
) -> tuple[list[str], list[object]]:
    """Cláusulas del ámbito de una búsqueda sobre ``licitaciones``: ``(clauses, params)``.

    Las comparten la fusión híbrida de ``/ask`` (sus **dos** listas, la FTS y la
    vectorial) y las listas de ``db.repositories.investigador``, para que acote
    igual la que responda. Con el filtro solo en la lista FTS, la fusión
    traía por el lado vectorial pliegos de cualquier tecnología o CCAA. Es
    también el ámbito de ``/search/semantic`` (``Ambito`` del Investigador):

    - ``ccaa``: OR dentro de la lista; con un solo valor, igualdad, como antes.
    - ``tecnologia``: el código en el CSV de la fila
      (:func:`db.sql_fragments.tecnologia_en_csv_sql`), nunca igualdad.
    - ``fecha_desde``/``fecha_hasta``: sobre ``fecha_publicacion``, y solo si
      son ``YYYY-MM-DD``; una mal formada se ignora.
    - ``importe_min``/``importe_max``: sobre el importe del núcleo
      (:func:`db.sql_fragments.columna_nucleo_sql`), la misma columna que
      filtra el listado. Una fila sin importe no pasa ninguno de los dos;
      una con 0 no pasa el máximo (:func:`db.sql_fragments.importe_hasta_sql`).
    - ``solo_abiertas``: el juicio de :func:`shared.estados.abierta_sql`.
    - ``cierre_desde``/``cierre_hasta``: sobre ``fecha_limite`` (fin del plazo
      de presentación), con la cota superior **exclusiva** del día siguiente:
      ``fecha_limite`` guarda la hora y ``'2026-09-20T14:00' <= '2026-09-20'``
      es falso. El mismo par de predicados que ``cierre_*`` del listado. Una
      fila sin plazo publicado no pasa ninguna de las dos.
    - ``procedimiento``: códigos CODICE comparados sin ceros a la izquierda
      (la fuente publica ``01`` y ``1``), como el filtro del listado.
    - ``organo``: OR entre nombres; cada uno casa si el órgano plegado
      contiene todas sus palabras (:func:`db.sql_fragments.palabras_de_organo`).

    Los seis últimos los pone el Investigador cuando la frase los dice («de
    más de 500K», «abiertas», «que cierran esta semana», «contratos
    menores», «del Ayuntamiento de Valencia»); el resto de llamantes no los pasa y su consulta no cambia en un
    carácter.

    ``ccaa`` y ``tecnologia`` aceptan una lista —el cuerpo JSON de ``/ask``— o
    el CSV de la barra de ámbito (:func:`csv_values`), y los valores en blanco
    no filtran: un ``""`` colado sería un filtro que no casa con nada, y la
    respuesta llegaría sin contexto y sin error. Las cláusulas salen en ese
    orden y los parámetros, en el de sus marcadores.
    """
    from db.sql_fragments import (
        columna_nucleo_sql,
        fecha_valida_sql,
        importe_hasta_sql,
        normaliza_codigo,
        palabras_de_organo,
        tecnologia_en_csv_sql,
    )
    from shared.estados import abierta_sql

    clauses: list[str] = []
    params: list[object] = []
    regiones = _valores_filtro(ccaa)
    if len(regiones) == 1:
        clauses.append(f"{alias}.ccaa = %s")
    elif regiones:
        # Se interpolan marcadores, nunca valores: éstos van siempre por params.
        marcadores = ", ".join(["%s"] * len(regiones))
        clauses.append(f"{alias}.ccaa IN ({marcadores})")
    params.extend(regiones)
    if tecnologias := _valores_filtro(tecnologia):
        clauses.append(tecnologia_en_csv_sql(f"{alias}.tecnologia", n=len(tecnologias)))
        params.extend(tecnologias)
    if fecha_desde and _FECHA_ISO_RE.match(fecha_desde):
        clauses.append(f"{alias}.fecha_publicacion >= %s")
        params.append(fecha_desde)
    if fecha_hasta and _FECHA_ISO_RE.match(fecha_hasta):
        clauses.append(f"{alias}.fecha_publicacion <= %s")
        params.append(fecha_hasta)
    importe = columna_nucleo_sql("importe", alias)
    if importe_min is not None:
        clauses.append(f"{importe} >= %s")
        params.append(float(importe_min))
    if importe_max is not None:
        clauses.append(importe_hasta_sql(importe))
        params.append(float(importe_max))
    if solo_abiertas:
        # Los estados cerrados van como literales —constantes de `shared`, no
        # entrada de usuario—, así que la cláusula no gasta marcadores.
        clauses.append(abierta_sql(f"{alias}.estado"))
    desde_ok = cierre_desde if cierre_desde and _FECHA_ISO_RE.match(cierre_desde) else None
    hasta_exclusivo = dia_siguiente(cierre_hasta) if cierre_hasta else None
    if desde_ok or hasta_exclusivo:
        limite = columna_nucleo_sql("fecha_limite", alias)
        clauses.append(fecha_valida_sql("fecha_limite", alias))
        if desde_ok:
            clauses.append(f"{limite} >= %s")
            params.append(desde_ok)
        if hasta_exclusivo:
            clauses.append(f"{limite} < %s")
            params.append(hasta_exclusivo)
    if codigos := sorted({normaliza_codigo(c) for c in procedimiento or () if c and c.strip()}):
        marcadores = ", ".join(["%s"] * len(codigos))
        # `NULLIF`+`COALESCE`: `ltrim('0','0')` deja '', que no es ningún código.
        clauses.append(
            f"COALESCE(NULLIF(ltrim(trim({alias}.procedimiento), '0'), ''), '0') IN ({marcadores})"
        )
        params.extend(codigos)
    if nombres := [n for n in organo or () if palabras_de_organo(n)]:
        clausula, valores = _organo_sql(alias, nombres)
        clauses.append(clausula)
        params.extend(valores)
    return clauses, params


def _organo_sql(alias: str, nombres: Sequence[str]) -> tuple[str, list[str]]:
    """``(cláusula, params)``: el órgano plegado contiene cada palabra de un nombre.

    Por palabras y no la frase entera porque quien escribe no copia el nombre
    de la fuente (:func:`db.sql_fragments.palabras_de_organo`). Cada ``LIKE``
    va sobre la expresión de ``idx_lic_organo_plegado_trgm``, así que lo
    resuelve el índice.
    """
    from db.sql_fragments import escape_like, fold_expr, palabras_de_organo

    plegado = fold_expr(f"{alias}.organo_contratacion")
    por_nombre: list[str] = []
    params: list[str] = []
    for nombre in nombres:
        palabras = []
        for variantes in palabras_de_organo(nombre):
            palabras.append("(" + " OR ".join([f"{plegado} LIKE %s"] * len(variantes)) + ")")
            params.extend(f"%{escape_like(v)}%" for v in variantes)
        por_nombre.append("(" + " AND ".join(palabras) + ")")
    return "(" + " OR ".join(por_nombre) + ")", params


def dia_siguiente(iso: str) -> str | None:
    """``YYYY-MM-DD`` + 1 día, o ``None`` si no es una fecha que exista.

    ``fecha_limite`` guarda el instante de cierre (``2026-08-28T14:00:00``), no
    el día: ``<= '2026-08-28'`` dejaría fuera lo que cierra ese mismo día. La
    cota exacta es «menor que el día siguiente», que sigue siendo sargable.
    """
    if not _FECHA_ISO_RE.match(iso):
        return None
    try:
        return (date.fromisoformat(iso) + timedelta(days=1)).isoformat()
    except ValueError:
        return None


def pg_vector_literal(vec: Sequence[float]) -> str:
    """Formato de texto que pgvector castea con ``::vector`` (``[0.1,0.2,...]``)."""
    return "[" + ",".join(repr(float(x)) for x in vec) + "]"


def rows_to_dicts(cursor: _PgConnAdapter | Cursor[tuple[object, ...]]) -> list[dict[str, Any]]:
    """Convierte todas las filas de un cursor en lista de dicts."""
    cols = [d[0] for d in cursor.description or ()]
    return [dict(zip(cols, row, strict=False)) for row in cursor.fetchall()]


def typed_rows(row_type: type[RowT], rows: list[dict[str, object]]) -> list[RowT]:
    """Las filas de :func:`rows_to_dicts` con la forma que declara su SELECT.

    Uso: ``typed_rows(PorEstadoRow, rows_to_dicts(cur))``. ``row_type`` es el
    ``TypedDict`` cuyas claves son los alias del SELECT y cuyos tipos son los
    que psycopg devuelve para esas columnas; desde ahí mypy comprueba cada
    acceso del servicio o la ruta que construye el DTO, en vez de dejar pasar
    cualquier ``row["columna"]`` como ``Any``.

    No valida en runtime: es una aserción de forma, y por eso vive en un solo
    sitio en vez de repartida en un ``cast`` por consulta. ``rows_to_dicts`` se
    sigue llamando en el módulo del repositorio, así que los tests que lo
    doblan y ``scripts/check_analytics_unbounded.py`` siguen viéndolo.
    """
    del row_type  # solo fija ``RowT``; la fila no cambia en runtime
    # cast: psycopg no tipa las filas; la correspondencia alias→clave la fija el
    # TypedDict declarado junto al SELECT y la comprueban sus tests de integración.
    return cast("list[RowT]", rows)


def vista_poblada(conn: _PgConnAdapter, vista: str) -> bool:
    """¿Se puede leer la vista materializada? No, si falta o está ``WITH NO DATA``.

    Sobre una vista sin poblar (la recién creada, o la del esquema de la suite,
    que sale de ``pg_dump --schema-only``) falla cualquier ``SELECT``.
    ``to_regclass`` devuelve ``NULL`` si no existe, en vez de lanzar.
    """
    fila = conn.execute(
        "SELECT relispopulated FROM pg_class WHERE oid = to_regclass(%s)", [vista]
    ).fetchone()
    return bool(fila and fila[0])


def refrescar_vista(conn: _PgConnAdapter, vista: str) -> int:
    """Refresca la vista materializada y devuelve cuántas filas quedaron.

    ``CONCURRENTLY`` salvo en el primer refresco: Postgres lo rechaza sobre una
    vista sin poblar, y ahí no hay lector al que el bloqueo haga esperar.
    """
    concurrente = "CONCURRENTLY " if vista_poblada(conn, vista) else ""
    conn.execute(f"REFRESH MATERIALIZED VIEW {concurrente}{vista}")
    fila = conn.execute(f"SELECT COUNT(*) FROM {vista}").fetchone()
    return int(fila[0]) if fila else 0


def count_where(conn: _PgConnAdapter, table: str, where: str, params: tuple[object, ...]) -> int:
    """SELECT COUNT(*) con cláusula WHERE opcional. Tabla whitelisted."""
    if table not in _ALLOWED_TABLES:
        raise ValueError(f"Tabla no permitida: {table!r}")
    sql = "SELECT COUNT(*) FROM " + table
    if where:
        sql += " WHERE " + where
    row = conn.execute(sql, params).fetchone()
    return int(row[0] if row else 0)


def _check_identifiers(table: str, col: str) -> None:
    if table not in _ALLOWED_TABLES:
        raise ValueError(f"Tabla no permitida: {table!r}")
    if not _SAFE_IDENTIFIER_RE.match(col):
        raise ValueError(f"Columna no permitida: {col!r}")


def _loose_scan_cte(table: str, col: str, *, seed: str) -> str:
    """CTE recursivo que salta de un valor distinto al siguiente por el btree.

    El *loose index scan* sustituye al ``SELECT DISTINCT``, que recorre el
    índice entero —1,64 M entradas para devolver 19 CCAA— y con el visibility
    map incompleto acaba bajando al heap de 972 MB: 39 s de media medidos en
    producción. Aquí cada paso pide "el primero mayor que el anterior", que el
    btree resuelve con un ``LIMIT 1``, así que el coste es una descensión por
    valor distinto y no por fila: 41,8 ms para ``ccaa``.

    ``seed`` decide el primer valor y con él qué cuenta como distinto, que es
    la única diferencia entre los dos consumidores (ver más abajo).
    """
    return (
        "WITH RECURSIVE saltos AS ("
        f"    {seed}"
        "  UNION ALL "
        f"    SELECT (SELECT l.{col} FROM {table} l "
        f"            WHERE l.{col} > saltos.v ORDER BY l.{col} LIMIT 1) "
        "     FROM saltos WHERE saltos.v IS NOT NULL"
        ")"
    )


def loose_distinct_strings(conn: _PgConnAdapter, table: str, col: str) -> list[str]:
    """Valores distintos no vacíos de ``col``, ordenados.

    Semilla ``col > ''``: es la forma sargable de "ni NULL ni cadena vacía"
    —el btree arranca en el primer valor útil en vez de filtrar fila a fila— y
    deja fuera la cadena vacía desde el principio, que es lo que quiere un
    selector de filtros. Asume colación determinista, igual que el ``DISTINCT``
    al que sustituye.
    """
    _check_identifiers(table, col)
    seed = f"(SELECT {col} AS v FROM {table} WHERE {col} > '' ORDER BY {col} LIMIT 1)"
    rows = conn.execute(
        _loose_scan_cte(table, col, seed=seed)
        + " SELECT v FROM saltos WHERE v IS NOT NULL AND v <> '' ORDER BY v"
    ).fetchall()
    return [str(r[0]) for r in rows]


def loose_distinct_count(conn: _PgConnAdapter, table: str, col: str) -> int:
    """Número de valores distintos de ``col``, equivalente a ``COUNT(DISTINCT col)``.

    Semilla ``MIN(col)`` y no ``col > ''`` como en
    :func:`loose_distinct_strings`: ``COUNT(DISTINCT)`` cuenta la cadena vacía
    como un valor más (solo ignora NULL), así que arrancar en el primer valor
    estrictamente mayor que ``''`` devolvería uno menos en cuanto el corpus
    tenga una fila con la columna vacía. ``MIN`` también resuelve por índice.
    """
    _check_identifiers(table, col)
    seed = f"(SELECT MIN({col}) AS v FROM {table})"
    row = conn.execute(
        _loose_scan_cte(table, col, seed=seed) + " SELECT COUNT(*) FROM saltos WHERE v IS NOT NULL"
    ).fetchone()
    return int(row[0] if row else 0)
