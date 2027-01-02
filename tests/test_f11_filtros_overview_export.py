"""Overview y exports aceptan procedimiento, provincia e importe máximo, como el listado.

Con la barra de ámbito acotada, los KPIs y el fichero tienen que contar lo mismo
que la tabla: los filtros viajan hasta el SQL con la semántica del listado, y el
último bloque compara recuentos contra Postgres.
"""

from __future__ import annotations

import asyncio
import inspect
from contextlib import nullcontext
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

import api.routes.analytics as rutas
import api.routes.exports as exports_mod
import db.repositories.licitaciones.export as repo_mod
from db.repositories.aggregates import (
    AggregateRepository,
    LicitacionesFilters,
    build_licitaciones_where,
)
from db.repositories.licitaciones import LicitacionRepository
from services.analytics._comun import to_repo_filters
from services.analytics.overview import OverviewFilters, OverviewResult
from shared.dto import FiltrosLicitacion
from tests.analitica_comun import sembrar


def _argumentos(handler: Any, **valores: Any) -> dict[str, Any]:
    """Todos los parámetros de una ruta a ``None``, salvo los que se dan."""
    return {**dict.fromkeys(inspect.signature(handler).parameters), **valores}


def test_overview_traduce_los_tres_filtros_al_repositorio() -> None:
    repo = to_repo_filters(
        OverviewFilters(importe_max=500_000, provincia="Madrid,Toledo", procedimiento="1")
    )
    assert (repo.importe_max, repo.provincia, repo.procedimiento) == (500_000, "Madrid,Toledo", "1")
    # Con cualquiera de ellos el overview ya no es global: no puede servirse
    # desde el snapshot precalculado.
    assert not repo.is_empty()


def test_la_ruta_de_overview_los_pasa_al_servicio() -> None:
    # `cache_response` envuelve el handler; se llama al original para no
    # depender de la caché del proceso.
    handler = getattr(rutas.overview, "__wrapped__", rutas.overview)
    valores = {
        "importe_max": 250_000.0,
        "provincia": "Sevilla",
        "procedimiento": "6",
        "solo_abiertas": True,
    }
    with patch.object(rutas, "get_overview", return_value=OverviewResult()) as servicio:
        handler(**_argumentos(handler, **valores, _user={"user_id": 1}))
    (filtros,) = servicio.call_args.args
    assert {campo: getattr(filtros, campo) for campo in valores} == valores


def test_el_where_de_analytics_entiende_los_tres() -> None:
    where, params = build_licitaciones_where(
        LicitacionesFilters(importe_max=100.0, provincia="Madrid,Toledo", procedimiento="01,1,6")
    )
    assert "importe <= %s" in where
    assert "(provincia IN (%s,%s) OR nuts_code IN (%s,%s,%s,%s))" in where
    assert "COALESCE(NULLIF(ltrim(trim(procedimiento), '0'), ''), '0') IN (%s,%s)" in where
    nuts = ["ES3", "ES30", "ES300", "ES425"]
    assert params == [100.0, "Madrid", "Toledo", *nuts, "1", "6"]


@pytest.mark.parametrize(
    ("filtros", "fragmentos", "params"),
    [
        pytest.param(
            {
                "importe_min": 10.0,
                "importe_max": 20.0,
                "provincia": "Toledo",
                "procedimiento": "06",
            },
            [
                "licitaciones.importe >= %s",
                "licitaciones.importe > %s AND licitaciones.importe <= %s",
                "(licitaciones.provincia IN (%s) OR licitaciones.nuts_code IN (%s))",
                "coalesce(nullif(ltrim(trim(licitaciones.procedimiento), %s), %s), %s) IN (%s)",
            ],
            [10.0, 0, 20.0, "Toledo", "ES425", "0", "", "0", "6", 5],
            id="importe_provincia_y_procedimiento",
        ),
        pytest.param(
            {"solo_abiertas": True, "cierre_desde": "2026-11-09", "cierre_hasta": "2026-11-10"},
            [
                "coalesce(licitaciones.estado, %s) NOT IN (%s, %s, %s, %s, %s)",
                "licitaciones.fecha_limite >= %s AND licitaciones.fecha_limite < %s",
            ],
            # La cota superior es exclusiva del día siguiente, como en el listado.
            [
                *("", "RES", "ADJ", "ANUL", "AGR", "EJEC"),
                *("2026-11-08T23:00:00+00:00", "2026-11-10T23:00:00+00:00", 5),
            ],
            id="solo_abiertas_y_ventana_de_cierre",
        ),
        pytest.param(
            {"fecha_desde": "2026-06", "fecha_hasta": "2026-06-30T23:59:59"},
            [
                "licitaciones.fecha_publicacion >= %s",
                "licitaciones.fecha_publicacion <= %s",
            ],
            # Sin validar en la ruta: descartarlas exportaría sin la cota y sin decirlo.
            ["2026-06", "2026-06-30T23:59:59", 5],
            id="fechas_de_publicacion_tal_como_llegan",
        ),
    ],
)
def test_la_consulta_del_export_aplica_los_filtros(
    monkeypatch: pytest.MonkeyPatch,
    filtros: dict[str, Any],
    fragmentos: list[str],
    params: list[Any],
) -> None:
    conexion = MagicMock()
    monkeypatch.setattr(repo_mod, "connect_read", lambda: nullcontext(conexion))
    monkeypatch.setattr(repo_mod, "rows_to_dicts", lambda cur: [])

    LicitacionRepository().fetch_for_pdf(limit=5, **filtros)

    sql, ligados = conexion.execute.call_args.args
    assert [f for f in fragmentos if f not in sql] == []
    assert list(ligados) == params


def test_el_csv_tambien_los_respeta() -> None:
    """El camino CSV/Excel consulta aparte del PDF: tienen que llegarle igual."""
    valores = {"importe_max": 300_000.0, "provincia": "Madrid", "procedimiento": "1"}
    argumentos = _argumentos(
        exports_mod.download_export,
        format="csv",
        recurso="licitaciones",
        solo_abiertas=False,
        por_lote=False,
        limit=100,
        _user={"user_id": 1},
        **valores,
    )
    with (
        patch("services.licitaciones.fetch_for_pdf", return_value=[]) as consultar,
        patch.object(exports_mod, "log_event", lambda **_: None),
    ):
        asyncio.run(exports_mod.download_export(**argumentos))

    assert {campo: consultar.call_args.kwargs[campo] for campo in valores} == valores


@pytest.mark.parametrize(
    ("filtros", "total"),
    [
        ({"importe_max": 500_000.0}, 2),
        ({"provincia": "Madrid"}, 3),
        ({"procedimiento": "1"}, 3),
        ({"ccaa": "Madrid,Castilla-La Mancha"}, 2),
        ({"provincia": "Madrid", "procedimiento": "1", "importe_max": 500_000.0}, 1),
    ],
)
def test_listado_overview_y_export_cuentan_lo_mismo(
    tmp_db: Any, filtros: dict[str, Any], total: int
) -> None:
    sembrar(
        {"id_externo": "P1", "importe": 100_000.0, "provincia": "Madrid", "procedimiento": "1"},
        {"id_externo": "P2", "importe": 900_000.0, "provincia": "Madrid", "procedimiento": "01"},
        {
            "id_externo": "P3",
            "importe": 100_000.0,
            "provincia": "Toledo",
            "procedimiento": "6",
            "ccaa": "Castilla-La Mancha",
        },
        {
            "id_externo": "P4",
            "importe": None,
            "provincia": "Madrid",
            "procedimiento": "1",
            "ccaa": "Madrid",
        },
        tecnologia="SAP",
        estado="PUB",
        fecha_publicacion="2026-09-01",
    )
    _cuentan_lo_mismo(filtros, total)


@pytest.mark.parametrize(
    ("provincia", "total"),
    [
        # Casi todo lo catalán trae el código sin el nombre.
        ("Barcelona", 1),
        ("Valencia", 2),
        # Como lo escribe la fuente: así está en vistas y enlaces de antes.
        ("Valencia/València", 2),
        ("Madrid,Barcelona", 2),
    ],
)
def test_la_provincia_casa_por_codigo_y_por_las_formas_en_que_se_escribe(
    tmp_db: Any, provincia: str, total: int
) -> None:
    sembrar(
        {"id_externo": "N1", "nuts_code": "ES511"},
        {"id_externo": "N2", "nuts_code": "ES523", "provincia": "Valencia/València"},
        {"id_externo": "N3", "provincia": "Valencia"},
        {"id_externo": "N4", "nuts_code": "ES30", "provincia": "Comunidad de Madrid"},
        # La comunidad entera: no dice en qué provincia.
        {"id_externo": "N5", "nuts_code": "ES52", "provincia": "Comunitat Valenciana"},
        tecnologia="SAP",
        estado="PUB",
        fecha_publicacion="2026-09-01",
    )
    _cuentan_lo_mismo({"provincia": provincia}, total)


def _cuentan_lo_mismo(filtros: dict[str, Any], total: int) -> None:
    repo = LicitacionRepository()
    assert repo.list_paginated(FiltrosLicitacion(**filtros), limit=200)[1] == total
    assert AggregateRepository().overview_kpis(LicitacionesFilters(**filtros))["total"] == total
    assert len(repo.fetch_for_pdf(limit=200, **filtros)) == total
