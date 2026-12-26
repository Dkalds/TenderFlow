r"""v206: índice de expresión del NIF normalizado de ``adjudicaciones``.

Revision ID: v206_adj_nif_normalizado_indice
Revises: v205_mv_canonicas_relanzamiento
Create Date: 2026-12-26

Qué falta
---------
Lo que una organización ganó se busca por empresa **o** por NIF normalizado
(``db.repositories.competencia_esperada``). La rama de la empresa tiene índice;
la del NIF, no, y con un ``OR`` basta una rama sin índice para recorrer la tabla
entera. Lo pagan, en organizaciones con NIF declarado, cada carga de Dirección
con menos de cinco ganadas o perdidas y ``GET /organizations/{id}/capabilities``
(Equipo y los primeros pasos de Resumen). Medido el 2026-12-26 en producción:
unos 9.300 bloques y 517 ms para llegar a 154 filas; 2,4 s de media en las 143
llamadas anteriores.

La rama del NIF no sobra: ese día 349 adjudicaciones tenían el NIF de una
empresa y el enlace a otra.

Por qué la expresión y no ``nif_normalizado``
---------------------------------------------
Esa columna (``v191``) la escribe el upsert. Las filas que ``db.empresas`` parte
en la base nacen sin ella hasta el siguiente backfill, y buscar por la columna
las perdería sin avisar.

El índice solo se usa si la expresión de la consulta coincide con la de aquí, y
una migración no importa código de la app: lo comprueba
``tests/test_v206_adj_nif_normalizado_indice_migration.py``. Si divergen, la
corrección es una revisión nueva, no editar esta.

``CONCURRENTLY``, el descarte del índice ``INVALID`` y el ``ANALYZE``, como en
``v195``. El código funciona sin el índice, solo que más lento: el orden entre
migrar y desplegar da igual.

DIALECT-GUARDED: solo actúa en Postgres.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "v206_adj_nif_normalizado_indice"
down_revision: str | Sequence[str] | None = "v205_mv_canonicas_relanzamiento"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDICE = "idx_adj_nif_norm"

#: Gemela congelada de ``db.repositories.competencia_esperada._NIF_NORMALIZADO``.
NIF_NORMALIZADO_SQL = r"upper(regexp_replace(nif, '[\s.-]', '', 'g'))"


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


def upgrade() -> None:
    if not _is_postgres():
        return
    with op.get_context().autocommit_block():
        op.execute("SET statement_timeout = 0")
        op.execute("SET lock_timeout = '30s'")
        _descartar_si_invalido(INDICE)
        op.execute(
            f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {INDICE} "
            f"ON adjudicaciones (({NIF_NORMALIZADO_SQL}))"
        )
        op.execute("ANALYZE adjudicaciones")
        op.execute("RESET lock_timeout")
        op.execute("RESET statement_timeout")


def downgrade() -> None:
    if not _is_postgres():
        return
    with op.get_context().autocommit_block():
        op.execute("SET statement_timeout = 0")
        op.execute("SET lock_timeout = '30s'")
        op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {INDICE}")
        op.execute("RESET lock_timeout")
        op.execute("RESET statement_timeout")
