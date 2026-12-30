"""La ventana del pipeline se lee con tope y lo declara (ADR-026, camino 2).

Por debajo del tope la respuesta es la de la consulta sin ``LIMIT``; con más filas, la
frontera es un plazo entero —nunca la mitad de los expedientes de un mismo plazo— y se
declara con ``truncado``/``cubre_hasta``.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

import pandas as pd
import pytest

from db.database import connect_read
from db.repositories.aggregates import AggregateRepository, LicitacionesFilters
from db.repositories.aggregates.filtros import _build_where
from db.repositories.base import rows_to_dicts
from db.sql_fragments import iso_guard
from db.upsert import Licitacion, upsert_licitaciones
from services.analytics import pipeline as pl
from services.analytics.pipeline import PipelineFilters, get_pipeline


def _iso(dias: int, horas: int = 0) -> str:
    return (datetime.now(UTC) + timedelta(days=dias, hours=horas)).isoformat()


def _fila(id_externo: str, fecha_limite: str, importe: float | None = 100_000.0) -> dict[str, Any]:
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


def _insertar(*filas: dict[str, Any]) -> None:
    upsert_licitaciones([Licitacion(**f) for f in filas])


# El corte, sin BD


@pytest.mark.parametrize(
    ("dias", "leidas", "cubre_hasta"),
    [
        (["01", "02", "03"], 3, None),
        # El cuarto parte el plazo 02, así que el tercero, del mismo plazo, también sale.
        (["01", "01", "02", "02"], 2, "2027-01-02"),
    ],
    ids=["cabe", "parte_un_plazo"],
)
def test_el_corte_saca_el_plazo_entero_que_parte_el_tope(
    dias: list[str], leidas: int, cubre_hasta: str | None
) -> None:
    filas = [_fila(str(i), f"2027-01-{dia}") for i, dia in enumerate(dias)]
    with patch.object(pl, "TOPE_VENTANA", 3):
        assert pl._recortar(filas) == (filas[:leidas], cubre_hasta)


def test_get_pipeline_declara_el_corte_y_cuenta_solo_lo_leido() -> None:
    filas = [_fila("A", _iso(2)), _fila("B", _iso(5)), _fila("C", _iso(9))]
    puntuadas = pd.DataFrame(
        {"id_externo": ["A", "B"], "score": [80, 10], "band": ["Caliente", "Fría"]}
    )
    with (
        patch.object(pl, "TOPE_VENTANA", 2),
        patch.object(pl._repo, "pipeline_window", return_value=filas) as ventana,
        patch.object(pl, "load_importe_percentiles"),
        patch.object(pl, "score_dataframe", return_value=puntuadas),
    ):
        result = get_pipeline(PipelineFilters(dias=30, limit=50))

    assert ventana.call_args.kwargs["limite"] == 3
    assert (result.truncado, result.cubre_hasta) == (True, filas[2]["fecha_limite"])
    assert (result.total_en_plazo, result.calientes) == (2, 1)


def test_get_pipeline_vacio_tras_el_corte_sigue_declarandolo() -> None:
    mismo_plazo = _iso(3)
    with (
        patch.object(pl, "TOPE_VENTANA", 2),
        patch.object(
            pl._repo, "pipeline_window", return_value=[_fila(c, mismo_plazo) for c in "ABC"]
        ),
    ):
        result = get_pipeline(PipelineFilters(dias=30, limit=50))

    assert (result.truncado, result.cubre_hasta, result.total_en_plazo) == (True, mismo_plazo, 0)


# Contra Postgres


def _ventana_sin_tope(filters: Any, *, hoy_iso: str, hasta_iso: str, limite: int) -> list[Any]:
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
    _insertar(
        _fila("PAR-1", _iso(1), 50_000.0),
        _fila("PAR-2", _iso(4), 1_200_000.0),
        _fila("PAR-3", _iso(4, horas=3), None),
        _fila("PAR-4", _iso(20), 300_000.0),
        _fila("PAR-5", _iso(45), 10_000.0),
        _fila("PAR-6", _iso(200), 900_000.0),
        _fila("PAR-VENCIDA", _iso(-2)),
    )
    filtros = PipelineFilters(dias=365, limit=3)

    nuevo = get_pipeline(filtros)
    with patch.object(pl._repo, "pipeline_window", side_effect=_ventana_sin_tope):
        antiguo = get_pipeline(filtros)

    assert nuevo.truncado is False
    assert nuevo.model_dump() == antiguo.model_dump()


def test_con_mas_filas_que_el_tope_corta_por_plazo_y_lo_declara(tmp_db) -> None:
    plazo_partido = _iso(6)
    plazos = [_iso(2), _iso(3), plazo_partido, plazo_partido, _iso(8)]
    _insertar(*(_fila(f"CORTE-{i}", plazo) for i, plazo in enumerate(plazos, 1)))

    with patch.object(pl, "TOPE_VENTANA", 3):
        result = get_pipeline(PipelineFilters(dias=30, limit=50))

    assert result.truncado is True
    # El texto lo guarda el upsert; el día es lo que no puede cambiar.
    assert (result.cubre_hasta or "")[:10] == plazo_partido[:10]
    assert sorted(e.id_externo for e in result.upcoming) == ["CORTE-1", "CORTE-2"]
    assert result.total_en_plazo == 2


def test_la_consulta_no_trae_mas_filas_que_el_limite(tmp_db) -> None:
    """El tope vive en el SQL: sin el ``LIMIT``, el corte de arriba seguiría en verde."""
    _insertar(*(_fila(f"LIM-{i}", _iso(i + 1)) for i in range(4)))

    filas = pl._repo.pipeline_window(
        LicitacionesFilters(), hoy_iso=_iso(0), hasta_iso=_iso(30), limite=2
    )

    assert [f["id_externo"] for f in filas] == ["LIM-0", "LIM-1"]
