"""v211: etiquetas por consenso de dos lecturas LLM y términos automáticos del diccionario.

``etiquetas_consenso``
----------------------
Una fila por licitación (o ejemplo del golden del repo) que leen dos pasadas LLM
independientes (``services.consenso_llm``). Es a la vez la cola —sin
``computed_at``, falta leerla— y el resultado.

- ``es_ti`` y ``sap`` son **columnas generadas**: solo valen algo si las dos
  lecturas coinciden. Que un desacuerdo no cuente no depende de quien escriba.
- ``origen`` solo admite ``'llm_consenso'``: una de estas filas no puede hacerse
  pasar por una etiqueta humana, que vive en ``ml_feedback``.
- ``sap_humana`` es la etiqueta de los ejemplos del golden versionado
  (``golden:<id>``), que no tienen fila en ``ml_feedback``.
- ``ejemplo_id`` va sin FK: los ejemplos del golden no existen en
  ``licitaciones``, y una fila huérfana no la lee nadie (todas las consultas
  cruzan con ``licitaciones``).

``tecnologias_keywords``
------------------------
``origen`` admite ``'auto'`` y ``medida`` guarda con qué cifras se decidió
(``services.tecnologias_auto``). Una propuesta descartada es una fila ``auto``
inactiva con su medida; las filas ``semilla`` y ``manual`` no la llevan.

RLS y permisos como ``v201``. DIALECT-GUARDED: solo actúa en Postgres.

Revision ID: v211_consenso_y_diccionario_auto
Revises: v210_reportes_dato_estado
Create Date: 2026-12-26
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects.postgresql import JSONB

revision: str = "v211_consenso_y_diccionario_auto"
down_revision: str | Sequence[str] | None = "v210_reportes_dato_estado"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLA = "etiquetas_consenso"
_CHECK_ORIGEN = "ck_tecnologias_keywords_origen"
_AHORA_ISO = "to_char(NOW() AT TIME ZONE 'utc', 'YYYY-MM-DD\"T\"HH24:MI:SS.US') || '+00:00'"


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _cambiar_origenes(origenes: str) -> None:
    op.execute(f"ALTER TABLE tecnologias_keywords DROP CONSTRAINT IF EXISTS {_CHECK_ORIGEN}")
    op.execute(
        f"ALTER TABLE tecnologias_keywords ADD CONSTRAINT {_CHECK_ORIGEN} "
        f"CHECK (origen IN ({origenes})) NOT VALID"
    )
    op.execute(f"ALTER TABLE tecnologias_keywords VALIDATE CONSTRAINT {_CHECK_ORIGEN}")


def upgrade() -> None:
    if not _is_postgres():
        return
    op.create_table(
        "etiquetas_consenso",
        sa.Column("ejemplo_id", sa.Text, primary_key=True),
        sa.Column("procedencia", sa.Text, nullable=False),
        sa.Column("origen", sa.Text, nullable=False, server_default="llm_consenso"),
        sa.Column("sap_humana", sa.Boolean, nullable=True),
        sa.Column("modelo_a", sa.Text, nullable=True),
        sa.Column("modelo_b", sa.Text, nullable=True),
        sa.Column("version", sa.Text, nullable=True),
        sa.Column("es_ti_a", sa.Boolean, nullable=True),
        sa.Column("es_ti_b", sa.Boolean, nullable=True),
        sa.Column("sap_a", sa.Boolean, nullable=True),
        sa.Column("sap_b", sa.Boolean, nullable=True),
        sa.Column(
            "es_ti",
            sa.Boolean,
            sa.Computed("CASE WHEN es_ti_a = es_ti_b THEN es_ti_a END", persisted=True),
        ),
        sa.Column(
            "sap",
            sa.Boolean,
            sa.Computed("CASE WHEN sap_a = sap_b THEN sap_a END", persisted=True),
        ),
        sa.Column("intentos", sa.Integer, nullable=False, server_default=sa.text("0")),
        # El formato ISO de la aplicación, como el resto de fechas de texto (v151).
        sa.Column("created_at", sa.Text, nullable=False, server_default=sa.text(_AHORA_ISO)),
        sa.Column("computed_at", sa.Text, nullable=True),
        sa.CheckConstraint("origen = 'llm_consenso'", name="ck_etiquetas_consenso_origen"),
        sa.CheckConstraint(
            "procedencia IN ('humana', 'golden', 'sap', 'muestra')",
            name="ck_etiquetas_consenso_procedencia",
        ),
    )
    op.execute(f"ALTER TABLE {_TABLA} ENABLE ROW LEVEL SECURITY")
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN "
        f"REVOKE ALL ON TABLE {_TABLA} FROM anon; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN "
        f"REVOKE ALL ON TABLE {_TABLA} FROM authenticated; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tenderflow_app') THEN "
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {_TABLA} TO tenderflow_app; "
        "IF NOT EXISTS (SELECT 1 FROM pg_policies "
        f"WHERE schemaname = current_schema() AND tablename = '{_TABLA}' "
        "AND policyname = 'tenderflow_app_full_access') THEN "
        f"CREATE POLICY tenderflow_app_full_access ON {_TABLA} "
        "FOR ALL TO tenderflow_app USING (true) WITH CHECK (true); "
        "END IF; END IF; END $$"
    )

    op.add_column("tecnologias_keywords", sa.Column("medida", JSONB, nullable=True))
    _cambiar_origenes("'semilla', 'manual', 'auto'")


def downgrade() -> None:
    if not _is_postgres():
        return
    # Las filas automáticas no caben en el CHECK anterior; se vuelven a proponer solas.
    op.execute("DELETE FROM tecnologias_keywords WHERE origen = 'auto'")
    _cambiar_origenes("'semilla', 'manual'")
    op.drop_column("tecnologias_keywords", "medida")
    op.drop_table(_TABLA)
