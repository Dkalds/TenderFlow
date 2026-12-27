"""Entradas malformadas devuelven 4xx, no 5xx.

Las tres operaciones que cubre este módulo estaban congeladas en ``KNOWN_5XX``
(``scripts/fuzz_api_contract.py``): bastaba un carácter enviado por cualquier
cliente para provocar un 500.

- ``\\x00`` en una cadena viajaba hasta Postgres, que no lo admite en columnas
  de texto, y su ``DataError`` salía como 500 (``POST /licitaciones/bulk-get``
  y ``PUT /feature-flags``).
- Bytes que no son UTF-8 válido en el path (``%ff``) reventaban al construir la
  respuesta de error (``DELETE /watchlist/items/{id_externo}``).

El saneo del cuerpo es una dependencia de toda la aplicación
(``api.cuerpo_sin_nul``) y no de cada endpoint: es una decisión de diseño, no un
parche por ruta. ``shared.dto.SafeStr`` lo repite en algunos campos del contrato.

Sobre el caso del path: el diagnóstico original ("rompe la decodificación antes
de que la ruta se ejecute") era falso. La ruta corría y respondía 404; lo que
reventaba era el propio manejador de errores, que metía ``str(request.url)`` —con
los bytes crudos del cliente— en un **header** llamado ``instance``. El fuzzer lo
destapó el 2026-08-07: ``.response(instance=...)`` convertía en header cualquier
kwarg, así que el campo nunca llegaba al body y sí a la cabecera.
"""

from __future__ import annotations

import re

import pytest


@pytest.fixture()
def api_key(api_db):
    """Key de un usuario admin: `PUT /feature-flags` exige ese rol.

    Sin él la ruta responde 403 antes de validar el cuerpo, y el test pasaría
    sin llegar a ejercitar el saneo que quiere fijar.
    """
    from api.auth import create_api_key
    from db.users import create_user, set_admin

    user_id = create_user(email="malformed-input@example.test", password_hash="test-hash")
    set_admin(user_id, True)
    return create_api_key("test-key", scopes="*", user_id=user_id)


def _auth(api_key: str) -> dict[str, str]:
    return {"X-API-Key": api_key}


def test_nul_byte_en_bulk_get_devuelve_422(client, api_key):
    response = client.post(
        "/api/v1/licitaciones/bulk-get",
        json={"ids": ["EXP-2024-001\x00"]},
        headers=_auth(api_key),
    )
    assert response.status_code == 422
    assert response.status_code < 500


def test_bulk_get_sigue_aceptando_ids_normales(client, api_key):
    """El validador no puede romper el camino feliz."""
    response = client.post(
        "/api/v1/licitaciones/bulk-get",
        json={"ids": ["EXP-2024-001"]},
        headers=_auth(api_key),
    )
    assert response.status_code == 200


def test_nul_byte_en_feature_flags_devuelve_422(client, api_key):
    response = client.put(
        "/api/v1/feature-flags",
        json={"flags": [{"flag": "mi\x00flag", "enabled": True}]},
        headers=_auth(api_key),
    )
    assert response.status_code == 422
    assert response.status_code < 500


def test_nul_byte_en_el_nombre_de_la_cuenta_devuelve_422(client, api_key):
    """Lo encontró el fuzzer el 2026-12-27."""
    response = client.patch(
        "/api/v1/me/account", json={"display_name": "Ana\x00"}, headers=_auth(api_key)
    )
    assert response.status_code == 422


def test_nul_byte_en_una_pregunta_al_organo_devuelve_422(client, api_key):
    """El contrato se valida antes de buscar la oportunidad: no hace falta crearla."""
    url = "/api/v1/pursuits/1/preguntas"
    for cuerpo in ({"texto": "¿Plazo\x00?"}, {"propuesta": "clave\x00"}):
        assert client.post(url, json=cuerpo, headers=_auth(api_key)).status_code == 422
    for cuerpo in ({"texto": "¿Plazo\x00?"}, {"respuesta": "Sí\x00"}):
        assert client.patch(f"{url}/p1", json=cuerpo, headers=_auth(api_key)).status_code == 422


@pytest.mark.parametrize(
    ("metodo", "url", "cuerpo", "campo"),
    [
        ("POST", "/api/v1/licitaciones/search", {"q": "sap\x00"}, ["body", "q"]),
        ("POST", "/api/v1/ask", {"question": "¿Qué plazo\x00 hay?"}, ["body", "question"]),
        ("POST", "/api/v1/pursuits", {"licitacion_id": "EXP-1\x00"}, ["body", "licitacion_id"]),
        ("PUT", "/api/v1/watchlist/items/EXP-1/nota", {"nota": "a\x00"}, ["body", "nota"]),
        ("POST", "/api/v1/notifications/read", {"ids": ["1", "a\x00"]}, ["body", "ids", 1]),
    ],
)
def test_nul_en_un_campo_corriente_devuelve_422_y_dice_cual(
    client, api_key, metodo, url, cuerpo, campo
):
    """Ninguno de estos campos es ``SafeStr``: respondían 500."""
    respuesta = client.request(metodo, url, json=cuerpo, headers=_auth(api_key))
    assert respuesta.status_code == 422, respuesta.text
    assert [e["loc"] for e in respuesta.json()["errors"]] == [campo]


def _operaciones_con_cuerpo_json() -> list[tuple[str, str]]:
    from api.app import app

    return [
        (metodo.upper(), ruta)
        for ruta, metodos in app.openapi()["paths"].items()
        for metodo, operacion in metodos.items()
        if "application/json" in operacion.get("requestBody", {}).get("content", {})
    ]


def test_ninguna_operacion_con_cuerpo_json_acepta_nul(client, api_key):
    """También las que se añadan: el filtro no depende de acordarse en cada campo."""
    operaciones = _operaciones_con_cuerpo_json()
    assert operaciones
    sin_filtro = []
    for metodo, ruta in operaciones:
        respuesta = client.request(
            metodo,
            re.sub(r"\{[^}]+\}", "1", ruta),
            json={"campo": [{"cla\x00ve": 1}]},
            headers=_auth(api_key),
        )
        errores = respuesta.json().get("errors") if respuesta.status_code == 422 else None
        if [e["type"] for e in errores or []] != ["nul_no_admitido"]:
            sin_filtro.append((metodo, ruta, respuesta.status_code))
    assert sin_filtro == []


def test_nul_en_un_cuerpo_utf16_devuelve_422(client, api_key):
    """``json`` detecta la codificación sola: el NUL no llega como ``\\u0000`` en UTF-8."""
    respuesta = client.post(
        "/api/v1/licitaciones/search",
        content='{"q": "sap\\u0000"}'.encode("utf-16"),
        headers={**_auth(api_key), "Content-Type": "application/json"},
    )
    assert respuesta.status_code == 422, respuesta.text
    assert respuesta.json()["errors"][0]["type"] == "nul_no_admitido"


def test_un_cuerpo_ancho_y_profundo_no_agota_la_memoria():
    """1 MB sin autenticar: copiar la ruta en cada nodo llegaba a gigabytes."""
    import tracemalloc

    from api.cuerpo_sin_nul import _campo_con_nul

    niveles = 500
    cuerpo: list[object] = [0] * 100_000 + ["\x00"]
    for _ in range(niveles):
        cuerpo = [cuerpo]
    tracemalloc.start()
    try:
        ruta = _campo_con_nul(cuerpo)
        _, pico = tracemalloc.get_traced_memory()
    finally:
        tracemalloc.stop()
    assert ruta == (*[0] * niveles, 100_000)
    assert pico < 1_000_000


def test_el_recorrido_sigue_tras_salir_de_una_rama():
    from api.cuerpo_sin_nul import _campo_con_nul

    assert _campo_con_nul({"a": [{"b": 1}, {}], "c": {"d": ["x", "y\x00"]}}) == ("c", "d", 1)
    assert _campo_con_nul({"a": [{"b": "x"}], "c": None}) is None
    assert _campo_con_nul("\x00") == ()


def test_la_secuencia_escapada_como_texto_no_es_un_nul(client, api_key):
    r"""``\u0000`` escrito tal cual son seis caracteres corrientes."""
    respuesta = client.post(
        "/api/v1/licitaciones/search", json={"q": "\\u0000"}, headers=_auth(api_key)
    )
    assert respuesta.status_code == 200, respuesta.text


def test_un_cuerpo_que_no_es_json_sigue_dando_422(client, api_key):
    respuesta = client.post(
        "/api/v1/licitaciones/search",
        content=b'{"q": ',
        headers={**_auth(api_key), "Content-Type": "application/json"},
    )
    assert respuesta.status_code == 422


def test_byte_no_utf8_en_el_path_no_es_5xx(client, api_key):
    """``%ff`` en el path no puede reventar antes de llegar a la ruta."""
    response = client.delete("/api/v1/watchlist/items/%ff", headers=_auth(api_key))
    assert response.status_code < 500


@pytest.mark.parametrize(
    "path",
    [
        # Bytes crudos tal y como los entrega ASGI (decodificados latin-1). El
        # test anterior mandaba `%ff`, que `unquote` sustituye por U+FFFD sin
        # avisar: pasaba en verde sin llegar a reproducir el fallo.
        "/api/v1/watchlist/items/Ký\xc7\x8dl",
        "/api/v1/licitaciones/h\x97\x04\xceVn\x04/escenarios-precio",
        "/api/v1/watchlist/items/\udcfd",  # surrogate suelto
    ],
)
def test_ningun_header_de_respuesta_lleva_bytes_no_ascii(api_db, api_key, path):
    """Un header con bytes crudos del cliente rompe el transporte, no el cliente.

    Se llama a la app ASGI a mano porque los clientes HTTP normalizan el path
    antes de enviarlo y el fallo no se reproduce a través de ellos.
    """
    import anyio

    from api.app import app

    mensajes: list[dict] = []

    async def receive() -> dict:
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message: dict) -> None:
        mensajes.append(message)

    async def run() -> None:
        await app(
            {
                "type": "http",
                "asgi": {"version": "3.0", "spec_version": "2.3"},
                "http_version": "1.1",
                "method": "DELETE",
                "scheme": "http",
                "path": path,
                "raw_path": path.encode("latin-1", "replace"),
                "query_string": b"",
                "root_path": "",
                "headers": [(b"host", b"test"), (b"x-api-key", api_key.encode())],
                "client": ("127.0.0.1", 1234),
                "server": ("test", 80),
            },
            receive,
            send,
        )

    anyio.run(run)

    inicio = next(m for m in mensajes if m["type"] == "http.response.start")
    assert inicio["status"] < 500
    for nombre, valor in inicio["headers"]:
        # `decode()` es utf-8: es lo que hacen los transportes reales al leer
        # la respuesta, y lo que reventaba con estos bytes.
        valor.decode("utf-8")
        assert valor.isascii(), f"header {nombre!r} lleva bytes no-ASCII: {valor!r}"


def test_pasar_un_campo_del_modelo_como_header_es_un_error():
    """`.response(instance=...)` era silencioso: creaba el header y perdía el campo.

    El método pasó a `respuesta_problema()` cuando el modelo bajó a `shared/dto/`;
    la guarda es la misma.
    """
    from api.errors import problem_500, respuesta_problema

    with pytest.raises(TypeError, match="no headers"):
        respuesta_problema(problem_500(), instance="http://x/y")


def test_el_instance_llega_al_body_y_no_a_los_headers(client, api_key):
    """RFC 7807: `instance` identifica la petición y va en el cuerpo."""
    response = client.post(
        "/api/v1/licitaciones/bulk-get",
        json={"ids": ["EXP-2024-001\x00"]},
        headers=_auth(api_key),
    )
    assert response.status_code == 422
    assert "instance" not in response.headers
    assert response.json()["instance"].endswith("/api/v1/licitaciones/bulk-get")


# ── NUL en la query string (fuzzer de contrato, 2026-08) ────────────────────
#
# El saneo del cuerpo ya estaba resuelto arriba (SafeStr). La query string era
# el hueco simétrico: `cpv`/`ccaa` de `/competitive/bajas` llegaban crudos a un
# parámetro SQL y psycopg respondía con `DataError: PostgreSQL text fields
# cannot contain NUL (0x00) bytes`, que salía como 500. Ninguno de los ~100
# `Query(...)` de texto del proyecto estaba saneado, así que el guard es
# transversal (`_RejectNulMiddleware`) y estos tests lo fijan como tal.


@pytest.mark.parametrize(
    "url",
    [
        # El caso exacto que reportó el fuzzer.
        "/api/v1/competitive/bajas?cpv=%00",
        "/api/v1/competitive/bajas?ccaa=%00",
        # Otra familia: prueba que el guard no es un parche de ruta.
        "/api/v1/analytics/organos?q=%00",
        "/api/v1/licitaciones?q=%00",
    ],
)
def test_nul_en_query_string_no_es_5xx(client, api_key, url):
    response = client.get(url, headers=_auth(api_key))
    assert response.status_code == 400, response.text
    assert response.headers["content-type"].startswith("application/problem+json")


def test_nul_literal_en_un_parametro_no_es_5xx(client, api_key):
    """Igual que el anterior pero con el byte crudo, no percent-encoded."""
    response = client.get(
        "/api/v1/competitive/bajas", params={"cpv": "\x00"}, headers=_auth(api_key)
    )
    assert response.status_code < 500


def test_la_misma_query_sin_nul_sigue_funcionando(client, api_key):
    """El guard no puede romper el camino feliz que protege."""
    response = client.get(
        "/api/v1/competitive/bajas", params={"cpv": "7200"}, headers=_auth(api_key)
    )
    assert response.status_code == 200


def test_el_guard_de_nul_esta_montado_en_la_app():
    """Estructural: si alguien lo desmonta, el 500 vuelve en silencio."""
    from api.app import _RejectNulMiddleware, app

    assert any(m.cls is _RejectNulMiddleware for m in app.user_middleware)
