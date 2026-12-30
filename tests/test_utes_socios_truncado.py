"""C3.2 — los socios de UTE se leen con tope y ``UTEResult`` declara el corte (ADR-026).

``load_ute_rows`` trae como mucho ``TOPE_SOCIOS`` adjudicaciones, las más recientes, y
el corte es por día (``services.analytics.corte``). Por debajo del tope, los socios son
los que salían de la lectura sin tope.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest

from services.analytics import utes as ut
from services.analytics.corte import recortar_por_dia
from services.analytics.utes import UTEFilters, get_utes


def _f(nombre: str, fecha: str | None) -> dict[str, Any]:
    return {"nombre": nombre, "importe_adjudicado": 100.0, "fecha_adjudicacion": fecha}


@pytest.mark.parametrize(
    ("fechas", "tope", "quedan", "corte"),
    [
        pytest.param(["2026-05-02", "2026-05-01"], 2, 2, None, id="sin_fila_de_mas_no_corta"),
        pytest.param(
            ["2026-05-03", "2026-05-01T10:00:00+00:00", "2026-05-01", "2026-05-01"],
            3,
            1,
            "2026-05-01",
            id="saca_entero_el_dia_que_parte_aunque_llegue_en_dos_formatos",
        ),
        pytest.param(["2026-05-03", None, None], 2, 1, None, id="corte_en_las_sin_fecha"),
    ],
)
def test_el_corte_es_por_dia(
    fechas: list[str | None], tope: int, quedan: int, corte: str | None
) -> None:
    leidas = [_f(f"E{i}", fecha) for i, fecha in enumerate(fechas)]
    assert recortar_por_dia(leidas, "fecha_adjudicacion", tope) == (leidas[:quedan], corte)


def _utes_sin_bd(leidas: list[dict[str, Any]], tope: int) -> tuple[ut.UTEResult, Any]:
    campos = ("total_ute", "importe_ute", "total_individual", "importe_individual")
    kpis = dict.fromkeys((*campos, "empresas_distintas"), 0)
    with (
        patch.object(ut, "TOPE_SOCIOS", tope),
        patch.object(ut._repo, "load_ute_rows", return_value=leidas) as lectura,
        patch.object(ut._repo, "ute_kpis", return_value=kpis),
        patch.object(ut._repo, "ute_top_miembros", return_value=[]),
        patch.object(ut._repo, "ute_evolucion", return_value=[]),
    ):
        return get_utes(UTEFilters()), lectura


#: Veinticinco UTE de dos socios, todas con un contrato y el mismo importe.
_EMPATADAS = [_f(f"UTE EMPRESA{i:02d} - SOCIA{i:02d}", "2026-05-01") for i in range(25)]


def test_el_top_20_no_depende_del_orden_de_lectura() -> None:
    """Con empates en el puesto 20, el `sorted` estable dejaba decidir al orden de lectura."""
    en_orden, _ = _utes_sin_bd(_EMPATADAS, tope=100)
    al_reves, _ = _utes_sin_bd(_EMPATADAS[::-1], tope=100)

    assert len(en_orden.socios_frecuentes) == 20
    assert en_orden.socios_frecuentes == al_reves.socios_frecuentes


def test_get_utes_pide_una_fila_de_mas_y_declara_el_corte() -> None:
    leidas = [
        _f("UTE ALFA - BETA", "2026-05-03"),
        _f("UTE ALFA - BETA", "2026-05-02"),
        _f("UTE GAMMA - DELTA", "2026-05-01"),
    ]

    res, lectura = _utes_sin_bd(leidas, tope=2)

    assert lectura.call_args.kwargs["limite"] == 3
    assert (res.socios_truncado, res.socios_corte) == (True, "2026-05-01")
    (par,) = res.socios_frecuentes
    assert (par.empresa_a, par.empresa_b, par.contratos) == ("ALFA", "BETA", 2)


def _sembrar(filas: list[dict[str, Any]]) -> None:
    from db.upsert import (
        Adjudicacion,
        Licitacion,
        replace_adjudicaciones_batch,
        upsert_licitaciones,
    )

    por_id = {f"UTE-TOPE-{i}": f for i, f in enumerate(filas)}
    upsert_licitaciones([Licitacion(id_externo=i, titulo=f"Contrato {i}") for i in por_id])
    _total, _dropped, failed = replace_adjudicaciones_batch(
        {i: [Adjudicacion(licitacion_id=i, **f)] for i, f in por_id.items()}
    )
    assert failed == 0


def _lectura_antigua(*, pattern: str, limite: int, **filtros: Any) -> list[dict[str, Any]]:
    """La consulta de ``load_ute_rows`` antes del tope, tal cual era."""
    from db.database import connect_read
    from db.repositories.adjudicaciones import _adj_filter_conditions
    from db.repositories.base import rows_to_dicts

    del limite  # la antigua no lo tenía
    conditions, params = _adj_filter_conditions(**filtros)
    where = " AND ".join(["COALESCE(a.nombre ~* %s, FALSE)", *conditions])
    # Fragmentos constantes del repo y marcadores %s: nada de entrada externa.
    sql = f"SELECT a.nombre, a.importe_adjudicado FROM adjudicaciones a WHERE {where}"  # noqa: S608
    with connect_read() as c:
        return [
            {**fila, "fecha_adjudicacion": None}
            for fila in rows_to_dicts(c.execute(sql, [pattern, *params]))
        ]


_FILAS_UTE = [
    _f("UTE ALFA - BETA", "2025-01-10"),
    _f("UTE ALFA - BETA - GAMMA", "2025-03-01"),
    _f("UTE BETA, GAMMA", "2025-06-15"),
    _f("UTE DELTA Y EPSILON", "2025-09-01"),
    _f("UTE DELTA - EPSILON (LOTE 2)", None),
    _f("EMPRESA SOLA SL", "2025-02-02"),
]


@pytest.mark.parametrize(
    ("filas", "pares"), [(_FILAS_UTE, 4), (_EMPATADAS, 20)], ids=["ute", "empates_en_el_puesto_20"]
)
def test_paridad_con_la_lectura_sin_tope(tmp_db, filas: list[dict[str, Any]], pares: int) -> None:
    """La lista se compara tal cual: el ``ORDER BY`` nuevo no cambia qué pares entran."""
    _sembrar(filas)

    nuevo = get_utes(UTEFilters())
    with patch.object(ut._repo, "load_ute_rows", side_effect=_lectura_antigua):
        antiguo = get_utes(UTEFilters())

    assert nuevo.socios_truncado is False
    assert len(nuevo.socios_frecuentes) == pares
    assert nuevo.socios_frecuentes == antiguo.socios_frecuentes


def test_con_mas_filas_que_el_tope_corta_por_dia_y_lo_declara(tmp_db) -> None:
    from db.repositories.adjudicaciones import AdjudicacionRepository

    _sembrar(_FILAS_UTE)

    with patch.object(ut, "TOPE_SOCIOS", 2):
        res = get_utes(UTEFilters())

    # Entran las dos más recientes; la tercera, del 2025-03-01, marca el corte.
    assert (res.socios_truncado, res.socios_corte) == (True, "2025-03-01")
    assert sorted((p.empresa_a, p.empresa_b) for p in res.socios_frecuentes) == [
        ("BETA", "GAMMA"),
        ("DELTA", "EPSILON"),
    ]
    # Los KPIs no se recortan: cuentan las cinco UTE.
    assert res.kpis.total_ute == 5

    # El tope vive en el SQL: sin el ``LIMIT``, lo de arriba seguiría en verde.
    filas = AdjudicacionRepository().load_ute_rows(pattern=ut._UTE_PATTERN, limite=2)
    assert [f["fecha_adjudicacion"] for f in filas] == ["2025-09-01", "2025-06-15"]
