"""v245: GIN sobre las tecnologías que infiere el modelo (``ml_tecnologias``).

Gemelo del de ``v142``. Buscar por tecnología desde una pregunta mira las dos
columnas, la etiqueta y la del modelo, y un ``OR`` solo usa índices si **todas** sus
ramas lo tienen: con ``ml_tecnologias`` sin el suyo, Postgres leía la tabla entera.
Medido en producción el 2027-01-02: 2,0-3,1 s con las dos columnas, 0,27 s con la
etiqueta sola.

La expresión va congelada y ``tests/test_indices_busqueda.py`` la compara con la viva,
como en ``v142``. Un ``CONCURRENTLY`` fallido deja un índice ``INVALID`` que el ``IF NOT
EXISTS`` de un reintento daría por bueno: se tira antes de crear.

DIALECT-GUARDED: solo actúa en Postgres.

Revision ID: v245_lic_ml_tecnologias_tokens_gin
Revises: v244_derivar_ml_por_lote
Create Date: 2027-01-02
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "v245_lic_ml_tecnologias_tokens_gin"
down_revision: str | Sequence[str] | None = "v244_derivar_ml_por_lote"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INDICE = "idx_lic_ml_tecnologias_tokens"

#: Gemela congelada de ``db.sql_fragments.tecnologia_tokens_sql("ml_tecnologias")``.
_TOKENS_ML_SQL = "string_to_array(replace(COALESCE(ml_tecnologias, ''), ' ', ''), ',')"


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
        _descartar_si_invalido(_INDICE)
        op.execute(
            f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {_INDICE} "
            f"ON licitaciones USING gin (({_TOKENS_ML_SQL}))"
        )
        op.execute("ANALYZE licitaciones")


def downgrade() -> None:
    if not _is_postgres():
        return
    with op.get_context().autocommit_block():
        op.execute("SET lock_timeout = '30s'")
        op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {_INDICE}")
