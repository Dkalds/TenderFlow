"""v245: los certificados ENS de empresas, del registro público del CCN.

Revision ID: v245_certificados_ens
Revises: v244_derivar_ml_por_lote
Create Date: 2027-01-02

``certificados_ens``: una fila por sistema certificado, sustituidas enteras en cada
lectura semanal (``scraper/registro_ens.py``). Solo personas jurídicas: ni autónomos
ni entidades públicas.

``caduca_en`` cuenta ya la prórroga, si la hay.
"""

from alembic import op

revision = "v245_certificados_ens"
down_revision = "v244_derivar_ml_por_lote"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE TABLE IF NOT EXISTS certificados_ens ("
        " certificado_id TEXT PRIMARY KEY,"
        " nif TEXT NOT NULL,"
        " nombre TEXT NOT NULL,"
        " domicilio TEXT,"
        " localidad TEXT,"
        " web TEXT,"
        " categoria TEXT NOT NULL CHECK (categoria IN ('BASICA', 'MEDIA', 'ALTA')),"
        " concedido_en DATE NOT NULL,"
        " caduca_en DATE NOT NULL,"
        " leido_en TIMESTAMPTZ NOT NULL DEFAULT now()"
        ")"
    )
    op.execute("CREATE INDEX IF NOT EXISTS idx_certificados_ens_nif ON certificados_ens (nif)")
    op.execute("ALTER TABLE certificados_ens ENABLE ROW LEVEL SECURITY")
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN "
        "REVOKE ALL ON TABLE certificados_ens FROM anon; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN "
        "REVOKE ALL ON TABLE certificados_ens FROM authenticated; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tenderflow_app') THEN "
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE certificados_ens TO tenderflow_app; "
        "DROP POLICY IF EXISTS tenderflow_app_full_access ON certificados_ens; "
        "CREATE POLICY tenderflow_app_full_access ON certificados_ens "
        "FOR ALL TO tenderflow_app USING (true) WITH CHECK (true); "
        "END IF; END $$"
    )


def downgrade() -> None:
    op.execute("DROP TABLE IF EXISTS certificados_ens")
