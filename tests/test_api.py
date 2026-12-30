"""La app real de la API por HTTP: autenticación, errores, límites, salud y listados."""

from __future__ import annotations

import base64
import time
from unittest.mock import MagicMock, patch

import pytest

from api.auth import hash_api_key, revoke_api_key
from api.routes import health
from config import settings
from tests.claves import clave_de_prueba, dueno_de_prueba
from tests.escenarios import sembrar_licitacion

_LISTADO = "/api/v1/licitaciones"
_CURSOR = f"{_LISTADO}/cursor"
_SEARCH = f"{_LISTADO}/search"
_WEBHOOK = {"name": "x", "url": "https://httpbin.org/post", "event_types": ["*"]}


@pytest.fixture()
def corpus(api_db):
    sembrar_licitacion(
        "LIC-001",
        "Sistema SAP ERP para AEAT",
        organo_contratacion="AEAT",
        importe=500000.0,
        estado="PUB",
        fecha_publicacion="2025-01-15",
        ccaa="Madrid",
        tecnologia="SAP",
    )
    sembrar_licitacion(
        "LIC-002",
        "Mantenimiento SAP Barcelona",
        organo_contratacion="Diputació Barcelona",
        importe=120000.0,
        estado="EV",
        fecha_publicacion="2025-02-10",
        ccaa="Cataluña",
        tecnologia="ORACLE",
    )


def _ids(resp) -> list[str]:
    assert resp.status_code == 200, resp.text
    return [i["id_externo"] for i in resp.json()["items"]]


# Autenticación y scopes


@pytest.mark.parametrize(
    ("metodo", "ruta"),
    [("GET", _LISTADO), ("GET", "/api/v1/adjudicaciones"), ("POST", _SEARCH)],
)
def test_sin_clave_es_401(client, metodo, ruta):
    resp = client.request(metodo, ruta, json={} if metodo == "POST" else None)
    assert resp.status_code == 401
    assert "problem+json" in resp.headers["content-type"]
    assert "WWW-Authenticate" in resp.headers


def test_una_clave_falsa_revocada_o_caducada_es_401(client, api_db):
    from db.database import connect

    revocada, caducada = clave_de_prueba("revocada"), clave_de_prueba("caducada")
    for clave in (revocada, caducada):
        assert client.get(_LISTADO, headers={"X-API-Key": clave}).status_code == 200

    revoke_api_key(hash_api_key(revocada))
    with connect() as c:
        c.execute(
            "UPDATE api_keys SET expires_at = %s WHERE key_hash = %s",
            ("2020-01-01T00:00:00+00:00", hash_api_key(caducada)),
        )
    estados = {
        clave: client.get(_LISTADO, headers={"X-API-Key": clave}).status_code
        for clave in ("wrong-key", revocada, caducada)
    }
    assert set(estados.values()) == {401}, estados


def test_una_clave_de_lectura_lee_y_no_crea_webhooks(client):
    lectora = {"X-API-Key": clave_de_prueba("lectora", scopes="licitaciones:read")}
    assert client.get(_LISTADO, headers=lectora).status_code == 200
    assert client.post("/api/v1/webhooks", json=_WEBHOOK, headers=lectora).status_code == 403


@pytest.mark.parametrize(
    "cambio",
    [
        {"url": "http://localhost/steal"},
        {"url": "https://localhost/steal"},
        {"url": "https://127.0.0.1/steal"},
        {"url": "https://192.168.1.1/internal"},
        {"url": "https://169.254.169.254/meta-data"},
        {"url": "ftp://example.com/hook"},
        {"event_types": ["INVALID"]},
    ],
    ids=lambda c: next(iter(c.values())),
)
def test_un_webhook_a_la_red_interna_o_mal_formado_es_422(client, cambio):
    admin = clave_de_prueba("admin", scopes="*", user_id=dueno_de_prueba("admin", admin=True))
    resp = client.post(
        "/api/v1/webhooks", json={**_WEBHOOK, **cambio}, headers={"X-API-Key": admin}
    )
    assert resp.status_code == 422, resp.text


# Límites de entrada


@pytest.mark.parametrize(
    ("metodo", "ruta", "criterio", "rechazado"),
    [
        ("GET", _LISTADO, {"q": "x" * 200}, None),
        ("GET", _LISTADO, {"q": "x" * 201}, ["query", "q"]),
        ("GET", _LISTADO, {"limit": 9999}, ["query", "limit"]),
        ("POST", _SEARCH, {"q": "SAP"}, None),
        ("POST", _SEARCH, {"q": "x" * 201}, ["body", "q"]),
    ],
    ids=["q-200", "q-201", "limit-9999", "search", "search-q-201"],
)
def test_limites_de_los_parametros(client, auth, metodo, ruta, criterio, rechazado):
    """El 422 dice qué parámetro falló (``errors``, la extensión de RFC 7807)."""
    donde = "params" if metodo == "GET" else "json"
    resp = client.request(metodo, ruta, headers=auth, **{donde: criterio})
    assert resp.status_code == (422 if rechazado else 200)
    if rechazado:
        assert [e["loc"] for e in resp.json()["errors"]] == [rechazado]


def test_un_cuerpo_de_mas_de_1_mb_es_413(client, auth):
    cabeceras = {**auth, "Content-Length": str(2 * 1024 * 1024)}
    resp = client.post(_SEARCH, content=b'{"q": "x"}', headers=cabeceras)
    assert resp.status_code == 413
    assert "demasiado grande" in resp.json()["detail"]


@pytest.mark.parametrize(
    ("cursor", "estado", "detalle"),
    [
        (base64.urlsafe_b64encode(b"2025-01-15|LIC-001").decode().rstrip("="), 200, ""),
        (base64.urlsafe_b64encode(b"x" * 1024).decode(), 400, "demasiado largo"),
        ("!!!not-base64!!!", 400, ""),
    ],
    ids=["valido", "largo", "mal-formado"],
)
def test_validacion_del_cursor(client, auth, cursor, estado, detalle):
    resp = client.get(_CURSOR, params={"cursor": cursor}, headers=auth)
    assert resp.status_code == estado
    assert detalle in resp.json().get("detail", "")


# Cabeceras de toda respuesta


def test_cabeceras_de_seguridad_y_correlacion(client):
    cabeceras = client.get("/api/v1/health").headers
    assert cabeceras["X-Content-Type-Options"] == "nosniff"
    assert cabeceras["X-Frame-Options"] == "DENY"
    assert "strict-origin" in cabeceras["Referrer-Policy"]
    assert "geolocation=()" in cabeceras["Permissions-Policy"]
    assert cabeceras["Content-Security-Policy"]
    assert cabeceras["X-Correlation-Id"]

    propia = client.get("/api/v1/health", headers={"X-Correlation-Id": "test-123"})
    assert propia.headers["X-Correlation-Id"] == "test-123"


# Salud: sin autenticación


def test_health_y_liveness(client):
    resp = client.get("/api/v1/health")
    assert resp.status_code == 200
    assert resp.json()["db"] == "ok"
    assert {"status", "timestamp"} <= resp.json().keys()

    vivo = client.get("/api/v1/health/live")
    assert (vivo.status_code, vivo.json()["status"]) == (200, "alive")


@pytest.fixture()
def resto_sano(monkeypatch):
    monkeypatch.setattr(health, "_check_redis", lambda: "unconfigured")
    monkeypatch.setattr(health, "_check_disk", lambda: "ok")


def test_readiness_con_la_bd_en_marcha(client, resto_sano):
    resp = client.get("/api/v1/health/ready")
    assert (resp.status_code, resp.json()["db"]) == (200, "ok")


def test_readiness_con_la_bd_colgada_es_503_sin_esperarla(client, resto_sano, monkeypatch):
    """El probe de la plataforma aguanta menos que los timeouts del pool: si el
    endpoint se cuelga, reinicia el proceso en vez de leer el estado degradado."""
    monkeypatch.setenv("HEALTH_CHECK_TIMEOUT_SECONDS", "0.2")
    monkeypatch.setattr(health, "_check_db", lambda: time.sleep(5) or "ok")
    t0 = time.monotonic()
    resp = client.get("/api/v1/health/ready")
    assert time.monotonic() - t0 < 4
    assert resp.status_code == 503
    assert (resp.json()["db"], resp.json()["status"]) == ("error", "degraded")


def test_el_sondeo_de_upstash_va_por_el_transporte_fijado(monkeypatch):
    monkeypatch.setattr(settings, "REDIS_URL", "rediss://:token@tenant.upstash.io:6379/0")
    monkeypatch.setattr(settings, "REDIS_REST_TOKEN", "")
    respuesta = MagicMock()
    respuesta.iter_content.return_value = iter([b'{"result":"PONG"}'])

    with patch.object(health, "pinned_https_request") as peticion:
        peticion.return_value.__enter__.return_value = respuesta
        assert health._check_redis() == "ok"

    peticion.assert_called_once_with(
        "GET",
        "https://tenant.upstash.io/PING",
        headers={"Authorization": "Bearer token"},
        timeout_seconds=5,
        allowed_hosts=frozenset({"tenant.upstash.io"}),
    )
    respuesta.raise_for_status.assert_called_once()


# Licitaciones, adjudicaciones y filtros


@pytest.mark.parametrize(
    ("filtro", "ids"),
    [
        ({}, ["LIC-002", "LIC-001"]),
        ({"ccaa": "Cataluña"}, ["LIC-002"]),
        ({"q": "AEAT"}, ["LIC-001"]),
        ({"estado": "PUB"}, ["LIC-001"]),
    ],
    ids=str,
)
def test_filtros_del_listado(client, auth, corpus, filtro, ids):
    resp = client.get(_LISTADO, params=filtro, headers=auth)
    assert _ids(resp) == ids
    assert resp.json()["total"] == len(ids)


def test_paginacion_por_offset(client, auth, corpus):
    resp = client.get(_LISTADO, params={"limit": 1, "with_total": False}, headers=auth)
    assert _ids(resp) == ["LIC-002"]
    pagina = resp.json()
    assert (pagina["limit"], pagina["offset"], pagina["total"]) == (1, 0, -1)


@pytest.mark.parametrize(
    ("criterio", "ids"),
    [
        ({"ccaa": ["Madrid", "Cataluña"]}, {"LIC-001", "LIC-002"}),
        ({"importe_min": 200000.0}, {"LIC-001"}),
    ],
    ids=["varias-ccaa", "importe"],
)
def test_busqueda_avanzada(client, auth, corpus, criterio, ids):
    resp = client.post(_SEARCH, json={**criterio, "with_total": True}, headers=auth)
    assert set(_ids(resp)) == ids
    assert resp.json()["total"] == len(ids)


def test_detalle(client, auth, corpus):
    resp = client.get(f"{_LISTADO}/LIC-001", headers=auth)
    assert (resp.status_code, resp.json()["id_externo"]) == (200, "LIC-001")
    assert "private" in resp.headers["Cache-Control"]

    ausente = client.get(f"{_LISTADO}/NO-EXISTE", headers=auth)
    assert (ausente.status_code, ausente.json()["status"]) == (404, 404)
    assert "title" in ausente.json()


def test_el_cursor_recorre_todo_sin_repetir(client, auth, corpus):
    primera = client.get(_CURSOR, params={"limit": 1}, headers=auth)
    assert _ids(primera) == ["LIC-002"]
    assert "Deprecation" not in primera.headers
    assert (primera.json()["limit"], primera.json()["has_more"]) == (1, True)

    siguiente = {"limit": 1, "cursor": primera.json()["next_cursor"]}
    ultima = client.get(_CURSOR, params=siguiente, headers=auth)
    assert _ids(ultima) == ["LIC-001"]
    # La última página no deja un cursor colgando.
    assert (ultima.json()["has_more"], ultima.json()["next_cursor"]) == (False, None)

    vacia = client.get(_CURSOR, params={"tecnologia": "NONEXISTENT"}, headers=auth).json()
    assert (vacia["items"], vacia["next_cursor"], vacia["has_more"]) == ([], None, False)


def test_adjudicaciones_sin_filas(client, auth):
    resp = client.get("/api/v1/adjudicaciones", headers=auth)
    assert _ids(resp) == []
    assert resp.json()["total"] == 0


def test_los_filtros_disponibles_son_listas(client, auth):
    data = client.get("/api/v1/meta/filters", headers=auth).json()
    for clave in ("estado", "ccaa", "tecnologia", "cpv"):
        assert isinstance(data[clave], list), clave
