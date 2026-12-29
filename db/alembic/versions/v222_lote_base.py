"""v222: base fiscal publicada por cada lote (ADR-032).

Sin releer la fuente no se puede acreditar la base del histórico.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "v222_lote_base"
down_revision: str | Sequence[str] | None = "v221_mv_empresas_sin_duplicados"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "lotes",
        sa.Column("importe_tipo", sa.Text(), nullable=True, server_default="desconocido"),
    )
    op.create_check_constraint(
        "ck_lotes_importe_tipo",
        "lotes",
        "importe_tipo IN ('sin_iva', 'con_iva', 'desconocido')",
        postgresql_not_valid=True,
    )


def downgrade() -> None:
    op.drop_constraint("ck_lotes_importe_tipo", "lotes", type_="check")
    op.drop_column("lotes", "importe_tipo")
