"""v256: el importe que ofertó cada licitador, leído del acta.

Revision ID: v256_acta_oferta
Revises: v250_lotes_fondos_y_contacto
Create Date: 2027-01-02

``acta_puntuaciones.oferta``: euros sin IVA, solo en la fila del total de cada
licitador. ``NULL`` es «el acta no lo dice o no se sabe si lleva IVA».

**Antes del código.** ``PuntuacionesActaRepository.guardar`` escribe la columna:
desplegado sin esta revisión, cada lectura del acta falla en el ``INSERT``.

``ADD COLUMN`` sin default no reescribe la tabla; ``lock_timeout`` para no esperar
detrás de una lectura del acta en curso. Downgrade: borra la columna.

DIALECT-GUARDED: solo actúa en Postgres.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "v256_acta_oferta"
down_revision: str | None = "v250_lotes_fondos_y_contacto"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if not _is_postgres():
        return
    op.execute("SET lock_timeout = '30s'")
    op.add_column("acta_puntuaciones", sa.Column("oferta", sa.Float(precision=53), nullable=True))
    op.execute("RESET lock_timeout")


def downgrade() -> None:
    if not _is_postgres():
        return
    op.drop_column("acta_puntuaciones", "oferta")
