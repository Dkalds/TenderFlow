"""v258: índices parciales de los sistemas dinámicos y de los contratos basados.

Revision ID: v258_lic_sda_indice
Revises: v257_lic_abiertas_sin_plazo
Create Date: 2027-01-02

Lo abierto de Licitaciones incluye los SDA que siguen vivos aunque su estado diga
adjudicado (``db.sql_fragments.SDA_VIVOS_SQL``), y cada búsqueda los busca. Son 126 filas
de 142.000: sin índice, encontrarlas lee la tabla entera (0,8 s en producción frente a
0,1 s sin ellas, 2027-01-02).

Los basados de un órgano los cuenta ``db.repositories.marcos.negocio`` para toda la página
de marcos a la vez. Con sesenta y siete órganos, Postgres prefería leer la tabla entera a
buscarlos por ``idx_lic_organo_id`` (89 ms frente a 14 ms en local con 100.000 filas).

Solo índices: no cambia filas. Downgrade: los borra.
"""

from __future__ import annotations

from alembic import op

revision: str = "v258_lic_sda_indice"
down_revision: str | None = "v257_lic_abiertas_sin_plazo"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

_INDICES = {
    "idx_lic_sda": "(id_externo) WHERE sistema_contratacion = 'sda'",
    "idx_lic_basados_organo": (
        "(organo_id) WHERE sistema_contratacion IN ('basado_marco', 'basado_sda')"
    ),
}


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    with op.get_context().autocommit_block():
        op.execute("SET lock_timeout = '30s'")
        for nombre, sobre in _INDICES.items():
            # Un CREATE CONCURRENTLY interrumpido puede dejar un índice INVALID.
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {nombre}")
            op.execute(f"CREATE INDEX CONCURRENTLY {nombre} ON licitaciones {sobre}")
        op.execute("RESET lock_timeout")


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    with op.get_context().autocommit_block():
        op.execute("SET lock_timeout = '30s'")
        for nombre in _INDICES:
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {nombre}")
        op.execute("RESET lock_timeout")
