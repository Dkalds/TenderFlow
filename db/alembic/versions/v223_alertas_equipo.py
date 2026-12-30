"""v223: consentimiento individual y revisión de las reglas compartidas.

Ninguna alta implícita. La campana se reparte sin ámbito desde el outbox y la
portabilidad recorre las organizaciones de la persona: RLS como en v128.
El downgrade conserva las reglas y los avisos previos, no las suscripciones.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "v223_alertas_equipo"
down_revision: str | Sequence[str] | None = "v222_lote_base"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

TABLAS_CORPORATIVAS = ("watchlist_rule_members",)
_TENANT = (
    "NULLIF(current_setting('app.organization_id', true), '') IS NULL OR "
    "organization_id = NULLIF(current_setting('app.organization_id', true), '')::integer"
)


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("SET LOCAL lock_timeout = '30s'")
    op.execute("ALTER TABLE watchlist_rules ADD COLUMN IF NOT EXISTS ultimo_aviso_equipo BIGINT")
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_watchlist_rules_tenant "
        "ON watchlist_rules (id, organization_id)"
    )
    op.execute(
        "CREATE TABLE IF NOT EXISTS watchlist_rule_members ("
        " rule_id INTEGER NOT NULL, organization_id INTEGER NOT NULL, user_id INTEGER NOT NULL,"
        " suscrita_desde TIMESTAMPTZ NOT NULL DEFAULT clock_timestamp(),"
        " solo_urgentes BOOLEAN NOT NULL DEFAULT FALSE,"
        " responsable BOOLEAN NOT NULL DEFAULT FALSE,"
        " revisada_hasta BIGINT,"
        " escalado_desde TIMESTAMPTZ, escalar_el TIMESTAMPTZ, aviso_pendiente BIGINT,"
        " PRIMARY KEY (rule_id, user_id),"
        " FOREIGN KEY (rule_id, organization_id) REFERENCES watchlist_rules(id, organization_id)"
        " ON DELETE CASCADE,"
        " FOREIGN KEY (organization_id, user_id) REFERENCES organization_memberships"
        " (organization_id, user_id) ON DELETE CASCADE"
        ")"
    )
    op.execute(
        "CREATE UNIQUE INDEX IF NOT EXISTS uq_watchlist_rule_responsable "
        "ON watchlist_rule_members (rule_id) WHERE responsable"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_watchlist_rule_members_usuario "
        "ON watchlist_rule_members (user_id, organization_id)"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_watchlist_rule_members_escalar "
        "ON watchlist_rule_members (escalar_el) WHERE escalar_el IS NOT NULL"
    )
    op.execute("ALTER TABLE watchlist_rule_members ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE watchlist_rule_members FORCE ROW LEVEL SECURITY")
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN "
        "REVOKE ALL ON TABLE watchlist_rule_members FROM anon; END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN "
        "REVOKE ALL ON TABLE watchlist_rule_members FROM authenticated; END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tenderflow_app') THEN "
        "GRANT SELECT, INSERT, UPDATE, DELETE ON watchlist_rule_members TO tenderflow_app; "
        "END IF; END $$"
    )
    for nombre, modo in (("tenant_scope", "PERMISSIVE"), ("tenant_guard", "RESTRICTIVE")):
        politica = f"{nombre}_watchlist_rule_members"
        op.execute(f"DROP POLICY IF EXISTS {politica} ON watchlist_rule_members")
        op.execute(
            f"CREATE POLICY {politica} ON watchlist_rule_members AS {modo} FOR ALL "
            f"USING ({_TENANT}) WITH CHECK ({_TENANT})"
        )


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("SET LOCAL lock_timeout = '30s'")
    op.execute("DROP TABLE IF EXISTS watchlist_rule_members")
    op.execute("DROP INDEX IF EXISTS uq_watchlist_rules_tenant")
    op.execute("ALTER TABLE watchlist_rules DROP COLUMN IF EXISTS ultimo_aviso_equipo")
