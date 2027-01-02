"""v254: a cuántos días paga cada administración y qué dice el anuncio sobre subcontratar.

Revision ID: v254_pago_y_subcontratacion
Revises: v251_revision_documento
Create Date: 2027-01-02

- ``pago_administraciones``: una fila por entidad de los ficheros mensuales del periodo
  medio de pago a proveedores de Hacienda, con su último dato: unas 21.000. No cuelga de
  ``organos``: Hacienda lista administraciones y el que licita es un órgano suyo; quién es
  de quién se decide al leer.
- ``licitaciones.subcontratacion``: lo que trae ``cac:AllowedSubcontractTerms``. Sin
  default, así que no reescribe la tabla; se llena con lo que se publique desde ahora.
"""

from __future__ import annotations

from alembic import op

revision = "v254_pago_y_subcontratacion"
down_revision = "v251_revision_documento"
branch_labels = None
depends_on = None

_TABLA = "pago_administraciones"


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '5s'")
    op.execute("ALTER TABLE licitaciones ADD COLUMN IF NOT EXISTS subcontratacion TEXT")
    op.execute("RESET lock_timeout")
    op.execute(
        # Nombre literal: tests/test_tablas_citadas_existen.py lo busca en el texto.
        "CREATE TABLE IF NOT EXISTS pago_administraciones ("
        " clave TEXT PRIMARY KEY,"
        " padre TEXT,"
        " alcance TEXT NOT NULL,"
        " comunidad TEXT NOT NULL,"
        " nombres TEXT[] NOT NULL,"
        " nombre TEXT NOT NULL,"
        " periodo TEXT NOT NULL,"
        " dias NUMERIC(8, 2),"
        " updated_at TEXT NOT NULL"
        ")"
    )
    op.execute(f"CREATE INDEX IF NOT EXISTS idx_{_TABLA}_nombres ON {_TABLA} USING GIN (nombres)")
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
        f"DROP POLICY IF EXISTS tenderflow_app_full_access ON {_TABLA}; "
        f"CREATE POLICY tenderflow_app_full_access ON {_TABLA} "
        "FOR ALL TO tenderflow_app USING (true) WITH CHECK (true); "
        "END IF; END $$"
    )


def downgrade() -> None:
    op.execute(f"DROP TABLE IF EXISTS {_TABLA}")
    op.execute("ALTER TABLE licitaciones DROP COLUMN IF EXISTS subcontratacion")
