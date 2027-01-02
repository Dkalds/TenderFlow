"""v249: índice de las licitaciones abiertas que no publican plazo.

Revision ID: v249_lic_abiertas_sin_plazo
Revises: v248_lic_ml_tecnologias_tokens_gin
Create Date: 2027-01-02

Las reglas de alerta también casan con lo abierto sin fecha límite publicado en el
último año. Sin este índice, cada recuento leía los 90.131 registros sin plazo para
quedarse con 1.213 (producción, 2027-01-02: 124 de los 139 ms de la consulta).

Los estados van en el orden de ``shared.estados.ESTADOS_CERRADOS``: Postgres solo usa
el índice si la condición de la consulta es la misma lista.
"""

from alembic import op

revision = "v249_lic_abiertas_sin_plazo"
down_revision = "v248_lic_ml_tecnologias_tokens_gin"
branch_labels = None
depends_on = None


def upgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("SET lock_timeout = '30s'")
        # Un CREATE CONCURRENTLY interrumpido puede dejar un índice INVALID.
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS idx_lic_abiertas_sin_plazo")
        op.execute(
            "CREATE INDEX CONCURRENTLY idx_lic_abiertas_sin_plazo "
            "ON licitaciones (fecha_publicacion) "
            "WHERE fecha_limite IS NULL "
            "AND COALESCE(estado, '') NOT IN ('RES', 'ADJ', 'ANUL', 'AGR', 'EJEC')"
        )
        op.execute("RESET lock_timeout")


def downgrade() -> None:
    with op.get_context().autocommit_block():
        op.execute("SET lock_timeout = '30s'")
        op.execute("DROP INDEX CONCURRENTLY IF EXISTS idx_lic_abiertas_sin_plazo")
        op.execute("RESET lock_timeout")
