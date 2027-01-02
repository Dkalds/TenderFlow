"""v246: cuántas ofertas se esperan en cada licitación, y la regla que filtra por ello.

Revision ID: v246_ofertas_esperadas
Revises: v243_perfil_y_entrega
Create Date: 2027-01-02

- ``ofertas_esperadas``: la estimación que enseña la ficha, guardada para poder filtrar
  por ella en SQL. ``detalle`` es la muestra de la que sale (media y contratos del órgano
  y del CPV). La rehace cada ingesta (``kpi_precompute``) para lo que está en plazo o se
  publicó en los últimos 90 días; sin muestra suficiente no hay fila. Sin dato personal y
  sin FK a ``licitaciones``, como ``v241``.
- ``watchlist_rules.max_ofertas_esperadas``: «hasta N ofertas esperadas». ``NULL`` es «este
  criterio no filtra», así que las reglas que ya existen no cambian de resultado.

**Antes del código**: la ficha, Licitaciones en plazo y las reglas leen las dos.

Sin índice por ``estimacion``: quien la busca llega siempre por la PK, desde una
licitación. ``ADD COLUMN`` sin default no reescribe la tabla; ``lock_timeout`` para no
esperar detrás de una lectura larga. Downgrade: borra la tabla y la columna, y con ella lo
que las reglas guardaran ahí.
"""

from __future__ import annotations

from alembic import op

revision: str = "v246_ofertas_esperadas"
down_revision: str | None = "v243_perfil_y_entrega"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def upgrade() -> None:
    op.execute(
        "CREATE TABLE IF NOT EXISTS ofertas_esperadas ("
        " licitacion_id TEXT PRIMARY KEY,"
        " estimacion INTEGER NOT NULL CHECK (estimacion >= 1),"
        " detalle JSONB NOT NULL,"
        " calculado_en TIMESTAMPTZ NOT NULL DEFAULT now()"
        ")"
    )
    op.execute("ALTER TABLE ofertas_esperadas ENABLE ROW LEVEL SECURITY")
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN "
        "REVOKE ALL ON TABLE ofertas_esperadas FROM anon; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN "
        "REVOKE ALL ON TABLE ofertas_esperadas FROM authenticated; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tenderflow_app') THEN "
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE ofertas_esperadas TO tenderflow_app; "
        "DROP POLICY IF EXISTS tenderflow_app_full_access ON ofertas_esperadas; "
        "CREATE POLICY tenderflow_app_full_access ON ofertas_esperadas "
        "FOR ALL TO tenderflow_app USING (true) WITH CHECK (true); "
        "END IF; END $$"
    )
    op.execute("SET lock_timeout = '30s'")
    op.execute("ALTER TABLE watchlist_rules ADD COLUMN IF NOT EXISTS max_ofertas_esperadas INTEGER")
    op.execute("RESET lock_timeout")


def downgrade() -> None:
    op.execute("SET lock_timeout = '30s'")
    op.execute("ALTER TABLE watchlist_rules DROP COLUMN IF EXISTS max_ofertas_esperadas")
    op.execute("RESET lock_timeout")
    op.execute("DROP TABLE IF EXISTS ofertas_esperadas")
