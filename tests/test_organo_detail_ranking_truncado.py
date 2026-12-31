"""El drill-down de órgano agrega KPIs y estacionalidad en SQL, y acota el ranking.

Solo el ranking lee filas, las ``TOPE_RANKING`` más recientes, y la respuesta
declara el corte con ``ranking_truncado``/``ranking_corte`` (ADR-026, camino 2).
Por debajo del tope, la respuesta es la que daba pandas sobre todas las filas,
con una diferencia buscada: pandas dejaba en NaT las fechas con otro formato que
la primera, y la estacionalidad perdía esas publicaciones.
"""

from __future__ import annotations

from datetime import date
from typing import Any
from unittest.mock import patch

import pandas as pd
import pytest

from db.database import connect, connect_read
from db.repositories.aggregates import LicitacionesFilters
from db.repositories.aggregates.filtros import _build_where
from db.repositories.base import rows_to_dicts
from services.analytics import organo_detail as od
from services.analytics._comun import to_repo_filters
from services.analytics.corte import recortar_por_dia
from services.analytics.organo_detail import OrganoDetailFilters, get_organo_detail
from tests.escenarios import sembrar_licitacion

ORGANO = "ORG RANKING"


def _fila(id_externo: str, fecha_publicacion: str | None) -> Any:
    """Fila como las de ``licitaciones_por_organo`` (``Any``: hace de TypedDict)."""
    return {
        "id_externo": id_externo,
        "titulo": f"Licitación {id_externo}",
        "organo_contratacion": ORGANO,
        "importe": 100_000.0,
        "cpv": "72000000",
        "tipo_contrato": "2",
        "estado": "PUB",
        "fecha_publicacion": fecha_publicacion,
        "fecha_limite": None,
        "ccaa": "Madrid",
        "tecnologia": "SAP",
        "url": None,
    }


# ── El corte, sin BD ────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("fechas", "tope", "quedan", "corte"),
    [
        pytest.param(
            ["2026-05-03", "2026-05-02", "2026-05-01", "2026-05-01"],
            3,
            2,
            "2026-05-01",
            id="saca-entera-la-fecha-que-parte-el-tope",
        ),
        # Comparando la cadena entera, la segunda se quedaba dentro de un día
        # que la respuesta dice excluir.
        pytest.param(
            ["2026-05-03", "2026-05-01T10:00:00+00:00", "2026-05-01", "2026-05-01"],
            3,
            1,
            "2026-05-01",
            id="el-dia-llega-en-dos-formatos",
        ),
        pytest.param(
            ["2026-05-03", "2026-05-01T18:00:00+00:00"], 1, 1, "2026-05-01", id="fila-con-hora"
        ),
        pytest.param(["2026-05-03", None, None], 2, 1, None, id="corte-en-las-sin-fecha"),
    ],
)
def test_el_corte_es_por_dia_entero(
    fechas: list[str | None], tope: int, quedan: int, corte: str | None
) -> None:
    leidas = [_fila(str(i), fecha) for i, fecha in enumerate(fechas)]
    assert recortar_por_dia(leidas, "fecha_publicacion", tope) == (leidas[:quedan], corte)


def _detalle_sin_bd(leidas: list[Any], por_mes: list[dict[str, Any]], tope: int) -> Any:
    kpis = {"total": 3, "importe_total": 300_000.0, "con_importe": 3, "adjudicadas": 0}
    with (
        patch.object(od, "TOPE_RANKING", tope),
        patch.object(od._repo, "organo_kpis", return_value=kpis),
        patch.object(od._repo, "organo_publicaciones_por_mes", return_value=por_mes),
        patch.object(od._repo, "licitaciones_por_organo", return_value=leidas),
        patch.object(od._adj_repo, "top_adjudicatarios_por_organo", return_value=[]),
        patch.object(od._adj_repo, "mayores_adjudicatarios_por_organo", return_value=[]),
        patch.object(od._adj_repo, "lead_time_mediano_por_organo", return_value=None),
        patch.object(od._adj_repo, "mejor_adjudicacion_por_licitacion", return_value=[]),
        patch.object(od, "load_importe_percentiles"),
    ):
        return get_organo_detail(ORGANO, OrganoDetailFilters())


def test_si_el_corte_no_deja_filas_el_ranking_sale_vacio_y_declarado() -> None:
    mismo_dia = [_fila(c, "2026-05-01") for c in "ABC"]

    result = _detalle_sin_bd(mismo_dia, [{"mes": "2026-05", "publicaciones": 3}], tope=2)

    assert result.kpis.total_licitaciones == 3
    assert result.top_scored == []
    assert (result.ranking_truncado, result.ranking_corte) == (True, "2026-05-01")


def test_un_mes_mal_escrito_se_salta_en_vez_de_tumbar_el_endpoint() -> None:
    # Una fila antigua «2019-3-05» da el bucket «2019-3-».
    por_mes = [{"mes": "2019-3-", "publicaciones": 1}, {"mes": "2026-05", "publicaciones": 2}]

    result = _detalle_sin_bd([], por_mes, tope=5)

    assert [(e.mes_numero, e.count) for e in result.estacionalidad] == [(5, 2)]


# ── Paridad y corte contra Postgres ─────────────────────────────────────────


def _insertar(*filas: Any) -> None:
    for fila in filas:
        sembrar_licitacion(**fila)


def _proyeccion_sin_tope(organo: str, filters: Any, **_: Any) -> list[dict[str, Any]]:
    """Todas las filas del órgano: lo que se leía antes del tope."""
    where, params = _build_where(filters)
    # `where` sale de `_build_where`, con marcadores %s: nada de entrada externa.
    sql = (
        "SELECT id_externo, titulo, organo_contratacion, importe, cpv, "  # noqa: S608
        "       tipo_contrato, estado, fecha_publicacion, fecha_limite, "
        "       ccaa, tecnologia, url "
        "FROM licitaciones "
        f"WHERE {where} AND organo_contratacion = %s"
    )
    with connect_read() as c:
        return rows_to_dicts(c.execute(sql, [*params, organo]))


@pytest.mark.parametrize(
    ("organo", "filtros"),
    [
        pytest.param(ORGANO, OrganoDetailFilters(), id="sin-filtros"),
        # El nombre llega tal cual está guardado, espacio final incluido, y con
        # un filtro de fecha activo: las cinco piezas tienen que medir lo mismo.
        pytest.param(
            "ORG ESPACIO ", OrganoDetailFilters(fecha_desde=date(2025, 2, 1)), id="espacio-y-fecha"
        ),
    ],
)
def test_paridad_con_el_calculo_en_pandas(
    tmp_db, organo: str, filtros: OrganoDetailFilters
) -> None:
    propias = {"organo_contratacion": organo}
    _insertar(
        {**_fila("PAR-1", "2025-01-15"), **propias},
        {**_fila("PAR-2", "2025-03-02"), **propias, "estado": "ADJ"},
        {**_fila("PAR-3", "2025-03-28"), **propias, "importe": None},
        {**_fila("PAR-4", "2025-07-10"), **propias, "importe": 2_500_000.0},
        {**_fila("PAR-5", "2026-01-20"), **propias},
        {**_fila("PAR-6", None), **propias},
        # Otro órgano, y el mismo nombre sin el espacio: ninguno puede colarse.
        {**_fila("OTRO-1", "2025-02-01"), "organo_contratacion": "OTRO"},
        {**_fila("OTRO-2", "2025-04-01"), "organo_contratacion": "ORG ESPACIO"},
    )

    nuevo = get_organo_detail(organo, filtros)
    with patch.object(od._repo, "licitaciones_por_organo", side_effect=_proyeccion_sin_tope):
        sin_tope = get_organo_detail(organo, filtros)

    df = pd.DataFrame(_proyeccion_sin_tope(organo, to_repo_filters(filtros)))
    importe = pd.to_numeric(df["importe"], errors="coerce")
    fechas = pd.to_datetime(df["fecha_publicacion"], errors="coerce", utc=True).dropna()
    assert nuevo.ranking_truncado is False
    assert nuevo.kpis.total_licitaciones == len(df) > 0
    assert nuevo.kpis.importe_total == pytest.approx(importe.sum())
    assert nuevo.kpis.importe_medio == pytest.approx(importe.mean())
    assert nuevo.kpis.pct_adjudicado == pytest.approx((df["estado"] == "ADJ").mean() * 100)
    assert nuevo.estacionalidad == od._estacionalidad([(f.year, f.month) for f in fechas])

    def ranking(result: od.OrganoDetailResult) -> list[tuple[str, float]]:
        return sorted((s.id_externo, s.score) for s in result.top_scored)

    assert ranking(nuevo) == ranking(sin_tope)


def test_la_estacionalidad_cuenta_las_fechas_de_otro_formato(tmp_db) -> None:
    _insertar(
        _fila("FMT-1", "2025-04-10"),
        _fila("FMT-2", "2025-04-20T10:00:00+00:00"),
        _fila("FMT-3", "2026-04-05"),
    )

    result = get_organo_detail(ORGANO, OrganoDetailFilters())

    # Tres publicaciones en los dos abriles del tramo. Con la fecha con hora
    # descartada, como hacía pandas, saldría 2 / 2 = 1.
    assert {e.mes_numero: (e.count, e.media) for e in result.estacionalidad}[4] == (2, 1.5)


def test_el_score_del_ranking_no_depende_del_formato_de_la_fecha_limite(tmp_db) -> None:
    _insertar(
        {**_fila("LIM-1", "2026-05-02"), "fecha_limite": "2099-01-15"},
        {**_fila("LIM-2", "2026-05-02"), "fecha_limite": "2099-01-15T10:00:00+00:00"},
    )

    [una, otra] = get_organo_detail(ORGANO, OrganoDetailFilters()).top_scored

    assert una.score == otra.score


def test_peso_del_comprador_exige_cinco_pesos_conocidos(tmp_db) -> None:
    _insertar(*(_fila(f"PESO-{i}", "2026-04-20") for i in range(6)))
    with connect() as conn:
        for i, peso in enumerate([20, 40, 90, 60]):
            conn.execute(
                "UPDATE licitaciones SET peso_precio_pct=%s WHERE id_externo=%s",
                (peso, f"PESO-{i}"),
            )
    assert get_organo_detail(ORGANO, OrganoDetailFilters()).kpis.peso_mediano is None
    with connect() as conn:
        conn.execute("UPDATE licitaciones SET peso_precio_pct=50 WHERE id_externo='PESO-4'")
    kpis = get_organo_detail(ORGANO, OrganoDetailFilters()).kpis
    assert (kpis.total_licitaciones, kpis.con_peso, kpis.peso_mediano) == (6, 5, 50)


def test_con_mas_licitaciones_que_el_tope_corta_el_ranking_y_no_los_kpis(tmp_db) -> None:
    dias = ("04", "03", "02", "02", "01")
    _insertar(*(_fila(f"CORTE-{i}", f"2026-05-{dia}") for i, dia in enumerate(dias, 1)))

    with patch.object(od, "TOPE_RANKING", 3):
        result = get_organo_detail(ORGANO, OrganoDetailFilters())
    # El tope vive en el SQL: sin el ``LIMIT``, el corte seguiría en verde.
    leidas = od._repo.licitaciones_por_organo(ORGANO, LicitacionesFilters(), limite=2)

    assert result.kpis.total_licitaciones == 5
    assert (result.ranking_truncado, result.ranking_corte) == (True, "2026-05-02")
    assert sorted(s.id_externo for s in result.top_scored) == ["CORTE-1", "CORTE-2"]
    assert [f["id_externo"] for f in leidas] == ["CORTE-1", "CORTE-2"]
