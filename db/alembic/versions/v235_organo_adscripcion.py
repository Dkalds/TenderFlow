"""v235: de quién depende cada organismo comprador.

Revision ID: v235_organo_adscripcion
Revises: v234_diario_reparaciones
Create Date: 2026-12-30

Una fila por identificador de organismo **en su fuente** (el de PLACSP, el de
agregadas o el nombre en PSCP), con su cadena jerárquica y lo que se deduce de
ella. No cuelga de ``organos``: allí una ficha junta varios identificadores
(543 lo hacían el día de esta migración), y un mismo nombre puede depender de dos
administraciones. ``organo_id`` es solo el puente para las fuentes que no publican
jerarquía (TED).
"""

from __future__ import annotations

from alembic import op

revision = "v235_organo_adscripcion"
down_revision = "v234_diario_reparaciones"
branch_labels = None
depends_on = None

_TABLA = "organo_adscripcion"


def upgrade() -> None:
    op.execute(
        # Nombre literal: tests/test_tablas_citadas_existen.py lo busca en el texto.
        "CREATE TABLE IF NOT EXISTS organo_adscripcion ("
        " clave TEXT PRIMARY KEY,"
        " organo_id INTEGER REFERENCES organos(organo_id) ON DELETE SET NULL,"
        " nombre TEXT NOT NULL,"
        " cadena TEXT[] NOT NULL,"
        " actividades SMALLINT[] NOT NULL,"
        " ministerio TEXT,"
        " sector TEXT,"
        " visto_en TEXT NOT NULL,"
        " updated_at TEXT NOT NULL"
        ")"
    )
    for columna in ("organo_id", "ministerio", "sector"):
        op.execute(f"CREATE INDEX IF NOT EXISTS idx_{_TABLA}_{columna} ON {_TABLA} ({columna})")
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
