"""v241: el examen de «¿es TI?» que se construye solo, y la puntuación en sombra.

Revision ID: v241_examen_nivel1
Revises: v240_fichas_relectura
Create Date: 2026-12-30

``examen_nivel1``: lo que leyeron dos modelos del pliego técnico de un expediente
(ADR-045). ``lectores`` es la pareja, ``clase`` dice si es un control de CPV
inequívoco y cuál es su respuesta, y ``completa`` si contestaron los dos.

``nivel1_sombra``: P(es TI) de cada versión del modelo sobre los expedientes
reservados, sirva o no. Con ella se decide si una versión entra o se retira.

Las dos se rehacen solas, sin dato personal y sin FK a ``licitaciones``, como
``v211``: la limpieza nocturna borra las versiones que ya no se comparan.
"""

from __future__ import annotations

from alembic import op

revision = "v241_examen_nivel1"
down_revision = "v240_fichas_relectura"
branch_labels = None
depends_on = None

_TABLAS = ("examen_nivel1", "nivel1_sombra")


def upgrade() -> None:
    # Nombres literales: tests/test_tablas_citadas_existen.py los busca en el texto.
    op.execute(
        "CREATE TABLE IF NOT EXISTS examen_nivel1 ("
        " licitacion_id TEXT NOT NULL,"
        " lectores TEXT NOT NULL,"
        " clase TEXT CHECK (clase IN ('ti', 'ajeno')),"
        " lectura_a BOOLEAN,"
        " lectura_b BOOLEAN,"
        " completa BOOLEAN NOT NULL,"
        " intentos INTEGER NOT NULL DEFAULT 1,"
        " leido_at TIMESTAMPTZ NOT NULL DEFAULT now(),"
        " PRIMARY KEY (licitacion_id, lectores)"
        ")"
    )
    op.execute(
        "CREATE TABLE IF NOT EXISTS nivel1_sombra ("
        " version INTEGER NOT NULL,"
        " licitacion_id TEXT NOT NULL,"
        " proba DOUBLE PRECISION NOT NULL,"
        " computed_at TIMESTAMPTZ NOT NULL DEFAULT now(),"
        " PRIMARY KEY (version, licitacion_id)"
        ")"
    )
    for tabla in _TABLAS:
        op.execute(f"ALTER TABLE {tabla} ENABLE ROW LEVEL SECURITY")
        op.execute(
            "DO $$ BEGIN "
            "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN "
            f"REVOKE ALL ON TABLE {tabla} FROM anon; "
            "END IF; "
            "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN "
            f"REVOKE ALL ON TABLE {tabla} FROM authenticated; "
            "END IF; "
            "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tenderflow_app') THEN "
            f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {tabla} TO tenderflow_app; "
            f"DROP POLICY IF EXISTS tenderflow_app_full_access ON {tabla}; "
            f"CREATE POLICY tenderflow_app_full_access ON {tabla} "
            "FOR ALL TO tenderflow_app USING (true) WITH CHECK (true); "
            "END IF; END $$"
        )


def downgrade() -> None:
    for tabla in reversed(_TABLAS):
        op.execute(f"DROP TABLE IF EXISTS {tabla}")
