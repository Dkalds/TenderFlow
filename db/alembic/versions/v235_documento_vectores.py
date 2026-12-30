"""v235: vectores de los pliegos en juego, en su propia tabla.

Revision ID: v235_documento_vectores
Revises: v234_diario_reparaciones
Create Date: 2026-12-30

El índice HNSW de ``documento_chunks`` (995 MB) no cabe en los 256 MB de
``shared_buffers``: guardar cada vector leía cientos de bloques de disco y la
pasada nocturna ponía unos 2 por segundo. Aquí van solo los de los expedientes en
juego (``db.repositories.documentos``), en ``halfvec``: con 200.000 filas el
índice ocupa 227 MB y la inserción no lee de disco (medido en local el
2026-12-30).

Nace vacía y la llena ``scheduler/jobs/documentos_embeddings.py``. La columna y el
índice de ``documento_chunks`` se quedan: el código desplegado los usa.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "v235_documento_vectores"
down_revision: str | Sequence[str] | None = "v234_diario_reparaciones"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLA = "documento_vectores"


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if not _is_postgres():
        return
    # La clave ajena toma un SHARE ROW EXCLUSIVE de un instante en documento_chunks.
    op.execute("SET LOCAL lock_timeout = '10s'")
    op.execute(
        "CREATE TABLE documento_vectores ("
        "documento_id INTEGER NOT NULL, "
        "chunk_index INTEGER NOT NULL, "
        "embedding halfvec(384) NOT NULL, "
        "embedding_version TEXT NOT NULL, "
        "PRIMARY KEY (documento_id, chunk_index), "
        "FOREIGN KEY (documento_id, chunk_index) "
        "REFERENCES documento_chunks (documento_id, chunk_index) ON DELETE CASCADE)"
    )
    op.execute(
        f"CREATE INDEX idx_documento_vectores_hnsw ON {_TABLA} "
        "USING hnsw (embedding halfvec_cosine_ops)"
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


def downgrade() -> None:
    if not _is_postgres():
        return
    op.drop_table(_TABLA)
