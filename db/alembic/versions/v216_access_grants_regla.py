"""v216: qué regla concedió un acceso, cuando no lo concedió una persona.

Revision ID: v216_access_grants_regla
Revises: v215_supresion_de_correo
Create Date: 2026-12-26

RFC 2026-12-26-conceder-acceso-automatico. ``access_grants.granted_by`` es FK a
``users`` y una regla no es un usuario: con ``granted_by`` a ``NULL`` la consola
no distinguía «lo concedió la regla» de «no se registró quién». La columna nueva
lleva ``auto:<regla>`` y es ``NULL`` en toda concesión humana.

DIALECT-GUARDED: solo actúa en Postgres.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "v216_access_grants_regla"
down_revision: str | Sequence[str] | None = "v215_supresion_de_correo"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if not _is_postgres():
        return
    # Anulable y sin default: no reescribe la tabla.
    op.add_column("access_grants", sa.Column("granted_by_rule", sa.Text, nullable=True))


def downgrade() -> None:
    if not _is_postgres():
        return
    op.drop_column("access_grants", "granted_by_rule")
