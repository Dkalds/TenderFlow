"""Última lectura del listado y del binario en origen, no de la caché local.

Sin backfill: ninguna fecha previa demuestra una comprobación en origen.
El downgrade pierde solo las marcas, no las versiones de los documentos.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision = "v227_vigilancia"
down_revision = "v226_capacidad"
branch_labels = None
depends_on = None


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("SET lock_timeout = '5s'")
    op.add_column(
        "licitaciones", sa.Column("documentos_comprobado_at", sa.TIMESTAMP(timezone=True))
    )
    op.add_column("documentos", sa.Column("comprobado_at", sa.TIMESTAMP(timezone=True)))
    op.execute("RESET lock_timeout")


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("SET lock_timeout = '5s'")
    op.drop_column("documentos", "comprobado_at")
    op.drop_column("licitaciones", "documentos_comprobado_at")
    op.execute("RESET lock_timeout")
