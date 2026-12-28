"""Las cinco consultas calientes de T2 leen el núcleo tipado detrás del flag.

Sin BD: se captura el SQL que cada consulta manda a la conexión con
``NUCLEO_TIPADO_LECTURA`` apagado (ni una sombra de ``v133``) y encendido. El
resultado contra datos reales es el paso 6 de
``docs/runbooks/nucleo-tipado-ventana.md``.
"""

from __future__ import annotations

import re
from collections.abc import Callable
from contextlib import nullcontext
from types import SimpleNamespace
from typing import Any

import pytest

import db.repositories.licitaciones.listado as lic
import db.repositories.publico as pub
from config import settings
from db.repositories.aggregates import (
    AggregateRepository,
    LicitacionesFilters,
    build_licitaciones_where,
)
from db.repositories.licitaciones import LicitacionRepository
from shared.dto import FiltrosLicitacion
from tests.dobles_aggregates import modulos_con_connect_read

_FILTROS = FiltrosLicitacion(
    fecha_desde="2026-01-01",
    fecha_hasta="2026-06-30",
    cierre_desde="2026-07-01",
    cierre_hasta="2026-07-31",
    importe_min=1000.0,
    importe_max=500000.0,
    dias_restantes_max=30,
)
_FILTROS_AGREGADOS = LicitacionesFilters(fecha_desde="2026-01-01", importe_min=10.0)


@pytest.fixture()
def lectura(monkeypatch: pytest.MonkeyPatch) -> Callable[[bool], None]:
    return lambda valor: monkeypatch.setattr(settings, "NUCLEO_TIPADO_LECTURA", valor)


@pytest.fixture()
def sentencias(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """El SQL que llega a la conexión, que no devuelve filas."""
    capturadas: list[str] = []
    cursor = SimpleNamespace(description=[("x",)], fetchall=list, fetchone=lambda: None)

    def _execute(sql: str, _params: Any = None) -> SimpleNamespace:
        capturadas.append(sql)
        return cursor

    conexion = SimpleNamespace(execute=_execute)
    for modulo in (lic, *modulos_con_connect_read(), pub):
        monkeypatch.setattr(modulo, "connect_read", lambda: nullcontext(conexion))
    monkeypatch.setattr(lic, "fts_available", lambda: True)
    return capturadas


def _con_todo(sql: str, *fragmentos: str) -> None:
    for fragmento in fragmentos:
        assert fragmento in sql


def _sin_sombras(*sentencias: str) -> None:
    for sql in sentencias:
        assert not re.search(r"fecha_publicacion_ts|fecha_limite_ts|importe_num|valor_num", sql)


# ── Listado ───────────────────────────────────────────────────────────────


def test_listado_apagado_no_toca_las_sombras(lectura: Any, sentencias: list[str]) -> None:
    lectura(False)
    LicitacionRepository().list_paginated(_FILTROS, sort="-importe")
    _conteo, datos = sentencias
    _sin_sombras(*sentencias)
    _con_todo(
        datos,
        "licitaciones.fecha_publicacion >= %s",
        "licitaciones.fecha_limite >= %s",
        "licitaciones.importe >= %s",
        "ORDER BY licitaciones.importe DESC",
    )
    assert "CAST(" not in datos


def test_listado_encendido_filtra_y_ordena_por_las_sombras(
    lectura: Any, sentencias: list[str]
) -> None:
    lectura(True)
    LicitacionRepository().list_paginated(_FILTROS)
    datos = sentencias[1]
    _con_todo(
        datos,
        "licitaciones.fecha_publicacion_ts >= %s",
        "licitaciones.fecha_publicacion_ts <= %s",
        "licitaciones.fecha_limite_ts >= %s",
        "licitaciones.fecha_limite_ts < %s",
        "licitaciones.importe_num >= %s",
        "licitaciones.importe_num <= %s",
        "TIMESTAMPTZ '1900-01-01 00:00:00+00'",
        "ORDER BY licitaciones.fecha_publicacion_ts DESC",
        "CAST(licitaciones.importe_num AS double precision) AS importe",
    )
    # Ni un filtro sobre el texto viejo: el WHERE solo compara sombras.
    where = datos.split("WHERE", 1)[1]
    assert not re.search(r"licitaciones\.(fecha_publicacion|fecha_limite|importe) ", where)


def test_el_orden_se_resuelve_en_cada_llamada(lectura: Any, sentencias: list[str]) -> None:
    """Sin caché de importación: cambiar el flag cambia el orden sin reiniciar."""
    lectura(True)
    LicitacionRepository().list_paginated(_FILTROS, sort="importe")
    lectura(False)
    LicitacionRepository().list_paginated(_FILTROS, sort="importe")
    assert "ORDER BY licitaciones.importe_num ASC" in sentencias[1]
    assert "ORDER BY licitaciones.importe ASC" in sentencias[3]


def test_listado_fts_sigue_el_flag(lectura: Any, sentencias: list[str]) -> None:
    con_texto = _FILTROS.model_copy(update={"q": "sap"})
    lectura(False)
    LicitacionRepository().list_paginated(con_texto)
    lectura(True)
    LicitacionRepository().list_paginated(con_texto)
    conteo_apagado, apagado, _conteo, encendido = sentencias

    _sin_sombras(conteo_apagado, apagado)
    _con_todo(
        apagado,
        "l.fecha_publicacion >= %s",
        "(l.fecha_limite >= '1900' AND l.fecha_limite < '3000')",
        "SELECT l.id_externo, l.titulo, l.organo_contratacion, l.importe,",
        "ORDER BY l.fecha_publicacion DESC",
    )
    _con_todo(
        encendido,
        "l.fecha_publicacion_ts >= %s",
        "l.fecha_limite_ts >= %s",
        "l.importe_num >= %s",
        "l.fecha_limite_ts >= TIMESTAMPTZ '1900-01-01 00:00:00+00'",
        "CAST(l.importe_num AS double precision) AS importe",
        "ORDER BY l.fecha_publicacion_ts DESC",
    )


# ── Cursor ────────────────────────────────────────────────────────────────


def test_el_cursor_sigue_el_flag(lectura: Any, sentencias: list[str]) -> None:
    for valor in (False, True):
        lectura(valor)
        LicitacionRepository().list_cursor(
            _FILTROS, cursor_fecha="2026-03-01T10:00:00+00:00", cursor_id="X-1"
        )
    apagado, encendido = sentencias

    _sin_sombras(apagado)
    _con_todo(
        apagado,
        "licitaciones.fecha_publicacion < %s",
        "licitaciones.fecha_publicacion = %s",
        "ORDER BY licitaciones.fecha_publicacion DESC, licitaciones.id_externo DESC",
    )
    _con_todo(
        encendido,
        "licitaciones.fecha_publicacion_ts < %s",
        "licitaciones.fecha_publicacion_ts = %s",
        "ORDER BY licitaciones.fecha_publicacion_ts DESC, licitaciones.id_externo DESC",
        "CAST(licitaciones.importe_num AS double precision) AS importe",
    )


def test_cursor_vacio_encendido_mira_la_fila_y_no_compara_con_texto(
    lectura: Any, sentencias: list[str]
) -> None:
    """El cursor ``|id`` lee la sombra de su fila; nula, sigue sin comparar con ``''``."""
    lectura(True)
    LicitacionRepository().list_cursor(cursor_fecha="", cursor_id="X-1")
    consulta_fila, listado = sentencias
    _con_todo(
        consulta_fila,
        "SELECT licitaciones.fecha_publicacion_ts",
        "WHERE licitaciones.id_externo = %s",
    )
    _con_todo(
        listado,
        "licitaciones.fecha_publicacion_ts IS NULL AND licitaciones.id_externo < %s",
        "licitaciones.fecha_publicacion_ts IS NOT NULL",
    )
    assert "licitaciones.fecha_publicacion_ts <" not in listado


# ── Scoring (universo del Radar y su distribución de importes) ────────────


def _scoring() -> None:
    repo = AggregateRepository()
    repo.scoring_candidates(hoy_iso="2026-09-19", filters=_FILTROS_AGREGADOS)
    repo.importe_percentiles_universo(hoy_iso="2026-09-19")
    repo.licitaciones_by_ids(["A"])


def test_scoring_apagado_es_el_de_siempre(lectura: Any, sentencias: list[str]) -> None:
    lectura(False)
    _scoring()
    _sin_sombras(*sentencias)
    candidatas, percentiles, por_ids = sentencias
    _con_todo(
        candidatas,
        f"SELECT {AggregateRepository._SCORING_COLS} FROM",
        "(fecha_limite >= '1900' AND fecha_limite < '3000') AND fecha_limite >= %s",
        "fecha_publicacion >= %s",
        "importe >= %s",
    )
    assert "ORDER BY importe)" in percentiles
    assert f"SELECT {AggregateRepository._SCORING_COLS} FROM" in por_ids


def test_scoring_encendido_lee_las_sombras(lectura: Any, sentencias: list[str]) -> None:
    lectura(True)
    _scoring()
    candidatas, percentiles, _por_ids = sentencias
    _con_todo(
        candidatas,
        "CAST(importe_num AS double precision) AS importe, cpv",
        "fecha_limite_ts >= TIMESTAMPTZ '1900-01-01 00:00:00+00'",
        "AND fecha_limite_ts >= %s",
        "fecha_publicacion_ts >= %s",
        "importe_num >= %s",
    )
    _con_todo(
        percentiles,
        "ORDER BY CAST(importe_num AS double precision))",
        "fecha_limite_ts >= %s",
    )


# ── Overview ──────────────────────────────────────────────────────────────


def test_overview_kpis_sigue_el_flag(lectura: Any, sentencias: list[str]) -> None:
    for valor in (False, True):
        lectura(valor)
        AggregateRepository().overview_kpis(_FILTROS_AGREGADOS)
    apagado, encendido = sentencias

    _sin_sombras(apagado)
    _con_todo(apagado, "COALESCE(SUM(importe), 0)", "AVG(importe)", "fecha_publicacion >= %s")
    _con_todo(
        encendido,
        "COALESCE(SUM(CAST(importe_num AS double precision)), 0)",
        "fecha_publicacion_ts >= %s",
        "importe_num >= %s",
    )


def test_el_constructor_comun_no_cambia_para_los_demas_agregados(lectura: Any) -> None:
    """``nucleo`` es opt-in: el resto de agregados no se mueve con el flag."""

    def where(**kwargs: Any) -> str:
        return build_licitaciones_where(_FILTROS_AGREGADOS, alias="l", **kwargs)[0]

    lectura(True)
    comun = where()
    _sin_sombras(comun)
    assert "l.fecha_publicacion_ts >= %s" in where(nucleo=True)
    lectura(False)
    assert where(nucleo=True) == comun


# ── Superficie pública ────────────────────────────────────────────────────


def test_la_superficie_publica_sigue_el_flag(lectura: Any, sentencias: list[str]) -> None:
    for valor in (False, True):
        lectura(valor)
        pub.PublicoRepository().ficha("X")
        pub.PublicoRepository().listar()
    ficha_apagada, listado_apagado, ficha, listado = sentencias

    _sin_sombras(ficha_apagada, listado_apagado)
    columnas = f"SELECT {', '.join(f'l.{c}' for c in pub._COLS_PUBLICAS)}, nullif("
    assert columnas in ficha_apagada
    assert columnas in listado_apagado

    importe = "l.organo_contratacion, CAST(l.importe_num AS double precision) AS importe"
    # La publicabilidad y el orden no se mueven: son la definición de la vista materializada.
    _con_todo(ficha, importe, pub._BASE_WHERE)
    _con_todo(listado, importe, "ORDER BY c.fecha_publicacion DESC NULLS LAST")
