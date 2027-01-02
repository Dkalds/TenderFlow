"""v251: la última revisión automática de cada documento de la oferta.

Revision ID: v251_revision_documento
Revises: v250_lotes_fondos_y_contacto
Create Date: 2027-01-02

``pursuit_attachments.revision_json``: qué encontró el revisor en ese adjunto, o en
qué estado está. Va en la fila del adjunto y no en una tabla aparte porque hay una
por fichero, se sobrescribe al volver a revisar y tiene que desaparecer con él.
Hereda su aislamiento por organización.

``ADD COLUMN`` sin default no reescribe la tabla; ``lock_timeout`` para no esperar
detrás de una lectura larga. Downgrade: borra la columna.

DIALECT-GUARDED: solo actúa en Postgres.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "v251_revision_documento"
down_revision: str | None = "v250_lotes_fondos_y_contacto"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if not _is_postgres():
        return
    op.execute("SET lock_timeout = '30s'")
    op.add_column("pursuit_attachments", sa.Column("revision_json", postgresql.JSONB()))
    op.execute("RESET lock_timeout")


def downgrade() -> None:
    if not _is_postgres():
        return
    op.drop_column("pursuit_attachments", "revision_json")
