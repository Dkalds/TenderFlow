"""Entradas malformadas devuelven 4xx, no 5xx (salieron del fuzzer, ``KNOWN_5XX``).

- ``\\x00`` en una cadena viajaba hasta Postgres, que no lo admite en columnas de
  texto. Lo rechazan para toda la aplicación ``api.cuerpo_sin_nul`` (cuerpo) y
  ``_RejectNulMiddleware`` (query string), no cada endpoint.
- Bytes que no son UTF-8 en el path: el manejador de errores metía
  ``str(request.url)`` en un **header** llamado ``instance``.
"""

from __future__ import annotations

import re

import pytest


@pytest.fixture()
def api_key(api_db):
    """Key de un admin: sin ese rol `PUT /feature-flags` responde 403 antes de validar."""
    from api.auth import create_api_key
    from db.users import create_user, set_admin

    user_id = create_user(email="malformed-input@example.test", password_hash="test-hash")
    set_admin(user_id, True)
    return create_api_key("test-key", scopes="*", user_id=user_id)


@pytest.mark.parametrize(
    ("metodo", "url", "cuerpo", "campo"),
    [
        ("POST", "licitaciones/bulk-get", {"ids": ["EXP-1\x00"]}, ["ids", 0]),
        (
            "PUT",
            "feature-flags",
            {"flags": [{"flag": "a\x00", "enabled": True}]},
            ["flags", 0, "flag"],
        ),
        ("PATCH", "me/account", {"display_name": "Ana\x00"}, ["display_name"]),
        ("POST", "pursuits/1/preguntas", {"texto": "¿Plazo\x00?"}, ["texto"]),
        ("POST", "pursuits/1/preguntas", {"propuesta": "clave\x00"}, ["propuesta"]),
        ("PATCH", "pursuits/1/preguntas/p1", {"texto": "¿Plazo\x00?"}, ["texto"]),
        ("PATCH", "pursuits/1/preguntas/p1", {"respuesta": "Sí\x00"}, ["respuesta"]),
        ("POST", "licitaciones/search", {"q": "sap\x00"}, ["q"]),
        ("POST", "ask", {"question": "¿Qué plazo\x00 hay?"}, ["question"]),
        ("POST", "pursuits", {"licitacion_id": "EXP-1\x00"}, ["licitacion_id"]),
        ("PUT", "watchlist/items/EXP-1/nota", {"nota": "a\x00"}, ["nota"]),
        ("POST", "notifications/read", {"ids": ["1", "a\x00"]}, ["ids", 1]),
    ],
)
def test_nul_en_un_campo_devuelve_422_y_dice_cual(client, auth, metodo, url, cuerpo, campo):
    respuesta = client.request(metodo, f"/api/v1/{url}", json=cuerpo, headers=auth)
    assert respuesta.status_code == 422, respuesta.text
    assert [e["loc"] for e in respuesta.json()["errors"]] == [["body", *campo]]
    # RFC 7807: `instance` identifica la petición y va en el cuerpo, no en un header.
    assert "instance" not in respuesta.headers
    assert respuesta.json()["instance"].endswith(f"/api/v1/{url}")


@pytest.mark.parametrize(
    ("metodo", "url", "peticion"),
    [
        ("POST", "licitaciones/bulk-get", {"json": {"ids": ["EXP-2024-001"]}}),
        # `\u0000` escrito tal cual son seis caracteres corrientes.
        ("POST", "licitaciones/search", {"json": {"q": "\\u0000"}}),
        ("GET", "competitive/bajas", {"params": {"cpv": "7200"}}),
    ],
)
def test_el_filtro_no_rompe_el_camino_feliz(client, auth, metodo, url, peticion):
    respuesta = client.request(metodo, f"/api/v1/{url}", headers=auth, **peticion)
    assert respuesta.status_code == 200, respuesta.text


def test_ninguna_operacion_con_cuerpo_json_acepta_nul(client, auth):
    """También las que se añadan: el filtro no depende de acordarse en cada campo."""
    from api.app import app

    operaciones = [
        (metodo.upper(), ruta)
        for ruta, metodos in app.openapi()["paths"].items()
        for metodo, operacion in metodos.items()
        if "application/json" in operacion.get("requestBody", {}).get("content", {})
    ]
    assert operaciones
    sin_filtro = []
    for metodo, ruta in operaciones:
        respuesta = client.request(
            metodo,
            re.sub(r"\{[^}]+\}", "1", ruta),
            json={"campo": [{"cla\x00ve": 1}]},
            headers=auth,
        )
        errores = respuesta.json().get("errors") if respuesta.status_code == 422 else None
        if [e["type"] for e in errores or []] != ["nul_no_admitido"]:
            sin_filtro.append((metodo, ruta, respuesta.status_code))
    assert sin_filtro == []


@pytest.mark.parametrize(
    ("contenido", "tipo"),
    [
        # `json` detecta la codificación sola: el NUL no llega como `\u0000` en UTF-8.
        ('{"q": "sap\\u0000"}'.encode("utf-16"), "nul_no_admitido"),
        (b'{"q": ', "json_invalid"),
    ],
    ids=["utf16", "no-es-json"],
)
def test_un_cuerpo_crudo_malformado_devuelve_422(client, auth, contenido, tipo):
    respuesta = client.post(
        "/api/v1/licitaciones/search",
        content=contenido,
        headers={**auth, "Content-Type": "application/json"},
    )
    assert respuesta.status_code == 422, respuesta.text
    assert respuesta.json()["errors"][0]["type"] == tipo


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


@pytest.mark.parametrize(
    "path",
    [
        # Bytes crudos tal y como los entrega ASGI (decodificados latin-1).
        "/api/v1/watchlist/items/Ký\xc7\x8dl",
        "/api/v1/licitaciones/h\x97\x04\xceVn\x04/escenarios-precio",
        "/api/v1/watchlist/items/\udcfd",  # surrogate suelto
        "/api/v1/watchlist/items/\ufffd",  # lo que `unquote` hace de un `%ff`
    ],
)
def test_ningun_header_de_respuesta_lleva_bytes_no_ascii(api_db, api_key, path):
    """Se llama a la app ASGI a mano: los clientes HTTP normalizan el path antes de enviarlo."""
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
        assert valor.isascii(), f"header {nombre!r} lleva bytes no-ASCII: {valor!r}"


def test_pasar_un_campo_del_modelo_como_header_es_un_error():
    """Era silencioso: creaba el header y perdía el campo."""
    from api.errors import problem_500, respuesta_problema

    with pytest.raises(TypeError, match="no headers"):
        respuesta_problema(problem_500(), instance="http://x/y")


@pytest.mark.parametrize(
    "url",
    [
        "competitive/bajas?cpv=%00",
        "competitive/bajas?ccaa=%00",
        "analytics/organos?q=%00",
        "licitaciones?q=%00",
    ],
)
def test_nul_en_query_string_no_es_5xx(client, auth, url):
    respuesta = client.get(f"/api/v1/{url}", headers=auth)
    assert respuesta.status_code == 400, respuesta.text
    assert respuesta.headers["content-type"].startswith("application/problem+json")
