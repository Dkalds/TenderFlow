"""v210: estado de los reportes «este dato está mal» de ``ml_feedback``.

Revision ID: v210_reportes_dato_estado
Revises: v207_adj_nif_normalizado_indice
Create Date: 2026-12-26

Los reportes de los usuarios son filas de ``ml_feedback`` con
``source = 'reporte:<tipo>'``. Hasta aquí no guardaban si alguien los había
atendido, así que la lista solo podía decir «recibidos». El paso
``reportes_dato`` del cierre los contrasta con la fuente y necesita dejar qué
decidió, por qué y cuándo:

- ``reporte_estado``: NULL mientras está abierto; después ``corregido``,
  ``coincide_con_la_fuente`` o ``no_contrastable``.
- ``reporte_resuelto_por``: ``auto:<regla>``, o el id de quien lo cerró a mano.
- ``reporte_resuelto_en``: ISO UTC, como ``created_at``.
- ``reporte_intentos``: veces que se intentó contrastar sin poder.
- ``reporte_huella``: SHA-256 del valor que tenía el dato al reportarlo. La
  huella y no el valor: el adjudicatario puede ser una persona física, y copiar
  su NIF aquí duplicaría un dato personal sin necesidad.

Columnas de una tabla que ya existe, sin valor por defecto que obligue a
reescribirla: el ``ALTER`` es instantáneo. El código anterior las ignora; el
nuevo las necesita, así que se aplica **antes** de desplegar.

DIALECT-GUARDED: solo actúa en Postgres.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "v210_reportes_dato_estado"
down_revision: str | Sequence[str] | None = "v207_adj_nif_normalizado_indice"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_CHECK = "ck_ml_feedback_reporte_estado"


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if not _is_postgres():
        return
    op.execute(
        "ALTER TABLE ml_feedback "
        "ADD COLUMN IF NOT EXISTS reporte_estado TEXT, "
        "ADD COLUMN IF NOT EXISTS reporte_resuelto_por TEXT, "
        "ADD COLUMN IF NOT EXISTS reporte_resuelto_en TEXT, "
        "ADD COLUMN IF NOT EXISTS reporte_intentos INTEGER NOT NULL DEFAULT 0, "
        "ADD COLUMN IF NOT EXISTS reporte_huella TEXT"
    )
    op.execute(f"ALTER TABLE ml_feedback DROP CONSTRAINT IF EXISTS {_CHECK}")
    op.execute(
        f"ALTER TABLE ml_feedback ADD CONSTRAINT {_CHECK} CHECK (reporte_estado IN "
        "('corregido', 'coincide_con_la_fuente', 'no_contrastable')) NOT VALID"
    )
    op.execute(f"ALTER TABLE ml_feedback VALIDATE CONSTRAINT {_CHECK}")


def downgrade() -> None:
    if not _is_postgres():
        return
    op.execute(
        f"ALTER TABLE ml_feedback DROP CONSTRAINT IF EXISTS {_CHECK}, "
        "DROP COLUMN IF EXISTS reporte_huella, "
        "DROP COLUMN IF EXISTS reporte_intentos, "
        "DROP COLUMN IF EXISTS reporte_resuelto_en, "
        "DROP COLUMN IF EXISTS reporte_resuelto_por, "
        "DROP COLUMN IF EXISTS reporte_estado"
    )
