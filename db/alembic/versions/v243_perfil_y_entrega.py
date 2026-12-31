"""v243: palabras que no quieres ver, cargo y cuándo te llegan los avisos.

Revision ID: v243_perfil_y_entrega
Revises: v242_uso_diario
Create Date: 2026-12-31

- ``user_profiles.excluidas_json``: palabras que apartan una licitación del Radar y
  de los avisos del perfil. Una lista JSON, como sus vecinas.
- ``users.cargo``: el que ve su equipo.
- ``user_notification_settings``: cuándo se entregan los avisos de una persona. Una
  fila por persona y solo si cambió algo: sin fila, el resumen sale como siempre.
  ``pausa_hasta`` es el primer día en que vuelven, y ``relevo_user_id`` quien recibe
  sus plazos mientras tanto. Si el relevo borra su cuenta se queda sin él, y el plazo
  vuelve a la persona.

``ADD COLUMN`` sin default no reescribe la tabla; ``lock_timeout`` para no esperar
detrás de una lectura larga de ``users``. Downgrade: borra lo añadido.

DIALECT-GUARDED: solo actúa en Postgres.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "v243_perfil_y_entrega"
down_revision: str | None = "v242_uso_diario"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

COLUMNAS = (("user_profiles", "excluidas_json"), ("users", "cargo"))


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if not _is_postgres():
        return
    op.execute("SET lock_timeout = '30s'")
    for tabla, columna in COLUMNAS:
        op.add_column(tabla, sa.Column(columna, sa.Text()))
    op.execute(
        "CREATE TABLE IF NOT EXISTS user_notification_settings ("
        " user_id INTEGER PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,"
        " pausa_hasta DATE,"
        " relevo_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,"
        " resumen_dias SMALLINT[] NOT NULL DEFAULT '{1,2,3,4,5,6,7}',"
        " resumen_hora SMALLINT NOT NULL DEFAULT 8 CHECK (resumen_hora BETWEEN 0 AND 23),"
        " resumen_enviado_el DATE,"
        " updated_at TIMESTAMPTZ NOT NULL DEFAULT now()"
        ")"
    )
    # El borrado de una cuenta busca a quién relevaba.
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_user_notification_settings_relevo "
        "ON user_notification_settings (relevo_user_id) WHERE relevo_user_id IS NOT NULL"
    )
    op.execute("RESET lock_timeout")
    op.execute("ALTER TABLE user_notification_settings ENABLE ROW LEVEL SECURITY")
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN "
        "REVOKE ALL ON TABLE user_notification_settings FROM anon; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN "
        "REVOKE ALL ON TABLE user_notification_settings FROM authenticated; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tenderflow_app') THEN "
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE user_notification_settings "
        "TO tenderflow_app; "
        "DROP POLICY IF EXISTS tenderflow_app_full_access ON user_notification_settings; "
        "CREATE POLICY tenderflow_app_full_access ON user_notification_settings "
        "FOR ALL TO tenderflow_app USING (true) WITH CHECK (true); "
        "END IF; END $$"
    )


def downgrade() -> None:
    if not _is_postgres():
        return
    op.execute("DROP TABLE IF EXISTS user_notification_settings")
    for tabla, columna in COLUMNAS:
        op.drop_column(tabla, columna)
