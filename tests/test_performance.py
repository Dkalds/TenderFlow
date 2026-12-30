"""Tests de volumen: upsert, agregados, feed, búsqueda y clustering sobre miles de filas.

Ninguno mira el reloj: una cota de tiempo mide el runner. Cada test comprueba lo que
decide el rendimiento, que es determinista.

Van marcados ``slow`` porque escriben 10 000 filas: quedan fuera de ``make check`` y de
``make test-unit``, y se corren a mano con ``make test-perf``. En CI **sí** corren:
``Tests (Postgres)`` no filtra por marker.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET
from contextlib import contextmanager
from datetime import UTC, datetime
from typing import Any

import pytest

from db.database import Licitacion, count_licitaciones, upsert_licitaciones

pytestmark = pytest.mark.slow

_CCAA = ("Madrid", "Cataluña", "Andalucía", "Valencia", "P. Vasco")
_ESTADOS = ("PUB", "ADJ", "ANUL", "RES", "EVA")


@pytest.fixture()
def sentencias(monkeypatch) -> list[str]:
    """Las sentencias que ``db.upsert`` envía a la BD: cada una es un viaje."""
    import db.upsert as up

    enviadas: list[str] = []
    conectar_de_verdad = up.connect

    class _Apuntando:
        def __init__(self, conn) -> None:
            self._conn = conn

        def execute(self, sql, *args):
            enviadas.append(sql)
            return self._conn.execute(sql, *args)

        def executemany(self, sql, seq):
            enviadas.append(sql)
            return self._conn.executemany(sql, seq)

    @contextmanager
    def apuntando():
        with conectar_de_verdad() as conn:
            yield _Apuntando(conn)

    monkeypatch.setattr(up, "connect", apuntando)
    return enviadas


def test_upsert_de_10k_filas(tmp_db, sentencias):
    """10 000 licitaciones entran enteras, en unas decenas de viajes a la BD y sin
    duplicarse al repetir. Los viajes son lo que decide cuánto tarda contra una BD
    remota; el umbral es holgado: solo salta si vuelve el patrón fila a fila."""
    db_mod, _ = tmp_db
    ahora = datetime.now(UTC).isoformat()
    lics = [
        Licitacion(
            id_externo=f"PERF-{i:06d}",
            titulo=f"Licitación {i}",
            descripcion=f"Descripción del proyecto {i} con consultoría SAP",
            organo_contratacion=f"Ministerio {i % 20}",
            importe=float(100_000 + i),
            cpv="72000000",
            tipo_contrato="2",
            estado=_ESTADOS[i % 5],
            fecha_publicacion=ahora,
            ccaa=_CCAA[i % 5],
            raw_keywords="SAP",
            fecha_extraccion=ahora,
        )
        for i in range(10_000)
    ]

    assert upsert_licitaciones(lics) == (10_000, 0)
    viajes = len(sentencias)
    assert viajes < 10_000 / 100, f"{viajes} viajes para 10 000 filas"

    assert upsert_licitaciones(lics) == (0, 10_000)
    assert len(sentencias) == 2 * viajes
    assert count_licitaciones() == 10_000

    with db_mod.connect() as c:
        por_ccaa = c.execute(
            "SELECT ccaa, COUNT(*), SUM(importe) FROM licitaciones GROUP BY ccaa"
        ).fetchall()
        por_estado = c.execute(
            "SELECT estado, COUNT(*) FROM licitaciones GROUP BY estado"
        ).fetchall()
        (con_un_cinco,) = c.execute(
            "SELECT COUNT(*) FROM licitaciones WHERE titulo LIKE %s", ["%Licitación 5%"]
        ).fetchone()
    assert {ccaa: (filas, suma) for ccaa, filas, suma in por_ccaa} == {
        ccaa: (2_000, float(sum(100_000 + i for i in range(resto, 10_000, 5))))
        for resto, ccaa in enumerate(_CCAA)
    }
    assert dict(por_estado) == dict.fromkeys(_ESTADOS, 2_000)
    assert con_un_cinco == 1_111


def test_un_feed_de_5_mb_pasa_entero_por_el_parser():
    """Con el límite de seguridad del lector de la ingesta puesto (``huge_tree=False``)
    salen las 1000 licitaciones, en orden y con el texto largo sin recortar."""
    from tests.feeds import parse_feed

    frase = (
        "Descripción extensa del proyecto {i} que incluye consultoría SAP, "
        "migración ABAP, desarrollo Fiori y formación de usuarios finales "
        "para el módulo FI/CO del Ministerio de Pruebas."
    )
    esperadas = [
        (
            f"https://example.com/licitacion/PERF-{i:06d}",
            f"Licitación SAP de prueba número {i} - Implantación S/4HANA",
            " ".join([frase.format(i=i)] * 28),
        )
        for i in range(1000)
    ]
    feed = ET.Element("feed", xmlns="http://www.w3.org/2005/Atom")
    for ident, titulo, resumen in esperadas:
        entry = ET.SubElement(feed, "entry")
        ET.SubElement(entry, "title").text = titulo
        ET.SubElement(entry, "summary").text = resumen
        ET.SubElement(entry, "id").text = ident
        ET.SubElement(entry, "updated").text = "2026-01-01T00:00:00+00:00"
    xml = ET.tostring(feed, encoding="unicode").encode("utf-8")
    assert len(xml) > 5_000_000

    leidas = [(lic.id_externo, lic.titulo, lic.descripcion) for lic, _ in parse_feed(xml)]
    assert leidas == esperadas


def _indices_del_plan(db_mod: Any, sql: str) -> set[str]:
    """Índices que usa el plan de ``sql`` con el recorrido secuencial vetado.

    Vetarlo hace la respuesta determinista: cuando casi todas las filas casan el
    planificador prefiere recorrer la tabla, y lo que se pregunta es si la consulta
    **puede** ir por un índice.
    """
    with db_mod.connect() as c:
        c.execute("SET LOCAL enable_seqscan = off")
        (plan,) = c.execute("EXPLAIN (FORMAT JSON) " + sql).fetchone()

    def _nodos(nodo: dict[str, Any]):
        yield nodo
        for hijo in nodo.get("Plans", []):
            yield from _nodos(hijo)

    return {nodo["Index Name"] for nodo in _nodos(plan[0]["Plan"]) if "Index Name" in nodo}


def test_la_busqueda_encuentra_lo_escrito_y_puede_ir_por_su_indice(tmp_db):
    from db.repositories.licitaciones import LicitacionRepository

    upsert_licitaciones(
        [
            Licitacion(
                id_externo=f"FTS-{i:06d}",
                titulo=(
                    "Implantación SAP HANA módulo "
                    f"{'finanzas' if i % 2 == 0 else 'logística'} licitación {i}"
                ),
                descripcion=f"Consultoría ABAP desarrollo Fiori {i}",
                fecha_extraccion="2026-01-01T00:00:00+00:00",
            )
            for i in range(10_000)
        ]
    )

    def buscar(q: str) -> tuple[int, int]:
        filas, total = LicitacionRepository().search_advanced(
            q=q, limit=20, solo_con_tecnologia=False, usar_fts=True
        )
        return len(filas), total

    assert buscar("SAP HANA") == (20, 10_000)
    assert buscar("finanzas") == (20, 5_000)
    assert buscar("oracle") == (0, 0)
    # Palabras sueltas y en otro orden: solo las encuentra ``search_vector``. Con
    # cero resultados se cae a un LIKE, que con las consultas de arriba da lo mismo.
    assert buscar("finanzas implantación") == (20, 5_000)
    # El mismo predicado que usa `search_advanced` con `usar_fts`.
    assert "idx_licitaciones_search_vector" in _indices_del_plan(
        tmp_db[0],
        "SELECT COUNT(*) FROM licitaciones "
        "WHERE search_vector @@ websearch_to_tsquery('spanish', 'SAP HANA')",
    )


def test_el_fallback_tfidf_no_pasa_de_256_columnas():
    """El tope acota el coste del clustering: la matriz se densifica y sin él tendría una
    columna por término. Este corpus tiene 600 términos y sus bigramas."""
    from services.analytics.clusters import _tfidf_embeddings

    textos = [
        " ".join(f"termino{(i * 7 + j * 13) % 600:03d}" for j in range(12)) for i in range(1_000)
    ]
    assert _tfidf_embeddings(textos).shape == (1_000, 256)
