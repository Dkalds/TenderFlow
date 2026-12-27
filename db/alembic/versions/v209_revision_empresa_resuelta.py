"""v209: la cola de empresas dudosas guarda a qué ficha fue a parar cada decisión.

Revision ID: v209_revision_empresa_resuelta
Revises: v208_mv_canonicas_relanzamiento_pscp
Create Date: 2026-12-26

``empresa_review_queue`` pasa a decidirla una regla, y una decisión automática
tiene que poder deshacerse. Para «unir» la fila ya decía con quién
(``candidato_empresa_id``); para «separar» no quedaba escrito qué ficha se creó o
se reutilizó, y sin eso no se sabe de dónde mover los contratos.

``NULL`` en todo lo resuelto antes de esta revisión: lo decidió una persona y no
se deshace desde la cola.

**Antes del código.** ``apply_review`` y la resolución de entidades escriben la
columna: sin ella falla la ingesta. Los preflight del deploy y de la ingesta paran
si falta la revisión.

Coste: ``ADD COLUMN`` sin default no reescribe la tabla, y la FK se valida contra
unas 3.000 filas a ``NULL``. ``ON DELETE SET NULL``: borrar una ficha no borra el
rastro de la decisión. ``lock_timeout`` para no esperar detrás de una lectura
larga y parar, mientras, a todas las demás.

Downgrade: borra la columna; las decisiones automáticas dejan de poder deshacerse.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "v209_revision_empresa_resuelta"
down_revision: str | Sequence[str] | None = "v208_mv_canonicas_relanzamiento_pscp"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.execute("SET lock_timeout = '30s'")
    op.execute(
        "ALTER TABLE empresa_review_queue ADD COLUMN IF NOT EXISTS empresa_resuelta_id "
        "INTEGER REFERENCES empresas(empresa_id) ON DELETE SET NULL"
    )
    op.execute("RESET lock_timeout")


def downgrade() -> None:
    op.execute("SET lock_timeout = '30s'")
    op.execute("ALTER TABLE empresa_review_queue DROP COLUMN IF EXISTS empresa_resuelta_id")
    op.execute("RESET lock_timeout")
