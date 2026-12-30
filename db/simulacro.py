"""SQL del simulacro de restauración (``scripts/simulacro_restauracion.py``) y del ensayo
de una migración (``scripts/ensayo_migracion.py``).

Las mismas consultas corren contra el origen (producción, por el pool de lectura)
y contra el destino (el Postgres efímero del runner, por :func:`conectar_destino`):
el simulacro compara las dos respuestas. Del origen solo se lee.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Collection, Iterable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass
from time import monotonic
from typing import TYPE_CHECKING, TypeAlias, TypeVar

import psycopg
from psycopg.rows import TupleRow

from db.database import connect_read
from db.mcp_rol import _ident

if TYPE_CHECKING:
    from db.connection import _PgConnAdapter

#: El adaptador del pool (origen) o una conexión psycopg (destino).
_Conexion: TypeAlias = "_PgConnAdapter | psycopg.Connection[TupleRow]"

T = TypeVar("T")

#: Un recuento exacto de la tabla más grande que se copia tarda segundos; el
#: límite evita que el simulacro se quede en producción si algo va mal.
_TIMEOUT_ORIGEN_MS = 120_000


@dataclass(frozen=True)
class Estructura:
    """Lo que hay que saber del origen antes de copiarlo."""

    tablas: tuple[str, ...]
    #: ``(tabla que referencia, tabla referenciada)``.
    claves_foraneas: tuple[tuple[str, str], ...]
    #: Extensiones instaladas en el propio esquema: la copia no las crea.
    extensiones: tuple[str, ...]
    #: Roles que nombran las políticas RLS: sin ellos no se restauran.
    roles: tuple[str, ...]


@dataclass(frozen=True)
class Foto:
    """Lo que se compara entre el origen y lo restaurado."""

    revision: str | None
    filas: Mapping[str, int]
    ultima_extraccion: str | None


def en_origen(fn: Callable[[_Conexion], T]) -> T:
    """Corre ``fn(conn)`` en producción con una conexión de solo lectura."""
    with connect_read(statement_timeout_ms=_TIMEOUT_ORIGEN_MS) as conn:
        return fn(conn)


@contextmanager
def conectar_destino(dsn: str) -> Iterator[psycopg.Connection[TupleRow]]:
    with psycopg.connect(dsn, autocommit=True, connect_timeout=10) as conn:
        yield conn


def _columna(c: _Conexion, consulta: str) -> tuple[str, ...]:
    return tuple(str(f[0]) for f in c.execute(consulta).fetchall())


def leer_estructura(c: _Conexion) -> Estructura:
    fks = c.execute(
        "SELECT DISTINCT a.relname, b.relname FROM pg_constraint k "
        "JOIN pg_class a ON a.oid = k.conrelid JOIN pg_class b ON b.oid = k.confrelid "
        "JOIN pg_namespace n ON n.oid = a.relnamespace "
        "WHERE k.contype = 'f' AND n.nspname = current_schema()"
    ).fetchall()
    return Estructura(
        tablas=_columna(
            c, "SELECT tablename FROM pg_tables WHERE schemaname = current_schema() ORDER BY 1"
        ),
        claves_foraneas=tuple((str(a), str(b)) for a, b in fks),
        extensiones=_columna(
            c,
            "SELECT e.extname FROM pg_extension e JOIN pg_namespace n ON n.oid = e.extnamespace "
            "WHERE n.nspname = 'public' ORDER BY 1",
        ),
        roles=_columna(
            c,
            "SELECT DISTINCT unnest(roles)::text FROM pg_policies "
            "WHERE schemaname = current_schema() ORDER BY 1",
        ),
    )


def fotografiar(c: _Conexion, tablas: Iterable[str]) -> Foto:
    """Recuento exacto de ``tablas``, revisión de Alembic y dato más reciente."""
    filas = {
        t: int(c.execute(f"SELECT COUNT(*) FROM {_ident(t)}").fetchall()[0][0]) for t in tablas
    }
    revision = c.execute("SELECT version_num FROM alembic_version").fetchone()
    ultima = c.execute("SELECT MAX(fecha_extraccion) FROM licitaciones").fetchone()
    return Foto(
        revision=str(revision[0]) if revision else None,
        filas=filas,
        ultima_extraccion=str(ultima[0]) if ultima and ultima[0] else None,
    )


def preparar_destino(c: _Conexion, estructura: Estructura) -> None:
    """Extensiones y roles sin login que la copia da por existentes."""
    for extension in estructura.extensiones:
        c.execute(f"CREATE EXTENSION IF NOT EXISTS {_ident(extension)} WITH SCHEMA public")
    existentes = set(_columna(c, "SELECT rolname FROM pg_roles"))
    for rol in estructura.roles:
        if rol != "public" and rol not in existentes:
            c.execute(f"CREATE ROLE {_ident(rol)} NOLOGIN")


def contar(c: _Conexion, consulta: str) -> int:
    """El número que devuelve una consulta de recuento (``COMPROBACION_PREVIA``)."""
    fila = c.execute(consulta).fetchone()
    return int(fila[0]) if fila else 0


#: Filas de más en cada tabla: con la segunda a nulos, una migración que exige un
#: valor donde el esquema permite que falte se ve aquí.
_FILAS_SINTETICAS = 4
#: Expresión por tipo de columna; ``{n}`` es el número de fila.
_VALOR_SINTETICO = {
    "text": "'sintetico-{n}'",
    "varchar": "'s{n}'",
    "int2": "{n} + 1",
    "int4": "{n} + 1",
    "int8": "{n} + 1",
    "numeric": "{n} + 1",
    "float4": "{n} + 1",
    "float8": "{n} + 1",
    "bool": "{n} % 2 = 0",
    "date": "CURRENT_DATE",
    "timestamp": "LOCALTIMESTAMP",
    "timestamptz": "now()",
    "json": "'{{}}'",
    "jsonb": "'{{}}'",
    "uuid": "gen_random_uuid()",
    "bytea": "'\\x00'",
}
#: Fechas que el esquema guarda como texto ISO 8601.
_FECHA_EN_TEXTO = re.compile(r"(?:^|_)(?:at|en|on|fecha|desde|hasta|date|until)(?:_|$)")
#: Texto que el código lee con ``json.loads``. No se sabe si espera una lista o un
#: objeto: donde puede faltar, falta.
_JSON_EN_TEXTO = re.compile(r"_json$|^(?:matched_terms|tecnologias_secundarias)$")


@dataclass(frozen=True)
class _Columna:
    nombre: str
    tipo: str
    obligatoria: bool
    #: ``(tabla, columna)`` a la que apunta su clave foránea.
    apunta_a: tuple[str, str] | None
    #: Un valor que su ``CHECK`` admite, ya entrecomillado.
    admitido: str | None

    def expresion(self, n: int) -> str:
        if self.apunta_a:
            tabla, columna = map(_ident, self.apunta_a)
            hay = f"(SELECT GREATEST(COUNT(*), 1) FROM (SELECT 1 FROM {tabla} LIMIT 50) x)"
            return f"(SELECT {columna} FROM {tabla} ORDER BY ctid OFFSET {n} % {hay} LIMIT 1)"
        if self.admitido:
            return self.admitido
        if self.tipo == "text" and _JSON_EN_TEXTO.search(self.nombre):
            return "'{}'" if self.obligatoria else "NULL"
        if self.tipo == "text" and _FECHA_EN_TEXTO.search(self.nombre):
            return "now()::text"
        if self.tipo.startswith("_"):
            return "'{}'"
        return _VALOR_SINTETICO.get(self.tipo, "NULL").format(n=n)


def _columnas_que_rellenar(c: _Conexion) -> dict[str, list[_Columna]]:
    """Las de cada tabla, sin las que ya tienen valor por defecto y son obligatorias."""
    filas = c.execute(
        "SELECT t.relname, a.attname, y.typname, a.attnotnull, b.relname, bf.attname, "
        "(SELECT substring(pg_get_constraintdef(k.oid) FROM '''[^'']+''') FROM pg_constraint k "
        " WHERE k.conrelid = t.oid AND k.contype = 'c' AND k.conkey = ARRAY[a.attnum] LIMIT 1) "
        "FROM pg_attribute a JOIN pg_class t ON t.oid = a.attrelid "
        "JOIN pg_namespace e ON e.oid = t.relnamespace JOIN pg_type y ON y.oid = a.atttypid "
        "LEFT JOIN LATERAL (SELECT f.confrelid, f.confkey[array_position(f.conkey, a.attnum)] AS n "
        " FROM pg_constraint f WHERE f.conrelid = t.oid AND f.contype = 'f' "
        " AND a.attnum = ANY (f.conkey) LIMIT 1) f ON TRUE "
        "LEFT JOIN pg_class b ON b.oid = f.confrelid "
        "LEFT JOIN pg_attribute bf ON bf.attrelid = f.confrelid AND bf.attnum = f.n "
        "WHERE e.nspname = current_schema() AND t.relkind = 'r' AND a.attnum > 0 "
        "AND NOT a.attisdropped AND a.attgenerated = '' AND a.attidentity = '' "
        "AND NOT (a.attnotnull AND a.atthasdef) ORDER BY 1, a.attnum"
    ).fetchall()
    columnas: dict[str, list[_Columna]] = {}
    for tabla, nombre, tipo, obligatoria, otra, otra_columna, admitido in filas:
        apunta_a = (str(otra), str(otra_columna)) if otra else None
        columnas.setdefault(str(tabla), []).append(
            _Columna(str(nombre), str(tipo), bool(obligatoria), apunta_a, admitido)
        )
    return columnas


def rellenar_con_sinteticos(
    c: psycopg.Connection[TupleRow], tablas: Iterable[str]
) -> tuple[list[str], list[str]]:
    """Mete filas inventadas en las tablas vacías: ``(rellenas, las que no se pudo)``.

    Los valores salen del tipo de la columna, de su clave foránea o de su ``CHECK``;
    ninguno, de datos reales. Una tabla puede necesitar que antes se llene otra, así
    que se repite mientras alguna entre.
    """
    columnas = _columnas_que_rellenar(c)
    faltan = [t for t in tablas if not c.execute(f"SELECT 1 FROM {_ident(t)} LIMIT 1").fetchone()]
    rellenas: list[str] = []
    while True:
        entran = [t for t in faltan if _insertar_sinteticas(c, t, columnas.get(t, []))]
        if not entran:
            return sorted(rellenas), sorted(faltan)
        rellenas += entran
        faltan = [t for t in faltan if t not in entran]


def _insertar_sinteticas(
    c: psycopg.Connection[TupleRow], tabla: str, columnas: list[_Columna]
) -> bool:
    entro = False
    for n in range(_FILAS_SINTETICAS):
        puestas = [col for col in columnas if col.obligatoria or n % 2 == 0]
        nombres = ", ".join(_ident(col.nombre) for col in puestas)
        valores = ", ".join(col.expresion(n) for col in puestas)
        try:
            with c.transaction():
                c.execute(
                    f"INSERT INTO {_ident(tabla)} ({nombres}) VALUES ({valores})"
                    if puestas
                    else f"INSERT INTO {_ident(tabla)} DEFAULT VALUES"
                )
            entro = True
        except psycopg.Error:
            continue  # la que no cabe en sus restricciones; si no cabe ninguna, se dice
    return entro


def triplicar(c: _Conexion, tabla: str, distintas: Collection[str]) -> None:
    """Dos copias más de cada fila, con otro valor en las columnas de texto ``distintas``."""
    columnas = _columna(
        c,
        f"SELECT attname FROM pg_attribute WHERE attrelid = '{_ident(tabla)}'::regclass AND attnum > 0 "
        "AND NOT attisdropped AND attgenerated = '' AND attidentity = '' ORDER BY attnum",
    )
    valores = (
        f"{_ident(col)} || '-copia-' || n" if col in distintas else _ident(col) for col in columnas
    )
    c.execute(
        f"INSERT INTO {_ident(tabla)} ({', '.join(map(_ident, columnas))}) "
        f"SELECT {', '.join(valores)} FROM {_ident(tabla)}, generate_series(1, 2) n"
    )


def vistas_con_filas(c: _Conexion) -> frozenset[str]:
    """Vistas materializadas del esquema que tienen alguna fila."""
    vistas = _columna(
        c,
        "SELECT matviewname FROM pg_matviews WHERE schemaname = current_schema() AND ispopulated",
    )
    return frozenset(
        v for v in vistas if c.execute(f"SELECT 1 FROM {_ident(v)} LIMIT 1").fetchone()
    )


def refrescar_vistas(c: _Conexion) -> dict[str, float]:
    """Refresca cada vista materializada: ``{vista: segundos}``."""
    medidas: dict[str, float] = {}
    for vista in _columna(
        c, "SELECT matviewname FROM pg_matviews WHERE schemaname = current_schema() ORDER BY 1"
    ):
        inicio = monotonic()
        c.execute(f"REFRESH MATERIALIZED VIEW {_ident(vista)}")
        medidas[vista] = round(monotonic() - inicio, 1)
    return medidas
