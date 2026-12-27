"""v219: ``totp_secrets`` recuerda el último código aceptado.

Revision ID: v219_totp_ultimo_contador
Revises: v218_costes_y_biblioteca
Create Date: 2026-12-27

Un código TOTP valía tantas veces como se presentara mientras durase su ventana
(±1 período, unos 90 segundos): quien lo viera teclear podía usarlo también.
RFC 6238 §5.2 exige que valga una sola.

``last_counter`` es el período (``segundos Unix // 30``) del último código
aceptado; ``db.totp.use_totp_code`` solo acepta uno posterior. ``NULL`` es
«ninguno todavía»: las altas que ya existen siguen valiendo y gastan su primer
código la próxima vez que se use.

**Antes del código.** Verificar un código y dar de alta un segundo factor
escriben la columna: desplegado sin esta revisión, las dos cosas fallan.

Coste: ``ADD COLUMN`` sin default no reescribe la tabla. ``lock_timeout`` para no
esperar detrás de una lectura larga y parar, mientras, a todas las demás.

Downgrade: borra la columna; los códigos vuelven a valer toda su ventana.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "v219_totp_ultimo_contador"
down_revision: str | Sequence[str] | None = "v218_costes_y_biblioteca"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("SET lock_timeout = '30s'")
    op.execute("ALTER TABLE totp_secrets ADD COLUMN IF NOT EXISTS last_counter BIGINT")
    op.execute("RESET lock_timeout")


def downgrade() -> None:
    op.execute("SET lock_timeout = '30s'")
    op.execute("ALTER TABLE totp_secrets DROP COLUMN IF EXISTS last_counter")
    op.execute("RESET lock_timeout")
