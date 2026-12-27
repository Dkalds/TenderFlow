"""SQL del simulacro de restauración (``scripts/simulacro_restauracion.py``).

Las mismas consultas corren contra el origen (producción, por el pool de lectura)
y contra el destino (el Postgres efímero del runner, por :func:`conectar_destino`):
el simulacro compara las dos respuestas. Del origen solo se lee.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator, Mapping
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
def conectar_destino(dsn: str) -> Iterator[_Conexion]:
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
