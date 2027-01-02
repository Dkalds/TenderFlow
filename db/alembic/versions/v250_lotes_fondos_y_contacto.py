"""v250: límite de lotes, fondos europeos y contacto del órgano.

Revision ID: v250_lotes_fondos_y_contacto
Revises: v248_lic_ml_tecnologias_tokens_gin
Create Date: 2027-01-02

Tres datos que las fuentes publican y no se leían.

- ``licitaciones.max_lotes_oferta`` y ``max_lotes_adjudicacion``: a cuántos lotes puede
  presentarse una empresa y cuántos puede llevarse. ``NULL``: el anuncio no lo dice.
- ``licitaciones.fondos_codigos``: los códigos de la lista ``FundingProgramCode`` de CODICE
  tal como se publican, en CSV («EU,FEDER»), y ``fondos_programa``, el texto del programa.
  ``NULL`` es que no consta, no que no haya fondos.
- ``licitacion_contacto``: el correo y el teléfono del anuncio. Van aparte, y no en
  ``licitaciones``, porque pueden ser de una persona: así ningún listado, exportación ni
  consulta que lea ``licitaciones`` se los lleva sin pedirlos. Sin el nombre del contacto,
  que no hace falta para preguntar. Se borran con su expediente.

Sin índices: las columnas se leen por la clave primaria o con la lista entera. Sin default:
``ADD COLUMN`` no reescribe la tabla. ``lock_timeout`` para no encolar ``licitaciones``
detrás de una lectura larga. Downgrade: borra lo añadido.

DIALECT-GUARDED: solo actúa en Postgres.
"""

from __future__ import annotations

import sqlalchemy as sa
from alembic import op

revision: str = "v250_lotes_fondos_y_contacto"
down_revision: str | None = "v248_lic_ml_tecnologias_tokens_gin"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

ENTERAS = ("max_lotes_oferta", "max_lotes_adjudicacion")
TEXTOS = ("fondos_codigos", "fondos_programa")


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if not _is_postgres():
        return
    op.execute("SET lock_timeout = '30s'")
    for columna in ENTERAS:
        op.add_column("licitaciones", sa.Column(columna, sa.Integer()))
    for columna in TEXTOS:
        op.add_column("licitaciones", sa.Column(columna, sa.Text()))
    op.execute(
        "CREATE TABLE IF NOT EXISTS licitacion_contacto ("
        " licitacion_id TEXT PRIMARY KEY REFERENCES licitaciones(id_externo) ON DELETE CASCADE,"
        " email TEXT,"
        " telefono TEXT,"
        " CHECK (email IS NOT NULL OR telefono IS NOT NULL)"
        ")"
    )
    op.execute("RESET lock_timeout")
    op.execute("ALTER TABLE licitacion_contacto ENABLE ROW LEVEL SECURITY")
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN "
        "REVOKE ALL ON TABLE licitacion_contacto FROM anon; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN "
        "REVOKE ALL ON TABLE licitacion_contacto FROM authenticated; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tenderflow_app') THEN "
        "GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE licitacion_contacto TO tenderflow_app; "
        "DROP POLICY IF EXISTS tenderflow_app_full_access ON licitacion_contacto; "
        "CREATE POLICY tenderflow_app_full_access ON licitacion_contacto "
        "FOR ALL TO tenderflow_app USING (true) WITH CHECK (true); "
        "END IF; END $$"
    )


def downgrade() -> None:
    if not _is_postgres():
        return
    op.execute("DROP TABLE IF EXISTS licitacion_contacto")
    for columna in (*TEXTOS, *ENTERAS):
        op.drop_column("licitaciones", columna)
