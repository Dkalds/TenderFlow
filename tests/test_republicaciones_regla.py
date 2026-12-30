"""La republicación tiene una regla, y es distinta por superficie (C4.2 / D23).

Las superficies que encabezan o abren una lista esconden también los ``pending``
que marca `detect_republicaciones`; las métricas de Mercado, solo los
``confirmed``. Esa asimetría es la que se rompe sola si alguien "unifica" los
dos fragmentos SQL por parecerse: aquí se fija el SQL emitido y quién lo pide.
El recorrido con Postgres está en ``tests/test_listado_esconde_duplicados.py``.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest
from sqlalchemy import and_, select

from api.routes.licitaciones import LicitacionDetail
from db.models import compile_query, licitaciones
from db.repositories.aggregates import LicitacionesFilters, build_licitaciones_where
from db.repositories.licitaciones import LicitacionRepository
from db.sql_fragments import exclude_duplicados_presentacion_sql, exclude_duplicados_sql

_REPOSITORIOS = Path(__file__).resolve().parent.parent / "db" / "repositories"

#: Encabezan o abren una lista: cuentan lo que la lista enseña.
PRESENTACION = (
    "overview_kpis",
    "overview_por_estado_y_embudo",
    "overview_por_mes",
    "overview_top_organos",
    "overview_yoy_and_recent",
    "publicadas_por_fecha",
    "overview_concentracion_organos",
    "overview_por_ccaa",
    "overview_ccaa_cubiertas",
    "overview_tasa_anulacion",
    "overview_para_hoy",
    "resumen_timeline_items",
    "resumen_novedades",
    "resumen_sankey",
    "resumen_top_licitaciones",
    "vencimientos_diarios",
    "vencimientos_kpis",
    "scoring_candidates",
    "pipeline_window",
)

#: Mercado y sus drill-downs: métricas que cuentan sobre el ámbito entero.
METRICA = (
    "trends_daily",
    "geography_by_ccaa",
    "tecnologias_entries",
    "cpv_top_por_count",
    "forecast_monthly",
    "tipos_contrato_breakdown",
    "_organos_where",
    "licitaciones_por_organo",
    "tecnologia_detalle_kpis",
)


def test_la_analitica_solo_esconde_confirmed() -> None:
    """Retirar un contrato de la cuota de mercado exige evidencia confirmada."""
    sql = exclude_duplicados_sql("a.licitacion_id")
    assert sql.startswith("a.licitacion_id NOT IN")
    assert "'confirmed'" in sql
    assert "pending" not in sql


def test_la_presentacion_esconde_tambien_pending() -> None:
    """En una lista que alguien lee, esconder de más solo cuesta una fila."""
    sql = exclude_duplicados_presentacion_sql("l.id_externo")
    assert sql.startswith("l.id_externo NOT IN")
    assert "'confirmed'" in sql
    assert "'pending'" in sql


@pytest.mark.parametrize(
    ("opciones", "esperado"),
    [
        ({}, "1 = 1"),
        (
            {"presentacion": True},
            "1 = 1 AND " + exclude_duplicados_presentacion_sql("id_externo"),
        ),
        (
            {"alias": "l", "presentacion": True},
            "1 = 1 AND " + exclude_duplicados_presentacion_sql("l.id_externo"),
        ),
    ],
    ids=["metrica", "presentacion", "presentacion_con_alias"],
)
def test_el_ambito_compartido_solo_esconde_cuando_se_le_pide(opciones, esperado: str) -> None:
    where, _ = build_licitaciones_where(LicitacionesFilters(), **opciones)
    assert where == esperado


def _cuerpo(metodo: str) -> str:
    patron = rf"    def {re.escape(metodo)}\(.*?(?=\n    def |\n    # ──|\Z)"
    # Un submódulo por familia: el método está en uno solo de ellos.
    for fichero in sorted((_REPOSITORIOS / "aggregates").glob("*.py")):
        cuerpo = re.search(patron, fichero.read_text(encoding="utf-8"), re.S)
        if cuerpo:
            return cuerpo.group(0)
    raise AssertionError(f"no se encontró {metodo}")


@pytest.mark.parametrize("metodo", PRESENTACION)
def test_las_superficies_de_presentacion_piden_la_exclusion(metodo: str) -> None:
    """Sin ella, su cifra contaría la copia del DOUE que el listado ya no enseña."""
    cuerpo = _cuerpo(metodo)
    assert "_build_where(" in cuerpo
    assert "presentacion=True" in cuerpo


@pytest.mark.parametrize("metodo", METRICA)
def test_las_metricas_de_mercado_no_la_piden(metodo: str) -> None:
    """«Métrica cuenta»: la agregación no esconde y el índice v144 la sigue sirviendo."""
    cuerpo = _cuerpo(metodo)
    assert "_build_where(" in cuerpo
    assert "presentacion" not in cuerpo


def test_el_listado_usa_la_variante_de_presentacion() -> None:
    """`_base_filters` es el universo del listado, el cursor y el export (D23)."""
    clausulas = LicitacionRepository._base_filters(solo_universo=False)
    sql, _ = compile_query(select(licitaciones.c.id_externo).where(and_(*clausulas)))
    assert exclude_duplicados_presentacion_sql("licitaciones.id_externo") in sql


def test_la_busqueda_de_texto_escribe_la_misma_regla() -> None:
    """La rama FTS monta su `WHERE` a mano: la cláusula tiene que estar en su código."""
    fuente = (_REPOSITORIOS / "licitaciones" / "listado.py").read_text(encoding="utf-8")
    cuerpo = re.search(r"def _list_fts\(.*?def list_cursor\(", fuente, re.S)
    assert cuerpo, "no se encontró _list_fts"
    assert 'exclude_duplicados_presentacion_sql("l.id_externo")' in cuerpo.group(0)


def test_la_analitica_de_adjudicaciones_no_cambio() -> None:
    """Una métrica competitiva no puede esconder un duplicado sin confirmar."""
    fuente = (_REPOSITORIOS / "adjudicaciones.py").read_text(encoding="utf-8")
    assert "exclude_duplicados_sql" in fuente
    assert "exclude_duplicados_presentacion_sql" not in fuente


def test_la_ficha_declara_la_republicacion() -> None:
    campo = LicitacionDetail.model_fields.get("republicacion_de")
    assert campo is not None, "la ficha no puede servir una republicación en silencio"
    assert campo.default is None, "no ser una republicación es el caso normal"
