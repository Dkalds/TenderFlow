"""El SQL del keyset y el cursor opaco del listado ordenado, sin BD.

La paginación completa contra Postgres está en
``tests/test_cursor_ordenado_integration.py``.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import MagicMock

import pytest

import db.repositories.licitaciones.listado as listado
from api.routes.licitaciones._base import _decode_cursor_orden, _encode_cursor_orden
from db.repositories.licitaciones import LicitacionRepository
from db.repositories.licitaciones.filtros import _orden, _orden_cursor
from shared.dto import FiltrosLicitacion


@pytest.fixture()
def conexion(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    conn = MagicMock()
    conn.__enter__.return_value = conn
    conn.execute.return_value.fetchone.return_value = (7,)
    conn.execute.return_value.fetchall.return_value = []
    monkeypatch.setattr(listado, "connect_read", lambda: conn)
    return conn


def _sentencia(conexion: MagicMock) -> tuple[str, list[Any]]:
    conexion.execute.assert_called_once()
    sql, params = conexion.execute.call_args.args
    return sql, list(params)


@pytest.mark.parametrize(
    ("sort", "columna", "descendente"),
    [
        ("fecha_publicacion", "fecha_publicacion", True),
        ("-fecha_publicacion", "fecha_publicacion", False),
        ("importe", "importe", False),
        ("-importe", "importe", True),
        ("titulo", "titulo", False),
        ("-titulo", "titulo", True),
    ],
)
def test_los_seis_ordenes_significan_lo_mismo_que_en_offset(
    sort: str, columna: str, descendente: bool
) -> None:
    """El front manda el mismo valor de ``sort`` a los dos listados."""
    col, desc = _orden_cursor(sort)
    assert (col.key, desc) == (columna, descendente)
    offset = f"licitaciones.{columna} {'DESC' if descendente else 'ASC'}"
    assert str(_orden(sort).compile()) == offset


def test_un_orden_desconocido_no_llega_al_sql() -> None:
    with pytest.raises(ValueError):
        _orden_cursor("ml_proba; DROP TABLE licitaciones")


def test_sin_orden_el_cursor_es_el_de_siempre(conexion: MagicMock) -> None:
    LicitacionRepository().list_cursor(cursor_fecha="2026-03-01", cursor_id="X", limit=10)
    sql, _ = _sentencia(conexion)
    assert "ORDER BY licitaciones.fecha_publicacion DESC, licitaciones.id_externo DESC" in sql
    assert "NULLS LAST" not in sql


@pytest.mark.parametrize(
    ("args", "keyset", "orden", "ultimos_params"),
    [
        pytest.param(
            {"sort": "-importe", "cursor_orden": (1000.0, "X-9")},
            "licitaciones.importe < %s OR licitaciones.importe = %s "
            "AND licitaciones.id_externo < %s OR licitaciones.importe IS NULL",
            "licitaciones.importe DESC NULLS LAST, licitaciones.id_externo DESC",
            [1000.0, 1000.0, "X-9"],
            id="con-valor",
        ),
        pytest.param(
            {"sort": "importe", "cursor_orden": (None, "X-9")},
            "licitaciones.importe IS NULL AND licitaciones.id_externo > %s",
            "licitaciones.importe ASC NULLS LAST, licitaciones.id_externo ASC",
            ["X-9"],
            id="en-la-cola-de-nulos-solo-avanza-el-id",
        ),
        pytest.param(
            {"sort": "titulo", "filtros": FiltrosLicitacion(ccaa="Madrid")},
            "",
            "licitaciones.titulo ASC NULLS LAST, licitaciones.id_externo ASC",
            ["Madrid"],
            id="primera-pagina",
        ),
    ],
)
def test_keyset_de_un_orden(
    conexion: MagicMock,
    args: dict[str, Any],
    keyset: str,
    orden: str,
    ultimos_params: list[Any],
) -> None:
    LicitacionRepository().list_cursor(**args, limit=10)
    sql, params = _sentencia(conexion)
    assert keyset in sql
    assert f"ORDER BY {orden}" in sql
    # Una fila de más para saber si hay siguiente.
    assert params[-len(ultimos_params) - 1 :] == [*ultimos_params, 11]


def test_el_total_cuenta_el_mismo_universo(conexion: MagicMock) -> None:
    filtros = FiltrosLicitacion(ccaa="Madrid", importe_min=10.0)
    assert LicitacionRepository().count_cursor(filtros) == 7
    sql, params = _sentencia(conexion)
    assert sql.startswith("SELECT count(*)")
    assert "licitaciones.inclusion_reason = 'cpv_ti_universe'" in sql  # el mismo `solo_universo`
    assert "Madrid" in params and 10.0 in params


@pytest.mark.parametrize("valor", [123456.78, None, "Suministro de licencias", 0.0])
def test_el_cursor_ordenado_va_y_vuelve(valor: Any) -> None:
    token = _encode_cursor_orden("-importe", valor, "PA-S 2026/000058")
    assert _decode_cursor_orden(token, "-importe") == (valor, "PA-S 2026/000058")
