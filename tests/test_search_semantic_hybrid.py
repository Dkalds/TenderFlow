"""POST /search/semantic y su fusión RRF contra Postgres con pgvector.

El modelo de embeddings se simula: se prueba la fusión, no la calidad del modelo, y la
suite no puede depender de que el extra ``[ml]`` esté instalado.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any
from unittest.mock import patch

import numpy as np
import pytest
from fastapi.testclient import TestClient

from db.database import connect
from db.feature_flags import FLAG_BUSQUEDA_SEMANTICA, set_flag
from db.search_backend import RRF_K, hybrid_search_docs
from db.upsert import Licitacion, upsert_licitaciones

_RUTA = "/api/v1/search/semantic"


def _vec(pos: int) -> list[float]:
    """Vector unitario en el eje ``pos``: distancia 0 consigo mismo y 1 con cualquier otro."""
    v = [0.0] * 384
    v[pos] = 1.0
    return v


@pytest.fixture()
def search_client(api_db, api_key):
    from api.app import app

    return TestClient(app, raise_server_exceptions=False, headers={"X-API-Key": api_key})


@pytest.fixture()
def embeddings_simulados(monkeypatch):
    """El modelo codifica cualquier consulta al eje 0, y la flag está encendida en su tabla."""
    monkeypatch.setattr("services.embeddings.embeddings_available", lambda: True)
    monkeypatch.setattr("services.embeddings.encode_texts", lambda texts, **kw: np.array([_vec(0)]))
    set_flag(FLAG_BUSQUEDA_SEMANTICA, enabled=True, rollout_pct=100)


def _seed(*filas: tuple[str, str], **campos: Any) -> None:
    """Una licitación por ``(id_externo, titulo)``."""
    upsert_licitaciones([Licitacion(id_externo=i, titulo=t, **campos) for i, t in filas])


def _seed_chunk(licitacion_id: str, embedding: list[float]) -> None:
    """Un documento extraído con un fragmento embebido."""
    with connect() as c:
        (documento_id,) = c.execute(
            "INSERT INTO documentos (licitacion_id, tipo, uri, status, texto) "
            "VALUES (%s, 'technical', %s, 'extracted', 'texto del pliego') RETURNING id",
            (licitacion_id, f"https://example.com/{licitacion_id}.pdf"),
        ).fetchone()
        c.execute(
            "INSERT INTO documento_chunks (documento_id, chunk_index, texto) "
            "VALUES (%s, 0, 'fragmento del pliego')",
            (documento_id,),
        )
        c.execute(
            "INSERT INTO documento_vectores "
            "(documento_id, chunk_index, embedding, embedding_version) "
            "VALUES (%s, 0, %s::halfvec, 'v-test')",
            (documento_id, json.dumps(embedding)),
        )


@pytest.fixture()
def dos_listas(api_db) -> None:
    """L-FTS casa con «sap» por texto y no tiene pliego; L-VEC solo llega por su fragmento."""
    _seed(
        ("L-FTS", "Servicios SAP para la sede"),
        ("L-VEC", "Gestión documental corporativa"),
        ccaa="Madrid",
    )
    _seed_chunk("L-VEC", _vec(0))


def _buscar(client: TestClient, q: str = "sap", **body: Any) -> tuple[str, list[str]]:
    """``source`` e ids de la respuesta."""
    resp = client.post(_RUTA, json={"q": q, **body})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    return data["source"], [h["id_externo"] for h in data["hits"]]


# ── La ruta ──────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("headers", [{}, {"X-API-Key": "wrong"}], ids=["sin clave", "otra clave"])
def test_sin_credencial_valida_es_401(client, headers):
    assert client.post(_RUTA, json={"q": "SAP"}, headers=headers).status_code == 401


@pytest.mark.parametrize("body", [{}, {"q": "SAP", "top_k": 9999}, {"q": "SAP", "alpha": 1.5}])
def test_un_cuerpo_invalido_es_422(search_client, body):
    assert search_client.post(_RUTA, json=body).status_code == 422


def test_si_el_motor_de_texto_falla_es_503(search_client):
    motor = "services.investigador.busqueda.buscar_por_texto"
    with patch(motor, side_effect=RuntimeError("bd caída")):
        assert search_client.post(_RUTA, json={"q": "SAP"}).status_code == 503


def test_los_filtros_se_aplican_en_la_propia_consulta(search_client):
    _seed(("L1", "Soporte SAP sede"), ccaa="Madrid", tecnologia="ERP,SAP")
    _seed(("L2", "Soporte SAP puerto"), ccaa="Cataluña", tecnologia="ORACLE")
    _seed(("L3", "Soporte SAP hospital"), ccaa="Galicia", tecnologia="SAP")

    def ids(**body: Any) -> set[str]:
        return set(_buscar(search_client, "soporte sap", **body)[1])

    assert ids() == {"L1", "L2", "L3"}
    assert ids(ccaa=["Madrid", "Cataluña"]) == {"L1", "L2"}
    assert ids(tecnologia=["ORACLE"]) == {"L2"}
    # El código se busca en el CSV de la fila: «ERP,SAP» también es SAP.
    assert ids(tecnologia=["SAP"]) == {"L1", "L3"}
    # El ámbito acota antes de recortar: los otros dos casan igual de bien.
    assert ids(ccaa=["Galicia"], top_k=1) == {"L3"}
    assert ids(ccaa=["Asturias"]) == set()


@pytest.mark.parametrize("body", [{}, {"alpha": 1.0}])
def test_la_fusion_completa_la_lista_del_texto(
    search_client, dos_listas, embeddings_simulados, body
):
    """Lo que casa por texto va primero sea cual sea ``alpha``."""
    data = search_client.post(_RUTA, json={"q": "sap", **body}).json()

    assert (data["q"], data["source"]) == ("sap", "rrf")
    assert {"top_k", "elapsed_ms"} <= data.keys()
    assert [(h["id_externo"], h["coincide_en"]) for h in data["hits"]] == [
        ("L-FTS", ["anuncio"]),
        ("L-VEC", ["significado"]),
    ]
    scores = [h["score"] for h in data["hits"]]
    assert max(scores) == pytest.approx(1.0)
    assert min(scores) >= 0.0


@pytest.mark.parametrize("motivo", ["alpha cero", "flag apagada", "sin modelo", "sin fragmentos"])
def test_sin_significado_responde_solo_el_texto(
    search_client, dos_listas, embeddings_simulados, monkeypatch, motivo
):
    if motivo == "flag apagada":
        set_flag(FLAG_BUSQUEDA_SEMANTICA, enabled=False, rollout_pct=100)
    elif motivo == "sin modelo":
        monkeypatch.setattr("services.embeddings.embeddings_available", lambda: False)
    elif motivo == "sin fragmentos":
        with connect() as c:
            c.execute("DELETE FROM documento_vectores")
    body = {"alpha": 0.0} if motivo == "alpha cero" else {}

    assert _buscar(search_client, **body) == ("fts", ["L-FTS"])


def test_sin_coincidencias_de_texto_cae_a_subcadena(search_client, dos_listas):
    """«ocumenta» no es un lexema de nada y sí una subcadena de «documental»."""
    assert _buscar(search_client, "ocumenta") == ("like", ["L-VEC"])


def test_el_ambito_acota_tambien_la_fusion(search_client, dos_listas, embeddings_simulados):
    """El fragmento de L-VEC, de fuera de Galicia, no se cuela como parecido."""
    _seed(("L-OTRA", "SAP en Galicia"), ccaa="Galicia")

    assert _buscar(search_client, ccaa=["Galicia"]) == ("fts", ["L-OTRA"])


# ── La consulta de fusión, que también usa el RAG (sin ``alpha``) ────────────


def _fusion(**kwargs: Any) -> list[dict[str, Any]]:
    return hybrid_search_docs("sap", _vec(0), limit=10, **kwargs)


def _ids(**filtros: Any) -> list[str]:
    return [d["id_externo"] for d in _fusion(**filtros)]


@pytest.mark.parametrize("alpha", [None, 0.5])
def test_sin_ponderar_cada_lista_pesa_lo_mismo(dos_listas, alpha):
    docs = _fusion(alpha=alpha)

    assert [d["id_externo"] for d in docs] == ["L-FTS", "L-VEC"]
    # Cada uno es primero en su única lista.
    assert [float(d["rrf_score"]) for d in docs] == [pytest.approx(1.0 / (RRF_K + 1))] * 2
    # Los fragmentos son lo que ``/ask`` cita.
    assert [[c["texto"] for c in d["chunks"]] for d in docs] == [[], ["fragmento del pliego"]]


def test_lo_que_sale_en_las_dos_listas_suma_y_va_primero(api_db):
    """Primero en las dos listas son dos sumandos iguales: no se pueden deduplicar."""
    # El id va el último por orden alfabético, que es como se deshacen los empates.
    _seed(("L-Z-AMBAS", "Servicios SAP"), ("L-VEC", "Gestión documental corporativa"))
    _seed_chunk("L-Z-AMBAS", _vec(0))
    _seed_chunk("L-VEC", _vec(1))

    docs = _fusion()
    assert [d["id_externo"] for d in docs] == ["L-Z-AMBAS", "L-VEC"]
    assert float(docs[0]["rrf_score"]) == pytest.approx(2.0 / (RRF_K + 1))


@pytest.mark.parametrize("alpha", [None, 0.5])
def test_un_empate_no_se_ordena_segun_el_plan(dos_listas, alpha):
    ordenes = []
    for ajuste in ("on", "off"):
        with connect() as conn:
            for opcion in ("enable_seqscan", "enable_sort"):
                conn.execute("SELECT set_config(%s, %s, true)", (opcion, ajuste))
            assert conn.execute("SHOW enable_sort").fetchone()[0] == ajuste
            ordenes.append([d["id_externo"] for d in _fusion(conn=conn, alpha=alpha)])

    assert ordenes == [["L-FTS", "L-VEC"], ["L-FTS", "L-VEC"]]


@pytest.fixture()
def dos_pliegos(api_db) -> None:
    """Dos licitaciones que solo llegan por su pliego; el de ORACLE es el más cercano."""
    _seed(
        ("L-SAP", "Gestión documental corporativa"),
        tecnologia="ERP,SAP",
        ccaa="Madrid",
        fecha_publicacion="2026-03-01",
    )
    _seed(
        ("L-ORACLE", "Digitalización del archivo histórico"),
        tecnologia="ORACLE",
        ccaa="Galicia",
        fecha_publicacion="2025-03-01",
    )
    _seed_chunk("L-ORACLE", _vec(0))
    _seed_chunk("L-SAP", _vec(1))


def test_los_filtros_acotan_el_lado_vectorial(dos_pliegos):
    """Sin ellos, una respuesta filtrada por SAP citaba el pliego de otra tecnología."""
    assert _ids() == ["L-ORACLE", "L-SAP"]

    (doc,) = _fusion(tecnologia=["SAP"])
    assert doc["id_externo"] == "L-SAP"
    assert doc["chunks"], "la licitación del ámbito conserva sus fragmentos"
    assert _ids(ccaa=["Madrid"]) == ["L-SAP"]
    assert _ids(ccaa=["Galicia"]) == ["L-ORACLE"]
    assert set(_ids(ccaa=["Galicia", "Madrid"])) == {"L-SAP", "L-ORACLE"}
    assert _ids(fecha_desde="2026-01-01") == ["L-SAP"]
    assert _ids(fecha_hasta="2025-12-31") == ["L-ORACLE"]


def test_la_lista_de_texto_encuentra_los_expedientes_multi_tecnologia(api_db):
    """Sin fragmentos la fusión es solo el FTS: nada más puede traer la fila."""
    _seed(("L-ERP-SAP", "Servicios SAP para la sede"), tecnologia="ERP,SAP")
    _seed(("L-ORACLE", "Servicios SAP sobre Oracle"), tecnologia="ORACLE")

    assert _ids(tecnologia="SAP") == ["L-ERP-SAP"]


def test_ask_con_los_filtros_del_investigador_no_cita_pliegos_de_fuera(
    search_client, dos_pliegos, embeddings_simulados, monkeypatch
):
    def _respuesta(*_args: object, **_kwargs: object) -> Iterator[str]:
        yield "Respuesta"

    monkeypatch.setattr("llm.client.stream_llm_response", _respuesta)
    resp = search_client.post(
        "/api/v1/ask",
        json={
            # No deja términos que buscar: responde lo más reciente del ámbito,
            # con el arranque de su pliego como fuente citable.
            "question": "¿Qué exige el pliego?",
            "ccaa": ["Madrid"],
            "tecnologia": ["SAP"],
            "fecha_desde": "2026-01-01",
            "fecha_hasta": "2026-12-31",
            "force": True,
        },
    )

    assert resp.status_code == 200, resp.text
    eventos = [
        json.loads(linea.removeprefix("data: "))
        for linea in resp.text.splitlines()
        if linea.startswith("data: {")
    ]
    (fuentes,) = [e["fuentes_documentos"] for e in eventos if "fuentes_documentos" in e]
    assert [f["id_externo"] for f in fuentes] == ["L-SAP"]
