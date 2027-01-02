"""v259: ``algun_lote_desierto`` en ``licitaciones`` — lo que quedó sin adjudicar.

Un desierto se publica como un resultado sin ganador y el lector solo guardaba los que
lo tienen: la base no podía decir de ninguno que quedó desierto. Medido en el feed de
PLACSP el 2027-01-02, en 6.543 expedientes: 228 con algún lote desierto, 107 de ellos
enteros. PSCP también lo publica (``resultat = 'Desert'``, 17.781 filas).

``NULL`` es «la fuente no lo dice, o se leyó antes de esta revisión»; ``FALSE``, que se
leyó el resultado y ninguno quedó desierto. El histórico lo trae la relectura de cada
fuente, no esta migración.

El índice es parcial porque son pocos. Un ``CONCURRENTLY`` fallido deja uno ``INVALID``
que el ``IF NOT EXISTS`` de un reintento daría por bueno: se tira antes de crear.

DIALECT-GUARDED: solo actúa en Postgres.

Revision ID: v259_lic_algun_lote_desierto
Revises: v258_lic_sda_indice
Create Date: 2027-01-02
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "v259_lic_algun_lote_desierto"
down_revision: str | Sequence[str] | None = "v258_lic_sda_indice"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_INDICE = "idx_lic_algun_lote_desierto"


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if not _is_postgres():
        return
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("ALTER TABLE licitaciones ADD COLUMN IF NOT EXISTS algun_lote_desierto boolean")
    # Alembic puede aplicar varias revisiones en la misma transacción: el
    # ``SET LOCAL`` no debe acotar los locks de las que vengan detrás.
    op.execute("RESET lock_timeout")
    with op.get_context().autocommit_block():
        op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {_INDICE}")
        op.execute(
            f"CREATE INDEX CONCURRENTLY {_INDICE} "
            "ON licitaciones (id_externo) WHERE algun_lote_desierto"
        )


def downgrade() -> None:
    if not _is_postgres():
        return
    with op.get_context().autocommit_block():
        op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {_INDICE}")
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("ALTER TABLE licitaciones DROP COLUMN IF EXISTS algun_lote_desierto")
    op.execute("RESET lock_timeout")
