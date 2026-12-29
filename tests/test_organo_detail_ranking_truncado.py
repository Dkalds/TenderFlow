"""C3.2 — el drill-down de órgano agrega KPIs y estacionalidad, y acota el ranking.

``licitaciones_por_organo`` traía todas las licitaciones del órgano a pandas
para sacar cuatro KPIs, una estacionalidad y un top 30 por score. Ahora:

- los KPIs salen de ``organo_kpis`` y la estacionalidad de
  ``organo_publicaciones_por_mes``, agregados sobre el órgano entero;
- solo el ranking lee filas, las ``TOPE_RANKING`` más recientes, y la respuesta
  declara el corte con ``ranking_truncado``/``ranking_corte`` (ADR-026, camino 2).

Paridad (Postgres): por debajo del tope, la respuesta es la que daba el cálculo
en pandas sobre la proyección sin tope. Hay una diferencia buscada: pandas
deduce el formato de fecha de la primera fila y dejaba como NaT las de otro
formato, así que la estacionalidad de un órgano con formatos mezclados perdía
publicaciones; ahora cuentan todas.
"""

from __future__ import annotations

from datetime import date
from typing import Any
from unittest.mock import patch

import pandas as pd
import pytest

from services.analytics import organo_detail as od
from services.analytics.organo_detail import OrganoDetailFilters, get_organo_detail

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


def test_el_corte_saca_entera_la_fecha_que_parte_el_tope() -> None:
    leidas = [
        _fila("A", "2026-05-03"),
        _fila("B", "2026-05-02"),
        _fila("C", "2026-05-01"),
        _fila("D", "2026-05-01"),
    ]
    with patch.object(od, "TOPE_RANKING", 3):
        filas, corte = od._recortar(leidas)
    assert [f["id_externo"] for f in filas] == ["A", "B"]
    assert corte == "2026-05-01"


def test_el_corte_es_por_dia_aunque_el_dia_llegue_en_dos_formatos() -> None:
    # En orden de texto descendente, la de hora va antes que la fecha sola del
    # mismo día: comparando la cadena entera, B se quedaba dentro de un día que
    # la respuesta dice excluir.
    leidas = [
        _fila("A", "2026-05-03"),
        _fila("B", "2026-05-01T10:00:00+00:00"),
        _fila("C", "2026-05-01"),
        _fila("D", "2026-05-01"),
    ]
    with patch.object(od, "TOPE_RANKING", 3):
        filas, corte = od._recortar(leidas)
    assert [f["id_externo"] for f in filas] == ["A"]
    assert corte == "2026-05-01"


def test_con_el_corte_en_una_fila_con_hora_el_corte_es_su_dia() -> None:
    leidas = [_fila("A", "2026-05-03"), _fila("B", "2026-05-01T18:00:00+00:00")]
    with patch.object(od, "TOPE_RANKING", 1):
        filas, corte = od._recortar(leidas)
    assert ([f["id_externo"] for f in filas], corte) == (["A"], "2026-05-01")


def test_con_el_corte_en_las_sin_fecha_quedan_todas_las_fechadas() -> None:
    leidas = [_fila("A", "2026-05-03"), _fila("B", None), _fila("C", None)]
    with patch.object(od, "TOPE_RANKING", 2):
        filas, corte = od._recortar(leidas)
    assert [f["id_externo"] for f in filas] == ["A"]
    assert corte is None


def _detalle_sin_bd(leidas: list[Any], por_mes: list[dict[str, Any]], tope: int) -> Any:
    kpis = {"total": 3, "importe_total": 300_000.0, "con_importe": 3, "adjudicadas": 0}
    with (
        patch.object(od, "TOPE_RANKING", tope),
        patch.object(od._repo, "organo_kpis", return_value=kpis),
        patch.object(od._repo, "organo_publicaciones_por_mes", return_value=por_mes),
        patch.object(od._repo, "licitaciones_por_organo", return_value=leidas),
        patch.object(od._adj_repo, "top_adjudicatarios_por_organo", return_value=[]),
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
    # Una fila antigua «2019-3-05» da el bucket «2019-3-»: pandas la dejaba en NaT.
    por_mes = [{"mes": "2019-3-", "publicaciones": 1}, {"mes": "2026-05", "publicaciones": 2}]

    result = _detalle_sin_bd([], por_mes, tope=5)

    assert [(e.mes_numero, e.count) for e in result.estacionalidad] == [(5, 2)]


# ── Paridad y corte contra Postgres ─────────────────────────────────────────


def _insertar(filas: list[dict[str, Any]]) -> None:
    from db.upsert import Licitacion, upsert_licitaciones

    upsert_licitaciones(
        [
            Licitacion(
                id_externo=f["id_externo"],
                titulo=f["titulo"],
                organo_contratacion=f["organo_contratacion"],
                importe=f["importe"],
                estado=f["estado"],
                fecha_publicacion=f["fecha_publicacion"],
                ccaa=f["ccaa"],
                tecnologia=f["tecnologia"],
            )
            for f in filas
        ]
    )


def _proyeccion_antigua(organo: str, filters: Any, *, limite: int) -> list[dict[str, Any]]:
    """La consulta de ``licitaciones_por_organo`` antes del tope, tal cual era."""
    from db.database import connect_read
    from db.repositories.aggregates.filtros import _build_where
    from db.repositories.base import rows_to_dicts

    del limite  # la antigua no lo tenía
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


def _referencia_pandas(filas: list[dict[str, Any]]) -> dict[str, Any]:
    """KPIs y estacionalidad como los calculaba el servicio en pandas."""
    df = pd.DataFrame(filas)
    importe = pd.to_numeric(df["importe"], errors="coerce")
    fechas = pd.to_datetime(df["fecha_publicacion"], errors="coerce", utc=True).dropna()
    total = len(df)
    con_importe = int(importe.notna().sum())
    return {
        "total": total,
        "importe_total": float(importe.sum(skipna=True)),
        "importe_medio": float(importe.sum(skipna=True) / con_importe) if con_importe else 0.0,
        "pct_adjudicado": len(df[df["estado"] == "ADJ"]) / total * 100,
        "estacionalidad": od._estacionalidad([(int(f.year), int(f.month)) for f in fechas]),
    }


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
    filas = [
        _fila("PAR-1", "2025-01-15"),
        _fila("PAR-2", "2025-03-02"),
        _fila("PAR-3", "2025-03-28"),
        _fila("PAR-4", "2025-07-10"),
        _fila("PAR-5", "2026-01-20"),
        _fila("PAR-6", None),
    ]
    for fila in filas:
        fila["organo_contratacion"] = organo
    filas[1]["estado"] = "ADJ"
    filas[2]["importe"] = None
    filas[3]["importe"] = 2_500_000.0
    # Otro órgano, y el mismo nombre sin el espacio: ninguno puede colarse.
    ajenas = [{**_fila("OTRO-1", "2025-02-01"), "organo_contratacion": "OTRO"}]
    if organo != organo.strip():
        ajenas.append({**_fila("OTRO-2", "2025-04-01"), "organo_contratacion": organo.strip()})
    _insertar([*filas, *ajenas])

    nuevo = get_organo_detail(organo, filtros)
    with patch.object(od._repo, "licitaciones_por_organo", side_effect=_proyeccion_antigua):
        con_la_proyeccion_antigua = get_organo_detail(organo, filtros)
    referencia = _referencia_pandas(
        _proyeccion_antigua(organo, od._to_repo_filters(filtros), limite=0)
    )

    assert nuevo.ranking_truncado is False
    assert nuevo.kpis.total_licitaciones == referencia["total"] > 0
    assert nuevo.kpis.importe_total == pytest.approx(referencia["importe_total"])
    assert nuevo.kpis.importe_medio == pytest.approx(referencia["importe_medio"])
    assert nuevo.kpis.pct_adjudicado == pytest.approx(referencia["pct_adjudicado"])
    assert nuevo.estacionalidad == referencia["estacionalidad"]

    def ranking(result: od.OrganoDetailResult) -> list[tuple[str, float]]:
        return sorted((s.id_externo, s.score) for s in result.top_scored)

    assert ranking(nuevo) == ranking(con_la_proyeccion_antigua)


def test_la_estacionalidad_cuenta_las_fechas_de_otro_formato(tmp_db) -> None:
    """Lo que pandas perdía: la segunda forma de fecha salía NaT."""
    _insertar(
        [
            _fila("FMT-1", "2025-04-10"),
            _fila("FMT-2", "2025-04-20T10:00:00+00:00"),
            _fila("FMT-3", "2026-04-05"),
        ]
    )

    result = get_organo_detail(ORGANO, OrganoDetailFilters())

    abril = {e.mes_numero: e.count for e in result.estacionalidad}[4]
    # Tres publicaciones en los dos abriles del tramo: round(1,5) = 2. Con la
    # fecha con hora descartada, como hacía pandas, saldría round(2 / 2) = 1.
    assert abril == 2


def test_peso_del_comprador_exige_cinco_pesos_conocidos(tmp_db) -> None:
    from db.database import connect

    _insertar([_fila(f"PESO-{i}", "2026-04-20") for i in range(6)])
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
    _insertar(
        [
            _fila("CORTE-1", "2026-05-04"),
            _fila("CORTE-2", "2026-05-03"),
            _fila("CORTE-3", "2026-05-02"),
            _fila("CORTE-4", "2026-05-02"),
            _fila("CORTE-5", "2026-05-01"),
        ]
    )

    with patch.object(od, "TOPE_RANKING", 3):
        result = get_organo_detail(ORGANO, OrganoDetailFilters())

    assert result.kpis.total_licitaciones == 5
    assert result.ranking_truncado is True
    assert result.ranking_corte == "2026-05-02"
    assert sorted(s.id_externo for s in result.top_scored) == ["CORTE-1", "CORTE-2"]


def test_la_consulta_no_trae_mas_filas_que_el_limite(tmp_db) -> None:
    """El tope vive en el SQL: sin el ``LIMIT``, el corte de arriba seguiría en verde."""
    from db.repositories.aggregates import LicitacionesFilters

    _insertar([_fila(f"LIM-{i}", f"2026-05-0{i + 1}") for i in range(4)])

    filas = od._repo.licitaciones_por_organo(ORGANO, LicitacionesFilters(), limite=2)

    assert [f["id_externo"] for f in filas] == ["LIM-3", "LIM-2"]
