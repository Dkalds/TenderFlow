"""El ``WHERE`` común de analytics entiende el ámbito tal y como lo manda la UI.

La barra de ámbito manda varias CCAAs, estados o tecnologías unidas por comas
(``web/src/lib/filters.ts``), y ``licitaciones.tecnologia`` es a su vez un CSV de
códigos por fila. Aquí se fija la forma del SQL sin tocar base y el recuento
real contra un corpus con los dos casos.
"""

from __future__ import annotations

from collections.abc import Callable
from unittest.mock import MagicMock

import pytest

from db.repositories.aggregates import (
    AggregateRepository,
    LicitacionesFilters,
    build_licitaciones_where,
)
from tests.dobles_aggregates import connect_read_de_aggregates
from tests.escenarios import sembrar_licitacion

# ── Forma del SQL — sin base de datos ──


@pytest.mark.parametrize(
    ("filtros", "clausula", "esperados"),
    [
        # Un valor va contra el índice btree; varios, a un IN.
        ({"ccaa": "Madrid"}, "ccaa = %s", ["Madrid"]),
        ({"ccaa": "Madrid,Cataluña"}, "ccaa IN (%s,%s)", ["Madrid", "Cataluña"]),
        ({"estado": "PUB, EV ,"}, "estado IN (%s,%s)", ["PUB", "EV"]),
    ],
)
def test_un_valor_es_igualdad_y_varios_un_in(filtros, clausula, esperados):
    where, params = build_licitaciones_where(LicitacionesFilters(**filtros))
    assert clausula in where
    assert params == esperados


def test_valor_en_blanco_no_anade_clausula():
    assert build_licitaciones_where(LicitacionesFilters(ccaa=" , ")) == ("1 = 1", [])


def test_tecnologia_casa_contra_el_csv_de_la_fila():
    """No es ``=``: la columna guarda ``"SAP,SALESFORCE"`` en una sola fila. Es
    solapamiento de arrays (``&&``) sobre la expresión normalizada del CSV, que un
    índice GIN puede resolver, y no un ``unnest`` por fila."""
    where, params = build_licitaciones_where(LicitacionesFilters(tecnologia="SAP"))
    assert "string_to_array(replace(COALESCE(tecnologia, ''), ' ', ''), ',')" in where
    assert "&& ARRAY[%s]::text[]" in where
    assert "unnest" not in where
    assert "tecnologia = " not in where
    assert params == ["SAP"]


def test_tecnologia_va_por_el_indice_parcial():
    """La guarda ``IS NOT NULL`` deja usar los índices btree de tecnología.

    Sin el GIN de la expresión, el ``&&`` a solas es un Seq Scan de ~870 MB por
    cada consulta del ámbito SAP; con la guarda, Postgres va por
    ``idx_lic_tecnologia`` (o por el cubriente de ``v144``) y evalúa el ``&&``
    sobre las filas etiquetadas. Va dentro del paréntesis para que el fragmento
    siga siendo una sola conjunción allí donde se pegue.
    """
    where, _ = build_licitaciones_where(LicitacionesFilters(tecnologia="SAP"))
    assert "(tecnologia IS NOT NULL AND string_to_array(" in where

    where, _ = build_licitaciones_where(LicitacionesFilters(tecnologia="SAP,ORACLE"), alias="l")
    assert "(l.tecnologia IS NOT NULL AND string_to_array(" in where
    assert where.endswith("&& ARRAY[%s,%s]::text[])")


def test_alias_califica_todas_las_columnas_del_ambito():
    where, _ = build_licitaciones_where(
        LicitacionesFilters(ccaa="Madrid,Cataluña", tecnologia="SAP", estado="PUB,EV"),
        alias="l",
    )
    assert "l.ccaa IN" in where
    assert "l.estado IN" in where
    assert "COALESCE(l.tecnologia, '')" in where


def _sql_de(llamada: Callable[[AggregateRepository], object], fila: tuple[int, ...] | None = None):
    """Las sentencias ``(sql, params)`` que ejecuta ``llamada`` y lo que devuelve."""
    conexion = MagicMock()
    conexion.__enter__.return_value = conexion
    conexion.execute.return_value = MagicMock(
        description=(), **{"fetchone.return_value": fila, "fetchall.return_value": []}
    )
    with connect_read_de_aggregates(return_value=conexion):
        resultado = llamada(AggregateRepository())
    return [c.args for c in conexion.execute.call_args_list], resultado


_TODO = LicitacionesFilters()


@pytest.mark.parametrize(
    "llamada",
    [
        lambda r: r.tecnologias_entries(_TODO),
        lambda r: r.tecnologias_cross_organo(_TODO, top_organos=5, top_techs=5),
        lambda r: r.tecnologias_cross_geo(_TODO, top_ccaa=5, top_techs=5),
        lambda r: r.tecnologias_evolucion(_TODO, top_techs=5),
        lambda r: r.tecnologia_detalle_items(_TODO, tech_codes=["SAP"], limit=5),
        lambda r: r.tecnologia_detalle_kpis(_TODO, tech_codes=["SAP"]),
        lambda r: r.tecnologias_mas_frecuentes(5),
    ],
    ids=["entries", "organo", "geo", "evolucion", "items", "kpis", "frecuentes"],
)
def test_los_explode_de_tecnologia_van_por_el_indice_parcial(llamada):
    """Sin filtro de tecnología no hay ``EXISTS`` que aporte la guarda: la pone
    cada consulta. El resultado no cambia —una fila sin tecnología no produce
    ningún ``code``—; el plan sí, de la tabla entera a las filas etiquetadas."""
    sentencias, _ = _sql_de(llamada)
    assert sentencias
    for sql, _ in sentencias:
        assert "tecnologia IS NOT NULL" in sql


@pytest.mark.parametrize(
    ("metodo", "extra"),
    [("tecnologia_detalle_items", {"limit": 5}), ("tecnologia_detalle_kpis", {})],
)
def test_el_detalle_de_tecnologia_solapa_arrays_sin_explotar_el_csv(metodo, extra):
    """Sin ``unnest`` no hay filas repetidas que deduplicar: ni ``DISTINCT ON``
    ni ``trim(code)``. Los parámetros siguen el orden ámbito → códigos → límite."""
    madrid, codigos = LicitacionesFilters(ccaa="Madrid"), ["SAP", "SALESFORCE"]
    [(sql, params)], _ = _sql_de(lambda r: getattr(r, metodo)(madrid, tech_codes=codigos, **extra))
    assert "unnest" not in sql
    assert "DISTINCT ON" not in sql
    assert "&& ARRAY[%s,%s]::text[]" in sql
    assert params == ["Madrid", *codigos, *extra.values()]


def test_sin_clasificar_se_calcula_como_complemento_de_las_etiquetadas():
    """El total y las etiquetadas van en subconsultas separadas, cada una por
    su índice; las sin clasificar salen de restar, con el ámbito repetido."""
    madrid = LicitacionesFilters(ccaa="Madrid")
    [(sql, params)], resultado = _sql_de(
        lambda r: r.tecnologias_total_y_sin_clasificar(madrid), fila=(10, 3)
    )

    assert resultado == (10, 7)
    assert sql.count("SELECT COUNT(*) FROM licitaciones WHERE") == 2
    assert "tecnologia IS NOT NULL AND trim(tecnologia) != ''" in sql
    assert "FILTER" not in sql
    assert params == ["Madrid", "Madrid"]


# ── Recuento real contra Postgres ──


@pytest.fixture()
def corpus(db) -> AggregateRepository:
    for id_externo, ccaa, tecnologia, estado in (
        ("W-01", "Madrid", "SAP", "PUB"),
        ("W-02", "Madrid", "SAP,SALESFORCE", "EV"),
        ("W-03", "Cataluña", "SALESFORCE", "PUB"),
        ("W-04", "Andalucía", "ORACLE", "ADJ"),
        ("W-05", "Galicia", None, "PUB"),
    ):
        campos = {"ccaa": ccaa, "tecnologia": tecnologia, "estado": estado}
        sembrar_licitacion(id_externo, "Licitación", importe=100_000.0, **campos)
    return AggregateRepository()


@pytest.mark.parametrize(
    ("filtros", "total"),
    [
        # Dos comunidades suman en vez de vaciar.
        ({"ccaa": "Madrid"}, 2),
        ({"ccaa": "Madrid,Cataluña"}, 3),
        # W-02 es ``"SAP,SALESFORCE"``: cuenta tanto para SAP como para Salesforce.
        ({"tecnologia": "SAP"}, 2),
        ({"tecnologia": "SALESFORCE"}, 2),
        ({"tecnologia": "SAP,ORACLE"}, 3),
        ({"tecnologia": "ORACLE"}, 1),
        ({"estado": "PUB"}, 3),
        ({"estado": "PUB,EV"}, 4),
        # Los filtros del ámbito se combinan con AND.
        ({"ccaa": "Madrid,Cataluña", "tecnologia": "SALESFORCE"}, 2),
        ({"ccaa": "Cataluña", "tecnologia": "SAP"}, 0),
    ],
)
def test_el_total_del_ambito(corpus, filtros, total):
    assert int(corpus.overview_kpis(LicitacionesFilters(**filtros))["total"]) == total


def test_sin_clasificar_cuenta_nulos_y_blancos(corpus):
    """El complemento de las etiquetadas deja fuera el NULL y el CSV en blanco."""
    sembrar_licitacion("W-06", "Licitación", ccaa="Galicia", tecnologia="  ")

    contar = corpus.tecnologias_total_y_sin_clasificar
    assert contar(LicitacionesFilters()) == (6, 2)
    assert contar(LicitacionesFilters(ccaa="Galicia")) == (2, 2)
    assert contar(LicitacionesFilters(tecnologia="SAP")) == (2, 0)


def test_el_detalle_cuenta_una_vez_la_licitacion_con_dos_codigos_pedidos(corpus):
    """W-02 es ``"SAP,SALESFORCE"`` y se piden los dos: sale y suma una sola vez.
    W-05, sin tecnología, no casa con ningún código."""
    codigos = ["SAP", "SALESFORCE"]
    filas = corpus.tecnologia_detalle_items(_TODO, tech_codes=codigos, limit=50)
    assert sorted(f["id_externo"] for f in filas) == ["W-01", "W-02", "W-03"]
    kpis = corpus.tecnologia_detalle_kpis(_TODO, tech_codes=codigos)
    assert kpis == (3, 300000.0, 100000.0)
