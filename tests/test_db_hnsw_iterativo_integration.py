"""La búsqueda por significado con filtros devuelve todos los fragmentos del ámbito.

Un índice HNSW entrega ``hnsw.ef_search`` vecinos (40) y el filtro se aplica
después: si los más cercanos son de fuera del ámbito, la lista vectorial llegaba
corta o vacía aunque hubiera fragmentos que cumplían. Producción sirve
``hnsw.iterative_scan = off`` (pgvector 0.8.2) y desde la 1.0 el defecto es otro,
así que aquí se pide ``off`` al abrir la conexión y se comprueba que el
``configure`` del pool lo corrige.
"""

from __future__ import annotations

from typing import Any

import psycopg

from db.connection import _make_pg_configure
from db.search_backend import PgTsBackend
from tests.conftest import _pg_test_url

_DIM = 384
_EN_GALICIA = 3


def _vec(x: float) -> str:
    """Vector en el plano de los dos primeros ejes: cuanto mayor ``x``, más lejos de la consulta."""
    return "[" + ",".join(["1", repr(x), *["0"] * (_DIM - 2)]) + "]"


def _sembrar() -> str:
    """200 fragmentos de Madrid pegados a la consulta y 3 de Galicia detrás. Devuelve el schema."""
    from db.database import connect
    from db.upsert import Licitacion, upsert_licitaciones

    upsert_licitaciones(
        [
            Licitacion(id_externo="MAD", titulo="Limpieza", ccaa="Madrid"),
            Licitacion(id_externo="GAL", titulo="Jardinería", ccaa="Galicia"),
        ]
    )
    with connect() as c:
        for lic, desde, cuantos in (("MAD", 0.0, 200), ("GAL", 1.0, _EN_GALICIA)):
            documento = c.execute(
                "INSERT INTO documentos (licitacion_id, tipo, uri, status, texto) "
                "VALUES (%s, 'technical', %s, 'extracted', 'texto') RETURNING id",
                (lic, f"https://example.com/{lic}.pdf"),
            ).fetchone()[0]
            for i in range(cuantos):
                c.execute(
                    "INSERT INTO documento_chunks (documento_id, chunk_index, texto) "
                    "VALUES (%s, %s, 'fragmento')",
                    (documento, i),
                )
                c.execute(
                    "INSERT INTO documento_vectores "
                    "(documento_id, chunk_index, embedding, embedding_version) "
                    "VALUES (%s, %s, %s::halfvec, 'v-test')",
                    (documento, i, _vec(desde + i / 1000)),
                )
        schema: str = c.execute("SELECT current_schema()").fetchone()[0]
        return schema


def _fragmentos_de_galicia(conn: Any) -> int:
    consulta = [1.0] + [0.0] * (_DIM - 1)
    hits = PgTsBackend().hybrid_search_docs(conn, "sinresultados", consulta, ccaa="Galicia")
    return sum(len(h["chunks"]) for h in hits)


def test_integration_el_ambito_estrecho_no_pierde_fragmentos(tmp_db: Any) -> None:
    schema = _sembrar()
    # Con doscientas filas el planificador ordenaría la tabla entera; en
    # producción (unos 190.000) entra por el índice, que es el caso que falla.
    opciones = (
        f"-c search_path={schema},public -c hnsw.iterative_scan=off "
        "-c enable_seqscan=off -c enable_sort=off -c enable_bitmapscan=off"
    )
    with psycopg.connect(_pg_test_url(), options=opciones, autocommit=True) as conn:
        assert _fragmentos_de_galicia(conn) < _EN_GALICIA, "la consulta no pasó por el índice"

        _make_pg_configure(read_only=True)(conn)

        assert _fragmentos_de_galicia(conn) == _EN_GALICIA
