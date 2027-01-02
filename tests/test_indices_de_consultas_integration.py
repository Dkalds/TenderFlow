"""Consultas vivas que dependen de un índice concreto: si dejan de casar, no falla nada más."""

from __future__ import annotations

from contextlib import nullcontext
from datetime import date
from unittest.mock import MagicMock

import pytest

from db.database import connect
from tests.planes import plan

pytestmark = pytest.mark.usefixtures("tmp_db")


@pytest.mark.parametrize(
    ("sql", "indice"),
    [
        (
            "SELECT 1 FROM acta_puntuaciones WHERE documento_id = 1",  # cascada al borrar
            "idx_acta_puntuaciones_documento",
        ),
        (
            "SELECT 1 FROM acta_puntuaciones WHERE licitador_normalizado = ANY(ARRAY['acme'])",
            "idx_acta_puntuaciones_licitador",
        ),
    ],
    ids=["por-documento", "por-licitador"],
)
def test_las_puntuaciones_de_un_acta_se_buscan_por_indice(sql: str, indice: str) -> None:
    assert indice in plan(sql)


def test_el_listado_por_cursor_recorre_su_indice_ya_ordenado() -> None:
    # Sin apagarlos, el índice simple de v134 más un incremental sort también sirve.
    obtenido = plan(
        "SELECT id_externo FROM licitaciones "
        "ORDER BY fecha_publicacion_ts DESC, id_externo DESC LIMIT 20",
        sin=("sort", "incremental_sort"),
    )
    assert "idx_lic_cursor_ts" in obtenido


@pytest.mark.parametrize(
    ("filtro", "indice"),
    [
        ({}, "idx_licitaciones_canonicas_fecha_pub"),
        ({"organo_slug": "ayuntamiento-de-x"}, "idx_licitaciones_canonicas_organo"),
    ],
    ids=["todo", "organo"],
)
def test_una_pagina_publica_recorre_su_indice_ya_ordenada(
    monkeypatch: pytest.MonkeyPatch, filtro: dict[str, str], indice: str
) -> None:
    """Sin ``Sort``: el índice da el orden, y ``LIMIT`` corta en la primera página.

    Se explica la consulta que emite ``listar``, no una copia. El corte va por debajo del
    cruce con ``licitaciones``: al revés, cada fila que se salta se lee entera.
    """
    from db.repositories.publico import PublicoRepository

    with connect() as c:
        espia = MagicMock(wraps=c)
        monkeypatch.setattr("db.repositories.publico.connect_read", lambda: nullcontext(espia))
        PublicoRepository().listar(limite=25, desplazamiento=100, **filtro)
    obtenido = plan(*espia.execute.call_args.args, sin=("bitmapscan", "hashjoin", "mergejoin"))
    assert indice in obtenido
    assert "Sort" not in obtenido
    assert obtenido.startswith("Nested Loop")


def test_lo_que_mueve_un_marco_no_lee_la_tabla_de_licitaciones(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Los basados de sus órganos salen de ``idx_lic_basados_organo``, que solo los tiene a ellos."""
    from db.repositories import marcos

    with connect() as c:
        espia = MagicMock(wraps=c)
        monkeypatch.setattr(marcos, "connect_read", lambda: nullcontext(espia))
        marcos.negocio(["SDA-1", "SDA-2"], desde=date(2026, 1, 1), hasta=date(2026, 12, 31))
    obtenido = plan(*espia.execute.call_args.args)
    assert "idx_lic_basados_organo" in obtenido
    assert "Seq Scan on licitaciones " not in obtenido


def test_lo_que_cierra_en_mercado_no_lee_la_tabla_de_licitaciones(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Los sistemas dinámicos que siguen abiertos salen de ``idx_lic_sda``."""
    from db.repositories.aggregates import AggregateRepository, mercado

    with connect() as c:
        espia = MagicMock(wraps=c)
        monkeypatch.setattr(mercado, "connect_read", lambda: nullcontext(espia))
        AggregateRepository().mercado_en_plazo(date(2026, 1, 1), pronto=date(2026, 1, 16))
    obtenido = plan(*espia.execute.call_args.args)
    assert "idx_lic_sda" in obtenido
    assert "Seq Scan on licitaciones " not in obtenido


def test_el_indice_de_la_analitica_es_uno_valido_y_lleva_sus_columnas() -> None:
    """Qué columnas necesitan las consultas lo fija ``tests/test_v144_indices_analitica.py``."""
    from db.alembic.versions.v200_lic_analitica_fuente import COLUMNAS_CUBIERTAS

    with connect() as c:
        [(nombre, valido, definicion)] = c.execute(
            "SELECT c.relname, i.indisvalid, pg_get_indexdef(i.indexrelid) FROM pg_index i "
            "JOIN pg_class c ON c.oid = i.indexrelid "
            # Los tests en paralelo comparten catálogo: solo el schema de este.
            "WHERE c.relname LIKE 'idx_lic_analitica%' "
            "AND c.relnamespace = current_schema()::regnamespace"
        ).fetchall()
    assert (nombre, valido) == ("idx_lic_analitica", True)
    assert definicion.endswith(f"(fecha_publicacion) INCLUDE ({', '.join(COLUMNAS_CUBIERTAS)})")
