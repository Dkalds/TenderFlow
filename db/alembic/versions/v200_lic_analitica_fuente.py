"""v200: ``idx_lic_analitica`` incluye ``fuente``.

Revision ID: v200_lic_analitica_fuente
Revises: v199_lic_analitica_id_externo
Create Date: 2026-12-25

Qué falta
---------
La variación interanual de Mercado (``trends_yoy``) contaba en las dos ventanas
todas las fuentes, también las que se añadieron por el camino. Compararla solo
con las que publicaban ya el año anterior obliga a leer ``fuente``, que el
índice no lleva: la consulta volvería al recorrido de la tabla entera.

Qué hace
--------
Lo mismo que ``v199``, con una columna más: construye el índice nuevo, tira el
anterior y le pone su nombre, así que nunca falta uno de los dos. Si falla a
medias, el reintento tira el índice inválido y retoma desde donde quedó.

El código anterior funciona con este índice, y el nuevo funciona sin él, solo
que más lento: aplicarla antes de desplegar.

DIALECT-GUARDED: solo actúa en Postgres.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "v200_lic_analitica_fuente"
down_revision: str | Sequence[str] | None = "v199_lic_analitica_id_externo"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDICE = "idx_lic_analitica"
#: Nombre transitorio mientras convive con el que sustituye.
INDICE_NUEVO = f"{INDICE}_v200"

#: Las de ``v199``, congeladas: es lo que restaura el downgrade.
COLUMNAS_V199: tuple[str, ...] = (
    "importe",
    "estado",
    "ccaa",
    "provincia",
    "cpv",
    "tipo_contrato",
    "organo_id",
    "organo_contratacion",
    "tecnologia",
    "id_externo",
)
COLUMNAS_CUBIERTAS: tuple[str, ...] = (*COLUMNAS_V199, "fuente")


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
    _sustituir(COLUMNAS_V199)
