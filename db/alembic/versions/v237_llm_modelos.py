"""v237: para qué sirve cada modelo de NVIDIA, y cuál se usa en cada tarea.

Revision ID: v237_llm_modelos
Revises: v236_documento_vectores
Create Date: 2026-12-30

Una fila por modelo y tarea con lo que midió su última batería
(``services/bateria_modelos.py``). El titular de una tarea es la fila con
``titular_desde``, como mucho una. ``referencia`` es la mejor medida que ha tenido
esa tarea: con el titular por debajo, el relevo fue forzado y hay algo peor en su
sitio. Unas decenas de filas que se reescriben: sin retención y sin dato personal.
"""

from __future__ import annotations

from alembic import op

revision = "v237_llm_modelos"
down_revision = "v236_documento_vectores"
branch_labels = None
depends_on = None

_TABLA = "llm_modelos"


def upgrade() -> None:
    op.execute(
        # Nombre literal: tests/test_tablas_citadas_existen.py lo busca en el texto.
        "CREATE TABLE IF NOT EXISTS llm_modelos ("
        " modelo TEXT NOT NULL,"
        " tarea TEXT NOT NULL CHECK (tarea IN ('etiquetado', 'fichas')),"
        " estado TEXT NOT NULL CHECK (estado IN ('apto', 'lento', 'descartado')),"
        " medida DOUBLE PRECISION,"
        " casos INTEGER NOT NULL,"
        " latencia_s DOUBLE PRECISION,"
        " motivo TEXT,"
        " evaluado_at TIMESTAMPTZ NOT NULL,"
        " titular_desde TIMESTAMPTZ,"
        " referencia DOUBLE PRECISION,"
        " PRIMARY KEY (modelo, tarea)"
        ")"
    )
    op.execute(
        f"CREATE UNIQUE INDEX IF NOT EXISTS uq_{_TABLA}_titular ON {_TABLA} (tarea) "
        "WHERE titular_desde IS NOT NULL"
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
        f"DROP POLICY IF EXISTS tenderflow_app_full_access ON {_TABLA}; "
        f"CREATE POLICY tenderflow_app_full_access ON {_TABLA} "
        "FOR ALL TO tenderflow_app USING (true) WITH CHECK (true); "
        "END IF; END $$"
    )


def downgrade() -> None:
    op.execute(f"DROP TABLE IF EXISTS {_TABLA}")
