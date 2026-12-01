"""C3.2 — la ventana del pipeline se lee con tope y lo declara (ADR-026, camino 2).

``AggregateRepository.pipeline_window`` traía la ventana de vencimientos entera
para puntuarla en Python. Ahora lee como mucho ``TOPE_VENTANA`` filas, las de
plazo más próximo, y ``PipelineResult`` dice con ``truncado``/``cubre_hasta``
hasta dónde llega lo que cuenta.

Dos cosas que probar:

- **Paridad** (Postgres): por debajo del tope, la respuesta es la misma que con
  la consulta sin ``LIMIT`` a la que sustituye.
- **El corte** (sin BD y con Postgres): con más filas que el tope, la frontera
  es un plazo entero —nunca la mitad de los expedientes de un mismo plazo— y se
  declara.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

import pandas as pd

from services.analytics import pipeline as pl
from services.analytics.pipeline import PipelineFilters, get_pipeline


def _iso(dias: int, horas: int = 0) -> str:
    return (datetime.now(UTC) + timedelta(days=dias, hours=horas)).isoformat()


def _fila(id_externo: str, fecha_limite: str, importe: float = 100_000.0) -> dict[str, Any]:
    return {
        "id_externo": id_externo,
        "titulo": f"Licitación {id_externo}",
        "organo_contratacion": "Ministerio Test",
        "importe": importe,
        "fecha_limite": fecha_limite,
        "estado": "PUB",
        "fecha_publicacion": _iso(-30),
        "tecnologia": "SAP",
        "ccaa": "Madrid",
    }


# ── El corte, sin BD ────────────────────────────────────────────────────────


def test_por_debajo_del_tope_no_recorta() -> None:
    filas = [_fila(f"A{i}", f"2027-01-0{i + 1}") for i in range(3)]
    with patch.object(pl, "TOPE_VENTANA", 3):
        assert pl._recortar(filas) == (filas, None)


def test_el_corte_saca_el_plazo_entero_que_parte_el_tope() -> None:
    # Tope 3 y se leen 4: el cuarto (plazo 02) parte el plazo 02, así que el
    # tercero, del mismo plazo, también sale.
    filas = [
        _fila("A", "2027-01-01"),
        _fila("B", "2027-01-01"),
        _fila("C", "2027-01-02"),
        _fila("D", "2027-01-02"),
    ]
    with patch.object(pl, "TOPE_VENTANA", 3):
        leidas, cubre_hasta = pl._recortar(filas)
    assert [f["id_externo"] for f in leidas] == ["A", "B"]
    assert cubre_hasta == "2027-01-02"


def test_get_pipeline_declara_el_corte_y_cuenta_solo_lo_leido() -> None:
    filas = [_fila("A", _iso(2)), _fila("B", _iso(5)), _fila("C", _iso(9))]
    puntuadas = pd.DataFrame(
        {"id_externo": ["A", "B"], "score": [80, 10], "band": ["Caliente", "Fría"]}
    )
    with (
        patch.object(pl, "TOPE_VENTANA", 2),
        patch.object(pl._repo, "pipeline_window", return_value=filas[:3]) as ventana,
        patch.object(pl, "load_importe_percentiles"),
        patch.object(pl, "score_dataframe", return_value=puntuadas),
    ):
        result = get_pipeline(PipelineFilters(dias=30, limit=50))

    assert ventana.call_args.kwargs["limite"] == 3
    assert result.truncado is True
    assert result.cubre_hasta == filas[2]["fecha_limite"]
    assert result.total_en_plazo == 2
    assert result.calientes == 1


def test_get_pipeline_vacio_tras_el_corte_sigue_declarandolo() -> None:
    mismo_plazo = _iso(3)
    filas = [_fila(c, mismo_plazo) for c in "ABC"]
    with (
        patch.object(pl, "TOPE_VENTANA", 2),
        patch.object(pl._repo, "pipeline_window", return_value=filas),
    ):
        result = get_pipeline(PipelineFilters(dias=30, limit=50))

    assert (result.truncado, result.cubre_hasta, result.total_en_plazo) == (True, mismo_plazo, 0)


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
                fecha_limite=f["fecha_limite"],
                estado=f["estado"],
                fecha_publicacion=f["fecha_publicacion"],
                tecnologia=f["tecnologia"],
                ccaa=f["ccaa"],
            )
            for f in filas
        ]
    )


def _ventana_antigua(filters: Any, *, hoy_iso: str, hasta_iso: str, limite: int) -> list[dict]:
    """La consulta de ``pipeline_window`` antes del tope, tal cual era."""
    from db.database import connect_read
    from db.repositories.aggregates import AggregateRepository
    from db.repositories.aggregates.filtros import _build_where
    from db.repositories.base import rows_to_dicts
    from db.sql_fragments import iso_guard

    del limite  # la antigua no lo tenía
    where, params = _build_where(filters, presentacion=True)
    sql = (
        # Fragmentos constantes del repo y marcadores %s: nada de entrada externa.
        f"SELECT {AggregateRepository._SCORING_COLS} FROM licitaciones "  # noqa: S608
        f"WHERE {where} AND {iso_guard('fecha_limite')} "
        "AND fecha_limite > %s AND fecha_limite < %s ORDER BY fecha_limite"
    )
    with connect_read() as c:
        return rows_to_dicts(c.execute(sql, [*params, hoy_iso, hasta_iso]))


def test_paridad_con_la_ventana_sin_tope(tmp_db) -> None:
    filas = [
        _fila("PAR-1", _iso(1), 50_000.0),
        _fila("PAR-2", _iso(4), 1_200_000.0),
        _fila("PAR-3", _iso(4, horas=3), 80_000.0),
        _fila("PAR-4", _iso(20), 300_000.0),
        _fila("PAR-5", _iso(45), 10_000.0),
        _fila("PAR-6", _iso(200), 900_000.0),
        _fila("PAR-VENCIDA", _iso(-2)),
    ]
    filas[2]["importe"] = None
    _insertar(filas)
    filtros = PipelineFilters(dias=365, limit=3)

    nuevo = get_pipeline(filtros)
    with patch.object(pl._repo, "pipeline_window", side_effect=_ventana_antigua):
        antiguo = get_pipeline(filtros)

    assert nuevo.truncado is False
    assert nuevo.model_dump() == antiguo.model_dump()


def test_con_mas_filas_que_el_tope_corta_por_plazo_y_lo_declara(tmp_db) -> None:
    plazo_partido = _iso(6)
    _insertar(
        [
            _fila("CORTE-1", _iso(2)),
            _fila("CORTE-2", _iso(3)),
            _fila("CORTE-3", plazo_partido),
            _fila("CORTE-4", plazo_partido),
            _fila("CORTE-5", _iso(8)),
        ]
    )

    with patch.object(pl, "TOPE_VENTANA", 3):
        result = get_pipeline(PipelineFilters(dias=30, limit=50))

    assert result.truncado is True
    # El texto lo guarda el upsert; el día es lo que no puede cambiar.
    assert (result.cubre_hasta or "")[:10] == plazo_partido[:10]
    assert sorted(e.id_externo for e in result.upcoming) == ["CORTE-1", "CORTE-2"]
    assert result.total_en_plazo == 2


def test_la_consulta_no_trae_mas_filas_que_el_limite(tmp_db) -> None:
    """El tope vive en el SQL: sin el ``LIMIT``, el corte de arriba seguiría en verde."""
    from db.repositories.aggregates import LicitacionesFilters

    _insertar([_fila(f"LIM-{i}", _iso(i + 1)) for i in range(4)])

    filas = pl._repo.pipeline_window(
        LicitacionesFilters(), hoy_iso=_iso(0), hasta_iso=_iso(30), limite=2
    )

    assert [f["id_externo"] for f in filas] == ["LIM-0", "LIM-1"]
