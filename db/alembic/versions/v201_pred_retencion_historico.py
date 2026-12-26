"""v201: ``predicciones_retencion_historico``, lo que se predijo antes de saberse.

``predicciones_retencion`` se reescribe cada noche y se purga: cuando un
contrato se renueva ya no queda la cifra que se enseñó, y no hay forma de medir
si acertaba. Aquí se conserva la **primera** predicción de cada expediente,
empresa y versión del modelo (``PrediccionesRepository.registrar_retencion``);
``services.ml.calibration.calibracion_retencion`` la compara con el desenlace.

``model_version`` entra en la clave y no admite nulos: el baseline, que en la
tabla servida va a NULL, se guarda como 0 (las versiones empiezan en 1). Una
fila por versión y no por noche: la tabla crece con los reentrenamientos.

``licitacion_id`` con ``ON DELETE CASCADE``, como ``predicciones_baja_sombra``.
``empresa_id`` sin FK a propósito: una predicción pasada no debe impedir fundir
o borrar una empresa del maestro.

RLS
---
Dato derivado, sin ``organization_id``: nace cerrada a ``anon``/
``authenticated`` y abierta a ``tenderflow_app``, como ``v174``.

DIALECT-GUARDED: solo actúa en Postgres.

Revision ID: v201_pred_retencion_historico
Revises: v200_lic_analitica_fuente
Create Date: 2026-12-25
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "v201_pred_retencion_historico"
down_revision: str | Sequence[str] | None = "v200_lic_analitica_fuente"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLA = "predicciones_retencion_historico"


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if not _is_postgres():
        return
    op.create_table(
        "predicciones_retencion_historico",
        sa.Column(
            "licitacion_id",
            sa.Text,
            sa.ForeignKey("licitaciones.id_externo", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("empresa_id", sa.Integer, nullable=False),
        sa.Column("model_version", sa.Integer, nullable=False),
        sa.Column("prob_retencion", sa.Float, nullable=False),
        sa.Column("computed_at", sa.Text, nullable=False),
        sa.PrimaryKeyConstraint(
            "licitacion_id", "empresa_id", "model_version", name="pk_pred_retencion_historico"
        ),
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
