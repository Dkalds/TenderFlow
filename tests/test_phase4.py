"""Tests para Phase 4: búsqueda semántica SSE y endpoint POST /search/semantic.

El campo ``source`` de la respuesta usa el vocabulario de la API
(``rrf``/``fts``/``like``/``filtros``, :data:`api.routes.search.SEARCH_SOURCES`),
que es el que comparte con la UI del Investigador y con el cliente generado: por
eso aquí se importan las constantes en vez de repetir el literal.

El motor se sustituye en su única entrada
(``services.investigador.busqueda.buscar_por_texto``): lo que estos tests fijan
es el contrato HTTP de la ruta. Que el motor encuentre lo que debe lo prueba,
con el SQL corriendo, ``tests/test_investigador_busqueda_bd.py``.
"""

from __future__ import annotations

import json
import time
from unittest.mock import patch

from api.routes.search import SOURCE_FTS, SOURCE_LIKE

# ─── helpers ─────────────────────────────────────────────────────────────────


def _motor(hits, fuente=SOURCE_FTS):
    """Sustituye el motor de texto por uno que devuelve ``hits`` por ``fuente``."""
    from services.investigador.busqueda import Resultado

    return patch(
        "services.investigador.busqueda.buscar_por_texto",
        return_value=Resultado(list(hits), fuente),
    )


_FAKE_HITS = [
    {
        "id_externo": "LIC-001",
        "titulo": "Consultoría SAP S/4HANA",
        "organo_contratacion": "AEAT",
        "importe": 250000.0,
        "descripcion": "Implantación SAP",
        "url": "https://example.com/lic/001",
        "fecha_publicacion": "2026-01-15",
        "ccaa": "Madrid",
        "estado": "EV",
        "score": 0.92,
        "fecha_limite": None,
        "tecnologia": "SAP",
        "coincide_en": ["anuncio"],
        "terminos_ausentes": [],
        "titulo_tramos": [],
        "extracto": [],
        "pasaje": None,
    },
    {
        "id_externo": "LIC-002",
        "titulo": "Soporte SAP ABAP",
        "organo_contratacion": "SEPE",
        "importe": 85000.0,
        "descripcion": "Mantenimiento correctivo",
        "url": "https://example.com/lic/002",
        "fecha_publicacion": "2026-01-20",
        "ccaa": "Cataluña",
        "estado": "ADJ",
        "score": 0.78,
        "fecha_limite": None,
        "tecnologia": "SAP",
        "coincide_en": ["anuncio"],
        "terminos_ausentes": [],
        "titulo_tramos": [],
        "extracto": [],
        "pasaje": None,
    },
]


# ─── POST /api/v1/search/semantic ────────────────────────────────────────────


class TestSemanticSearchEndpoint:
    """Tests para el endpoint de búsqueda semántica."""

    def test_empty_query_rejected(self, client, auth):
        resp = client.post("/api/v1/search/semantic", json={"q": ""}, headers=auth)
        assert resp.status_code == 422

    def test_query_too_long_rejected(self, client, auth):
        resp = client.post("/api/v1/search/semantic", json={"q": "x" * 501}, headers=auth)
        assert resp.status_code == 422

    def test_top_k_out_of_range_rejected(self, client, auth):
        # El tope es 100: «Mostrar más» del Investigador pide tandas mayores
        # que la primera (`_MAX_TOP_K` de `api/routes/search.py`).
        resp = client.post("/api/v1/search/semantic", json={"q": "SAP", "top_k": 101}, headers=auth)
        assert resp.status_code == 422
        resp = client.post("/api/v1/search/semantic", json={"q": "SAP", "top_k": 0}, headers=auth)
        assert resp.status_code == 422

    def test_alpha_out_of_range_rejected(self, client, auth):
        resp = client.post("/api/v1/search/semantic", json={"q": "SAP", "alpha": 1.5}, headers=auth)
        assert resp.status_code == 422

    def test_returns_200_with_fts(self, client, auth):
        """Cuando el texto devuelve hits, se devuelve respuesta 200 con source ``fts``."""
        with _motor(_FAKE_HITS):
            resp = client.post(
                "/api/v1/search/semantic",
                json={"q": "SAP S/4HANA", "top_k": 5},
                headers=auth,
            )

        assert resp.status_code == 200
        data = resp.json()
        assert data["source"] == SOURCE_FTS
        assert len(data["hits"]) == 2
        assert data["hits"][0]["id_externo"] == "LIC-001"
        assert "score" in data["hits"][0]
        assert data["elapsed_ms"] >= 0

    def test_falls_back_to_like_when_all_empty(self, client, auth):
        """Si el motor tuvo que degradar a subcadena, la respuesta dice ``like``."""
        with _motor([_FAKE_HITS[0]], SOURCE_LIKE):
            resp = client.post(
                "/api/v1/search/semantic",
                json={"q": "SAP"},
                headers=auth,
            )

        assert resp.status_code == 200
        assert resp.json()["source"] == SOURCE_LIKE

    def test_returns_503_on_search_exception(self, client, auth):
        """Si el motor falla, devuelve 503."""
        with patch(
            "services.investigador.busqueda.buscar_por_texto",
            side_effect=RuntimeError("FTS not available"),
        ):
            resp = client.post(
                "/api/v1/search/semantic",
                json={"q": "SAP"},
                headers=auth,
            )
        assert resp.status_code == 503

    def test_response_schema(self, client, auth):
        """Verifica que la respuesta cumple el schema SemanticSearchResponse."""
        with _motor([]):
            resp = client.post(
                "/api/v1/search/semantic",
                json={"q": "consulta vacia"},
                headers=auth,
            )

        assert resp.status_code == 200
        data = resp.json()
        assert set(data.keys()) >= {"q", "top_k", "source", "hits", "elapsed_ms", "interpretacion"}
        assert isinstance(data["hits"], list)

    def test_custom_alpha_passed(self, client, auth):
        """El parametro alpha se acepta sin error 422."""
        with _motor([]):
            resp = client.post(
                "/api/v1/search/semantic",
                json={"q": "SAP", "alpha": 0.5},
                headers=auth,
            )
        assert resp.status_code == 200

    def test_sin_motor_sustituido_una_bd_vacia_responde_200(self, client, auth):
        """El camino entero contra la BD del test, sin nada sembrado: ninguna de
        las consultas del motor revienta con el corpus vacío."""
        resp = client.post(
            "/api/v1/search/semantic",
            json={"q": "mantenimiento SAP abiertas en Madrid de más de 500K"},
            headers=auth,
        )

        assert resp.status_code == 200, resp.text
        data = resp.json()
        assert data["hits"] == []
        assert data["interpretacion"]["ccaa"] == ["Madrid"]
        assert data["interpretacion"]["en_plazo"] is True


# ─── GET /api/v1/licitaciones/stream (SSE) ────────────────────────────────────


class TestSSEStream:
    """Tests para el endpoint SSE /licitaciones/stream."""

    def test_sin_novedades_emite_heartbeat_y_cierra_al_agotar_la_duracion(self, client, auth):
        """Cabeceras y formato del stream entero, con el generador real."""
        with (
            patch("db.cache_signal.get_signal_timestamp", return_value=0.0),
            # forzar cierre inmediato para el test
            patch("api.routes.stream._MAX_DURATION_SECONDS", 0),
        ):
            resp = client.get("/api/v1/licitaciones/stream", headers=auth)

        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers["content-type"]
        # Autenticado: no debe quedar almacenado en cachés compartidas.
        assert resp.headers["cache-control"] == "private, no-store"

        # SSE válido: cada evento es «event: X» seguido de «data: {...}».
        eventos = []
        for bloque in resp.text.strip().split("\n\n"):
            evento, datos = bloque.split("\n")
            eventos.append(
                (evento.removeprefix("event: "), json.loads(datos.removeprefix("data: ")))
            )
        heartbeat, cierre = eventos
        assert heartbeat[0] == "heartbeat"
        assert isinstance(heartbeat[1], dict)
        assert cierre == ("close", {"reason": "max_duration_reached"})

    def test_emits_licitaciones_nuevas_on_signal(self, client, auth):
        """Cuando hay señal de nueva ingesta, emite evento licitaciones_nuevas."""
        fake_items = [
            {
                "id_externo": "LIC-X",
                "titulo": "Test",
                "organo_contratacion": None,
                "importe": None,
                "url": None,
                "fecha_publicacion": None,
                "ccaa": None,
                "estado": None,
            }
        ]

        # Una marca del centinela posterior al checkpoint del cliente (0.0): una
        # sola señal, que el cliente atiende una vez.
        with (
            patch("db.cache_signal.get_signal_timestamp", return_value=time.time()),
            patch("api.routes.stream._fetch_recent", return_value=fake_items),
            # El stream no se corta al emitir: dura hasta este plazo. Con
            # `_POLL_INTERVAL` a 10 ms la señal llega en milisegundos, y 0,4 s
            # deja margen de sobra en una CI cargada.
            patch("api.routes.stream._MAX_DURATION_SECONDS", 0.4),
            patch("api.routes.stream._POLL_INTERVAL", 0.01),
        ):
            resp = client.get("/api/v1/licitaciones/stream", headers=auth)

        body = resp.text
        assert "event: licitaciones_nuevas" in body
        event_data = None
        for line in body.splitlines():
            if line.startswith("data:") and "licitaciones_nuevas" not in line:
                try:
                    parsed = json.loads(line[len("data:") :].strip())
                    if "items" in parsed:
                        event_data = parsed
                        break
                except json.JSONDecodeError:
                    pass
        assert event_data is not None
        assert event_data["total_nuevas"] == 1

    def test_last_event_id_header_accepted(self, client, auth):
        """El header Last-Event-ID debe ser aceptado sin error."""
        ts = str(time.time())
        with (
            patch("db.cache_signal.get_signal_timestamp", return_value=0.0),
            patch("api.routes.stream._MAX_DURATION_SECONDS", 0),
        ):
            resp = client.get(
                "/api/v1/licitaciones/stream",
                headers={**auth, "Last-Event-ID": ts},
            )
        assert resp.status_code == 200
