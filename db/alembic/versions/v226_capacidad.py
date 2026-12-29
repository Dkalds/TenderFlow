"""Estimaciones de oferta y disponibilidad privada de cada miembro."""

from alembic import op

revision = "v226_capacidad"
down_revision = "v225_radar_equipo"
branch_labels = None
depends_on = None
TABLAS_CORPORATIVAS = ("pursuit_capacity",)


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("SET LOCAL lock_timeout = '30s'")
    op.execute(
        "ALTER TABLE pursuit_tasks ADD COLUMN horas_estimadas NUMERIC(7,2), "
        "ADD COLUMN dependencias INTEGER[] NOT NULL DEFAULT '{}', "
        "ADD CONSTRAINT ck_pursuit_tasks_horas CHECK (horas_estimadas BETWEEN 0.01 AND 10000) NOT VALID"
    )
    op.execute("ALTER TABLE pursuit_tasks VALIDATE CONSTRAINT ck_pursuit_tasks_horas")
    op.execute(
        "CREATE TABLE pursuit_capacity ("
        " organization_id INTEGER NOT NULL, user_id INTEGER NOT NULL,"
        " horas_semanales NUMERIC(5,2) CHECK (horas_semanales BETWEEN 0 AND 120),"
        " ausencias DATE[] NOT NULL DEFAULT '{}',"
        " PRIMARY KEY (organization_id, user_id),"
        " FOREIGN KEY (organization_id, user_id) REFERENCES "
        " organization_memberships(organization_id, user_id) ON DELETE CASCADE)"
    )
    op.execute("ALTER TABLE pursuit_capacity ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE pursuit_capacity FORCE ROW LEVEL SECURITY")
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN "
        "REVOKE ALL ON pursuit_capacity FROM anon; END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN "
        "REVOKE ALL ON pursuit_capacity FROM authenticated; END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tenderflow_app') THEN "
        "GRANT SELECT, INSERT, UPDATE ON pursuit_capacity TO tenderflow_app; END IF; END $$"
    )
    tenant = "organization_id = (SELECT NULLIF(current_setting('app.organization_id', true), '')::integer)"
    for nombre, modo in (("tenant_scope", "PERMISSIVE"), ("tenant_guard", "RESTRICTIVE")):
        op.execute(
            f"CREATE POLICY {nombre}_pursuit_capacity ON pursuit_capacity AS {modo} "
            f"FOR ALL USING ({tenant}) WITH CHECK ({tenant})"
        )


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute("DROP TABLE pursuit_capacity")
    op.execute("ALTER TABLE pursuit_tasks DROP COLUMN dependencias, DROP COLUMN horas_estimadas")
