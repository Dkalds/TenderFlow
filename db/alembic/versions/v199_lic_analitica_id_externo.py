"""v199: ``idx_lic_analitica`` incluye ``id_externo``.

Revision ID: v199_lic_analitica_id_externo
Revises: v198_mv_canonicas_organo_slug
Create Date: 2026-12-25

Qué falta
---------
``idx_lic_analitica`` (``v144``) deja responder a una agregación sin leer la
tabla, pero solo si no pide columnas de fuera. Las que esconden duplicados —el
Resumen y sus repartos con un filtro de fecha— comparan ``id_externo``, que no
está: vuelven al recorrido de la tabla entera. Medido en producción el
2026-12-25 con un índice hipotético (``hypopg``): el reparto por comunidad de
los últimos meses baja de un coste de 28.891 a 4.627, y sin filtros pasa de Seq
Scan a Index Only Scan.

Qué hace
--------
Construye el índice con esa columna de más, tira el anterior y le pone su
nombre. En ese orden nunca falta uno de los dos. ``id_externo`` mide 48 bytes de
media: unos 8 MB sobre ~159.000 filas.

``CONCURRENTLY`` en bloque autocommit, como ``v144``. Si falla a medias, el
reintento tira el índice inválido (``_descartar_si_invalido``, como ``v143``) y
retoma desde donde quedó.

DIALECT-GUARDED: solo actúa en Postgres.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "v199_lic_analitica_id_externo"
down_revision: str | Sequence[str] | None = "v198_mv_canonicas_organo_slug"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDICE = "idx_lic_analitica"
#: Nombre transitorio mientras convive con el que sustituye.
INDICE_NUEVO = f"{INDICE}_v199"

#: Las de ``v144``, congeladas: es lo que restaura el downgrade.
COLUMNAS_V144: tuple[str, ...] = (
    "importe",
    "estado",
    "ccaa",
    "provincia",
    "cpv",
    "tipo_contrato",
    "organo_id",
    "organo_contratacion",
    "tecnologia",
)
COLUMNAS_CUBIERTAS: tuple[str, ...] = (*COLUMNAS_V144, "id_externo")


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _descartar_si_invalido(nombre: str) -> None:
    """Tira ``nombre`` si existe como ``INVALID`` (un ``CONCURRENTLY`` fallido)."""
    fila = (
        op.get_bind()
        .exec_driver_sql(
            "SELECT i.indisvalid FROM pg_index i "
            "JOIN pg_class c ON c.oid = i.indexrelid WHERE c.relname = %s",
            (nombre,),
        )
        .fetchone()
    )
    if fila is not None and not fila[0]:
        op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {nombre}")


def _sustituir(columnas: tuple[str, ...]) -> None:
    with op.get_context().autocommit_block():
        op.execute("SET statement_timeout = 0")
        op.execute("SET lock_timeout = '30s'")
        _descartar_si_invalido(INDICE_NUEVO)
        op.execute(
            f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {INDICE_NUEVO} "
            f"ON licitaciones (fecha_publicacion) INCLUDE ({', '.join(columnas)})"
        )
        op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {INDICE}")
        op.execute(f"ALTER INDEX {INDICE_NUEVO} RENAME TO {INDICE}")
        op.execute("RESET lock_timeout")
        op.execute("RESET statement_timeout")


def upgrade() -> None:
    if not _is_postgres():
        return
    _sustituir(COLUMNAS_CUBIERTAS)


def downgrade() -> None:
    if not _is_postgres():
        return
    _sustituir(COLUMNAS_V144)
