"""Los cinco agregados de ``services.analytics.resumen``, contra Postgres."""

from __future__ import annotations

import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import patch

import pytest

from scripts.check_layers import CAPAS
from services.analytics.resumen import (
    ResumenHoyFilters,
    SankeyFilters,
    TimelineScatterFilters,
    TopLicitacionesFilters,
    get_resumen_hoy,
    get_resumen_novedades_desde,
    get_sankey_flow,
    get_timeline_scatter,
    get_top_licitaciones,
)
from tests.analitica_comun import iso, sembrar, sembrar_adjudicaciones

pytestmark = pytest.mark.usefixtures("tmp_db")


def _fila(id_externo: str, *, publicada: int = -10, limite: int = 30, **campos) -> dict:
    """Licitación abierta de Madrid; los plazos, en días desde hoy."""
    return {
        "id_externo": id_externo,
        "importe": 100_000.0,
        "estado": "PUB",
        "fecha_publicacion": iso(publicada),
        "fecha_limite": iso(limite),
        "ccaa": "Madrid",
        "tipo_contrato": "2",
        **campos,
    }


def test_novedades_cuenta_lo_publicado_desde_el_corte():
    """El corte viaja en la respuesta: el cliente marca con él las filas nuevas."""
    desde = iso(-2)
    sembrar(_fila("NEW1", publicada=-1), _fila("NEW2", publicada=-1), _fila("OLD1", publicada=-5))

    result = get_resumen_novedades_desde(desde)

    assert result.desde == desde
    assert result.count == 2
    assert sorted(s.id_externo for s in result.sample) == ["NEW1", "NEW2"]


def test_novedades_capa_la_muestra_a_las_diez_mas_recientes():
    sembrar(*(_fila(f"N{i:02d}", publicada=-i) for i in range(1, 16)))

    result = get_resumen_novedades_desde(iso(-30))

    assert result.count == 15
    assert [s.id_externo for s in result.sample] == [f"N{i:02d}" for i in range(1, 11)]


def test_nadie_cuenta_novedades_desde_users_last_login():
    """Ninguna migración crea esa columna: leerla deja las novedades siempre vacías."""
    lectura = re.compile(r"""(\[|\.get\()\s*["']last_login["']""")
    raiz = Path(__file__).resolve().parents[1]
    assert not [
        str(ruta)
        for paquete in CAPAS
        for ruta in (raiz / paquete).rglob("*.py")
        if lectura.search(ruta.read_text(encoding="utf-8"))
    ]


def test_hoy_calientes_y_vencimientos():
    """Con estos importes el P75 es 162.500: solo A1 es caliente."""
    sembrar(
        _fila("A1", importe=200_000.0, limite=1),
        _fila("A2", importe=150_000.0, limite=1),
        _fila("B1", importe=50_000.0, limite=60),
        _fila("B2", importe=10_000.0, limite=90),
    )

    result = get_resumen_hoy(ResumenHoyFilters())

    assert result.vencen_48h == 2
    assert result.calientes == 1
    assert result.total_activas == 4


def test_hoy_descuenta_los_estados_terminales_y_no_enumera_los_abiertos():
    """`ADM` y un código sin documentar siguen abiertos: una lista blanca los perdería."""
    sembrar(
        _fila("P1", estado="PUB", publicada=0),
        _fila("E1", estado="EV", ccaa="Cataluña"),
        _fila("D1", estado="ADM"),
        _fila("X1", estado="XYZ"),
        _fila("R1", estado="RES"),
        _fila("A1", estado="ADJ"),
        _fila("N1", estado="ANUL"),
    )

    todo = get_resumen_hoy(ResumenHoyFilters())
    assert todo.total_activas == 4
    assert todo.nuevas_24h == 1
    assert get_resumen_hoy(ResumenHoyFilters(ccaa="Cataluña")).total_activas == 1


def test_timeline_expone_los_campos_de_cada_licitacion():
    fila = _fila(
        "ted:T1",
        organo_contratacion="Ayuntamiento",
        importe=500_000.0,
        tipo_contrato="3",
        fuente="ted",
    )
    sembrar(fila)

    (item,) = get_timeline_scatter(TimelineScatterFilters()).items

    assert item.fecha_publicacion is not None
    for campo in (
        "id_externo",
        "organo_contratacion",
        "importe",
        "ccaa",
        "tipo_contrato",
        "fecha_limite",
    ):
        assert getattr(item, campo) == fila[campo]
    assert item.estado == "PUB"
    assert item.fuente == "ted"


def test_timeline_va_de_lo_mas_reciente_a_lo_mas_antiguo_y_filtra_por_fecha():
    sembrar(
        _fila("VIEJA", publicada=-40), _fila("MEDIA", publicada=-10), _fila("NUEVA", publicada=-1)
    )

    todo = get_timeline_scatter(TimelineScatterFilters())
    assert [i.id_externo for i in todo.items] == ["NUEVA", "MEDIA", "VIEJA"]

    desde = (datetime.now(UTC) - timedelta(days=20)).date()
    filtrado = get_timeline_scatter(TimelineScatterFilters(fecha_desde=desde))
    assert [i.id_externo for i in filtrado.items] == ["NUEVA", "MEDIA"]


def test_timeline_muestrear_cubre_toda_la_ventana():
    """Sin `muestrear` salen las más recientes, que se agolpan en la cabecera del rango."""
    sembrar(*(_fila(f"D{dia:03d}", publicada=-dia) for dia in range(1, 31)))

    with patch("services.analytics.resumen._TIMELINE_LIMIT", 5):
        recientes = get_timeline_scatter(TimelineScatterFilters())
        muestra = get_timeline_scatter(TimelineScatterFilters(muestrear=True))

    # `total` cuenta la ventana entera, no las filas devueltas.
    assert recientes.total == muestra.total == 30
    assert recientes.muestreado is False
    assert muestra.muestreado is True
    assert [i.id_externo for i in recientes.items] == ["D001", "D002", "D003", "D004", "D005"]
    # Una de cada `ceil(30/5) = 6`.
    assert [i.id_externo for i in muestra.items] == ["D001", "D007", "D013", "D019", "D025"]


def test_timeline_no_se_declara_muestreado_si_la_ventana_cabe_entera():
    sembrar(*(_fila(f"C{i}", publicada=-i) for i in range(1, 4)))

    result = get_timeline_scatter(TimelineScatterFilters(muestrear=True))

    assert len(result.items) == result.total == 3
    assert result.muestreado is False


def test_sankey_enlaza_tipo_con_estado():
    sembrar(
        _fila("S1", tipo_contrato="2", estado="PUB"),
        _fila("S2", tipo_contrato="2", estado="ADJ"),
        _fila("S3", tipo_contrato="3", estado="PUB"),
        _fila("S4", tipo_contrato="3", estado="ADJ"),
        _fila("SIN-TIPO", tipo_contrato=None, estado="EV"),
    )

    result = get_sankey_flow(SankeyFilters())

    assert sorted(n.id for n in result.nodes) == ["estado_ADJ", "estado_PUB", "tipo_2", "tipo_3"]
    assert sorted((e.source, e.target, e.value) for e in result.links) == [
        ("tipo_2", "estado_ADJ", 1),
        ("tipo_2", "estado_PUB", 1),
        ("tipo_3", "estado_ADJ", 1),
        ("tipo_3", "estado_PUB", 1),
    ]


def test_top_licitaciones_por_importe_con_su_adjudicatario():
    sembrar(*(_fila(f"T{i}", importe=i * 100_000.0) for i in range(1, 11)))
    sembrar_adjudicaciones(
        {
            "licitacion_id": "T10",
            "nombre": "EMPRESA GANADORA S.A.",
            "importe_adjudicado": 800_000.0,
            "fecha_adjudicacion": iso(),
        }
    )

    result = get_top_licitaciones(TopLicitacionesFilters(n=3))

    assert [(i.id_externo, i.adjudicatario, i.baja_pct) for i in result.items] == [
        ("T10", "EMPRESA GANADORA S.A.", pytest.approx(20.0)),
        ("T9", None, None),
        ("T8", None, None),
    ]


def test_sin_licitaciones():
    hoy = get_resumen_hoy(ResumenHoyFilters())
    assert (hoy.calientes, hoy.vencen_48h, hoy.nuevas_24h, hoy.total_activas) == (0, 0, 0, 0)
    assert get_timeline_scatter(TimelineScatterFilters()).items == []
    assert get_sankey_flow(SankeyFilters()).nodes == []
    assert get_sankey_flow(SankeyFilters()).links == []
    assert get_top_licitaciones(TopLicitacionesFilters()).items == []
