"""Lo que la portada de Competencia enseña además del ranking.

Como en ``tests/test_analytics_competitors.py``: la carga va parcheada y la
identidad la resuelve Postgres.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, timedelta
from typing import Any
from unittest.mock import patch

import pytest

from services.analytics import competitors
from services.analytics.competitors import CompetitorFilters, CompetitorResult, get_competitors

pytestmark = pytest.mark.usefixtures("tmp_db")

HOY = date(2026, 12, 31)


def _fila(lic: str, nombre: str, importe: float | None, fecha: str, **resto: Any) -> dict[str, Any]:
    return {
        "licitacion_id": lic,
        "titulo": f"Contrato {lic}",
        "nombre": nombre,
        "importe_adjudicado": importe,
        "fecha_adjudicacion": fecha,
        **resto,
    }


def _entre(filas: list[dict[str, Any]]) -> Callable[..., list[dict[str, Any]]]:
    """La carga, acotando por fecha como el ``WHERE`` de verdad."""

    def cargar(
        *, fecha_desde: str | None, fecha_hasta: str | None, **_resto: Any
    ) -> list[dict[str, Any]]:
        return [
            f
            for f in filas
            if (fecha_desde or "") <= f["fecha_adjudicacion"] <= (fecha_hasta or "9999")
        ]

    return cargar


def _competidores(
    filas: list[dict[str, Any]],
    *,
    incluir_graficos: bool = True,
    **filtros: Any,  # los de CompetitorFilters, de varios tipos
) -> CompetitorResult:
    with (
        patch("services.analytics.competitors.load_for_competitors", side_effect=_entre(filas)),
        patch("services.analytics.competitors.hoy_peninsular", return_value=HOY),
    ):
        return get_competitors(CompetitorFilters(**filtros), incluir_graficos=incluir_graficos)


ANIO = {"fecha_desde": date(2026, 1, 1), "fecha_hasta": date(2026, 12, 31)}


def test_ordenar_por_importe_decide_tambien_a_quien_se_corta():
    filas = [
        _fila("L1", "Muchos SL", 10.0, "2026-02-01"),
        _fila("L2", "Muchos SL", 10.0, "2026-03-01"),
        _fila("L3", "Uno grande SA", 900.0, "2026-04-01"),
    ]
    assert [c.nombre for c in _competidores(filas, limit=1).competitors] == ["Muchos SL"]
    por_importe = _competidores(filas, limit=1, orden="importe")
    assert [c.nombre for c in por_importe.competitors] == ["Uno grande SA"]
    assert por_importe.total_empresas == 2


def test_lo_que_hace_cada_empresa():
    alfa = {"presupuesto_efectivo": 200.0, "ccaa": "Madrid"}
    res = _competidores(
        [
            _fila(
                "L1",
                "Alfa SA",
                100.0,
                "2026-02-10",
                organo_contratacion="Aena",
                tecnologia="SAP,CLOUD_INFRA",
                **alfa,
            ),
            _fila(
                "L2",
                "Alfa SA",
                150.0,
                "2026-02-20",
                organo_contratacion="Renfe",
                tecnologia="MICROSOFT",
                **alfa,
            ),
            _fila("L3", "Alfa SA", None, "2026-11-05", organo_contratacion="Renfe"),
        ],
        tecnologia="SAP,MICROSOFT",
        **ANIO,
    )
    (empresa,) = res.competitors
    assert [(o.valor, o.count, o.importe) for o in empresa.organos] == [
        ("Renfe", 2, 150.0),
        ("Aena", 1, 100.0),
    ]
    # La nube no es del ámbito, aunque el contrato de SAP también la lleve.
    assert [(t.valor, t.count) for t in empresa.tecnologias] == [("MICROSOFT", 1), ("SAP", 1)]
    assert empresa.mayor is not None
    assert (empresa.mayor.licitacion_id, empresa.mayor.importe) == ("L2", 150.0)
    assert (empresa.baja_media, empresa.comparables) == (pytest.approx(37.5), 2)

    assert [m.mes for m in res.meses] == [f"2026-{m:02d}" for m in range(1, 13)]
    assert empresa.actividad == [m.count for m in res.meses]
    assert (empresa.actividad[1], empresa.actividad[10], sum(empresa.actividad)) == (2, 1, 3)
    # Sin importe publicado sigue siendo lo último que han ganado.
    assert [(c.licitacion_id, c.importe) for c in res.ultimos] == [
        ("L3", None),
        ("L2", 150.0),
        ("L1", 100.0),
    ]


def test_la_actividad_no_inventa_meses_fuera_del_periodo():
    res = _competidores(
        [_fila("L1", "Alfa SA", 1.0, "2026-05-10")],
        fecha_desde=date(2026, 4, 1),
        fecha_hasta=date(2026, 6, 30),
    )
    assert [m.mes for m in res.meses] == ["2026-04", "2026-05", "2026-06"]
    assert res.competitors[0].actividad == [0, 1, 0]


def test_una_muestra_recortada_no_ensena_meses_que_no_trajo(monkeypatch):
    """Llegan las más recientes: antes del corte no hubo cero contratos, no se sabe."""
    monkeypatch.setattr(competitors, "LIMITE_COMPETIDORES", 3)
    filas = [
        _fila("L1", "Alfa SA", 1.0, "2026-10-20"),
        _fila("L2", "Alfa SA", 1.0, "2026-11-10"),
        _fila("L3", "Alfa SA", 1.0, "2026-12-10"),
    ]
    res = _competidores(filas, **ANIO)
    assert res.truncado
    assert [(m.mes, m.count) for m in res.meses] == [("2026-11", 1), ("2026-12", 1)]
    assert res.competitors[0].actividad == [1, 1]


def test_frente_al_mismo_periodo_del_anio_anterior():
    filas = [
        _fila("N1", "Alfa SA", 300.0, "2026-03-01", n_ofertas_recibidas=1),
        _fila("N2", "Alfa SA", 100.0, "2026-04-01", n_ofertas_recibidas=3),
        _fila("N3", "Nueva SL", 100.0, "2026-05-01"),
        _fila(
            *("V1", "ALFA, S.A.", 50.0, "2025-06-01"),
            n_ofertas_recibidas=1,
            presupuesto_efectivo=100.0,
        ),
        _fila("V2", "Se fue SL", 25.0, "2025-07-01"),
        _fila("V3", "Se fue SL", 25.0, "2025-08-01"),
        _fila("X1", "Alfa SA", 9e6, "2024-08-01"),
    ]
    res = _competidores(filas, **ANIO)
    antes = {c.nombre: c.anterior for c in res.competitors}
    assert antes["Alfa SA"] is not None
    assert (antes["Alfa SA"].count, antes["Alfa SA"].importe) == (1, 50.0)
    assert antes["Nueva SL"] is None

    assert res.total_adjudicaciones == 3
    assert res.pct_oferta_unica == 50.0
    anterior = res.anterior
    assert anterior is not None
    assert (anterior.desde, anterior.hasta) == ("2025-01-01", "2025-12-31")
    assert (anterior.total_adjudicaciones, anterior.total_empresas) == (3, 2)
    assert (anterior.importe_total, anterior.hhi) == (100.0, 5000.0)
    # Cada media, con la base que dice si vale.
    assert (anterior.baja_media, anterior.comparables) == (50.0, 1)
    assert anterior.pct_oferta_unica == 100.0
    assert anterior.cobertura_ofertas_pct == pytest.approx(100 / 3)
    # Quien más cae puede no estar ya en el ranking: hay que poder decirlo.
    assert [(a.nombre, a.count) for a in anterior.ya_no_ganan] == [("Se fue SL", 2)]


@pytest.mark.parametrize(
    ("filtros", "motivo"),
    [
        pytest.param({}, "sin principio no hay tramo que mover", id="historico"),
        pytest.param(ANIO, "nadie ganó nada entonces", id="sin-previas"),
    ],
)
def test_sin_con_que_comparar_no_hay_anterior(filtros, motivo):
    res = _competidores([_fila("L1", "Alfa SA", 1.0, "2026-02-01")], **filtros)
    assert res.anterior is None, motivo
    assert res.competitors[0].anterior is None


@pytest.mark.parametrize("lleno", ["2026", "2025"])
def test_un_tramo_recortado_no_se_compara(monkeypatch, lleno):
    """Una muestra contra un periodo entero daría un cambio que no existe."""
    monkeypatch.setattr(competitors, "LIMITE_COMPETIDORES", 3)
    filas = [
        _fila("A", "Alfa SA", 1.0, "2026-02-01"),
        _fila("B", "Alfa SA", 1.0, "2025-02-01"),
        *[_fila(f"R{i}", "Beta SL", 1.0, f"{lleno}-03-0{i}") for i in range(1, 4)],
    ]
    assert _competidores(filas, **ANIO).anterior is None


def test_quien_domina_en_cada_segmento():
    comunes = {"organo_contratacion": "Aena", "tecnologia": "SAP", "cpv": "72260000"}
    res = _competidores(
        [
            _fila("L1", "Alfa SA", 75.0, "2026-02-01", ccaa="Madrid", **comunes),
            _fila("L2", "Beta SL", 25.0, "2026-02-02", ccaa="Madrid", **comunes),
            # Sin comunidad no es un sitio: no entra como si lo fuera.
            _fila("L3", "Beta SL", 900.0, "2026-02-03", ccaa=None, **comunes),
        ]
    )
    por = {(s.dimension, s.valor): s for s in res.segmentos}
    assert set(por) == {
        ("ccaa", "Madrid"),
        ("organo", "Aena"),
        ("cpv", "7226"),
        ("tecnologia", "SAP"),
    }
    madrid = por["ccaa", "Madrid"]
    assert (madrid.count, madrid.importe, madrid.hhi) == (2, 100.0, 6250.0)
    assert [(lider.empresa, lider.cuota) for lider in madrid.lideres] == [
        ("Alfa SA", 75.0),
        ("Beta SL", 25.0),
    ]
    assert por["cpv", "7226"].nombre == "Servicios relacionados con el software"
    celdas = {(c.ccaa, c.empresa): c.importe for c in res.heatmap_ccaa}
    assert celdas == {("Madrid", "Alfa SA"): 75.0, ("Madrid", "Beta SL"): 25.0}


def test_un_segmento_con_importes_que_se_anulan_no_tiene_lideres():
    filas = [
        _fila("L1", "Alfa SA", 50.0, "2026-02-01", ccaa="Madrid"),
        _fila("L2", "Beta SL", -50.0, "2026-02-02", ccaa="Madrid"),
    ]
    assert [s.lideres for s in _competidores(filas).segmentos] == [[]]


@pytest.mark.parametrize("fecha_desde", [None, date(2, 1, 1), date(202, 1, 1)])
def test_una_fecha_imposible_cuenta_como_sin_fecha(fecha_desde):
    """PLACSP ha publicado adjudicaciones del año 26 y de 2033."""
    filas = [
        _fila("L1", "Alfa SA", 1.0, "2026-02-01"),
        _fila("L2", "Alfa SA", 1.0, "2033-03-21"),
        _fila("L3", "Alfa SA", 1.0, "0206-10-29"),
    ]
    res = _competidores(filas, fecha_desde=fecha_desde)
    alfa = res.competitors[0]
    assert (alfa.count, alfa.ultima, alfa.contratos_por_anio) == (3, "2026-02-01", 3)
    assert [c.licitacion_id for c in res.ultimos] == ["L1"]
    assert (res.primera_fecha, sum(m.count for m in res.meses)) == ("2026-02-01", 1)


def test_la_exportacion_trae_las_empresas_de_la_pantalla_sin_su_detalle():
    """Dos nombres de este año son la misma empresa porque una fila del anterior los une."""
    filas = [
        _fila("L1", "Alfa SA", 1.0, "2026-02-01", nif="A58818501"),
        _fila("L2", "Alfa Consultoría SL", 2.0, "2026-03-01", nif="B78596323"),
        _fila("V1", "Alfa SA", 1.0, "2025-02-01", nif="B78596323"),
    ]
    en_pantalla = _competidores(filas, **ANIO)
    exportado = _competidores(filas, incluir_graficos=False, **ANIO)
    assert [(c.count, c.importe) for c in exportado.competitors] == [(2, 3.0)]
    assert [(c.count, c.importe) for c in en_pantalla.competitors] == [(2, 3.0)]
    assert (exportado.segmentos, exportado.competitors[0].actividad) == ([], [])


@pytest.mark.parametrize(
    ("desde", "hasta", "esperado"),
    [
        (date(2026, 1, 1), date(2026, 12, 31), (date(2025, 1, 1), date(2025, 12, 31))),
        # Doce meses justos: el día que comparten los dos tramos es del de ahora.
        (date(2025, 12, 31), None, (date(2024, 12, 31), date(2025, 12, 30))),
        # Un tramo que acaba en el futuro se compara hasta hoy.
        (date(2026, 7, 1), date(2027, 6, 30), (date(2025, 7, 1), date(2025, 12, 31))),
        (date(2024, 3, 1), date(2026, 2, 28), (date(2022, 3, 1), date(2024, 2, 28))),
        (None, date(2026, 1, 1), None),
        (HOY + timedelta(days=1), None, None),
        # Al teclear «2026» en el ámbito, el campo pasa por 0002, 0020 y 0202.
        (date(202, 1, 1), None, None),
    ],
)
def test_ventana_anterior(desde, hasta, esperado):
    assert competitors.detalle.ventana_anterior(desde, hasta, HOY) == esperado
