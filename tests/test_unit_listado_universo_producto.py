"""El listado enseña lo que entra por su CPV, no solo lo etiquetado (2026-10-31).

Sin BD. El listado, la búsqueda de texto, el calendario de vencimientos y la
lectura de fichas de PSCP comparten un predicado,
:func:`db.sql_fragments.universo_producto_sql`.
"""

from __future__ import annotations

from sqlalchemy.dialects import postgresql

from db.repositories.aggregates import AggregateRepository
from db.repositories.licitaciones import LicitacionRepository
from db.sql_fragments import universo_producto_sql, universo_tecnologico_sql
from scraper.connectors.pscp import INCLUSION_CPV_TI as PSCP
from scraper.pipeline import INCLUSION_CPV_TI as PLACSP

_UNIVERSO = universo_producto_sql("licitaciones")


def test_es_el_universo_tecnologico_mas_lo_que_entra_por_cpv() -> None:
    """El literal es el que escriben los conectores."""
    assert PSCP == PLACSP == "cpv_ti_universe"
    assert universo_producto_sql("l") == (
        f"({universo_tecnologico_sql('l')} OR l.inclusion_reason = 'cpv_ti_universe')"
    )


def test_el_listado_filtra_por_el_universo_y_no_por_la_etiqueta() -> None:
    def compilado(**kw: bool) -> str:
        return " AND ".join(
            str(c.compile(dialect=postgresql.dialect(), compile_kwargs={"literal_binds": True}))
            for c in LicitacionRepository._base_filters(**kw)
        )

    assert _UNIVERSO in compilado()
    assert "licitaciones.tecnologia != ''" not in compilado()
    assert _UNIVERSO not in compilado(solo_universo=False)


def test_el_calendario_cuenta_el_mismo_universo_que_el_listado() -> None:
    assert _UNIVERSO == AggregateRepository._VENCIMIENTOS_UNIVERSO
