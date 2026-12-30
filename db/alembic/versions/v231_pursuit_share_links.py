"""v231: enlaces compartibles revocables y con caducidad para la vista de comité.

Revision ID: v231_pursuit_share_links
Revises: v230_watchlist_multivalor_y_webhook
Create Date: 2026-12-29

Permite compartir el dossier de comité de una oportunidad (CU-40) con dirección
o socios de UTE sin cuenta en la plataforma, mediante un token de un solo
vistazo cuyo hash SHA-256 se guarda aquí. Nunca expone costes internos ni
márgenes (CU-44).
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "v231_pursuit_share_links"
down_revision: str | Sequence[str] | None = "v230_watchlist_multivalor_y_webhook"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _proteger_tabla() -> None:
    """Data API cerrada y permisos para el rol runtime ``tenderflow_app``.

    Sin ``FORCE ROW LEVEL SECURITY`` por tenant: un enlace compartido anónimo
    se resuelve por ``token_hash`` antes de conocer ``organization_id`` (mismo
    criterio que ``organization_invitations`` en ``test_rls_tenant_scope_integration``).
    Una vez resuelto, ``leer_dossier_compartido`` abre ``tenant_scope(org_id)``.
    """
    op.execute("ALTER TABLE pursuit_share_links ENABLE ROW LEVEL SECURITY")
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN "
        "REVOKE ALL ON TABLE pursuit_share_links FROM anon; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN "
        "REVOKE ALL ON TABLE pursuit_share_links FROM authenticated; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tenderflow_app') THEN "
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE pursuit_share_links TO tenderflow_app; "
        "GRANT USAGE, SELECT ON SEQUENCE pursuit_share_links_id_seq TO tenderflow_app; "
        "DROP POLICY IF EXISTS tenderflow_app_full_access ON pursuit_share_links; "
        "CREATE POLICY tenderflow_app_full_access ON pursuit_share_links "
        "FOR ALL TO tenderflow_app USING (true) WITH CHECK (true); "
        "END IF; END $$"
    )


def upgrade() -> None:
    op.execute("SET lock_timeout = '30s'")
    op.execute(
        """
        CREATE TABLE IF NOT EXISTS pursuit_share_links (
            id BIGSERIAL PRIMARY KEY,
            pursuit_id INTEGER NOT NULL REFERENCES pursuits(id) ON DELETE CASCADE,
            organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,
            token_hash TEXT NOT NULL UNIQUE,
            etiqueta TEXT,
            created_by INTEGER REFERENCES users(id) ON DELETE SET NULL,
            created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
            expires_at TIMESTAMPTZ NOT NULL,
            revoked_at TIMESTAMPTZ
        )
        """
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS idx_pursuit_share_links_pursuit "
        "ON pursuit_share_links (pursuit_id, organization_id)"
    )
    _proteger_tabla()
    op.execute("RESET lock_timeout")


def downgrade() -> None:
    op.execute("SET lock_timeout = '30s'")
    op.execute("DROP TABLE IF EXISTS pursuit_share_links")
    op.execute("RESET lock_timeout")
