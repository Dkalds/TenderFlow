"""v217: rastro duradero del mantenimiento automático (simulacro, informe, vigía).

Revision ID: v217_registros_mantenimiento
Revises: v207_adj_nif_normalizado_indice
Create Date: 2026-12-26

``ops_events`` se purga a los 30 días y el simulacro de restauración es mensual:
ahí no se puede saber si el último bueno tiene más de 45 días, ni comparar el
informe de un mes con el del anterior. Una fila por ``(tipo, periodo)``, que se
reescribe al repetir: solo cifras agregadas, ningún dato personal.

Escriben ``scripts/simulacro_restauracion.py``, ``scheduler/jobs/informe_mensual.py``
y ``scheduler/vigia_turnos.py`` por ``db/registros_mantenimiento.py``. Son unas
docenas de filas al año: sin retención.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "v217_registros_mantenimiento"
down_revision: str | Sequence[str] | None = "v207_adj_nif_normalizado_indice"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLA = "registros_mantenimiento"


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if not _is_postgres():
        return
    op.create_table(
        "registros_mantenimiento",
        sa.Column("tipo", sa.Text, nullable=False),
        sa.Column("periodo", sa.Text, nullable=False),
        sa.Column("registrado_at", sa.TIMESTAMP(timezone=True), nullable=False),
        sa.Column("ok", sa.Boolean, nullable=False),
        sa.Column("duracion_s", sa.Float, nullable=True),
        sa.Column("datos", postgresql.JSONB, nullable=False, server_default=sa.text("'{}'::jsonb")),
        sa.PrimaryKeyConstraint("tipo", "periodo", name="pk_registros_mantenimiento"),
    )
    op.execute(f"ALTER TABLE {_TABLA} ENABLE ROW LEVEL SECURITY")
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN "
        f"REVOKE ALL ON TABLE {_TABLA} FROM anon; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN "
        f"REVOKE ALL ON TABLE {_TABLA} FROM authenticated; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tenderflow_app') THEN "
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {_TABLA} TO tenderflow_app; "
        "IF NOT EXISTS (SELECT 1 FROM pg_policies "
        f"WHERE schemaname = current_schema() AND tablename = '{_TABLA}' "
        "AND policyname = 'tenderflow_app_full_access') THEN "
        f"CREATE POLICY tenderflow_app_full_access ON {_TABLA} "
        "FOR ALL TO tenderflow_app USING (true) WITH CHECK (true); "
        "END IF; END IF; END $$"
    )


def downgrade() -> None:
    if not _is_postgres():
        return
    op.drop_table(_TABLA)
