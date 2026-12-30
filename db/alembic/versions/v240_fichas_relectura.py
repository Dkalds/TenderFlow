"""v240: ``tender_fact_sheets.relectura_*_at`` — qué fichas toca releer y desde cuándo.

Revision ID: v240_fichas_relectura
Revises: v237_llm_modelos
Create Date: 2026-12-30

Las fichas «a revisar» o fallidas se vuelven a leer solas, unas pocas por noche
(ADR-046). Dos marcas:

- ``relectura_pedida_at``: alguien abrió la ficha. Las de licitaciones vencidas son más
  de mil y casi nadie las mira: solo entran por aquí.
- ``relectura_intentada_at``: la última vez que se volvió a leer sin dejarla bien. Un
  fallo no toca la ficha guardada ni su ``updated_at``, y sin esta marca las mismas
  veinte ocuparían el lote cada noche.

**Antes del código**: guardar una ficha escribe la segunda, ``GET /ficha-pliego`` la
primera, y el selector nocturno lee las dos.

``ADD COLUMN`` sin default no reescribe la tabla; ``lock_timeout`` para no esperar
detrás del lote de fichas. Downgrade: borra las columnas.

DIALECT-GUARDED: solo actúa en Postgres.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "v240_fichas_relectura"
down_revision: str | None = "v237_llm_modelos"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

TABLA = "tender_fact_sheets"
COLUMNAS = ("relectura_pedida_at", "relectura_intentada_at")


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if not _is_postgres():
        return
    op.execute("SET lock_timeout = '30s'")
    for columna in COLUMNAS:
        op.add_column(TABLA, sa.Column(columna, sa.DateTime(timezone=True)))
    op.execute("RESET lock_timeout")


def downgrade() -> None:
    if not _is_postgres():
        return
    for columna in COLUMNAS:
        op.drop_column(TABLA, columna)
