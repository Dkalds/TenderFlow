"""Composición del SQL que busca matches nuevos de una regla de vigilancia, sin BD.

Vigila dos propiedades que fallan **en silencio**: que los ``%s`` cuadren con los
parámetros, y que el corte temporal sea inclusivo (con ``>``, lo publicado el día del
chequeo no se avisaba jamás, y un test con días distintos pasaba igual).
"""

from __future__ import annotations

import pytest

from config import settings
from db.models import compile_query
from db.repositories.watchlist_rules import _stmt_matches
from services.watchlist_rules import _MATCH_COLS, WatchlistRule, _rule_clauses


def _compilar(regla: WatchlistRule, desde: str | None, user_id: int | None):
    stmt = _stmt_matches(_rule_clauses(regla), _MATCH_COLS, desde=desde, limit=50, user_id=user_id)
    return compile_query(stmt)


@pytest.mark.parametrize(
    ("regla", "desde", "user_id"),
    [
        (WatchlistRule(), None, None),
        (WatchlistRule(), "2026-08-01", None),
        (WatchlistRule(keyword="sap"), "2026-08-01", 4217),
        (
            WatchlistRule(keyword="sap", cpv="72", min_importe=1000.0, ccaa="Madrid"),
            "2026-08-28",
            4218,
        ),
    ],
)
def test_los_placeholders_cuadran_con_los_parametros(regla, desde, user_id):
    sql, params = _compilar(regla, desde, user_id)
    assert sql.count("%s") == len(params)


def test_el_corte_temporal_es_inclusivo():
    sql, _ = _compilar(WatchlistRule(), "2026-08-01", None)
    # Por cuándo entró en la base, y además en plazo o recién publicada.
    assert "COALESCE(licitaciones.primera_extraccion, licitaciones.fecha_extraccion) >= " in sql
    assert "fecha_limite >= " in sql
    assert "fecha_publicacion >= " in sql
    # Y no hay ningún `>` suelto sobre esas columnas que lo contradiga.
    assert "fecha_publicacion > " not in sql
    assert "extraccion) > " not in sql


def test_con_user_id_se_excluye_lo_ya_notificado():
    sql, params = _compilar(WatchlistRule(keyword="sap"), "2026-08-01", 4217)
    assert "NOT EXISTS" in sql
    # Correlacionado con la fila externa: si no, descartaría todo o nada.
    assert "n.licitacion_id = licitaciones.id_externo" in sql
    # El id, más la clave legada que la base deriva de él para las alertas
    # escritas sin id (v181).
    assert "n.user_id = " in sql
    assert "clave_legada_de_usuario(" in sql
    # Los valores viajan como parámetros, nunca interpolados.
    assert 4217 in params
    assert "rule_match" in params


def test_sin_user_id_no_hay_anti_join():
    """La vista previa de una regla no debe ocultar lo ya notificado."""
    sql, _ = _compilar(WatchlistRule(keyword="sap"), "2026-08-01", None)
    assert "NOT EXISTS" not in sql
    assert "user_notifications" not in sql


def test_la_pagina_siguiente_empieza_despues_del_ultimo():
    """Ordenada por la clave: por ``fecha_publicacion`` los empates no se pueden paginar."""
    sql, params = compile_query(
        _stmt_matches([], _MATCH_COLS, desde=None, limit=50, user_id=None, despues_de="L7")
    )
    assert "licitaciones.id_externo > " in sql
    assert "ORDER BY licitaciones.id_externo" in sql
    assert "LIMIT" in sql
    assert params == ["L7", 50]
    assert "fecha_publicacion >" not in sql  # sin fecha no hay corte


def test_con_las_sombras_encendidas_el_corte_se_compara_como_instante(monkeypatch):
    monkeypatch.setattr(settings, "FECHAS_TS_LECTURA", True)
    sql, params = _compilar(WatchlistRule(), "2026-08-01", None)
    assert "primera_extraccion_ts" in sql
    assert "(%s)::timestamptz" in sql
    assert sql.count("%s") == len(params)
