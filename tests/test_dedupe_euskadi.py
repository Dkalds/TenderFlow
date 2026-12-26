"""Dedupe del RSS de Euskadi contra las agregadas de PLACSP.

El mismo anuncio llega por ``euskadi_rss`` y, días después, por
``placsp_agregadas``, con la misma carpeta del portal vasco en la URL: 682 de 682
agregadas vascas la llevan (producción, 2026-12-01). El par de abajo es real: la
agregada ``…:9173/2026`` de Galdakao, carpeta ``expjaso753117``; la fila del RSS
es la que el conector escribiría para ella.
"""

from __future__ import annotations

from typing import Any

import pytest

_AGREGADA_URL = (
    "https://www.contratacion.euskadi.eus/webkpe00-kpeperfi/es/contenidos/"
    "anuncio_contratacion/expjaso753117/es_doc/index.html"
)


@pytest.fixture()
def db(tmp_db):
    db_mod, _ = tmp_db
    return db_mod


def _insertar_rss(c: Any) -> None:
    c.execute(
        "INSERT INTO licitaciones (id_externo, titulo, url, fecha_publicacion, fuente, "
        " tecnologia, fecha_extraccion) VALUES (%s, %s, %s, %s, %s, %s, %s)",
        (
            "euskadi_rss:expjaso753117",
            "Servicio de mantenimiento de la APP del Ayuntamiento de Galdakao",
            "https://www.euskadi.eus/contenidos/anuncio_contratacion/expjaso753117/es_doc/index.html",
            "2026-12-01",
            "euskadi_rss",
            "DESARROLLO",
            "2026-12-01T12:00:00+00:00",
        ),
    )


def _insertar_agregada(
    c: Any, *, estado: str | None = "RES", importe: float | None = 40000.0
) -> None:
    # Como en producción: sin `tecnologia`; publicable por su `analysis_universe` nulo.
    c.execute(
        "INSERT INTO licitaciones (id_externo, titulo, organo_contratacion, importe, url, "
        " fecha_publicacion, fuente, estado, fecha_extraccion) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (
            "placsp_agregadas:18512_18513_18515:9173/2026",
            "Servicio de mantenimiento de la APP del Ayuntamiento de Galdakao",
            "Ayuntamiento de Galdakao-Alcalde",
            importe,
            _AGREGADA_URL,
            "2026-11-23",
            "placsp_agregadas",
            estado,
            "2026-12-03T12:00:00+00:00",
        ),
    )


def _marcas(c: Any) -> list[tuple[Any, ...]]:
    return [
        tuple(r)
        for r in c.execute(
            "SELECT licitacion_id, canonical_id, status, clave_match FROM licitaciones_duplicados"
        ).fetchall()
    ]


def test_integration_la_agregada_que_llega_despues_se_queda_como_canonica(db) -> None:
    from db.database import connect, connect_read
    from services.dedupe import detect_duplicados_euskadi

    with connect() as c:
        _insertar_rss(c)
    assert detect_duplicados_euskadi().confirmados == 0

    with connect() as c:
        _insertar_agregada(c)
    resultado = detect_duplicados_euskadi()

    assert resultado.confirmados == 1
    with connect_read() as c:
        assert _marcas(c) == [
            (
                "euskadi_rss:expjaso753117",
                "placsp_agregadas:18512_18513_18515:9173/2026",
                "confirmed",
                "carpeta_euskadi:expjaso753117",
            )
        ]
    # Idempotente: la fila ya marcada no vuelve a evaluarse.
    assert detect_duplicados_euskadi().evaluadas == 0


def test_integration_una_agregada_que_no_se_publica_no_tapa_la_fila_del_rss(db) -> None:
    """Sin importe ni descripción la agregada no es publicable: esconder el RSS perdería el contrato."""
    from db.database import connect, connect_read
    from services.dedupe import detect_duplicados_euskadi

    with connect() as c:
        _insertar_rss(c)
        _insertar_agregada(c, importe=None)

    assert detect_duplicados_euskadi().confirmados == 0
    with connect_read() as c:
        assert _marcas(c) == []


def test_integration_un_anuncio_previo_no_tapa_la_fila_del_rss(db) -> None:
    from db.database import connect, connect_read
    from services.dedupe import detect_duplicados_euskadi

    with connect() as c:
        _insertar_rss(c)
        _insertar_agregada(c, estado="PRE")

    assert detect_duplicados_euskadi().confirmados == 0
    with connect_read() as c:
        assert _marcas(c) == []


@pytest.mark.parametrize(
    ("fuente", "corre"),
    [("euskadi_rss", True), ("placsp_agregadas", True), ("pscp", False)],
)
def test_el_cierre_de_la_pasada_lanza_el_dedupe_de_euskadi_solo_en_sus_fuentes(
    monkeypatch: pytest.MonkeyPatch, fuente: str, corre: bool
) -> None:
    from scraper.connectors import base

    llamadas: list[str] = []
    for nombre in (
        "detect_duplicates",
        "detect_republicaciones",
        "detect_duplicados_por_referencia",
        "retirar_marcas_que_tapan",
        "retirar_marcas_reciprocas",
    ):
        monkeypatch.setattr(f"services.dedupe.{nombre}", lambda *a, **kw: None)
    monkeypatch.setattr(
        "services.dedupe.detect_duplicados_euskadi", lambda: llamadas.append(fuente)
    )
    monkeypatch.setattr("services.entity_resolution.resolve_all_unlinked", lambda **kw: None)
    monkeypatch.setattr("services.contract_events.derive_new_events", lambda *a, **kw: None)
    monkeypatch.setattr("db.cache_signal.signal_cache_invalidation", lambda: None)

    base._post_ingestion(fuente)

    assert llamadas == ([fuente] if corre else [])
