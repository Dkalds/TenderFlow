"""v220: retira la tabla ``mat_clusters``.

Revision ID: v220_retirar_mat_clusters
Revises: v219_totp_ultimo_contador
Create Date: 2026-12-28

Guardaba el clúster de cada licitación (TF-IDF + KMeans), recalculado entero en
cada pasada. Dejó de calcularse el 2026-11-08 porque nadie la leía (ADR-026,
addenda de 2026-11-08 y 2026-12-28).

Medido en producción el 2026-12-28: unas 22.500 filas y 9 MB, sin lecturas desde
el 2026-11-09, y sin claves foráneas, vistas, funciones ni disparadores que
dependan de ella. A diferencia de ``v202``, se borra con filas: son derivadas y
llevan desde entonces congeladas.

El código anterior tampoco la usa, así que puede aplicarse antes de desplegar. Aun
así espera a una persona: un ``DROP`` no es aditivo (ADR-042).

Downgrade: recrea la tabla vacía. Las filas no vuelven, y el código que las
calculaba ya no existe.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "v220_retirar_mat_clusters"
down_revision: str | Sequence[str] | None = "v219_totp_ultimo_contador"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("SET lock_timeout = '30s'")
    op.execute("DROP TABLE IF EXISTS mat_clusters")
    op.execute("RESET lock_timeout")


def downgrade() -> None:
    op.execute(
        "CREATE TABLE IF NOT EXISTS mat_clusters ("
        "id_externo TEXT NOT NULL, "
        "cluster_id INTEGER NOT NULL, "
        "cluster_label TEXT NOT NULL, "
        "updated_at TEXT NOT NULL, "
        "PRIMARY KEY (id_externo))"
    )
    op.execute("CREATE INDEX IF NOT EXISTS idx_mat_clusters_cluster ON mat_clusters (cluster_id)")
    op.execute("ALTER TABLE mat_clusters ENABLE ROW LEVEL SECURITY")
