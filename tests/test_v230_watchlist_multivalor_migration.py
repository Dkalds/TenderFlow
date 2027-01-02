"""v230: reglas multi-valor, exclusiones y webhook por regla."""

from __future__ import annotations

import importlib
from typing import Any
from unittest.mock import patch

import pytest

from db.database import connect
from services.watchlist_rules import WatchlistRule, comprobar_criterios

_COLUMNAS = {
    "ccaas",
    "provincias",
    "cpvs",
    "tecnologias",
    "excluir_organos",
    "excluir_cpvs",
    "webhook_id",
}


def _presentes(c: Any) -> set[str]:
    filas = c.execute(
        "SELECT column_name FROM information_schema.columns "
        "WHERE table_schema = current_schema() AND table_name = 'watchlist_rules'"
    ).fetchall()
    return _COLUMNAS & {f[0] for f in filas}


def test_comprobar_criterios_multivalor() -> None:
    comprobar_criterios(
        WatchlistRule(
            visibility="organization",
            ccaas=["Madrid", "Andalucía"],
            provincias=["Sevilla"],
            webhook_id=5,
        )
    )

    with pytest.raises(ValueError, match="reglas compartidas"):
        comprobar_criterios(WatchlistRule(visibility="private", webhook_id=5))

    with pytest.raises(ValueError, match="comunidad elegida"):
        comprobar_criterios(WatchlistRule(ccaas=["Madrid"], provincias=["Sevilla"]))

    with pytest.raises(ValueError, match="sin publicidad"):
        comprobar_criterios(WatchlistRule(procedimiento="03", max_ofertas_esperadas=2))


def test_v230_baja_y_sube(tmp_db: object) -> None:
    modulo = importlib.import_module("db.alembic.versions.v230_watchlist_multivalor_y_webhook")
    with connect() as c, patch.object(modulo, "op") as op_falso:
        op_falso.execute.side_effect = c.execute
        assert _presentes(c) == _COLUMNAS
        modulo.downgrade()
        assert _presentes(c) == set()
        modulo.upgrade()
        modulo.upgrade()
        assert _presentes(c) == _COLUMNAS
