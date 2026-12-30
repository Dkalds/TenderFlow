"""KPIs y desgloses de ``services.analytics.overview.get_overview`` sobre un dataset fijo.

Las fechas son relativas a ahora, así que ``por_mes`` se deriva del dataset: el
reparto por meses cambia según el día en que corra la suite.
"""

from __future__ import annotations

from collections import Counter, defaultdict
from contextlib import contextmanager
from datetime import UTC, date, datetime, timedelta

import pytest

from db.repositories.aggregates import AggregateRepository, LicitacionesFilters
from services.analytics.overview import OverviewFilters, concentracion_top, get_overview
from tests.analitica_comun import iso, sembrar

pytestmark = pytest.mark.usefixtures("tmp_db")

# (id, estado, ccaa, órgano, importe, horas hasta la publicación, horas hasta el límite)
_ROWS: list[tuple[str, str, str | None, str, float | None, float, float | None]] = [
    ("OV-01", "PUB", "Madrid", "O1", 100000.0, -120, 4800),
    ("OV-02", "EV", "Madrid", "O2", 200000.0, -240, 40),  # vence en 48h
    ("OV-03", "RES", "Madrid", "O3", 50000.0, -480, -120),  # límite ya pasado
    ("OV-04", "ADJ", "Madrid", "O4", 300000.0, -960, -2400),
    ("OV-05", "ANUL", "Cataluña", "O5", 400000.0, -9600, None),  # publicada hace más de 365 días
    ("OV-06", "PUB", "Cataluña", "O6", 500000.0, -1080, 16),  # vence en 48h
    ("OV-07", "EV", "Cataluña", "O7", 10000.0, -12, 24000),  # nueva en 24h
    ("OV-08", "RES", None, "O8", None, -1440, None),
    ("OV-09", "ADJ", "Valencia", "O9", 150000.0, -1680, -240),
    ("OV-10", "PUB", "Valencia", "O10", 600000.0, -1920, 48000),
    ("OV-11", "EV", "Andalucía", "O11", 700000.0, -2160, 120000),
    ("OV-12", "ANUL", "Andalucía", "O12", 250000.0, -2400, -1200),
]
_IMPORTE_TOTAL = 3_260_000.0


@pytest.fixture()
def dataset(tmp_db) -> None:
    sembrar(
        *(
            {
                "id_externo": id_externo,
                "titulo": "Servicio SAP cloud" if id_externo == "OV-01" else "Suministro",
                "organo_contratacion": organo,
                "importe": importe,
                "estado": estado,
                "fecha_publicacion": iso(pub_h / 24),
                "fecha_limite": iso(limite_h / 24) if limite_h is not None else None,
                "ccaa": ccaa,
                "fecha_extraccion": iso(pub_h / 24),
            }
            for id_externo, estado, ccaa, organo, importe, pub_h, limite_h in _ROWS
        )
    )


@pytest.mark.usefixtures("dataset")
def test_kpis():
    res = get_overview(OverviewFilters())

    assert res.total_licitaciones == 12
    assert res.importe_total == pytest.approx(_IMPORTE_TOTAL)
    assert res.importe_medio == pytest.approx(_IMPORTE_TOTAL / 11)  # OV-08 no trae importe
    assert res.organos_unicos == 12
    # Fuera del top 10 queda O7 (10.000).
    assert res.concentracion_top10 == pytest.approx(3_250_000 / _IMPORTE_TOTAL * 100)
    # Andalucía 950.000, Cataluña 910.000 y Valencia 750.000; Madrid es la cuarta.
    assert res.concentracion_geo_top3 == pytest.approx(2_610_000 / _IMPORTE_TOTAL * 100)
    assert res.ccaa_cubiertas == 4  # la CCAA nula de OV-08 no cuenta
    # OV-05 (anulada hace ~400 días) queda fuera de la ventana de 12 meses.
    assert res.tasa_anulacion == pytest.approx(1 / 11 * 100)
    assert res.nuevas_24h == 1
    assert res.vencen_48h == 2


@pytest.mark.usefixtures("dataset")
def test_un_organo_repetido_cuenta_una_vez_y_la_ccaa_nula_ninguna():
    sembrar({"id_externo": "OV-13", "organo_contratacion": "O1", "ccaa": None})

    res = get_overview(OverviewFilters())
    assert (res.total_licitaciones, res.organos_unicos, res.ccaa_cubiertas) == (13, 12, 4)
    # Con filtros la cuenta va por otra consulta.
    assert get_overview(OverviewFilters(q="OV-13")).ccaa_cubiertas == 0


@pytest.mark.usefixtures("dataset")
def test_desgloses_por_estado_mes_organo_y_ccaa():
    res = get_overview(OverviewFilters())

    assert {e.estado: e.n for e in res.por_estado} == Counter(r[1] for r in _ROWS)

    por_mes: defaultdict[str, list[float]] = defaultdict(list)
    for fila in _ROWS:
        por_mes[iso(fila[5] / 24)[:7]].append(fila[4] or 0.0)
    assert {m.mes: (m.n_licitaciones, m.importe) for m in res.por_mes} == {
        mes: (len(importes), pytest.approx(sum(importes))) for mes, importes in por_mes.items()
    }

    # O8 no trae importe y aun así figura, con 0.
    assert {o.organo_contratacion: (o.n, o.importe) for o in res.top_organos} == {
        r[3]: (1, pytest.approx(r[4] or 0.0)) for r in _ROWS
    }

    # De más a menos expedientes, y sin la fila que no tiene CCAA.
    assert [c.n for c in res.por_ccaa] == [4, 3, 2, 2]
    assert {c.ccaa: (c.n, c.importe) for c in res.por_ccaa} == {
        "Madrid": (4, pytest.approx(650_000)),
        "Cataluña": (3, pytest.approx(910_000)),
        "Valencia": (2, pytest.approx(750_000)),
        "Andalucía": (2, pytest.approx(950_000)),
    }


@pytest.mark.usefixtures("dataset")
def test_funnel_lleva_todos_los_codigos_en_orden_fijo_y_suma_el_total():
    """Los cinco escalones se miden contra su propia suma; el resto, contra el ámbito."""
    sembrar({"id_externo": "OV-AGR", "estado": "AGR", "fecha_publicacion": iso(-50)})

    res = get_overview(OverviewFilters())

    assert [(f.estado, f.n, f.en_embudo) for f in res.funnel_estados] == [
        ("PUB", 3, True),
        ("EV", 3, True),
        ("RES", 2, True),
        ("ADJ", 2, True),
        ("ANUL", 2, True),
        ("PRE", 0, False),
        ("AGR", 1, False),
        ("EJEC", 0, False),
        ("CPM", 0, False),
    ]
    assert res.funnel_denominador == 12
    assert res.fuera_del_embudo == 1
    assert [f.pct for f in res.funnel_estados] == pytest.approx(
        [f.n / (12 if f.en_embudo else 13) * 100 for f in res.funnel_estados]
    )


def test_concentracion_top_ignora_los_grupos_sin_importe():
    assert concentracion_top([100.0, None, 300.0, 200.0, 50.0], top_n=2) == (500.0, 650.0)
    assert concentracion_top([None, None], top_n=3) == (0.0, 0.0)


def _dia_de_hace_500_horas() -> date:
    return (datetime.now(UTC) - timedelta(hours=500)).date()


@pytest.mark.usefixtures("dataset")
@pytest.mark.parametrize(
    ("filtros", "total", "importe"),
    [
        ({"ccaa": "Madrid"}, 4, 650_000.0),
        ({"estado": "ANUL"}, 2, 650_000.0),
        # OV-04 vale justo el mínimo y entra; OV-08, sin importe, no.
        ({"importe_min": 300_000}, 5, 2_500_000.0),
        ({"q": "OV-07"}, 1, 10_000.0),
        ({"q": "o11"}, 1, 700_000.0),
        ({"q": "sap"}, 1, 100_000.0),
        ({"q": "nomatch-xyz"}, 0, 0.0),
        ({"fecha_desde": _dia_de_hace_500_horas()}, 4, 360_000.0),
    ],
    ids=["ccaa", "estado", "importe_min", "q_id", "q_organo", "q_titulo", "q_nada", "fecha_desde"],
)
def test_filtros(filtros, total, importe):
    res = get_overview(OverviewFilters(**filtros))

    assert res.total_licitaciones == sum(e.n for e in res.por_estado) == total
    assert res.importe_total == pytest.approx(importe)


def _comparacion_30d(filtros: LicitacionesFilters) -> dict[str, float]:
    return AggregateRepository().overview_yoy_and_recent(
        filtros, hace_30d_iso=iso(-30), hace_60d_iso=iso(-60)
    )


@pytest.mark.parametrize(
    ("filtros", "esperado"),
    [
        (LicitacionesFilters(), {"lics_30d": 3.0, "lics_prev30d": 1.0, "importe_30d": 17.0}),
        (
            LicitacionesFilters(ccaa="Madrid"),
            {"lics_30d": 1.0, "lics_prev30d": 1.0, "importe_30d": 10.0},
        ),
    ],
    ids=["todo", "madrid"],
)
def test_yoy_cuenta_cada_ventana_con_sus_bordes(filtros, esperado):
    """Fuera quedan lo anterior a 60 días y lo que no trae una fecha legible."""
    from db.database import connect

    filas = [
        ("YOY-FUTURA", iso(5), 7.0, "Cataluña"),
        ("YOY-SIN-IMPORTE", iso(-2), None, "Cataluña"),
        ("YOY-RECIENTE", iso(-29), 10.0, "Madrid"),
        ("YOY-PREVIA", iso(-31), 100.0, "Madrid"),
        ("YOY-ANTIGUA", iso(-61), 1000.0, "Madrid"),
        ("YOY-ILEGIBLE", "9999-01-01", 1000.0, "Madrid"),
        ("YOY-SIN-FECHA", None, 1000.0, "Madrid"),
    ]
    with connect() as c:
        for fila in filas:
            c.execute(
                "INSERT INTO licitaciones (id_externo, titulo, estado, fecha_publicacion, "
                "importe, ccaa, fecha_extraccion) VALUES (%s, 'x', 'PUB', %s, %s, %s, '2026-09-01')",
                fila,
            )

    assert _comparacion_30d(filtros) == esperado


def test_yoy_entra_por_la_fecha_y_no_recorre_la_tabla(monkeypatch):
    """La ventana va en el ``WHERE``: solo en los ``FILTER``, el índice no acota nada."""
    from db.database import connect
    from db.repositories.aggregates import overview as repo_overview

    lanzadas: list[tuple[str, list[object]]] = []

    @contextmanager
    def _anotar():
        with connect() as c:

            class _Conn:
                def execute(self, sql, params):
                    lanzadas.append((sql, params))
                    return c.execute(sql, params)

            yield _Conn()

    monkeypatch.setattr(repo_overview, "connect_read", _anotar)
    _comparacion_30d(LicitacionesFilters())

    ((sql, params),) = lanzadas
    with connect() as c:
        c.execute("SET LOCAL enable_seqscan = off")
        plan = "\n".join(str(f[0]) for f in c.execute("EXPLAIN " + sql, params).fetchall())
    condiciones = [linea for linea in plan.splitlines() if "Index Cond" in linea]
    # El valor del corte, y no solo la columna: ``iso_guard`` también la acota (``>= '1900'``).
    assert any(str(params[-1]) in linea for linea in condiciones), plan


def test_sin_licitaciones():
    res = get_overview(OverviewFilters())
    assert res.total_licitaciones == 0
    assert res.ccaa_cubiertas == 0
    assert res.por_estado == []
    assert res.por_mes == []
    assert res.top_organos == []
