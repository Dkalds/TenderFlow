"""v234: diario por fila de las reparaciones masivas de datos.

Revision ID: v234_diario_reparaciones
Revises: v233_licitaciones_unicas
Create Date: 2026-12-30

Una reparación que corre sola de noche tiene que poder deshacerse. Los triggers
anotan cada fila que crea, cambia o borra, con su contenido previo, y **solo
actúan en la transacción que fija ``tenderflow.reparacion``**
(``db.diario_reparaciones.activar``): para la aplicación y la ingesta el coste es
evaluar el ``WHEN``. En triggers y no en cada escritura porque una operación
escribe desde media docena de funciones, y lo que una olvidara anotar no se
podría deshacer.

No es aditiva para ``scripts/clasificar_migracion.py`` (crea triggers en tablas en
uso): se lanza con ``migrate.yml``. ``CREATE TRIGGER`` toma un ``SHARE ROW
EXCLUSIVE`` de un instante; el ``lock_timeout`` evita esperar detrás de una
escritura larga con la tabla encolada detrás.

La función no es ``SECURITY DEFINER`` y no fija ``search_path``: escribe en el
diario del mismo esquema que la tabla, con los permisos de quien repara.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "v234_diario_reparaciones"
down_revision: str | Sequence[str] | None = "v233_licitaciones_unicas"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLA = "diario_reparaciones"

#: Tabla anotada → columnas de su clave primaria.
_ANOTADAS: dict[str, tuple[str, ...]] = {
    "empresas": ("empresa_id",),
    "adjudicaciones": ("id",),
    "empresa_aliases": ("id",),
    "ute_miembros": ("ute_empresa_id", "miembro_empresa_id"),
    "empresa_review_queue": ("id",),
    "predicciones_retencion": ("licitacion_id", "empresa_id"),
    "predicciones_retencion_historico": ("licitacion_id", "empresa_id", "model_version"),
}

_FUNCION = f"""
CREATE OR REPLACE FUNCTION anotar_reparacion() RETURNS trigger LANGUAGE plpgsql AS $$
DECLARE
    antes jsonb;
    despues jsonb;
BEGIN
    IF TG_OP <> 'INSERT' THEN antes := to_jsonb(OLD); END IF;
    IF TG_OP <> 'DELETE' THEN despues := to_jsonb(NEW); END IF;
    IF antes IS NOT DISTINCT FROM despues THEN RETURN NULL; END IF;
    INSERT INTO {_TABLA} (corrida, tabla, clave, op, antes, despues)
    SELECT current_setting('tenderflow.reparacion'), TG_TABLE_NAME,
           jsonb_object_agg(k, COALESCE(antes, despues) -> k), left(TG_OP, 1), antes, despues
      FROM unnest(TG_ARGV) AS k;
    RETURN NULL;
END; $$
"""


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if not _is_postgres():
        return
    op.execute("SET LOCAL lock_timeout = '10s'")
    op.create_table(
        "diario_reparaciones",
        sa.Column("id", sa.BigInteger, sa.Identity(always=True), primary_key=True),
        sa.Column("corrida", sa.Text, nullable=False),
        sa.Column("tx", sa.BigInteger, nullable=False, server_default=sa.text("txid_current()")),
        sa.Column("tabla", sa.Text, nullable=False),
        sa.Column("clave", postgresql.JSONB, nullable=False),
        sa.Column("op", sa.Text, nullable=False),
        sa.Column("antes", postgresql.JSONB, nullable=True),
        sa.Column("despues", postgresql.JSONB, nullable=True),
        sa.Column(
            "registrado_at",
            sa.TIMESTAMP(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column("deshecho_at", sa.TIMESTAMP(timezone=True), nullable=True),
        sa.Column("conservado", sa.Boolean, nullable=False, server_default=sa.text("false")),
        sa.CheckConstraint("op IN ('I', 'U', 'D')", name="ck_diario_reparaciones_op"),
    )
    op.create_index("idx_diario_reparaciones_corrida", _TABLA, ["corrida", "id"])
    op.create_index("idx_diario_reparaciones_tx", _TABLA, ["tx"])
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
    op.execute(_FUNCION)
    op.execute("REVOKE EXECUTE ON FUNCTION anotar_reparacion() FROM PUBLIC")
    for tabla, clave in _ANOTADAS.items():
        argumentos = ", ".join(f"'{c}'" for c in clave)
        op.execute(
            f"CREATE TRIGGER trg_anotar_reparacion AFTER INSERT OR UPDATE OR DELETE ON {tabla} "
            "FOR EACH ROW "
            "WHEN (COALESCE(current_setting('tenderflow.reparacion', true), '') <> '') "
            f"EXECUTE FUNCTION anotar_reparacion({argumentos})"
        )


def downgrade() -> None:
    if not _is_postgres():
        return
    for tabla in _ANOTADAS:
        op.execute(f"DROP TRIGGER IF EXISTS trg_anotar_reparacion ON {tabla}")
    op.execute("DROP FUNCTION IF EXISTS anotar_reparacion()")
    op.drop_table(_TABLA)
