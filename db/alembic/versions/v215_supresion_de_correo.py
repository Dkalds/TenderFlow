"""v215: lista de supresión del correo y registro de envíos e incidencias.

Revision ID: v215_supresion_de_correo
Revises: v207_adj_nif_normalizado_indice
Create Date: 2026-12-26

Los rebotes y las quejas se quedaban en el panel del proveedor (o en el buzón
remitente) y el sistema seguía escribiendo a esas direcciones.

1. ``email_supresiones``: a qué direcciones no se escribe. Guarda SHA-256 de la
   dirección normalizada y no la dirección: el mailer solo necesita comparar.
   Sigue siendo dato personal (seudonimizado): caduca con
   ``RETENTION_EMAIL_SUPRESIONES_DAYS`` y no la ve el rol del MCP.
2. ``email_eventos``: un renglón por envío y por rebote o queja, sin dirección.
   ``UNIQUE (proveedor, evento_id)`` hace idempotente el webhook, y el recuento
   de 24 horas es la tasa que vigila el healthcheck.

DIALECT-GUARDED: solo actúa en Postgres.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "v215_supresion_de_correo"
down_revision: str | Sequence[str] | None = "v207_adj_nif_normalizado_indice"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _protect_table(table: str) -> None:
    """La misma protección que v154 da a ``email_verification_tokens``."""
    op.execute(f"ALTER TABLE {table} ENABLE ROW LEVEL SECURITY")
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN "
        f"REVOKE ALL ON TABLE {table} FROM anon; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN "
        f"REVOKE ALL ON TABLE {table} FROM authenticated; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tenderflow_app') THEN "
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {table} TO tenderflow_app; "
        f"GRANT USAGE, SELECT ON SEQUENCE {table}_id_seq TO tenderflow_app; "
        f"CREATE POLICY tenderflow_app_full_access ON {table} "
        "FOR ALL TO tenderflow_app USING (true) WITH CHECK (true); "
        "END IF; END $$"
    )


def upgrade() -> None:
    if not _is_postgres():
        return
    # Los nombres literales: `tests/test_tablas_citadas_existen.py` lee de las
    # migraciones qué tablas existen, y solo ve literales.
    op.create_table(
        "email_supresiones",
        sa.Column("id", sa.Integer, primary_key=True, autoincrement=True),
        sa.Column("email_hash", sa.Text, nullable=False, unique=True),
        sa.Column("motivo", sa.Text, nullable=False),
        sa.Column("proveedor", sa.Text, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint("motivo IN ('rebote', 'queja')", name="ck_email_supresiones_motivo"),
    )
    op.create_table(
        "email_eventos",
        sa.Column("id", sa.BigInteger, primary_key=True, autoincrement=True),
        sa.Column("proveedor", sa.Text, nullable=False),
        # NULL en los envíos y en el rechazo síncrono de SMTP, que no traen id.
        sa.Column("evento_id", sa.Text, nullable=True),
        sa.Column("tipo", sa.Text, nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("NOW()"),
        ),
        sa.CheckConstraint(
            "tipo IN ('enviado', 'rebote', 'rebote_blando', 'queja')",
            name="ck_email_eventos_tipo",
        ),
        sa.UniqueConstraint("proveedor", "evento_id", name="uq_email_eventos_proveedor_evento"),
    )
    op.create_index("ix_email_eventos_created_at", "email_eventos", ["created_at"])
    _protect_table("email_supresiones")
    _protect_table("email_eventos")


def downgrade() -> None:
    if not _is_postgres():
        return
    op.drop_table("email_eventos")
    op.drop_table("email_supresiones")
