"""v230: reglas de vigilancia multi-valor, exclusiones y webhook por regla.

Revision ID: v230_watchlist_multivalor_y_webhook
Revises: v229_radar_historial
Create Date: 2026-12-29

Hasta ahora ``watchlist_rules`` admitía un único valor escalar en ``ccaa``,
``provincia``, ``cpv`` y ``tecnologia``: declarar dos comunidades descartaba el
filtro geográfico al crear alertas por defecto, y no había forma de excluir
órganos o CPV concretos ni de enrutar una regla compartida a un canal concreto
de Slack/Teams (``webhooks.id``).

Todas las columnas nuevas admiten ``NULL`` y no reescriben la tabla. Las
columnas escalares previas se conservan íntegras para compatibilidad. La FK de
``webhook_id`` se crea ``NOT VALID`` y se valida aparte con ``lock_timeout``.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "v230_watchlist_multivalor_y_webhook"
down_revision: str | Sequence[str] | None = "v229_radar_historial"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COLUMNAS = (
    ("ccaas", "TEXT[]"),
    ("provincias", "TEXT[]"),
    ("cpvs", "TEXT[]"),
    ("tecnologias", "TEXT[]"),
    ("excluir_organos", "TEXT[]"),
    ("excluir_cpvs", "TEXT[]"),
    ("webhook_id", "INTEGER"),
)


def upgrade() -> None:
    op.execute("SET lock_timeout = '30s'")
    for nombre, tipo in _COLUMNAS:
        op.execute(f"ALTER TABLE watchlist_rules ADD COLUMN IF NOT EXISTS {nombre} {tipo}")
    op.execute(
        """
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM pg_constraint
                WHERE conname = 'fk_watchlist_rules_webhook_id'
                  AND conrelid = 'watchlist_rules'::regclass
            ) THEN
                ALTER TABLE watchlist_rules
                ADD CONSTRAINT fk_watchlist_rules_webhook_id
                FOREIGN KEY (webhook_id) REFERENCES webhooks(id) ON DELETE SET NULL NOT VALID;
            END IF;
        END $$;
        """
    )
    op.execute("ALTER TABLE watchlist_rules VALIDATE CONSTRAINT fk_watchlist_rules_webhook_id")
    op.execute("RESET lock_timeout")


def downgrade() -> None:
    op.execute("SET lock_timeout = '30s'")
    op.execute(
        "ALTER TABLE watchlist_rules DROP CONSTRAINT IF EXISTS fk_watchlist_rules_webhook_id"
    )
    for nombre, _tipo in _COLUMNAS:
        op.execute(f"ALTER TABLE watchlist_rules DROP COLUMN IF EXISTS {nombre}")
    op.execute("RESET lock_timeout")
