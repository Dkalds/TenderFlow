"""El listado y los agregados filtran ``q`` y ``tecnologia`` con la misma expresión.

``db/repositories/aggregates/filtros.py::build_licitaciones_where`` (KPIs y
agregados) y ``LicitacionRepository._base_filters`` (listado y cursor) son dos
implementaciones del filtro de la misma pantalla. No basta con que hagan lo
mismo: la expresión de cada columna tiene que ser **la misma cadena** y sin
parámetros ligados, porque ``translate(titulo, $1, $2)`` no casa con un índice
de expresión en cuanto Postgres usa un plan genérico.

Primero el SQL emitido, sin BD; después, contra Postgres, el mismo recuento por
los dos caminos.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import and_, select

from db.models import compile_query, licitaciones
from db.repositories.aggregates import (
    AggregateRepository,
    LicitacionesFilters,
    build_licitaciones_where,
)
from db.repositories.licitaciones import LicitacionRepository
from db.sql_fragments import (
    FOLD_DST,
    FOLD_SRC,
    _literal_constante_sql,
    exclude_duplicados_presentacion_sql,
    fold_expr,
    tecnologia_en_csv_sql,
    tecnologia_tokens_sql,
)
from shared.dto import FiltrosLicitacion

#: Columnas en las que busca ``q``, en el orden en que las emiten los dos lados.
_COLUMNAS_Q = ("titulo", "descripcion", "organo_contratacion", "id_externo")

#: Una expresión plegada completa. Las tablas de plegado no contienen comas ni
#: paréntesis, así que basta esto.
_PLEGADO_RE = re.compile(r"lower\(translate\([\w.]+, [^,)]+, [^,)]+\)\)")

_TOKENS = tecnologia_tokens_sql("licitaciones.tecnologia")


def _listado(**filtros: Any) -> tuple[str, list[Any]]:
    """SQL y parámetros del ``WHERE`` del listado, sin el filtro de clasificadas."""
    clausulas = LicitacionRepository._base_filters(
        FiltrosLicitacion(**filtros), solo_universo=False
    )
    return compile_query(select(licitaciones.c.id_externo).where(and_(*clausulas)))


def _agregados(**filtros: Any) -> tuple[str, list[Any]]:
    """El ``WHERE`` de los agregados, calificado como lo califica SQLAlchemy.

    Con ``presentacion=True``, como lo llaman los KPIs que encabezan el listado
    (ADR-026 D23).
    """
    return build_licitaciones_where(
        LicitacionesFilters(**filtros), alias="licitaciones", presentacion=True
    )


@pytest.fixture
def espiar(monkeypatch: pytest.MonkeyPatch) -> Any:
    """``espiar(modulo)`` sustituye su ``connect_read`` y devuelve la lista de lo ejecutado."""

    def _espiar(modulo: ModuleType) -> list[tuple[str, list[Any]]]:
        ejecutado: list[tuple[str, list[Any]]] = []

        class _Conexion:
            def execute(self, sql: str, params: Any) -> object:
                ejecutado.append((sql, list(params)))
                return object()

        @contextmanager
        def _connect_read() -> Iterator[_Conexion]:
            yield _Conexion()

        monkeypatch.setattr(modulo, "connect_read", _connect_read)
        monkeypatch.setattr(modulo, "rows_to_dicts", lambda _cur: [])
        return ejecutado

    return _espiar


def test_q_pliega_las_mismas_columnas_con_la_misma_cadena_y_sin_parametros() -> None:
    """Las cuatro columnas de la frase tal cual y, por cada palabra, el órgano dos
    veces: el ``LIKE`` que usa el índice y la regex que exige la palabra entera."""
    sql_listado, params_listado = _listado(q="Murcía")
    sql_agregados, params_agregados = _agregados(q="Murcía")

    esperado = [
        fold_expr(f"licitaciones.{c}") for c in (*_COLUMNAS_Q, *["organo_contratacion"] * 2)
    ]
    assert _PLEGADO_RE.findall(sql_listado) == esperado
    assert _PLEGADO_RE.findall(sql_agregados) == esperado
    # Lo único que viaja como parámetro es lo que se busca: la frase plegada
    # una vez por columna, y después sus palabras.
    assert params_listado == params_agregados
    assert params_listado[: len(_COLUMNAS_Q)] == ["%murcia%"] * len(_COLUMNAS_Q)
    assert set(params_listado[len(_COLUMNAS_Q) :]) == {"murcía", "%murcia%", r"\mmurciae?s?\M"}


def test_q_sin_alias_es_la_expresion_del_indice_propuesto() -> None:
    """``docs/plans/2026-09-indices-busqueda-propuestos.md`` propone un GIN trigram
    por columna sobre esta misma cadena: si ``fold_expr`` cambia de texto, la
    migración tendrá que reescribir los índices en el mismo cambio."""
    where, _ = build_licitaciones_where(LicitacionesFilters(q="x"))
    assert _PLEGADO_RE.findall(where) == [
        f"lower(translate({c}, '{FOLD_SRC}', '{FOLD_DST}'))" for c in _COLUMNAS_Q
    ]
    assert len(FOLD_SRC) == len(FOLD_DST), "translate() empareja carácter a carácter"


def test_el_filtro_de_organo_del_listado_tambien_pliega_con_literales() -> None:
    sql, params = _listado(organo="Ayuntamiento de Alcalá")
    assert _PLEGADO_RE.findall(sql) == [fold_expr("licitaciones.organo_contratacion")]
    assert params == ["%ayuntamiento de alcala%"]


@pytest.mark.parametrize("valor", ["a'b", "a\\b", "50%"])
def test_un_literal_constante_con_caracteres_peligrosos_no_se_emite(valor: str) -> None:
    """La comilla, la barra y el ``%`` harían que el literal dijera otra cosa."""
    with pytest.raises(ValueError, match="no admitidos"):
        _literal_constante_sql(valor)


def test_tecnologia_usa_la_misma_expresion_en_los_dos_lados() -> None:
    """La expresión de la columna es idéntica y sin parámetros, que van a la
    derecha del ``&&``; solo el lado de los valores cambia de grafía."""
    sql_listado, params_listado = _listado(tecnologia="SAP,ORACLE")
    sql_agregados, params_agregados = _agregados(tecnologia="SAP,ORACLE")

    assert "%s" not in _TOKENS
    assert f"{_TOKENS} && CAST(ARRAY[%s, %s] AS TEXT[])" in sql_listado
    assert f"{_TOKENS} && ARRAY[%s,%s]::text[]" in sql_agregados
    assert params_listado == params_agregados == ["SAP", "ORACLE"]
    # Ni ``unnest`` por fila en los agregados ni ``LIKE`` en el listado.
    assert "unnest" not in sql_agregados
    assert "LIKE" not in sql_listado
    assert "licitaciones.tecnologia = " not in sql_listado + sql_agregados


def test_tecnologia_un_marcador_por_codigo_y_ninguno_sin_codigos() -> None:
    assert tecnologia_en_csv_sql("l.tecnologia", n=3).count("%s") == 3
    with pytest.raises(ValueError):
        tecnologia_en_csv_sql("l.tecnologia", n=0)


def test_tecnologia_en_blanco_no_filtra_en_ninguno_de_los_dos_lados() -> None:
    """Un ``,`` suelto de la barra de ámbito no puede convertirse en un filtro vacío:
    solo queda la exclusión de duplicados de presentación (ADR-026 D23)."""
    sin_duplicados = exclude_duplicados_presentacion_sql("licitaciones.id_externo")
    sql_listado, params_listado = _listado(tecnologia=" , ")
    assert sql_listado.endswith(f"WHERE {sin_duplicados}")
    assert params_listado == []
    assert _agregados(tecnologia=" , ") == (f"1 = 1 AND {sin_duplicados}", [])


def test_el_export_y_la_agenda_emiten_el_mismo_fragmento(espiar: Any) -> None:
    import db.repositories.licitaciones.export as repo_mod
    from db.repositories.base import ambito_agenda_sql

    ejecutado = espiar(repo_mod)
    LicitacionRepository().fetch_for_pdf(tecnologia="SAP,ORACLE", limit=5)
    ((sql, params),) = ejecutado
    assert f"{tecnologia_tokens_sql('tecnologia')} && ARRAY[%s,%s]::text[]" in sql
    assert params == ["SAP", "ORACLE", 5]

    clausulas, params = ambito_agenda_sql("l", tecnologias=["SAP"], ccaas=None)
    assert clausulas == [tecnologia_en_csv_sql("l.tecnologia", n=1)]
    assert f"{tecnologia_tokens_sql('l.tecnologia')} && ARRAY[%s]::text[]" in clausulas[0]
    assert params == ["SAP"]


def test_las_reglas_filtran_por_la_expresion_indexada_y_leen_licitaciones_una_vez(
    espiar: Any,
) -> None:
    """La alerta por defecto es solo tecnología: con ``unnest`` no usaba ningún
    índice. La regla y el plazo vivo van en el mismo nivel para que se combinen."""
    import db.repositories.agenda as repo_mod
    from services.watchlist_rules import WatchlistRule, predicado_de_regla

    clausulas = predicado_de_regla(WatchlistRule(id=1, tecnologia="SAP"))
    assert clausulas is not None
    regla, params_regla = compile_query(and_(*clausulas))
    assert f"{_TOKENS} && CAST(ARRAY[%s] AS TEXT[])" in regla
    assert "unnest" not in regla
    assert params_regla[0] == "SAP"

    ejecutado = espiar(repo_mod)
    repo_mod.signal_rows(
        clausulas, user_id=7, organization_id=21, tecnologias=["ORACLE"], ccaas=["Madrid"], limit=9
    )
    ((sql, params),) = ejecutado
    assert len(re.findall(r"FROM licitaciones\b", sql)) == 1
    assert sql.count("%s") == len(params)
    assert params[:3] == [21, 7, "SAP"]
    assert params[-3:] == ["ORACLE", "Madrid", 9]


def test_renovaciones_filtra_la_tecnologia_igual_en_el_listado_y_los_totales(espiar: Any) -> None:
    """Con ``l.tecnologia IN (…)``, filtrar por SAP escondía los contratos «ERP,SAP»."""
    import db.repositories.renovaciones as repo_mod
    import services.competitive.renovaciones as svc_mod

    ejecutado = espiar(repo_mod)
    codigos = ["SAP", "ORACLE"]
    repo_mod.proximas_renovaciones(tecnologias=codigos)
    svc_mod.resumen_renovaciones(tecnologias=codigos)
    svc_mod.totales_renovaciones(tecnologias=codigos)

    fragmento = tecnologia_en_csv_sql("l.tecnologia", n=len(codigos))
    assert len(ejecutado) == 3
    for sql, params in ejecutado:
        assert fragmento in sql
        assert "l.tecnologia IN" not in sql
        # Tantos `%s` antes del fragmento como parámetros antes de los códigos.
        primero = sql[: sql.index(fragmento)].count("%s")
        assert params[primero : primero + len(codigos)] == codigos


# (id, titulo, descripcion, organo, tecnologia). La última, sin tecnología, no
# casa con ningún ``q``: el listado aplica siempre «solo clasificadas» y los
# agregados no, y descuadraría el recuento por un motivo que no se mide aquí.
_FILAS = (
    ("PF-01", "Mantenimiento en Murcia", None, "Consejería", "SAP"),
    ("PF-02", "Soporte ERP", None, "Ayuntamiento de Alcalá", "SAP,SALESFORCE"),
    ("PF-03", "Migración HANA", None, "Diputación", "SAPHANA"),
    ("PF-04", "Licencias", None, "Universidad", " SAP , ORACLE"),
    ("PF-05", "Base de datos", "Proyecto en Múrcia", "Hospital", "ORACLE"),
    ("PF-06", "Minúsculas", None, "Cabildo", "sap"),
    ("PF-07", "Otra cosa sin señal", None, "Nadie", None),
)


@pytest.fixture()
def corpus(tmp_db: tuple[ModuleType, Path]) -> None:
    with tmp_db[0].connect() as conn:
        for fila in _FILAS:
            conn.execute(
                "INSERT INTO licitaciones (id_externo, titulo, descripcion, "
                "organo_contratacion, tecnologia, estado, fecha_publicacion, "
                "fecha_extraccion) VALUES (%s, %s, %s, %s, %s, 'PUB', '2026-09-01', "
                "'2026-09-01T00:00:00+00:00')",
                fila,
            )


@pytest.mark.usefixtures("corpus")
@pytest.mark.parametrize(
    ("filtros", "esperado"),
    [
        # Código entero del CSV, con los multi-tecnología y los espacios fuera.
        ({"tecnologia": "SAP"}, 3),
        # `SAPHANA` no es `SAP`; `sap` en minúscula es otro código.
        ({"tecnologia": "sap"}, 1),
        ({"tecnologia": "ORACLE"}, 2),
        ({"tecnologia": "SAP,ORACLE"}, 4),
        ({"tecnologia": "SALESFORCE"}, 1),
        # `q` pliega acentos en los dos lados: título y descripción.
        ({"q": "murcia"}, 2),
        ({"q": "MÚRCIA"}, 2),
        ({"q": "alcala"}, 1),
        ({"q": "pf-03"}, 1),
        ({"q": "murcia", "tecnologia": "ORACLE"}, 1),
    ],
)
def test_listado_agregados_y_export_cuentan_lo_mismo(
    filtros: dict[str, Any], esperado: int
) -> None:
    total_listado = LicitacionRepository().count_cursor(FiltrosLicitacion(**filtros))
    total_agregados = AggregateRepository().overview_kpis(LicitacionesFilters(**filtros))["total"]
    total_export = len(LicitacionRepository().fetch_for_pdf(**filtros))
    assert total_listado == total_agregados == total_export == esperado
