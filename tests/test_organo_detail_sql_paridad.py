"""Paridad del drill-down de órgano: tres consultas acotadas contra el cálculo en pandas.

La muestra incluye los casos que separan las dos semánticas: hora en la fecha de
publicación y fecha pelada en la de adjudicación (días completos, no resta de
calendario), un intervalo que cruza el cambio de hora de marzo, adjudicaciones
sin nombre, importe o fecha y anteriores a la publicación, y otro órgano.
"""

from __future__ import annotations

from typing import Any, NamedTuple

import pandas as pd
import pytest

from db.database import connect_read
from db.repositories.adjudicaciones import (
    _EMPRESA_KEY_SQL,
    _GRAPH_FROM,
    AdjudicacionRepository,
)
from db.repositories.aggregates import LicitacionesFilters, build_licitaciones_where
from db.repositories.base import rows_to_dicts
from db.sql_fragments import _ts_utc
from services.analytics.organo_detail import (
    OrganoDetailFilters,
    _adj_lookup_for,
    get_organo_detail,
)
from tests.escenarios import sembrar_licitacion
from tests.recorridos import sembrar_adjudicacion

ORGANO = "ORG PARIDAD"
_REPO = AdjudicacionRepository()

#: id → (órgano, fecha_publicacion, importe, tecnologia)
_LICITACIONES = {
    "P1": (ORGANO, "2025-01-01T10:00:00", 1_000_000.0, "SAP"),
    "P2": (ORGANO, "2025-01-05T23:30:00", 500_000.0, "SAP"),
    "P3": (ORGANO, "2025-03-20T12:00:00", 300_000.0, "ORACLE"),
    "P4": (ORGANO, "2025-02-01T00:00:00", 200_000.0, "SAP"),
    "P5": (ORGANO, "2025-02-10T08:00:00", None, "SAP"),
    "P6": (ORGANO, "2025-04-01T09:15:00", 800_000.0, "SAP"),
    "OTRO1": ("ORG AJENO", "2025-01-01T10:00:00", 900_000.0, "SAP"),
}
#: (licitación, nombre, importe, fecha_adjudicacion). Fechas todas peladas: con
#: formatos mezclados `pd.to_datetime` infiere el del primer valor y anula los demás.
_ADJUDICACIONES = [
    ("P1", "ALFA SA", 900_000.0, "2025-01-11"),  # 9 días completos, no 10
    ("P1", "BETA SL", 50_000.0, "2025-01-11"),
    ("P2", "ALFA SA", 450_000.0, "2025-02-05"),
    ("P3", "ALFA SA", 280_000.0, "2025-04-20"),  # cruza el cambio de hora
    ("P3", "GAMMA SA", None, "2025-04-21"),
    ("P4", "BETA SL", 150_000.0, "2025-01-15"),  # anterior a la publicación
    ("P5", "ALFA SA", 100_000.0, None),
    ("P6", "BETA SL", None, "2025-06-01"),
    ("P6", "DELTA SA", 700_000.0, "2025-05-15"),
    ("OTRO1", "ALFA SA", 850_000.0, "2025-01-02"),
]


class Muestra(NamedTuple):
    filtros: LicitacionesFilters
    referencia: pd.DataFrame


@pytest.fixture(
    params=[
        pytest.param(LicitacionesFilters(), id="sin-filtro"),
        pytest.param(LicitacionesFilters(tecnologia="SAP"), id="tecnologia"),
        pytest.param(LicitacionesFilters(fecha_desde="2025-02-01"), id="fecha-desde"),
    ]
)
def muestra(tmp_db: Any, request: pytest.FixtureRequest) -> Muestra:
    """Los filtros y todas las adjudicaciones del órgano que los pasan."""
    for lic_id, (organo, publicada, importe, tecnologia) in _LICITACIONES.items():
        sembrar_licitacion(
            lic_id,
            f"Licitación {lic_id}",
            organo_contratacion=organo,
            importe=importe,
            estado="ADJ",
            fecha_publicacion=publicada,
            tecnologia=tecnologia,
        )
    for lic_id, nombre, importe, fecha in _ADJUDICACIONES:
        sembrar_adjudicacion(lic_id, nombre, importe_adjudicado=importe, fecha_adjudicacion=fecha)

    where, params = build_licitaciones_where(request.param, alias="l")
    sql = (
        f"SELECT a.licitacion_id, {_EMPRESA_KEY_SQL} AS nombre, "
        "       a.importe_adjudicado AS importe, a.fecha_adjudicacion, l.fecha_publicacion "
        f"{_GRAPH_FROM}"
        f"WHERE {where} AND l.organo_contratacion = %s"
    )
    with connect_read() as c:
        df = pd.DataFrame(rows_to_dicts(c.execute(sql, [*params, ORGANO])))
    return Muestra(request.param, df.assign(importe=pd.to_numeric(df["importe"], errors="coerce")))


def test_top_adjudicatarios_igual_que_pandas(muestra: Muestra) -> None:
    grupos = muestra.referencia.groupby("nombre")
    referencia = {
        str(nombre): (len(filas), float(filas["importe"].sum())) for nombre, filas in grupos
    }
    top = _REPO.top_adjudicatarios_por_organo(ORGANO, muestra.filtros)

    assert {f["nombre"]: (f["count"], float(f["importe"] or 0)) for f in top} == referencia
    assert len(top) == len(referencia)
    veces = [f["count"] for f in top]
    assert veces == sorted(veces, reverse=True)


def test_mayores_adjudicatarios_igual_que_pandas(muestra: Muestra) -> None:
    """Por importe: uno con un solo contrato grande va delante de quien gana más veces."""
    sumas = muestra.referencia.groupby("nombre")["importe"].sum()
    referencia = sumas[sumas > 0].sort_values(ascending=False)

    mayores = _REPO.mayores_adjudicatarios_por_organo(ORGANO, muestra.filtros, limit=2)

    assert [(f["nombre"], f["importe"]) for f in mayores] == list(referencia.head(2).items())


def test_un_organo_grande_no_pierde_a_quien_gana_una_vez_pero_mucho(tmp_db: Any) -> None:
    sembrar_licitacion("G", "Muchos contratos", organo_contratacion=ORGANO, estado="ADJ")
    for n in range(25):
        sembrar_adjudicacion("G", f"AAA {n:02}", importe_adjudicado=10.0)
    sembrar_adjudicacion("G", "ZETA SA", importe_adjudicado=132_890_749.0)

    detalle = get_organo_detail(ORGANO, OrganoDetailFilters())

    assert "ZETA SA" not in {a.nombre for a in detalle.top_adjudicatarios}
    assert detalle.mayores_adjudicatarios[0].nombre == "ZETA SA"
    assert len(detalle.mayores_adjudicatarios) == 5


def test_lead_time_mediano_igual_que_pandas(muestra: Muestra) -> None:
    publicada, adjudicada = (
        pd.to_datetime(muestra.referencia[columna], errors="coerce", utc=True)
        for columna in ("fecha_publicacion", "fecha_adjudicacion")
    )
    dias = (adjudicada - publicada).dt.days
    assert _REPO.lead_time_mediano_por_organo(ORGANO, muestra.filtros) == float(
        dias[dias > 0].median()
    )


def test_mejor_adjudicacion_igual_que_pandas(muestra: Muestra) -> None:
    ids = ["P1", "P2", "P3", "P5", "P6", "OTRO1", "NO-EXISTE"]
    df = muestra.referencia
    mejores = (
        df[df["licitacion_id"].isin(ids)]
        .sort_values("importe", ascending=False)
        .drop_duplicates(subset=["licitacion_id"], keep="first")
    )
    filas = _REPO.mejor_adjudicacion_por_licitacion(ORGANO, ids, muestra.filtros)
    assert {f["licitacion_id"]: (f["nombre"], f["importe_adjudicado"]) for f in filas} == {
        fila.licitacion_id: (fila.nombre, None if pd.isna(fila.importe) else fila.importe)
        for fila in mejores.itertuples()
    }


def test_lead_time_no_depende_de_la_zona_de_la_sesion(tmp_db: Any) -> None:
    """Con la sesión en Madrid, el intervalo que cruza el cambio de hora sigue en UTC."""
    with connect_read() as c:
        c.execute("SET TIME ZONE 'Europe/Madrid'")
        # El f-string sólo interpola `_ts_utc` sobre nombres de columna fijos.
        dias = c.execute(
            "SELECT floor(extract(epoch FROM (fin - ini)) / 86400) FROM ("  # noqa: S608
            f"SELECT {_ts_utc('x.fin_txt')} AS fin, {_ts_utc('x.ini_txt')} AS ini "
            "FROM (SELECT '2025-04-20T12:00:00'::text AS fin_txt, "
            "'2025-03-20T12:00:00'::text AS ini_txt) x) y"
        ).fetchone()
        c.execute("RESET TIME ZONE")
    assert float(dias[0]) == 31


def test_lead_time_se_salta_las_fechas_que_no_existen(tmp_db: Any) -> None:
    for lic_id, adjudicada in [("P1", "2025-01-21"), ("P2", "2025-02-31")]:
        sembrar_licitacion(
            lic_id, lic_id, organo_contratacion=ORGANO, fecha_publicacion="2025-01-01"
        )
        sembrar_adjudicacion(lic_id, "ALFA SA", fecha_adjudicacion=adjudicada)

    assert _REPO.lead_time_mediano_por_organo(ORGANO) == 20


def test_lead_time_sin_adjudicaciones_es_none(tmp_db: Any) -> None:
    assert _REPO.lead_time_mediano_por_organo("ORG INEXISTENTE") is None


def test_mejor_adjudicacion_sin_ids_no_consulta() -> None:
    assert _REPO.mejor_adjudicacion_por_licitacion(ORGANO, []) == []


def test_lookup_deriva_baja_y_formatea_fecha() -> None:
    lookup = _adj_lookup_for(
        [
            {
                "licitacion_id": "P1",
                "nombre": "ALFA SA",
                "importe_adjudicado": 900_000.0,
                "importe_licitacion": 1_000_000.0,
                "fecha_adjudicacion": "2025-01-11",
            },
            {
                "licitacion_id": "P6",
                "nombre": None,
                "importe_adjudicado": None,
                "importe_licitacion": 800_000.0,
                "fecha_adjudicacion": None,
            },
        ]
    )
    assert lookup["P1"] == {
        "empresa": "ALFA SA",
        "baja_pct": pytest.approx(10.0),
        "fecha_adjudicacion": "11/01/2025",
    }
    assert lookup["P6"] == {"empresa": None, "baja_pct": None, "fecha_adjudicacion": None}
