"""El historial incluye descartes restaurados, fuera del índice único de v225."""

from alembic import op

revision = "v229_radar_historial"
down_revision = "v228_matriz_oferta"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("SET lock_timeout = '30s'")
        # Un CREATE CONCURRENTLY interrumpido puede dejar un índice INVALID.
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS idx_radar_historial")
        op.execute(
            "CREATE INDEX CONCURRENTLY idx_radar_historial "
            "ON radar_dismissals (user_id, organization_id, created_at DESC)"
        )
        op.execute("RESET lock_timeout")


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("SET lock_timeout = '30s'")
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS idx_radar_historial")
        op.execute("RESET lock_timeout")
