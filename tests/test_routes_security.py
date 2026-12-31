"""``api/routes/security.py`` contra Postgres.

Los reportes del navegador (``csp-report``, ``client-error``) son públicos y sin
autenticación: lo que se fija son sus topes y qué **no** registran. Sin BD,
``tests/test_unit_security_csp_violaciones.py`` y ``tests/test_unit_security_leaked_key.py``.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from db.audit import log_action
from db.database import connect_read
from db.repositories.client_errors import registrar
from tests.claves import clave_de_prueba, dueno_de_prueba

_CSP = "/api/v1/security/csp-report"
_ERROR = "/api/v1/security/client-error"
_ERRORES = "/api/v1/security/client-errors"
_FILTRADA = "/api/v1/security/leaked-key"


@pytest.fixture
def log() -> Iterator[MagicMock]:
    with patch("api.routes.security.log") as mock_log:
        yield mock_log


@pytest.fixture
def sin_cupo() -> Iterator[None]:
    with patch("api.routes.security.get_rate_limiter") as limiter:
        limiter.return_value.check.return_value = False
        yield


def _filas(sql: str) -> list[tuple[Any, ...]]:
    with connect_read() as c:
        return [tuple(f) for f in c.execute(sql).fetchall()]


# ── csp-report ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    "campos",
    [
        (
            "https://evil.example/x.js",
            "script-src",
            "https://app.example/p",
            "https://app.example/m",
        ),
        # Lo que falta viaja como cadena vacía; no es motivo para perder el reporte.
        ("", "", "", ""),
    ],
    ids=["completo", "vacío"],
)
def test_csp_report_guarda_cada_campo_en_su_columna(client, campos: tuple[str, ...]):
    claves = ("blocked-uri", "violated-directive", "document-uri", "source-file")
    reporte = {clave: valor for clave, valor in zip(claves, campos, strict=True) if valor}

    assert client.post(_CSP, json={"csp-report": reporte}).status_code == 204

    ((*guardado, creado),) = _filas(
        "SELECT blocked_uri, violated_directive, document_uri, source_file, created_at "
        "FROM csp_violations"
    )
    assert tuple(guardado) == campos
    assert creado


@pytest.mark.parametrize(
    ("direccion", "guardada"),
    [
        # Tras la ruta viajan la pregunta del Investigador y los enlaces de un solo uso.
        ("/investigador?consulta=SAP+en+SECRETO#x", "/investigador"),
        # El del dossier de comité lleva el token en la propia ruta.
        ("/compartido/SECRETO", "/compartido/***REDACTED***"),
    ],
    ids=["query", "token-en-la-ruta"],
)
def test_csp_report_no_guarda_lo_secreto_de_la_direccion(client, log, direccion, guardada):
    app = "https://app.example"
    reporte = dict.fromkeys(("blocked-uri", "document-uri", "source-file"), f"{app}{direccion}")

    assert client.post(_CSP, json={"csp-report": reporte}).status_code == 204

    fila = _filas("SELECT blocked_uri, document_uri, source_file FROM csp_violations")
    assert [tuple(f) for f in fila] == [(f"{app}{guardada}",) * 3]
    log.warning.assert_called_once()
    assert "SECRETO" not in str(log.warning.call_args)


def test_csp_report_invalido_se_descarta_en_silencio(client):
    assert client.post(_CSP, content=b"not json").status_code == 204
    assert _filas("SELECT 1 FROM csp_violations") == []


def test_csp_report_sin_cupo_se_descarta_en_silencio(client, sin_cupo):
    assert client.post(_CSP, json={"csp-report": {}}).status_code == 204
    assert _filas("SELECT 1 FROM csp_violations") == []


# ── client-error ─────────────────────────────────────────────────────────────


def _registrado(client: Any, log: MagicMock, payload: dict[str, Any]) -> dict[str, Any]:
    """Lo que llega al log al reportar ``payload``, sin credenciales y desde una IP conocida."""
    resp = client.post(
        _ERROR, json={"message": "boom", **payload}, headers={"X-Forwarded-For": "203.0.113.7"}
    )
    assert resp.status_code == 204
    log.warning.assert_called_once()
    assert log.warning.call_args.args == ("client_error",)
    campos: dict[str, Any] = log.warning.call_args.kwargs
    # La IP es dato personal: junto a ``path`` y ``user_agent`` sería un rastro de navegación.
    assert "client_ip" not in campos
    assert "203.0.113.7" not in json.dumps(campos)
    return campos


_VALIDO = {
    "message": "Cannot read properties of undefined",
    "source": "onerror",
    "context": "ConsoleRail.logout",
    "path": "/mercado",
    "stack": "at f (/_next/static/chunks/app.js:1:2)",
    "digest": "1a2b3c4d",
}


@pytest.mark.parametrize(
    ("payload", "campos"),
    [
        pytest.param(_VALIDO, _VALIDO, id="válido"),
        # Texto libre en ``source`` reventaría la cardinalidad del agregador.
        pytest.param({"source": "x" * 200}, {"source": "desconocido"}, id="origen desconocido"),
        pytest.param({"digest": "no es; DROP TABLE"}, {"digest": ""}, id="digest inválido"),
        pytest.param(
            {"path": "/mercado?empresa=Acme+SL&email=persona@example.com#seccion"},
            {"path": "/mercado"},
            id="ruta con query",
        ),
        pytest.param(
            {"path": "/compartido/SECRETO"},
            {"path": "/compartido/***REDACTED***"},
            id="ruta con token",
        ),
        # Una URL absoluta puede traer credenciales en el userinfo: se tira entera.
        pytest.param({"path": "https://u:x@evil.example/x"}, {"path": ""}, id="ruta absoluta"),
        # Por debajo del tope del cuerpo (4096) y por encima de los de campo.
        pytest.param(
            {"message": "m" * 500, "stack": "s" * 2500},
            {"message": "m" * 300, "stack": "s" * 2000},
            id="truncado",
        ),
    ],
)
def test_client_error_sanea_lo_que_registra(
    client, log, payload: dict[str, Any], campos: dict[str, Any]
):
    assert campos.items() <= _registrado(client, log, payload).items()


def test_client_error_ignora_los_campos_no_declarados(client, log):
    """Aunque el frontend mande datos de formulario, no llegan al log."""
    registrado = _registrado(
        client, log, {"email": "persona@example.com", "extra": {"nif": "N1"}, "cookie": "s=abc"}
    )
    assert not {"email", "extra", "cookie"} & registrado.keys()
    assert "persona@example.com" not in json.dumps(registrado)


@pytest.mark.parametrize(
    ("cuerpo", "status"),
    [
        (b"no es json", 204),
        (b'{"message": "   ", "source": "onerror"}', 204),
        (b'{"message": {"anidado": true}}', 204),
        # 4 KiB es el presupuesto; por encima no hay diagnóstico, hay sumidero.
        (json.dumps({"message": "x" * 8000}).encode(), 413),
    ],
    ids=["no json", "mensaje vacío", "tipo incorrecto", "demasiado grande"],
)
def test_client_error_no_registra_lo_que_descarta(client, log, cuerpo: bytes, status: int):
    assert client.post(_ERROR, content=cuerpo).status_code == status
    log.warning.assert_not_called()


def test_client_error_sin_cupo_responde_204_sin_registrar(client, log, sin_cupo):
    """No 429: el navegador reintentaría."""
    assert client.post(_ERROR, json={"message": "boom"}).status_code == 204
    log.warning.assert_not_called()


def test_el_admin_ve_los_errores_agregados_por_huella(client):
    for _ in range(3):
        registrar(mensaje="boom", ruta="/mercado", origen="onerror", build="b1")
    clave = clave_de_prueba("admin", scopes="*", user_id=dueno_de_prueba(admin=True))

    resp = client.get(_ERRORES, headers={"X-API-Key": clave})

    assert resp.status_code == 200, resp.text
    (fila,) = resp.json()["items"]
    assert (fila["mensaje"], fila["ruta"], fila["ocurrencias"]) == ("boom", "/mercado", 3)


def test_el_origen_separa_los_de_la_api_de_los_del_navegador(client):
    registrar(mensaje="boom", ruta="/mercado", origen="onerror", build="b1")
    registrar(mensaje="sin origen", ruta="/radar", origen=None, build=None)
    registrar(mensaje="RuntimeError", ruta="GET /api/v1/x", origen="api", build="a1b2c3d")
    clave = clave_de_prueba("admin", scopes="*", user_id=dueno_de_prueba(admin=True))

    def mensajes(filtro: str) -> set[str]:
        resp = client.get(f"{_ERRORES}{filtro}", headers={"X-API-Key": clave})
        assert resp.status_code == 200, resp.text
        return {fila["mensaje"] for fila in resp.json()["items"]}

    assert mensajes("?origen=api") == {"RuntimeError"}
    assert mensajes("?origen=navegador") == {"boom", "sin origen"}
    assert mensajes("") == {"boom", "sin origen", "RuntimeError"}


def test_un_navegador_no_puede_hacerse_pasar_por_la_api(client):
    client.post(_ERROR, content=json.dumps({"message": "falso", "source": "api", "path": "/x"}))
    assert _filas("SELECT origen FROM client_errors") == [("desconocido",)]


def test_llenar_el_tope_del_navegador_no_deja_fuera_a_la_api(api_db, monkeypatch):
    monkeypatch.setattr("db.repositories.client_errors.MAX_FILAS", 1)
    for mensaje in ("uno", "dos"):
        registrar(mensaje=mensaje, ruta="/x", origen="onerror", build=None)
        registrar(mensaje=mensaje, ruta="/x", origen="api", build=None)

    filas = _filas("SELECT origen, mensaje FROM client_errors ORDER BY origen")
    assert filas == [("api", "uno"), ("onerror", "uno")]


def test_los_errores_agregados_son_solo_para_admin(client, auth):
    assert client.get(_ERRORES, headers=auth).status_code == 403


# ── leaked-key y rastro de auditoría ─────────────────────────────────────────


@pytest.fixture
def firma_valida(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("api.routes.security._verify_github_signature", lambda *_args: None)


def test_una_clave_filtrada_se_revoca(client, firma_valida):
    filtrada = clave_de_prueba("filtrada")
    tokens = [{"token": t, "type": "lic_token", "url": "u"} for t in (filtrada, "lic_otra", "")]

    resp = client.post(_FILTRADA, json=tokens)

    assert resp.status_code == 200
    assert resp.json() == [
        {"token_raw": filtrada, "token_type": "lic_token", "label": "true_positive"},
        {"token_raw": "lic_otra", "token_type": "lic_token", "label": "false_positive"},
    ]
    # El prefijo identifica la clave sin exponerla; el tier por defecto lo pone la tabla.
    assert _filas("SELECT prefix, tier, is_active FROM api_keys") == [(filtrada[:8], "free", 0)]


def test_un_aviso_que_no_es_json_es_400(client, firma_valida):
    assert client.post(_FILTRADA, content=b"not json").status_code == 400


def test_la_cadena_de_auditoria_nace_en_genesis_y_enlaza_cada_fila(tmp_db):
    """Cambiar el origen rompería la verificación de las cadenas ya escritas."""
    log_action("user1", "sess1", "a", "detail A")
    log_action("user1", "sess1", "b", "detail B")

    primera, segunda = _filas("SELECT prev_hash, this_hash FROM audit_log ORDER BY id")
    assert primera[0] == "genesis"
    assert len(primera[1]) == 64
    assert segunda[0] == primera[1]
