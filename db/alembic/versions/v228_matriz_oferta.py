"""Conservar la matriz documental y los supuestos junto a cada revisión privada."""

from alembic import op

revision = "v228_matriz_oferta"
down_revision = "v227_vigilancia"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("SET LOCAL lock_timeout = '30s'")
    op.execute(
        "ALTER TABLE pursuit_reviews ADD COLUMN evidencias JSONB NOT NULL DEFAULT '{}', "
        "ADD COLUMN doble BOOLEAN NOT NULL DEFAULT FALSE, "
        "ADD COLUMN segunda BOOLEAN NOT NULL DEFAULT FALSE, ADD COLUMN escenario JSONB"
    )


def downgrade() -> None:
    op.execute(
        "ALTER TABLE pursuit_reviews DROP COLUMN evidencias, DROP COLUMN doble, "
        "DROP COLUMN segunda, DROP COLUMN escenario"
    )
