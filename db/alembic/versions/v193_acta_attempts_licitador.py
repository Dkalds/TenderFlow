"""v193: tope de reintentos del acta y búsqueda por licitador en las puntuaciones.

Revision ID: v193_acta_attempts_licitador
Revises: v192_api_keys_validar_dueno
Create Date: 2026-11-30

Qué corrige
-----------
Dos ``shortcut:`` de ``db/repositories/puntuaciones_acta.py`` que impiden leer
actas más allá de las oportunidades:

* ``acta_extracciones.attempts``: ``expedientes_pendientes`` reencolaba en cada
  pasada, sin tope, los ``error`` y los ``sin_tabla`` con actas por descargar.
  Igual que ``tender_fact_sheets.attempts`` (v187), cuenta las lecturas
  seguidas que acabaron en ``error`` o ``sin_tabla`` y vuelve a 0 con ``ok`` o
  ``sin_acta``; el selector deja de reencolar al llegar al tope, salvo que
  cambie un acta del expediente.
* ``idx_acta_puntuaciones_licitador``: ``puntuaciones_de_licitadores`` (perfil
  de competidor, CU-18) filtra por ``licitador_normalizado`` y el único índice
  de la tabla empezaba por ``licitacion_id``: recorría la tabla entera.

Las filas existentes nacen con 0: no hay historial de intentos.

**Antes del código.** ``PuntuacionesActaRepository.guardar`` escribe
``attempts``: desplegado sin esta revisión, cada lectura del acta falla en el
``INSERT``. Se aplica con ``migrate.yml`` antes del despliegue del worker.

Coste
-----
``ADD COLUMN ... NOT NULL DEFAULT 0`` con default constante no reescribe la
tabla (Postgres ≥ 11). El índice va **sin** ``CONCURRENTLY``, dentro de la
transacción de la revisión: medido el 2026-11-30, ``acta_puntuaciones`` tiene 0
filas, así que el ``SHARE`` lock dura un instante, y a cambio un fallo no deja
un índice ``INVALID`` y se deshace junto con la columna. Si la revisión se
aplicara con la tabla ya llena, pasarla a ``CONCURRENTLY`` como ``v188``.
``lock_timeout`` para no esperar detrás de una lectura del acta en curso.

Downgrade: borra el índice y la columna.

DIALECT-GUARDED: solo actúa en Postgres.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "v193_acta_attempts_licitador"
down_revision: str | None = "v192_api_keys_validar_dueno"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

INDICE = "idx_acta_puntuaciones_licitador"


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if not _is_postgres():
        return
    op.execute("SET lock_timeout = '30s'")
    op.add_column(
        "acta_extracciones",
        sa.Column("attempts", sa.Integer(), nullable=False, server_default=sa.text("0")),
    )
    op.create_index(INDICE, "acta_puntuaciones", ["licitador_normalizado"])
    op.execute("RESET lock_timeout")


def downgrade() -> None:
    if not _is_postgres():
        return
    op.drop_index(INDICE, table_name="acta_puntuaciones")
    op.drop_column("acta_extracciones", "attempts")
