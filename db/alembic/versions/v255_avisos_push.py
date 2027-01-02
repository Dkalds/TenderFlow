"""v255: avisos en el móvil y en el escritorio (Web Push).

Revision ID: v255_avisos_push
Revises: v254_pago_y_subcontratacion
Create Date: 2027-01-02

- ``push_subscriptions``: un navegador de una persona que pidió los avisos.
  ``endpoint`` es la dirección que da el servicio push del navegador y ``p256dh`` y
  ``auth`` cifran lo que se le manda (RFC 8291). ``session_hash`` es la última sesión que
  se abrió en él: cerrarla borra la fila (``db/sessions.py``), y que caduque no, hasta que
  se purga 30 días después y el dispositivo se va con ella.
- ``user_notifications.push_titulo`` y ``push_at``: qué se dice en el dispositivo y
  cuándo salió. Van en la fila de la campana porque su índice único ya impide repetir un
  hecho. Sin título, ese aviso no sale del navegador.

``ADD COLUMN`` sin default no reescribe la tabla. El índice es parcial, vacío al crearse,
y va ``CONCURRENTLY`` porque la tabla ya tiene filas. Downgrade: borra lo añadido.

DIALECT-GUARDED: solo actúa en Postgres.
"""

from __future__ import annotations

from alembic import op

revision: str = "v255_avisos_push"
down_revision: str | None = "v254_pago_y_subcontratacion"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _descartar_si_invalido(nombre: str) -> None:
    """Tira ``nombre`` si existe como ``INVALID`` (un ``CONCURRENTLY`` fallido)."""
    fila = (
        op.get_bind()
        .exec_driver_sql(
            "SELECT i.indisvalid FROM pg_index i "
            "JOIN pg_class c ON c.oid = i.indexrelid WHERE c.relname = %s",
            (nombre,),
        )
        .fetchone()
    )
    if fila is not None and not fila[0]:
        op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {nombre}")


def upgrade() -> None:
    if not _is_postgres():
        return
    op.execute("SET lock_timeout = '30s'")
    op.execute("ALTER TABLE user_notifications ADD COLUMN IF NOT EXISTS push_titulo TEXT")
    op.execute("ALTER TABLE user_notifications ADD COLUMN IF NOT EXISTS push_at TIMESTAMPTZ")
    op.execute(
        "CREATE TABLE IF NOT EXISTS push_subscriptions ("
        " id INTEGER GENERATED ALWAYS AS IDENTITY PRIMARY KEY,"
        " user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,"
        " session_hash TEXT NOT NULL REFERENCES sessions(token_hash) ON DELETE CASCADE,"
        " endpoint TEXT NOT NULL UNIQUE,"
        " p256dh TEXT NOT NULL,"
        " auth TEXT NOT NULL,"
        " created_at TIMESTAMPTZ NOT NULL DEFAULT now(),"
        " ultimo_envio_at TIMESTAMPTZ"
        ")"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_push_subscriptions_user ON push_subscriptions (user_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_push_subscriptions_session "
        "ON push_subscriptions (session_hash)"
    )
    op.execute("RESET lock_timeout")
    op.execute("ALTER TABLE push_subscriptions ENABLE ROW LEVEL SECURITY")
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN "
        "REVOKE ALL ON TABLE push_subscriptions FROM anon; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN "
        "REVOKE ALL ON TABLE push_subscriptions FROM authenticated; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tenderflow_app') THEN "
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE push_subscriptions TO tenderflow_app; "
        "DROP POLICY IF EXISTS tenderflow_app_full_access ON push_subscriptions; "
        "CREATE POLICY tenderflow_app_full_access ON push_subscriptions "
        "FOR ALL TO tenderflow_app USING (true) WITH CHECK (true); "
        "END IF; END $$"
    )
    with op.get_context().autocommit_block():
        op.execute("SET lock_timeout = '30s'")
        _descartar_si_invalido("ix_user_notifications_push_pendiente")
        op.execute(
            "CREATE INDEX CONCURRENTLY IF NOT EXISTS ix_user_notifications_push_pendiente "
            "ON user_notifications (user_id) WHERE push_titulo IS NOT NULL AND push_at IS NULL"
        )
        op.execute("RESET lock_timeout")


def downgrade() -> None:
    if not _is_postgres():
        return
    op.execute("DROP TABLE IF EXISTS push_subscriptions")
    op.execute("ALTER TABLE user_notifications DROP COLUMN IF EXISTS push_titulo")
    op.execute("ALTER TABLE user_notifications DROP COLUMN IF EXISTS push_at")
