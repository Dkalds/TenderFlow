"""v246: cuánto ha gastado la IA cada día, también desde GitHub Actions.

Revision ID: v246_gasto_ia_diario
Revises: v245_ofertas_esperadas
Create Date: 2027-01-02

El tope de gasto se contaba solo en Redis, que los trabajos de Actions no alcanzan:
cada uno empezaba de cero y el tope no los frenaba. Una fila por día UTC con el
total de la plataforma, sin persona ni organización: no hay de quién borrar ni qué
exportar, y son 365 filas al año, así que no se purga.
"""

from __future__ import annotations

from alembic import op

revision = "v246_gasto_ia_diario"
down_revision = "v245_ofertas_esperadas"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE TABLE IF NOT EXISTS gasto_ia_diario (dia DATE PRIMARY KEY, usd NUMERIC NOT NULL)"
    )
    op.execute("ALTER TABLE gasto_ia_diario ENABLE ROW LEVEL SECURITY")
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN "
        "REVOKE ALL ON TABLE gasto_ia_diario FROM anon; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN "
        "REVOKE ALL ON TABLE gasto_ia_diario FROM authenticated; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tenderflow_app') THEN "
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE gasto_ia_diario TO tenderflow_app; "
        "DROP POLICY IF EXISTS tenderflow_app_full_access ON gasto_ia_diario; "
        "CREATE POLICY tenderflow_app_full_access ON gasto_ia_diario "
        "FOR ALL TO tenderflow_app USING (true) WITH CHECK (true); "
        "END IF; END $$"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS gasto_ia_diario")
