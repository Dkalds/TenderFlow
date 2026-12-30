"""v230: reglas multi-valor, exclusiones y webhook por regla."""

from __future__ import annotations

import importlib
from typing import Any
from unittest.mock import patch

import pytest

from db.database import connect
from db.models import compile_query
from services.watchlist_rules import WatchlistRule, clausulas_criterios, comprobar_criterios


def _migracion() -> Any:
    return importlib.import_module("db.alembic.versions.v230_watchlist_multivalor_y_webhook")


def test_encadena_con_v229() -> None:
    modulo = _migracion()
    assert modulo.revision == "v230_watchlist_multivalor_y_webhook"
    assert modulo.down_revision == "v229_radar_historial"


def test_regla_multivalor_exclusiones_y_webhook_validan_y_compilan() -> None:
    regla = WatchlistRule(
        visibility="organization",
        ccaas=["Madrid", "Andalucía"],
        provincias=["Sevilla"],
        cpvs=["72", "48"],
        tecnologias=["SAP", "ORACLE"],
        excluir_cpvs=["725"],
        excluir_organos=["Ayuntamiento de Ejemplo"],
        webhook_id=5,
    )
    comprobar_criterios(regla)
    clausulas = clausulas_criterios(regla, hoy_iso="2026-12-29")
    assert clausulas
    sql, params = compile_query(clausulas[0])
    assert sql and params

    with pytest.raises(ValueError, match="reglas compartidas"):
        comprobar_criterios(WatchlistRule(visibility="private", webhook_id=5))

    with pytest.raises(ValueError, match="comunidad elegida"):
        comprobar_criterios(WatchlistRule(ccaas=["Madrid"], provincias=["Sevilla"]))


def test_v230_baja_y_sube(tmp_db: object) -> None:
    modulo = _migracion()
    with connect() as c:
        with patch.object(modulo, "op") as op_falso:
            op_falso.execute.side_effect = c.execute
            modulo.downgrade()
            modulo.upgrade()
            modulo.upgrade()
        cols = {
            row[0]
            for row in c.execute(
                "SELECT column_name FROM information_schema.columns "
                "WHERE table_schema = current_schema() AND table_name = 'watchlist_rules'"
            ).fetchall()
        }
        assert {
            "ccaas",
            "provincias",
            "cpvs",
            "tecnologias",
            "excluir_organos",
            "excluir_cpvs",
            "webhook_id",
        } <= cols
