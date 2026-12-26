"""v202: retira la tabla ``feature_store`` y 15 índices que otro ya cubre.

Revision ID: v202_retirar_feature_store
Revises: v201_pred_retencion_historico
Create Date: 2026-12-26

La tabla
--------
``feature_store`` no tiene código que la lea ni la escriba. En producción
(medido el 2026-12-26) tiene 0 filas y ninguna escritura registrada, y no
cuelgan de ella claves foráneas, vistas ni funciones. Aun así, si al aplicar esto
tuviera alguna fila, la migración aborta: que esté vacía es lo que la hace
reversible, y con datos habría que decidir antes qué se hace con ellos.

Los índices
-----------
Cada uno repite entera la clave de otro índice completo de su tabla, o su
principio, así que ese otro resuelve las mismas búsquedas y el retirado solo
costaba escritura y unos 36 MB. Los que cubren son restricciones de unicidad o
claves primarias, salvo dos índices sueltos que por eso no se pueden retirar sin
más: ``idx_documentos_status_created`` y ``idx_notif_pref_uniq``.

La auditoría listaba 22. Los otros siete se conservan:

- ``idx_lts_lic`` e ``idx_documentos_licitacion``: el índice que los cubre es 7 y
  14 veces mayor (313 MB frente a 44, y 81 frente a 6) y son los más usados de su
  tabla. Medido con volúmenes como los de producción, sin ellos los recorridos de
  la tabla entera (``NOT EXISTS`` por licitación) tardan entre 1,6 y 2,3 veces más.
- ``idx_domain_events_pendientes``, ``idx_ml_feedback_source_human``,
  ``idx_pursuit_attachments_indexables`` e ``idx_tecnologias_keywords_activas``:
  son parciales. Su condición filtra filas que el índice completo no filtra.
- ``idx_mat_top_empresas_ccaa``: solo está en producción, en una tabla que
  ``v58`` ya había borrado. El esquema migrado no tiene ninguna de las dos.

``CONCURRENTLY`` porque las tablas son grandes y tienen escritura de la ingesta.
Todo es repetible: si un ``DROP`` se queda sin el lock, se vuelve a lanzar.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "v202_retirar_feature_store"
down_revision: str | Sequence[str] | None = "v201_pred_retencion_historico"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

#: ``(índice, tabla, columnas)``. Las columnas son la definición con la que
#: ``downgrade`` lo recrea; ``tests/test_v202_*`` comprueba con ellas que en la
#: base migrada queda otro índice que las cubre.
INDICES_CUBIERTOS: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    ("idx_documento_chunks_documento", "documento_chunks", ("documento_id",)),
    ("idx_documento_pages_document", "documento_pages", ("documento_id", "page_number")),
    ("idx_documentos_status", "documentos", ("status",)),
    ("idx_domain_event_dispatches_evento", "domain_event_dispatches", ("event_id",)),
    ("idx_idem_key", "idempotency_keys", ("idem_key", "endpoint")),
    ("idx_lotes_licitacion", "lotes", ("licitacion_id",)),
    ("idx_notif_pref_user", "notification_preferences", ("user_id",)),
    ("idx_notif_reads_user", "notification_reads", ("user_key",)),
    ("ix_organization_revenues_org", "organization_revenues", ("organization_id",)),
    ("idx_radar_dismissals_user_id", "radar_dismissals", ("user_id",)),
    ("idx_saved_filters_user", "saved_filters", ("user_key",)),
    ("idx_sessions_token", "sessions", ("token_hash",)),
    ("idx_totp_user", "totp_secrets", ("user_id",)),
    ("idx_user_profiles_user_id", "user_profiles", ("user_id",)),
    ("idx_wl_user", "watchlist_cpv", ("user_key",)),
)

_BORRAR_FEATURE_STORE = """
DO $$
BEGIN
    IF to_regclass('feature_store') IS NULL THEN
        RETURN;
    END IF;
    IF EXISTS (SELECT 1 FROM feature_store) THEN
        RAISE EXCEPTION 'v202: feature_store tiene filas; no se borra una tabla con datos';
    END IF;
    DROP TABLE feature_store;
END
$$
"""


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if not _is_postgres():
        return
    with op.get_context().autocommit_block():
        op.execute("SET statement_timeout = 0")
        op.execute("SET lock_timeout = '30s'")
        op.execute(_BORRAR_FEATURE_STORE)
        for indice, _tabla, _columnas in INDICES_CUBIERTOS:
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {indice}")
        op.execute("RESET lock_timeout")
        op.execute("RESET statement_timeout")


def downgrade() -> None:
    """Recrea los índices y la tabla vacía, como la dejaban ``baseline002`` y ``v52``."""
    if not _is_postgres():
        return
    with op.get_context().autocommit_block():
        op.execute("SET statement_timeout = 0")
        op.execute("SET lock_timeout = '30s'")
        for indice, tabla, columnas in INDICES_CUBIERTOS:
            # Un intento interrumpido deja el índice INVALID, y el `IF NOT EXISTS`
            # lo daría por bueno.
            op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {indice}")
            op.execute(f"CREATE INDEX CONCURRENTLY {indice} ON {tabla} ({', '.join(columnas)})")
        op.execute(
            "CREATE TABLE IF NOT EXISTS feature_store ("
            "id SERIAL PRIMARY KEY, "
            "entity_type TEXT NOT NULL, "
            "entity_id TEXT NOT NULL, "
            "feature_name TEXT NOT NULL, "
            "value_json TEXT NOT NULL, "
            "version TEXT NOT NULL DEFAULT 'v1', "
            "computed_at TEXT NOT NULL, "
            "UNIQUE (entity_type, entity_id, feature_name, version))"
        )
        op.execute(
            "CREATE INDEX IF NOT EXISTS idx_feature_store_entity "
            "ON feature_store (entity_type, entity_id)"
        )
        op.execute(
            "CREATE INDEX IF NOT EXISTS idx_feature_store_name "
            "ON feature_store (entity_type, feature_name)"
        )
        op.execute("ALTER TABLE feature_store ENABLE ROW LEVEL SECURITY")
        op.execute("RESET lock_timeout")
        op.execute("RESET statement_timeout")
