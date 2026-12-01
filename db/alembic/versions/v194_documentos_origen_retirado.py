"""v194: ``documentos.origen`` y ``documentos.retirado_at``.

Revision ID: v194_documentos_origen_retirado
Revises: v193_acta_attempts_licitador
Create Date: 2026-11-30

Qué falla hoy
-------------
Un pliego que la plataforma de origen retira o sustituye se sigue presentando
como vigente: ``upsert_meta`` solo inserta y refresca, nunca da de baja lo que
la fuente ya no lista. La ficha, el asistente y las citas leen entonces la
versión vieja de un pliego rectificado.

Dar de baja exige saber **quién escribió cada fila**: una pasada solo puede
retirar lo suyo. El host de la URI no sirve. El 2026-11-30, 58 licitaciones
agregadas tenían pliegos alojados en la PSCP llegados por el ATOM de PLACSP,
con otra identidad que la que da la ficha de la PSCP: decidir por host habría
retirado 251 pliegos vigentes al pasar la pasada de la PSCP.

Qué hace
--------
1. ``origen text``: la pasada que escribió la fila (``placsp``, ``pscp``,
   ``andalucia``, ``navarra``, ``ted``, ``tacrc``). ``NULL`` es «no se sabe» y
   una fila así **nunca se retira sola**. ``CHECK`` con la lista cerrada: una
   errata en un escritor cambiaría en silencio el alcance de la baja.
2. ``retirado_at timestamptz``: cuándo la fuente dejó de listarlo. Retirar es
   marcar: el texto, los fragmentos y el binario se conservan (ADR-029 §C rige
   igual), y la marca se quita si la fuente vuelve a listar el documento.

Solo esquema. El ``origen`` de las filas que ya existen lo rellena
``scripts/backfill_documentos_origen.py``, por lotes y fuera de esta revisión:
``db/alembic/env.py`` aplica toda la cadena en una transacción, así que un
``UPDATE`` de ~185 000 filas aquí retendría el ``ACCESS EXCLUSIVE`` del
``ADD COLUMN`` hasta el ``COMMIT`` y bloquearía la ficha, el asistente y la
búsqueda mientras durase. Hasta que el relleno pase, esas filas tienen
``origen`` nulo y no se dan de baja: es el lado seguro.

Bloqueos
--------
``lock_timeout`` va antes del primer ``ALTER``: sin él, un ``ADD COLUMN`` que
espera detrás de una lectura larga (los embeddings, el RAG) encola detrás de sí
todas las lecturas de ``documentos``. Los dos ``ADD COLUMN`` sin valor por
defecto son solo de catálogo, y el ``VALIDATE`` recorre una columna recién
creada y vacía.

Downgrade: quita el ``CHECK`` y las dos columnas (se pierden las marcas de
retirada y el origen).

DIALECT-GUARDED: solo actúa en Postgres.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "v194_documentos_origen_retirado"
down_revision: str | Sequence[str] | None = "v193_acta_attempts_licitador"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ORIGENES = ("placsp", "pscp", "andalucia", "navarra", "ted", "tacrc")
RESTRICCION = "ck_documentos_origen"


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if not _is_postgres():
        return
    # SET + RESET y no SET LOCAL: alembic aplica la cadena en una transacción,
    # y un SET LOCAL arrastraría el límite a las revisiones siguientes.
    op.execute("SET lock_timeout = '5s'")
    op.add_column("documentos", sa.Column("origen", sa.Text(), nullable=True))
    op.add_column(
        "documentos", sa.Column("retirado_at", sa.TIMESTAMP(timezone=True), nullable=True)
    )
    valores = ", ".join(f"'{o}'" for o in ORIGENES)
    op.execute(
        f"ALTER TABLE documentos ADD CONSTRAINT {RESTRICCION} "
        f"CHECK (origen IN ({valores})) NOT VALID"
    )
    op.execute(f"ALTER TABLE documentos VALIDATE CONSTRAINT {RESTRICCION}")
    op.execute("RESET lock_timeout")


def downgrade() -> None:
    if not _is_postgres():
        return
    op.execute(f"ALTER TABLE documentos DROP CONSTRAINT IF EXISTS {RESTRICCION}")
    op.drop_column("documentos", "retirado_at")
    op.drop_column("documentos", "origen")
