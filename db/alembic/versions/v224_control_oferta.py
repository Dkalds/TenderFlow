"""Revisiones de la oferta y esfuerzo de preventa, privados de la organización."""

from alembic import op

revision = "v224_control_oferta"
down_revision = "v223_alertas_equipo"
branch_labels = None
depends_on = None
TABLAS_CORPORATIVAS = ("pursuit_reviews",)


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute(
        "CREATE TABLE pursuit_reviews ("
        " organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,"
        " pursuit_id INTEGER NOT NULL REFERENCES pursuits(id) ON DELETE CASCADE,"
        " revision INTEGER NOT NULL CHECK (revision > 0),"
        " actor_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL,"
        " created_at TIMESTAMPTZ NOT NULL DEFAULT now(),"
        " huella TEXT NOT NULL, confirmada BOOLEAN NOT NULL, firma BOOLEAN NOT NULL,"
        " excepcion TEXT, justificante_id INTEGER, oferta_id INTEGER,"
        " horas NUMERIC(9,2) CHECK (horas >= 0),"
        " coste_eur NUMERIC(14,2) CHECK (coste_eur >= 0),"
        " coste_real_eur NUMERIC(14,2) CHECK (coste_real_eur >= 0),"
        " PRIMARY KEY (organization_id, pursuit_id, revision))"
    )
    op.execute("ALTER TABLE pursuit_reviews ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE pursuit_reviews FORCE ROW LEVEL SECURITY")
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN "
        "REVOKE ALL ON pursuit_reviews FROM anon; END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN "
        "REVOKE ALL ON pursuit_reviews FROM authenticated; END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tenderflow_app') THEN "
        "GRANT SELECT, INSERT ON pursuit_reviews TO tenderflow_app; END IF; END $$"
    )
    tenant = "organization_id = (SELECT NULLIF(current_setting('app.organization_id', true), '')::integer)"
    for nombre, modo in (("tenant_scope", "PERMISSIVE"), ("tenant_guard", "RESTRICTIVE")):
        op.execute(
            f"CREATE POLICY {nombre}_pursuit_reviews ON pursuit_reviews AS {modo} "
            f"FOR ALL USING ({tenant}) WITH CHECK ({tenant})"
        )


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("DROP TABLE pursuit_reviews")
