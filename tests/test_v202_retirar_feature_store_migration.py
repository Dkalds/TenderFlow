"""v202: retira ``feature_store`` y los índices que otro de su tabla ya cubre.

Lo que importa no es que el ``DROP`` se emita, sino que ninguna tabla se quede
sin un índice que resuelva las búsquedas del retirado, que una ``feature_store``
con filas no se borre y que ``downgrade`` devuelva el esquema que había.
"""

from __future__ import annotations

import importlib
from collections.abc import Iterator
from types import ModuleType
from typing import Any
from unittest.mock import patch

import psycopg
import pytest

from db.database import connect
from tests.conftest import _pg_test_url


def _migracion() -> Any:
    return importlib.import_module("db.alembic.versions.v202_retirar_feature_store")


def _correr(funcion: str, ejecutar: Any, *, dialecto: str = "postgresql") -> None:
    modulo = _migracion()
    with patch.object(modulo, "op") as op_falso:
        op_falso.get_bind.return_value.dialect.name = dialecto
        op_falso.execute.side_effect = ejecutar
        getattr(modulo, funcion)()


def test_encadena_con_v201() -> None:
    modulo = _migracion()
    assert modulo.revision == "v202_retirar_feature_store"
    assert modulo.down_revision == "v201_pred_retencion_historico"


def test_fuera_de_postgres_no_emite_nada() -> None:
    emitido: list[str] = []
    _correr("upgrade", emitido.append, dialecto="sqlite")
    _correr("downgrade", emitido.append, dialecto="sqlite")
    assert emitido == []


def test_upgrade_mira_la_tabla_antes_de_tirar_ningun_indice() -> None:
    emitido: list[str] = []
    _correr("upgrade", emitido.append)
    assert emitido[:2] == ["SET statement_timeout = 0", "SET lock_timeout = '30s'"]
    assert "DROP TABLE feature_store" in emitido[2]
    assert emitido[3:-2] == [
        f"DROP INDEX CONCURRENTLY IF EXISTS {indice}"
        for indice, _, _ in _migracion().INDICES_CUBIERTOS
    ]
    assert emitido[-2:] == ["RESET lock_timeout", "RESET statement_timeout"]


def test_downgrade_tira_cada_indice_antes_de_recrearlo() -> None:
    """Un intento interrumpido lo deja INVALID y el ``CREATE`` chocaría con él."""
    emitido: list[str] = []
    _correr("downgrade", emitido.append)
    for indice, _, _ in _migracion().INDICES_CUBIERTOS:
        tirar = emitido.index(f"DROP INDEX CONCURRENTLY IF EXISTS {indice}")
        assert emitido[tirar + 1].startswith(f"CREATE INDEX CONCURRENTLY {indice} ON ")


# ---------------------------------------------------------------------------
# Contra el esquema migrado
# ---------------------------------------------------------------------------

#: Columnas, en orden, de cada índice btree válido, completo (sin ``WHERE``) y sin
#: expresiones en las columnas que se comparan. ``attname`` es NULL en una expresión.
_INDICES_COMPLETOS = """
SELECT t.relname, c.relname, array_agg(a.attname::text ORDER BY k.pos)
  FROM pg_index i
  JOIN pg_class c ON c.oid = i.indexrelid
  JOIN pg_class t ON t.oid = i.indrelid
  JOIN pg_am am ON am.oid = c.relam AND am.amname = 'btree'
 CROSS JOIN LATERAL unnest(i.indkey::int2[]) WITH ORDINALITY AS k(attnum, pos)
  LEFT JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = k.attnum AND k.attnum > 0
 WHERE t.relnamespace = current_schema()::regnamespace
   AND i.indisvalid AND i.indpred IS NULL AND k.pos <= i.indnkeyatts
 GROUP BY t.relname, c.relname
"""


def _definiciones(c: Any) -> dict[str, str]:
    filas = c.execute(
        "SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = current_schema()"
    ).fetchall()
    return {fila[0]: fila[1] for fila in filas}


def test_cada_indice_retirado_tiene_otro_que_lo_cubre(tmp_db: tuple[ModuleType, Any]) -> None:
    with connect() as c:
        completos = c.execute(_INDICES_COMPLETOS).fetchall()
        existentes = _definiciones(c)
    for indice, tabla, columnas in _migracion().INDICES_CUBIERTOS:
        assert indice not in existentes
        assert [
            nombre
            for otra_tabla, nombre, claves in completos
            if otra_tabla == tabla and tuple(claves[: len(columnas)]) == columnas
        ], f"{tabla} se queda sin índice que empiece por {columnas}"


def test_los_parciales_y_los_de_mas_uso_se_conservan(tmp_db: tuple[ModuleType, Any]) -> None:
    with connect() as c:
        assert {
            "idx_lts_lic",
            "idx_documentos_licitacion",
            "idx_domain_events_pendientes",
            "idx_ml_feedback_source_human",
            "idx_pursuit_attachments_indexables",
            "idx_tecnologias_keywords_activas",
        } <= _definiciones(c).keys()


@pytest.fixture()
def conexion_suelta(tmp_db: tuple[ModuleType, Any]) -> Iterator[Any]:
    """Conexión en autocommit sobre el schema del test: ``CONCURRENTLY`` lo exige."""
    with connect() as c:
        esquema = c.execute("SELECT current_schema()").fetchone()[0]
    with psycopg.connect(_pg_test_url(), autocommit=True) as conn:
        conn.execute("SELECT set_config('search_path', %s, false)", (f"{esquema}, public",))
        yield conn


#: Lo que había en v201, copiado de su catálogo y no de la migración: si saliera de
#: ella, una columna mal escrita allí pasaría por buena.
_EN_V201 = {
    "idx_documento_chunks_documento": "documento_chunks USING btree (documento_id)",
    "idx_documento_pages_document": "documento_pages USING btree (documento_id, page_number)",
    "idx_documentos_status": "documentos USING btree (status)",
    "idx_domain_event_dispatches_evento": "domain_event_dispatches USING btree (event_id)",
    "idx_idem_key": "idempotency_keys USING btree (idem_key, endpoint)",
    "idx_lotes_licitacion": "lotes USING btree (licitacion_id)",
    "idx_notif_pref_user": "notification_preferences USING btree (user_id)",
    "idx_notif_reads_user": "notification_reads USING btree (user_key)",
    "ix_organization_revenues_org": "organization_revenues USING btree (organization_id)",
    "idx_radar_dismissals_user_id": "radar_dismissals USING btree (user_id)",
    "idx_saved_filters_user": "saved_filters USING btree (user_key)",
    "idx_sessions_token": "sessions USING btree (token_hash)",
    "idx_totp_user": "totp_secrets USING btree (user_id)",
    "idx_user_profiles_user_id": "user_profiles USING btree (user_id)",
    "idx_wl_user": "watchlist_cpv USING btree (user_key)",
    "feature_store_pkey": "feature_store USING btree (id)",
    "feature_store_entity_type_entity_id_feature_name_version_key": (
        "feature_store USING btree (entity_type, entity_id, feature_name, version)"
    ),
    "idx_feature_store_entity": "feature_store USING btree (entity_type, entity_id)",
    "idx_feature_store_name": "feature_store USING btree (entity_type, feature_name)",
}


@pytest.mark.schema_propio  # recrea y vuelve a borrar una tabla y quince índices
def test_ida_y_vuelta(conexion_suelta: Any) -> None:
    c = conexion_suelta
    esquema = c.execute("SELECT current_schema()").fetchone()[0]
    antes = _definiciones(c)

    _correr("downgrade", c.execute)
    recreados = _definiciones(c)
    assert {
        nombre: recreados[nombre].split(f" ON {esquema}.")[1]
        for nombre in recreados.keys() - antes.keys()
    } == _EN_V201
    assert c.execute(
        "SELECT column_name, data_type, is_nullable FROM information_schema.columns "
        "WHERE table_schema = %s AND table_name = 'feature_store' ORDER BY ordinal_position",
        (esquema,),
    ).fetchall() == [
        ("id", "integer", "NO"),
        ("entity_type", "text", "NO"),
        ("entity_id", "text", "NO"),
        ("feature_name", "text", "NO"),
        ("value_json", "text", "NO"),
        ("version", "text", "NO"),
        ("computed_at", "text", "NO"),
    ]
    assert c.execute(
        "SELECT relrowsecurity FROM pg_class WHERE oid = 'feature_store'::regclass"
    ).fetchone() == (True,)

    _correr("upgrade", c.execute)
    assert _definiciones(c) == antes
    # Un `upgrade` cortado a medias se vuelve a lanzar entero.
    _correr("upgrade", c.execute)
    assert _definiciones(c) == antes


@pytest.mark.schema_propio  # recrea la tabla retirada
def test_con_filas_aborta_y_no_borra_nada(conexion_suelta: Any) -> None:
    c = conexion_suelta
    _correr("downgrade", c.execute)
    c.execute(
        "INSERT INTO feature_store (entity_type, entity_id, feature_name, value_json, computed_at) "
        "VALUES ('licitacion', 'x', 'f', '1', '2026-12-26')"
    )
    with pytest.raises(psycopg.errors.RaiseException, match="feature_store tiene filas"):
        _correr("upgrade", c.execute)
    assert c.execute("SELECT count(*) FROM feature_store").fetchone() == (1,)
    assert "idx_sessions_token" in _definiciones(c)
