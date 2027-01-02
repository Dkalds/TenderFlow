"""v258: lo que cada organización preveía ganar en el año, mes a mes.

Revision ID: v258_previstos_mensuales
Revises: v257_lic_abiertas_sin_plazo
Create Date: 2027-01-02

``previstos_mensuales``: el previsto a fin de año de Dirección
(``CumbreAnual.fin_previsto_eur``) tal como estaba la primera vez que lo hubo cada mes.
El previsto se recalcula con lo abierto hoy, así que sin guardarlo no hay forma de
saber después si acertaba. ``mes`` es el día 1; la clave impide dos fotos del mismo mes.

**Antes del código.** Dirección lee la tabla: desplegado sin esta revisión, da error.

Tabla nueva y vacía; ``lock_timeout`` por la clave ajena a ``organizations``. Lleva la
RLS por organización de v128. Downgrade: borra la tabla y con ella las fotos, que no se
pueden recalcular.

DIALECT-GUARDED: solo actúa en Postgres.
"""

from __future__ import annotations

from alembic import op

revision: str = "v258_previstos_mensuales"
down_revision: str | None = "v257_lic_abiertas_sin_plazo"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

TABLAS_CORPORATIVAS: tuple[str, ...] = ("previstos_mensuales",)

_PREDICADO_TENANT = (
    "NULLIF(current_setting('app.organization_id', true), '') IS NULL "
    "OR organization_id = NULLIF(current_setting('app.organization_id', true), '')::integer"
)


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if not _is_postgres():
        return
    op.execute("SET lock_timeout = '30s'")
    op.execute(
        "CREATE TABLE IF NOT EXISTS previstos_mensuales ("
        " organization_id INTEGER NOT NULL REFERENCES organizations(id) ON DELETE CASCADE,"
        " mes DATE NOT NULL CHECK (EXTRACT(DAY FROM mes) = 1),"
        " fin_previsto_eur NUMERIC(18, 2) NOT NULL CHECK (fin_previsto_eur >= 0),"
        " created_at TIMESTAMPTZ NOT NULL DEFAULT now(),"
        " PRIMARY KEY (organization_id, mes)"
        ")"
    )
    op.execute("RESET lock_timeout")
    op.execute("ALTER TABLE previstos_mensuales ENABLE ROW LEVEL SECURITY")
    op.execute("ALTER TABLE previstos_mensuales FORCE ROW LEVEL SECURITY")
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN "
        "REVOKE ALL ON TABLE previstos_mensuales FROM anon; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN "
        "REVOKE ALL ON TABLE previstos_mensuales FROM authenticated; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tenderflow_app') THEN "
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE previstos_mensuales TO tenderflow_app; "
        "DROP POLICY IF EXISTS tenderflow_app_full_access ON previstos_mensuales; "
        "CREATE POLICY tenderflow_app_full_access ON previstos_mensuales "
        "FOR ALL TO tenderflow_app USING (true) WITH CHECK (true); "
        "END IF; END $$"
    )
    for nombre, modo in (("tenant_scope", "PERMISSIVE"), ("tenant_guard", "RESTRICTIVE")):
        politica = f"{nombre}_previstos_mensuales"
        op.execute(f"DROP POLICY IF EXISTS {politica} ON previstos_mensuales")
        op.execute(
            f"CREATE POLICY {politica} ON previstos_mensuales AS {modo} FOR ALL "
            f"USING ({_PREDICADO_TENANT}) WITH CHECK ({_PREDICADO_TENANT})"
        )


def downgrade() -> None:
    if not _is_postgres():
        return
    op.execute("DROP TABLE IF EXISTS previstos_mensuales")
