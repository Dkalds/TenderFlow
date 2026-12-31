"""Cuánto ocupa la base y qué tablas pesan más."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Final

from db.database import connect_read
from db.healthcheck import tamano_bd

#: Tablas que guarda la foto diaria: más de las que se enseñan, para que la que sube
#: puestos tenga con qué compararse.
TABLAS_EN_LA_FOTO: Final = 40


@dataclass(frozen=True)
class TamanoTabla:
    nombre: str
    #: Con sus índices y su TOAST.
    bytes: int
    #: Estimación del planificador; ``None`` si la tabla nunca se ha analizado.
    filas: int | None


def medir(limite: int) -> tuple[int, list[TamanoTabla]]:
    """``(bytes de la base, sus ``limite`` tablas mayores)``, de mayor a menor."""
    with connect_read() as conn:
        total = tamano_bd(conn)
        filas = conn.execute(
            # El esquema se escribe a mano y no con `regclass`: la foto la hace un rol y
            # la compara otro, y el nombre no puede depender de su `search_path`.
            "SELECT CASE WHEN n.nspname = 'public' THEN c.relname::text "
            "            ELSE n.nspname || '.' || c.relname END, "
            "       pg_total_relation_size(c.oid) AS bytes, "
            "       CASE WHEN c.reltuples >= 0 THEN c.reltuples::bigint END "
            "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE c.relkind IN ('r', 'm') "
            "  AND left(n.nspname, 3) <> 'pg_' AND n.nspname <> 'information_schema' "
            "ORDER BY bytes DESC NULLS LAST, 1 LIMIT %s",
            (limite,),
        ).fetchall()
    # Sin bytes: una tabla borrada entre leer el catálogo y medirla.
    return total, [TamanoTabla(str(f[0]), int(f[1]), f[2]) for f in filas if f[1] is not None]


def foto() -> dict[str, object]:
    """Lo que se guarda cada día en ``registros_mantenimiento``."""
    total, tablas = medir(TABLAS_EN_LA_FOTO)
    return {"total": total, "tablas": {t.nombre: t.bytes for t in tablas}}
