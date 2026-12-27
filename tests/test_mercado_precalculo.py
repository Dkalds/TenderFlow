"""Mercado, Renovaciones, Licitaciones y Precio abren con lo que dejó la ingesta.

Para cada vista, tres cosas: lo guardado es lo mismo que calculado en vivo, sin
filtros se sirve lo guardado sin volver a la tabla, y con un filtro se calcula —
servir ahí lo guardado enseñaría el mercado entero como si fuera el ámbito pedido.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from db.database import connect, now_utc_iso
from services.analytics import (
    forecast_svc,
    geography,
    organos,
    proyectos_modulos,
    tecnologias,
    trends,
    trends_cpv,
)
from services.competitive import bajas, renovaciones
from services.licitaciones import TOTAL_LISTADO, total_del_listado
from services.ml import pricing_scenarios
from services.precalculo import Precalculo, filas_precalculadas
from shared.dto import FiltrosLicitacion

PIEZAS = (
    geography.GEOGRAFIA,
    organos.ORGANOS,
    proyectos_modulos.PROYECTOS,
    tecnologias.TECNOLOGIAS,
    trends_cpv.TENDENCIAS_CPV,
    forecast_svc.PREVISION,
    renovaciones.RENOVACIONES,
    renovaciones.CARTERA,
    bajas.REFERENCIA_CPV4,
    pricing_scenarios.HISTORICO,
    TOTAL_LISTADO,
)

#: Cada vista: sin argumentos, como se abre; con ellos, con un filtro que no quita nada.
VISTAS: dict[str, Callable[..., Any]] = {
    "geografia": lambda **f: geography.get_geography(geography.GeoFilters(**f)),
    "organos": lambda **f: organos.get_organos(organos.OrganosFilters(**f)),
    "proyectos": lambda **f: proyectos_modulos.get_proyectos_modulos(
        proyectos_modulos.ProyectosModulosFilters(**f)
    ),
    "tecnologias": lambda **f: tecnologias.get_tecnologias(tecnologias.TecnologiasFilters(**f)),
    "por_mes": lambda **f: trends.get_trends(trends.TrendsFilters(**f)),
    "por_dia": lambda **f: trends.get_trends(trends.TrendsFilters(group_by="day", **f)),
    "cpv": lambda **f: trends_cpv.get_trends_cpv(trends_cpv.TrendsCpvFilters(**f)),
    "prevision": lambda **f: forecast_svc.get_forecast_volume(forecast_svc.ForecastFilters(**f)),
    "renovaciones": lambda **f: renovaciones.listado_renovaciones(
        renovaciones.FiltrosRenovaciones(min_importe=1.0 if f else None)
    ),
    "total": lambda **f: total_del_listado(FiltrosLicitacion(**f)),
}


def _insertar(id_externo: str, i: int, *, ccaa: str) -> None:
    """Un expediente adjudicado, tecnológico, y que vence dentro de un mes."""
    ahora = datetime.now(UTC)
    # Meses cerrados y seguidos: la previsión necesita una serie, no un punto.
    publicada = (ahora.replace(day=15) - timedelta(days=30 * (i % 12 + 1))).date().isoformat()
    vence = (ahora + timedelta(days=30 + i)).date().isoformat()
    cpv = ("72000000", "48000000", "72220000")[i % 3]
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fuente, organo_contratacion, cpv, "
            "ccaa, provincia, tecnologia, tipo_contrato, importe, importe_tipo, "
            "importe_base_sin_iva, estado, fecha_publicacion, fecha_fin, fecha_extraccion) VALUES (%s, 'Soporte SAP FI', "
            "'placsp', %s, %s, %s, %s, 'SAP', '2', %s, 'sin_iva', 100000, 'ADJ', %s, %s, %s)",
            (
                id_externo,
                f"Órgano {i % 4}",
                cpv,
                ccaa,
                ccaa,
                100_000.55 + i,
                publicada,
                vence,
                now_utc_iso(),
            ),
        )
        c.execute(
            "INSERT INTO adjudicaciones (licitacion_id, nombre, nif, importe_adjudicado, "
            "fecha_adjudicacion, n_ofertas_recibidas, fecha_extraccion) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
            (id_externo, "Alfa SA", "A58818501", 70_000.25 + i, publicada, 3, now_utc_iso()),
        )


@pytest.fixture
def corpus(tmp_db):
    for i in range(24):
        _insertar(f"MP-{i}", i, ccaa="Madrid" if i % 3 else "Galicia")


def _precalcular() -> None:
    from db.kpi_precompute import compute_and_persist_snapshots

    compute_and_persist_snapshots(filas_precalculadas((*PIEZAS, trends.TENDENCIAS)))


def _fechar(computed_at: datetime) -> None:
    with connect() as c:
        c.execute("UPDATE kpi_snapshots SET computed_at = %s", (computed_at.isoformat(),))


@pytest.mark.parametrize("pieza", PIEZAS, ids=lambda p: p.metrica)
def test_lo_guardado_es_lo_calculado(corpus, pieza) -> None:
    en_vivo = pieza.calcular()
    assert en_vivo, "el corpus no llega a esta pieza"
    _precalcular()

    leido = pieza.leer()

    assert leido is not None
    assert leido[1] == en_vivo


@pytest.mark.parametrize("vista", VISTAS)
def test_sin_filtros_lo_guardado_y_con_filtro_en_vivo(corpus, vista) -> None:
    ver = VISTAS[vista]
    al_abrir, filtrada = ver(), ver(fecha_desde="2000-01-01")
    _precalcular()
    _insertar("NUEVA", 0, ccaa="Madrid")

    assert ver() == al_abrir
    assert ver(fecha_desde="2000-01-01") != filtrada


def test_la_cartera_de_otro_horizonte_se_calcula(corpus) -> None:
    _precalcular()
    _insertar("NUEVA", 0, ccaa="Madrid")

    assert renovaciones.cartera_en_juego(months=6).totales.contratos_venciendo == 24
    assert renovaciones.cartera_en_juego(months=12).totales.contratos_venciendo == 25


def test_la_cartera_guardada_sin_corte_de_riesgo_no_se_sirve(corpus) -> None:
    """La escribió el código que contaba el alto riesgo desde 0,6: son otras cifras."""
    _precalcular()
    with connect() as c:
        c.execute(
            "UPDATE kpi_snapshots SET valor_text = (valor_text::jsonb #- '{totales,riesgo_alto}')::text "
            "WHERE metrica = %s",
            (renovaciones.CARTERA.metrica,),
        )

    assert renovaciones.CARTERA.leer() is None


def test_renovaciones_de_ayer_no_valen_hoy(corpus, monkeypatch) -> None:
    """Los días que faltan y el orden cuentan desde hoy, aunque el snapshot esté vigente."""
    _precalcular()
    _insertar("NUEVA", 0, ccaa="Madrid")
    ayer = datetime.now(UTC) - timedelta(days=1)
    leer = Precalculo.leer
    monkeypatch.setattr(
        Precalculo, "leer", lambda self: (ayer.isoformat(), v[1]) if (v := leer(self)) else None
    )

    assert len(VISTAS["renovaciones"]().items) == 25
    assert renovaciones.cartera_en_juego(months=6).totales.contratos_venciendo == 25


def test_la_prevision_de_otro_mes_no_vale(corpus, monkeypatch) -> None:
    """Con el mes cerrado de por medio, la proyección empieza en otro sitio."""
    guardada = ("2020-01-31T23:00:00+00:00", forecast_svc.ForecastVolumeResult(modelo="viejo"))
    monkeypatch.setattr(Precalculo, "leer", lambda self: guardada)

    assert VISTAS["prevision"]().modelo != "viejo"


def test_un_snapshot_caducado_se_calcula(corpus) -> None:
    _precalcular()
    _fechar(datetime.now(UTC) - timedelta(hours=13))
    _insertar("NUEVA", 0, ccaa="Madrid")

    assert VISTAS["total"]() == 25


def test_los_escenarios_de_precio_leen_el_historico_una_vez(corpus, monkeypatch) -> None:
    """Lo guardado da los mismos escenarios, y la segunda ficha ni siquiera lo relee."""
    en_vivo = pricing_scenarios.get_price_scenarios("MP-0")
    assert en_vivo is not None and en_vivo.distribution is not None
    pricing_scenarios.clear_historico_cache()
    _precalcular()

    def _no(*_a: Any, **_kw: Any) -> Any:
        raise AssertionError("se volvió a leer el histórico")

    monkeypatch.setattr(pricing_scenarios.PricingRepository, "load_history", _no)
    assert pricing_scenarios.get_price_scenarios("MP-0") == en_vivo
    monkeypatch.setattr(Precalculo, "leer", _no)
    assert pricing_scenarios.get_price_scenarios("MP-0") == en_vivo


def test_mi_baja_toma_los_cpv4_de_lo_guardado(corpus, monkeypatch) -> None:
    claves = ["4800", "7200", "7222"]
    en_vivo = bajas.bajas_de_mercado("cpv4", claves)
    assert {k: v["contratos"] for k, v in en_vivo.items()} == dict.fromkeys(claves, 8)
    _precalcular()
    monkeypatch.setattr(bajas, "referencias_de_baja", lambda *_a, **_kw: pytest.fail("en vivo"))

    assert bajas.bajas_de_mercado("cpv4", claves) == en_vivo
