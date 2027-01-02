"""Calendario de vencimientos (``services.analytics.vencimientos``).

Sin BD, la aritmética de ventanas y el ensamblado; con BD, que cada día cuente
lo que el listado devuelve al abrir su enlace.
"""

from __future__ import annotations

from datetime import date, timedelta
from unittest.mock import MagicMock

import pytest

import services.analytics.vencimientos as v_mod
from services.analytics.vencimientos import (
    MAX_VENTANA_DIAS,
    VencimientoDia,
    VencimientosFilters,
    VentanaInvalida,
    dia_pico,
    get_vencimientos,
    tramo_pico,
    validar_ventana,
    ventanas_kpi,
)
from shared.dates import to_iso_datetime
from shared.dto import FiltrosLicitacion
from tests.analitica_comun import sembrar


def test_validar_ventana_acepta_un_anio_bisiesto_entero():
    validar_ventana(date(2028, 1, 1), date(2028, 12, 31))  # 366 días


def test_validar_ventana_rechaza_mas_de_366_dias():
    with pytest.raises(VentanaInvalida, match=str(MAX_VENTANA_DIAS)):
        validar_ventana(date(2026, 1, 1), date(2027, 1, 2))


def test_validar_ventana_rechaza_ventana_invertida():
    with pytest.raises(VentanaInvalida):
        validar_ventana(date(2026, 5, 2), date(2026, 5, 1))


@pytest.mark.parametrize(
    ("hoy", "ventanas"),
    [
        (date(2026, 9, 19), ("2026-09-19", "2026-09-20", "2026-09-26", "2026-10-01")),
        (date(2026, 12, 29), ("2026-12-29", "2026-12-30", "2027-01-05", "2027-01-01")),
    ],
    ids=["mismo_anio", "cruza_de_anio"],
)
def test_ventanas_kpi_son_cotas_exclusivas(hoy, ventanas):
    assert tuple(ventanas_kpi(hoy)) == ventanas


def test_dia_pico_primer_maximo_y_vacio():
    dias = [
        VencimientoDia(fecha="2026-01-02", count=3, importe=0),
        VencimientoDia(fecha="2026-01-05", count=7, importe=0),
        VencimientoDia(fecha="2026-01-09", count=7, importe=0),
    ]
    pico = dia_pico(dias)
    assert pico is not None and pico.fecha == "2026-01-05"
    assert dia_pico([]) is None


def test_tramo_pico_son_cinco_dias_seguidos_de_calendario():
    dias = [
        VencimientoDia(fecha=fecha, count=count, importe=0)
        for fecha, count in [
            ("2026-12-30", 4),
            ("2027-01-08", 13),
            ("2027-01-11", 18),
            ("2027-01-12", 15),
            # A cinco días del 8: ya no entra, aunque sea el siguiente con cierres.
            ("2027-01-13", 7),
        ]
    ]
    tramo = tramo_pico(dias)
    assert tramo is not None
    assert (tramo.desde, tramo.hasta, tramo.count) == ("2027-01-08", "2027-01-12", 46)
    assert tramo_pico([]) is None


@pytest.fixture()
def repo(monkeypatch) -> MagicMock:
    doble = MagicMock()
    doble.vencimientos_diarios.return_value = [
        {"dia": "2026-09-20", "count": 2, "importe": 1500.0},
        {"dia": "2026-09-22", "count": 5, "importe": None},
    ]
    doble.vencimientos_kpis.return_value = {
        "hoy": 1,
        "proximos_7d": 7,
        "resto_mes": 9,
        "tras_ventana": 3,
        "en_plazo": 12,
        "abiertas_tras_ventana": 5,
        "abiertas": 15,
    }
    monkeypatch.setattr(v_mod, "_repo", doble)
    return doble


def test_get_vencimientos_ensambla_serie_pico_y_kpis(repo):
    res = get_vencimientos(
        VencimientosFilters(
            desde=date(2026, 1, 1),
            hasta=date(2026, 12, 31),
            ccaa="Madrid,Galicia",
            solo_abiertas=True,
        ),
        hoy=date(2026, 9, 19),
    )

    # El importe nulo sale como 0.
    assert [(d.fecha, d.importe) for d in res.dias] == [("2026-09-20", 1500.0), ("2026-09-22", 0.0)]
    assert res.total == 7
    assert res.dia_pico is not None and res.dia_pico.fecha == "2026-09-22"
    assert res.kpis.hoy == "2026-09-19"
    assert (res.kpis.vencen_hoy, res.kpis.vencen_7d, res.kpis.vencen_resto_mes) == (1, 7, 9)

    (filtros,), kw = repo.vencimientos_diarios.call_args
    # La cota superior es exclusiva: el día siguiente al `hasta`.
    assert kw == {"desde_iso": "2026-01-01", "hasta_exclusivo_iso": "2027-01-01"}
    assert filtros.ccaa == "Madrid,Galicia"
    assert filtros.solo_abiertas is True
    assert repo.vencimientos_kpis.call_args.kwargs["manana_iso"] == "2026-09-20"


def test_hoy_es_el_de_la_peninsula(repo, monkeypatch):
    """Pasada la medianoche en Madrid, el día de UTC aún es ayer: sus cierres ya no están en plazo."""
    monkeypatch.setattr(v_mod, "hoy_peninsular", lambda: date(2026, 10, 15))
    ventana = VencimientosFilters(desde=date(2026, 1, 1), hasta=date(2026, 1, 1))
    assert get_vencimientos(ventana).kpis.hoy == "2026-10-15"


def test_get_vencimientos_valida_la_ventana_antes_de_consultar(repo):
    with pytest.raises(VentanaInvalida):
        get_vencimientos(VencimientosFilters(desde=date(2026, 1, 1), hasta=date(2028, 1, 1)))
    assert repo.mock_calls == []


def test_ruta_traduce_ventana_invalida_a_422():
    from fastapi import HTTPException

    from api.routes.analytics import calendario_vencimientos

    # `cache_response` envuelve la función; `__wrapped__` es la ruta desnuda.
    ruta = getattr(calendario_vencimientos, "__wrapped__", calendario_vencimientos)
    sin_filtrar = dict.fromkeys(
        (
            "fecha_desde",
            "fecha_hasta",
            "ccaa",
            "tecnologia",
            "estado",
            "q",
            "importe_min",
            "importe_max",
            "provincia",
            "procedimiento",
        )
    )
    with pytest.raises(HTTPException) as exc:
        ruta(
            desde=date(2026, 5, 2),
            hasta=date(2026, 5, 1),
            solo_abiertas=False,
            _user={},
            **sin_filtrar,
        )
    assert exc.value.status_code == 422


def _sembrar(*filas: dict) -> None:
    sembrar(
        *filas,
        fecha_publicacion="2026-08-01",
        ccaa="Madrid",
        tecnologia="SAP",
        estado="PUB",
    )


def test_vencimientos_cuentan_lo_mismo_que_el_listado_del_dia(tmp_db):
    from db.repositories.licitaciones import LicitacionRepository

    sin_etiqueta = {
        "fecha_limite": "2026-09-20",
        "importe": 25.0,
        "tecnologia": "",
        "analysis_universe": "pscp_observed",
    }
    _sembrar(
        {"id_externo": "V1", "fecha_limite": "2026-09-20", "importe": 100.0},
        # Con hora: tiene que caer en su día.
        {"id_externo": "V2", "fecha_limite": "2026-09-20T14:00:00+02:00", "importe": 50.0},
        {"id_externo": "V3", "fecha_limite": "2026-09-21", "importe": 10.0},
        # Fuera del universo del listado: el calendario tampoco la cuenta.
        {**sin_etiqueta, "id_externo": "V4"},
        # Sin etiqueta pero guardada por su CPV: el listado sí la enseña.
        {**sin_etiqueta, "id_externo": "V7", "inclusion_reason": "cpv_ti_universe"},
        {"id_externo": "V5", "fecha_limite": "2026-10-15", "ccaa": "Galicia"},
        {"id_externo": "V6", "fecha_limite": None},
    )

    res = get_vencimientos(
        VencimientosFilters(desde=date(2026, 9, 1), hasta=date(2026, 10, 31)),
        hoy=date(2026, 9, 20),
    )
    assert [(d.fecha, d.count) for d in res.dias] == [
        ("2026-09-20", 3),
        ("2026-09-21", 1),
        ("2026-10-15", 1),
    ]
    assert res.dias[0].importe == 175.0
    assert res.total == 5
    assert res.dia_pico is not None and res.dia_pico.fecha == "2026-09-20"
    assert (res.kpis.vencen_hoy, res.kpis.vencen_7d, res.kpis.vencen_resto_mes) == (3, 4, 4)

    _items, total = LicitacionRepository().list_paginated(
        FiltrosLicitacion(cierre_desde="2026-09-20", cierre_hasta="2026-09-20"), limit=50
    )
    assert total == 3


@pytest.mark.parametrize("tipada", [False, True], ids=["texto", "nucleo_tipado"])
@pytest.mark.parametrize("dia", [date(2026, 1, 15), date(2026, 7, 15)], ids=["invierno", "verano"])
def test_lo_que_cierra_a_las_doce_y_media_cae_en_su_dia(tmp_db, monkeypatch, dia, tipada):
    """A esa hora en UTC aún es la víspera. El día, sus cifras y el listado que
    abre tienen que decir lo mismo."""
    from config import settings
    from db.repositories.aggregates import AggregateRepository, LicitacionesFilters
    from db.repositories.licitaciones import LicitacionRepository

    monkeypatch.setattr(settings, "NUCLEO_TIPADO_LECTURA", tipada)
    vispera, siguiente = (dia + timedelta(days=d) for d in (-1, 1))
    _sembrar(
        {"id_externo": "VISPERA", "fecha_limite": to_iso_datetime(vispera.isoformat(), "23:59")},
        {"id_externo": "MADRUGADA", "fecha_limite": to_iso_datetime(dia.isoformat(), "00:30")},
        {"id_externo": "NOCHE", "fecha_limite": to_iso_datetime(dia.isoformat(), "23:59")},
        {"id_externo": "SIN-HORA", "fecha_limite": dia.isoformat()},
        {"id_externo": "MANANA", "fecha_limite": to_iso_datetime(siguiente.isoformat(), "00:30")},
    )

    res = get_vencimientos(VencimientosFilters(desde=vispera, hasta=siguiente), hoy=dia)

    assert [(d.fecha, d.count) for d in res.dias] == [
        (vispera.isoformat(), 1),
        (dia.isoformat(), 3),
        (siguiente.isoformat(), 1),
    ]
    assert (res.kpis.vencen_hoy, res.kpis.en_plazo) == (3, 4)
    repo = LicitacionRepository()
    for d in res.dias:
        un_dia = {"cierre_desde": d.fecha, "cierre_hasta": d.fecha}
        assert repo.list_paginated(FiltrosLicitacion(**un_dia))[1] == d.count
        assert repo.search_advanced(**un_dia)[1] == d.count
    nuevas, _ = AggregateRepository().resumen_novedades(
        LicitacionesFilters(),
        desde_iso="2020-01-01",
        sample_limit=1,
        cierre_desde_iso=dia.isoformat(),
    )
    assert nuevas == res.kpis.en_plazo


def test_vencimientos_respetan_el_ambito_global(tmp_db):
    galicia = {"fecha_limite": "2026-09-20", "ccaa": "Galicia", "importe": 100.0}
    _sembrar(
        {"id_externo": "G1", "fecha_limite": "2026-09-20"},
        {**galicia, "id_externo": "G2"},
        {**galicia, "id_externo": "G3", "estado": "RES"},
        {**galicia, "id_externo": "G4", "importe": 900.0},
        # Tras la ventana, y en otro año: «después» no tiene techo.
        {**galicia, "id_externo": "G5", "fecha_limite": "2028-02-01T14:00:00+01:00"},
    )
    res = get_vencimientos(
        VencimientosFilters(
            desde=date(2026, 9, 1),
            hasta=date(2026, 9, 30),
            ccaa="Galicia",
            importe_max=500.0,
            solo_abiertas=True,
        ),
        hoy=date(2026, 9, 1),
    )
    assert (res.total, res.despues, res.kpis.en_plazo) == (1, 1, 2)
