"""v206: autovacuum de ``adjudicaciones`` al 2 %, como ``licitaciones`` desde ``v144``.

Revision ID: v206_autovacuum_adjudicaciones
Revises: v205_mv_canonicas_relanzamiento
Create Date: 2026-12-26

Por qué
-------
La ingesta borra y reinserta las adjudicaciones de cada expediente que la fuente
reenvía. Con el umbral por defecto (20 %) la tabla acumula unas 27.000 filas
muertas antes de limpiarse: en producción, medido el 2026-12-26, llevaba 22.736
para 135.039 vivas y siete días sin pasar.

Mientras tanto el mapa de visibilidad está a medias (6.226 de 8.915 páginas) y
los *Index Only Scan* leen también la tabla: 1.545 visitas al heap para 3.492
filas en el cruce con ``licitaciones``. Al 2 % limpia cada ~2.750 filas muertas,
que a ese ritmo es alrededor de una vez al día.

El umbral de inserciones, que ``v144`` también baja, se queda por defecto: aquí
el de filas muertas (~2.750) salta mucho antes que el de insertadas (~28.000).
Una carga que solo inserte expedientes nuevos no lo adelanta.

Qué no hace
-----------
``idx_lts_tecnologia`` (154 MB, 9 usos) parecía sobrar y se queda: es el que
resuelve ``tecnologia_predicha`` con ``min_proba_tech``. Impidiendo su uso, la
misma consulta toca 36.000 páginas en vez de 7.500.

``ALTER TABLE ... SET`` de un parámetro de autovacuum no reescribe la tabla ni
bloquea lecturas o escrituras.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "v206_autovacuum_adjudicaciones"
down_revision: str | Sequence[str] | None = "v205_mv_canonicas_relanzamiento"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if not _is_postgres():
        return
    op.execute("SET LOCAL lock_timeout = '30s'")
    op.execute("ALTER TABLE adjudicaciones SET (autovacuum_vacuum_scale_factor = 0.02)")


def downgrade() -> None:
    if not _is_postgres():
        return
    op.execute("SET LOCAL lock_timeout = '30s'")
    op.execute("ALTER TABLE adjudicaciones RESET (autovacuum_vacuum_scale_factor)")
