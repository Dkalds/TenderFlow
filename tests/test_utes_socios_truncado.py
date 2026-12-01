"""C3.2 — los socios de UTE se leen con tope y lo declaran (ADR-026, camino 2).

``AdjudicacionRepository.load_ute_rows`` traía todas las adjudicaciones a UTE
del ámbito para parsear sus miembros en Python. Ahora lee como mucho
``TOPE_SOCIOS``, las más recientes, y ``UTEResult`` declara el corte con
``socios_truncado``/``socios_corte``. El corte es por día y vive en
``services.analytics.corte``, que comparte con el ranking del drill-down de
órgano.

Paridad (Postgres): por debajo del tope, los socios son los que salían de la
proyección sin tope.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

from services.analytics import utes as ut
from services.analytics.corte import recortar_por_dia
from services.analytics.utes import UTEFilters, get_utes

# ── El corte por día, sin BD ────────────────────────────────────────────────


def _f(nombre: str, fecha: str | None) -> dict[str, Any]:
    return {"nombre": nombre, "importe_adjudicado": 100.0, "fecha_adjudicacion": fecha}


def test_sin_fila_de_mas_no_corta() -> None:
    leidas = [_f("A", "2026-05-02"), _f("B", "2026-05-01")]
    assert recortar_por_dia(leidas, "fecha_adjudicacion", 2) == (leidas, None)


def test_saca_entero_el_dia_que_parte_el_tope_aunque_llegue_en_dos_formatos() -> None:
    leidas = [
        _f("A", "2026-05-03"),
        _f("B", "2026-05-01T10:00:00+00:00"),
        _f("C", "2026-05-01"),
        _f("D", "2026-05-01"),
    ]
    filas, corte = recortar_por_dia(leidas, "fecha_adjudicacion", 3)
    assert ([f["nombre"] for f in filas], corte) == (["A"], "2026-05-01")


def test_con_el_corte_en_las_sin_fecha_quedan_todas_las_fechadas() -> None:
    leidas = [_f("A", "2026-05-03"), _f("B", None), _f("C", None)]
    filas, corte = recortar_por_dia(leidas, "fecha_adjudicacion", 2)
    assert ([f["nombre"] for f in filas], corte) == (["A"], None)


_KPIS_VACIOS: dict[str, Any] = {
    "total_ute": 0,
    "importe_ute": 0,
    "total_individual": 0,
    "importe_individual": 0,
    "empresas_distintas": 0,
}


def _utes_sin_bd(leidas: list[dict[str, Any]], tope: int) -> tuple[ut.UTEResult, Any]:
    with (
        patch.object(ut, "TOPE_SOCIOS", tope),
        patch.object(ut._repo, "load_ute_rows", return_value=leidas) as lectura,
        patch.object(ut._repo, "ute_kpis", return_value=_KPIS_VACIOS),
        patch.object(ut._repo, "ute_top_miembros", return_value=[]),
        patch.object(ut._repo, "ute_evolucion", return_value=[]),
    ):
        return get_utes(UTEFilters()), lectura


def _veinticinco_pares_empatados() -> list[dict[str, Any]]:
    """Veinticinco UTE de dos socios, todas con un contrato y el mismo importe."""
    return [_f(f"UTE EMPRESA{i:02d} - SOCIA{i:02d}", "2026-05-01") for i in range(25)]


def test_el_top_20_no_depende_del_orden_de_lectura() -> None:
    """Con empates en el puesto 20, el `sorted` estable dejaba decidir al orden
    en que llegaban las filas: el `ORDER BY` nuevo habría cambiado qué pares se
    ven sin que hubiera corte."""
    filas = _veinticinco_pares_empatados()

    en_orden, _ = _utes_sin_bd(filas, tope=100)
    al_reves, _ = _utes_sin_bd(list(reversed(filas)), tope=100)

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
    assert [(p.empresa_a, p.empresa_b, p.contratos) for p in res.socios_frecuentes] == [
        ("ALFA", "BETA", 2)
    ]


# ── Paridad y corte contra Postgres ─────────────────────────────────────────


def _sembrar(filas: list[dict[str, Any]]) -> None:
    from db.upsert import (
        Adjudicacion,
        Licitacion,
        replace_adjudicaciones_batch,
        upsert_licitaciones,
    )

    grouped: dict[str, list[Adjudicacion]] = {}
    lics = []
    for i, f in enumerate(filas):
        lic_id = f"UTE-TOPE-{i}"
        lics.append(Licitacion(id_externo=lic_id, titulo=f"Contrato {lic_id}"))
        grouped[lic_id] = [
            Adjudicacion(
                licitacion_id=lic_id,
                nombre=f["nombre"],
                importe_adjudicado=f["importe_adjudicado"],
                fecha_adjudicacion=f["fecha_adjudicacion"],
            )
        ]
    upsert_licitaciones(lics)
    _total, _dropped, failed = replace_adjudicaciones_batch(grouped)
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


def _filas_ute() -> list[dict[str, Any]]:
    return [
        _f("UTE ALFA - BETA", "2025-01-10"),
        _f("UTE ALFA - BETA - GAMMA", "2025-03-01"),
        _f("UTE BETA, GAMMA", "2025-06-15"),
        _f("UTE DELTA Y EPSILON", "2025-09-01"),
        _f("UTE DELTA - EPSILON (LOTE 2)", None),
        _f("EMPRESA SOLA SL", "2025-02-02"),
    ]


def test_paridad_con_la_lectura_sin_tope(tmp_db) -> None:
    _sembrar(_filas_ute())

    nuevo = get_utes(UTEFilters())
    with patch.object(ut._repo, "load_ute_rows", side_effect=_lectura_antigua):
        antiguo = get_utes(UTEFilters())

    assert nuevo.socios_truncado is False
    assert len(nuevo.socios_frecuentes) > 0

    def pares(res: ut.UTEResult) -> list[tuple[str, str, int, float]]:
        return sorted(
            (p.empresa_a, p.empresa_b, p.contratos, p.importe) for p in res.socios_frecuentes
        )

    assert pares(nuevo) == pares(antiguo)


def test_paridad_con_empates_en_el_puesto_20_compara_la_lista_tal_cual(tmp_db) -> None:
    """Con más de 20 pares empatados, el orden de lectura decidía cuáles entraban.

    Aquí la lista se compara sin ordenar: la consulta nueva (con `ORDER BY`) y
    la antigua (orden del heap) tienen que dar los mismos veinte, en el mismo
    orden.
    """
    _sembrar(_veinticinco_pares_empatados())

    nuevo = get_utes(UTEFilters())
    with patch.object(ut._repo, "load_ute_rows", side_effect=_lectura_antigua):
        antiguo = get_utes(UTEFilters())

    assert len(nuevo.socios_frecuentes) == 20
    assert nuevo.socios_frecuentes == antiguo.socios_frecuentes


def test_con_mas_filas_que_el_tope_corta_por_dia_y_lo_declara(tmp_db) -> None:
    _sembrar(_filas_ute())

    with patch.object(ut, "TOPE_SOCIOS", 2):
        res = get_utes(UTEFilters())

    # Las dos más recientes: 2025-09-01 (DELTA/EPSILON) y 2025-06-15
    # (BETA/GAMMA); la tercera, 2025-03-01, marca el corte.
    assert (res.socios_truncado, res.socios_corte) == (True, "2025-03-01")
    assert sorted((p.empresa_a, p.empresa_b) for p in res.socios_frecuentes) == [
        ("BETA", "GAMMA"),
        ("DELTA", "EPSILON"),
    ]
    # Los KPIs no se recortan: cuentan las cinco UTE.
    assert res.kpis.total_ute == 5


def test_la_consulta_no_trae_mas_filas_que_el_limite(tmp_db) -> None:
    """El tope vive en el SQL: sin el ``LIMIT``, el corte de arriba seguiría en verde."""
    from db.repositories.adjudicaciones import AdjudicacionRepository

    _sembrar(_filas_ute())

    filas = AdjudicacionRepository().load_ute_rows(pattern=ut._UTE_PATTERN, limite=2)

    assert [f["fecha_adjudicacion"] for f in filas] == ["2025-09-01", "2025-06-15"]
