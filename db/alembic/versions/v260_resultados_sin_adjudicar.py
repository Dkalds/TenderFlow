"""v260: lo que se cerró sin adjudicar, y qué concurso vuelve a salir.

Revision ID: v260_resultados_sin_adjudicar
Revises: v259_previstos_mensuales
Create Date: 2027-01-02

- ``resultados_sin_adjudicar``: desierto, desistimiento o renuncia que publica la
  fuente, por lote cuando lo dice. Va aparte de ``adjudicaciones`` porque allí cada
  fila es un ganador: una sin empresa entraría en cuotas, bajas y medias de ofertas.
  ``lote_numero`` vacío es el expediente entero, y forma parte de la clave.
  ``faltan_lotes``: el expediente tiene más lotes, y no se guardan por no ser de TI.
- ``relanzamientos``: qué licitación parece la nueva convocatoria de cuál. La clave
  es la nueva: una licitación relanza como mucho a una. Lo calcula
  ``services/relanzamientos.py`` y se puede borrar y rehacer entera.
- ``watchlist_rules.solo_relanzadas``: el criterio de alerta que las usa.

**Antes del código**: la ficha, Licitaciones en plazo y las reglas leen las tres.

Las dos tablas nacen vacías. ``ADD COLUMN`` con un default constante no reescribe la
tabla; ``lock_timeout`` para no esperar detrás de una lectura larga. Las claves
ajenas siguen al expediente si cambia de id (``ON UPDATE CASCADE``, como en v164).

Downgrade: borra lo añadido.

DIALECT-GUARDED: solo actúa en Postgres.
"""

from __future__ import annotations

from alembic import op

revision: str = "v260_resultados_sin_adjudicar"
down_revision: str | None = "v259_previstos_mensuales"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

TABLAS = ("resultados_sin_adjudicar", "relanzamientos")

_EXPEDIENTE = "REFERENCES licitaciones (id_externo) ON DELETE CASCADE ON UPDATE CASCADE"


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if not _is_postgres():
        return
    op.execute("SET lock_timeout = '30s'")
    op.execute(
        "CREATE TABLE IF NOT EXISTS resultados_sin_adjudicar ("
        f" licitacion_id TEXT NOT NULL {_EXPEDIENTE},"
        " lote_numero TEXT NOT NULL DEFAULT '',"
        " motivo TEXT NOT NULL CONSTRAINT ck_resultados_sin_adjudicar_motivo"
        " CHECK (motivo IN ('desierto', 'desistimiento', 'renuncia', 'sin_adjudicar')),"
        " descripcion TEXT,"
        " fecha DATE,"
        " num_ofertas INTEGER,"
        " faltan_lotes BOOLEAN NOT NULL DEFAULT FALSE,"
        " fecha_extraccion TEXT NOT NULL,"
        " PRIMARY KEY (licitacion_id, lote_numero)"
        ")"
    )
    op.execute(
        "CREATE TABLE IF NOT EXISTS relanzamientos ("
        f" licitacion_id TEXT PRIMARY KEY {_EXPEDIENTE},"
        f" anterior_id TEXT NOT NULL {_EXPEDIENTE},"
        " CONSTRAINT ck_relanzamientos_distintas CHECK (licitacion_id <> anterior_id)"
        ")"
    )
    op.execute(
        "CREATE INDEX IF NOT EXISTS ix_relanzamientos_anterior ON relanzamientos (anterior_id)"
    )
    op.execute(
        "ALTER TABLE watchlist_rules "
        "ADD COLUMN IF NOT EXISTS solo_relanzadas BOOLEAN NOT NULL DEFAULT FALSE"
    )
    op.execute("RESET lock_timeout")
    for tabla in TABLAS:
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
    if not _is_postgres():
        return
    op.execute("SET lock_timeout = '30s'")
    op.execute("ALTER TABLE watchlist_rules DROP COLUMN IF EXISTS solo_relanzadas")
    for tabla in TABLAS:
        op.execute(f"DROP TABLE IF EXISTS {tabla}")
    op.execute("RESET lock_timeout")
