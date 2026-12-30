"""v242: totales diarios de los eventos de uso y de los correos enviados.

Revision ID: v242_uso_diario
Revises: v241_examen_nivel1
Create Date: 2026-12-30

``uso_diario``: cuántas veces pasó cada evento en un día. La fila con
``propiedad`` y ``valor`` vacíos es el total del evento; las demás, el reparto
por cada dimensión de su catálogo (``shared/eventos_producto.py``).

Sin persona, organización ni sesión: no hay de quién borrar ni qué exportar.
"""

from __future__ import annotations

from alembic import op

revision = "v242_uso_diario"
down_revision = "v241_examen_nivel1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE TABLE IF NOT EXISTS uso_diario ("
        " dia DATE NOT NULL,"
        " evento TEXT NOT NULL,"
        " propiedad TEXT NOT NULL DEFAULT '',"
        " valor TEXT NOT NULL DEFAULT '',"
        " n BIGINT NOT NULL,"
        " PRIMARY KEY (dia, evento, propiedad, valor)"
        ")"
    )
    op.execute("ALTER TABLE uso_diario ENABLE ROW LEVEL SECURITY")
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN "
        "REVOKE ALL ON TABLE uso_diario FROM anon; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN "
        "REVOKE ALL ON TABLE uso_diario FROM authenticated; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tenderflow_app') THEN "
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE uso_diario TO tenderflow_app; "
        "DROP POLICY IF EXISTS tenderflow_app_full_access ON uso_diario; "
        "CREATE POLICY tenderflow_app_full_access ON uso_diario "
        "FOR ALL TO tenderflow_app USING (true) WITH CHECK (true); "
        "END IF; END $$"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS uso_diario")
