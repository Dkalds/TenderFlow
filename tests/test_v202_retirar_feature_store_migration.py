"""v202: los índices que retira los cubre otro, y una ``feature_store`` con filas no se borra."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import psycopg
import pytest

from db.alembic.versions import v202_retirar_feature_store as v202
from db.database import connect
from tests.conftest import _pg_test_url

#: Columnas, en orden, de cada índice btree válido, completo (sin ``WHERE``) y sin
#: expresiones en las columnas que se comparan. ``attname`` es NULL en una expresión.
_INDICES_COMPLETOS = """
SELECT c.relname, array_agg(a.attname::text ORDER BY k.pos)
  FROM pg_index i
  JOIN pg_class c ON c.oid = i.indexrelid
  JOIN pg_am am ON am.oid = c.relam AND am.amname = 'btree'
 CROSS JOIN LATERAL unnest(i.indkey::int2[]) WITH ORDINALITY AS k(attnum, pos)
  LEFT JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = k.attnum AND k.attnum > 0
 WHERE i.indrelid = %s::regclass
   AND i.indisvalid AND i.indpred IS NULL AND k.pos <= i.indnkeyatts
 GROUP BY c.relname
"""


def _indices(c: Any) -> set[str]:
    filas = c.execute(
        "SELECT indexname FROM pg_indexes WHERE schemaname = current_schema()"
    ).fetchall()
    return {str(fila[0]) for fila in filas}


@pytest.mark.parametrize(
    ("indice", "tabla", "columnas"), v202.INDICES_CUBIERTOS, ids=lambda v: v if v else None
)
def test_cada_indice_retirado_tiene_otro_que_lo_cubre(
    tmp_db: Any, indice: str, tabla: str, columnas: tuple[str, ...]
) -> None:
    with connect() as c:
        completos = c.execute(_INDICES_COMPLETOS, (tabla,)).fetchall()
        assert indice not in _indices(c)
    assert any(tuple(claves[: len(columnas)]) == columnas for _, claves in completos), completos


def test_los_parciales_y_los_de_mas_uso_se_conservan(tmp_db: Any) -> None:
    with connect() as c:
        assert {
            "idx_lts_lic",
            "idx_documentos_licitacion",
            "idx_domain_events_pendientes",
            "idx_ml_feedback_source_human",
            "idx_pursuit_attachments_indexables",
            "idx_tecnologias_keywords_activas",
        } <= _indices(c)


@pytest.mark.schema_propio  # recrea la tabla retirada
def test_con_filas_aborta_y_no_borra_nada(tmp_db: Any) -> None:
    with connect() as c:
        esquema = c.execute("SELECT current_schema()").fetchone()[0]
    # En autocommit: ``CONCURRENTLY`` lo exige.
    with (
        psycopg.connect(_pg_test_url(), autocommit=True) as c,
        patch.object(v202, "op") as op_falso,
    ):
        c.execute("SELECT set_config('search_path', %s, false)", (f"{esquema}, public",))
        op_falso.get_bind.return_value.dialect.name = "postgresql"
        op_falso.execute.side_effect = c.execute
        v202.downgrade()
        c.execute(
            "INSERT INTO feature_store (entity_type, entity_id, feature_name, value_json, "
            "computed_at) VALUES ('licitacion', 'x', 'f', '1', '2026-12-26')"
        )
        with pytest.raises(psycopg.errors.RaiseException, match="feature_store tiene filas"):
            v202.upgrade()
        assert c.execute("SELECT count(*) FROM feature_store").fetchone() == (1,)
        assert "idx_sessions_token" in _indices(c)
