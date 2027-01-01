"""``observability.logging``: contexto del evento y redacción de secretos.

``.secrets.baseline`` registra por número de línea los dos secretos de prueba de
``test_redacta…``: si una edición los mueve, falla el hook de detect-secrets.
"""

from __future__ import annotations

import io
import json
import logging

import pytest
from structlog.contextvars import clear_contextvars
from uvicorn.logging import AccessFormatter

from observability.logging import (
    bind_run_context,
    configure_logging,
    get_logger,
    install_access_log_redactor,
    redact_dsn,
    redact_query_credentials,
    redact_text,
)

_REDACTADO = "***REDACTED***"


@pytest.fixture(autouse=True)
def _sin_contexto():
    clear_contextvars()
    yield
    clear_contextvars()


# ── Línea de acceso de uvicorn ──────────────────────────────────────────────


def _linea_de_acceso(ruta_con_query: str) -> str:
    """La línea de ``GET ruta_con_query``, por el logger y el formatter de uvicorn."""
    install_access_log_redactor()
    acceso = logging.getLogger("uvicorn.access")
    salida = io.StringIO()
    handler = logging.StreamHandler(salida)
    handler.setFormatter(AccessFormatter('%(client_addr)s - "%(request_line)s" %(status_code)s'))
    nivel, propaga = acceso.level, acceso.propagate
    acceso.addHandler(handler)
    acceso.setLevel(logging.INFO)
    acceso.propagate = False
    try:
        acceso.info('%s - "%s %s HTTP/%s" %d', "1.2.3.4:5", "GET", ruta_con_query, "1.1", 302)
    finally:
        acceso.removeHandler(handler)
        acceso.setLevel(nivel)
        acceso.propagate = propaga
    return salida.getvalue()


def test_el_callback_de_google_no_deja_code_ni_state_en_el_access_log():
    ruta = "/api/v1/auth/oauth/google/callback"
    linea = _linea_de_acceso(f"{ruta}?state=SECRETO-1&code=4/0AQ-SECRETO&scope=email%20openid")

    assert "SECRETO" not in linea
    assert f"{ruta}?state=[REDACTED]&code=[REDACTED]&scope=email%20openid" in linea


@pytest.mark.parametrize(
    "param", ["token", "code", "state", "id_token", "access_token", "u", "t", "k"]
)
def test_cada_parametro_credencial_se_redacta_en_cualquier_ruta(param):
    """``u``/``t``/``k``: la firma del calendario y de los enlaces de baja no caduca."""
    linea = _linea_de_acceso(f"/api/v1/cualquier/ruta?limit=5&{param}=VALOR-SECRETO")
    assert f"?limit=5&{param}=[REDACTED] " in linea
    assert "VALOR-SECRETO" not in linea


# ── Eventos de structlog ────────────────────────────────────────────────────


@pytest.fixture()
def registra(capsys):
    """Emite un evento con los logs en JSON y devuelve la línea que sale."""

    def _registra(**campos: object) -> dict:
        configure_logging(level="INFO", json_logs=True)
        get_logger("tests.redact").info("evento", **campos)
        return json.loads(capsys.readouterr().err)

    return _registra


def test_redacta_los_campos_de_nombre_sensible(registra):
    campos = {"password": "hunter2", "token": "abc123", "email": "a@example.com"}
    data = registra(**campos, user="alice")
    assert {campo: data[campo] for campo in campos} == dict.fromkeys(campos, _REDACTADO)
    assert data["user"] == "alice"


def test_redacta_correos_y_tokens_incrustados_en_un_texto(registra):
    data = registra(error="delivery to person@example.com failed at https://x.example/cb?token=abc")
    assert "person@example.com" not in data["error"]
    assert data["error"].endswith(f"?token={_REDACTADO}")


def test_un_secreto_de_entorno_demasiado_corto_no_se_redacta(registra, monkeypatch):
    """Con menos de cuatro caracteres saldrían falsos positivos por todas partes."""
    monkeypatch.setenv("DASHBOARD_PASSWORD", "ab")
    assert registra(note="this is ab safe")["note"] == "this is ab safe"


def test_sin_run_id_se_genera_uno():
    run_id = bind_run_context()
    assert len(run_id) == 12


@pytest.mark.parametrize("plantilla", ["{}", "postgresql://db?application_name={}"])
def test_redacta_el_valor_de_una_variable_de_entorno_sensible(registra, monkeypatch, plantilla):
    secret = "super-secret-token-xyz"
    monkeypatch.setenv("API_HMAC_SECRET", secret)
    data = registra(campo=plantilla.format(secret), host="example")
    assert data["campo"] == plantilla.format(_REDACTADO)
    assert data["host"] == "example"


def test_redact_token_en_el_fragmento_de_un_enlace(registra):
    """El enlace de recuperación lleva el token tras ``#``, no en la query."""
    token = "tok_-" + "x" * 38
    enlace = "https://app.example/restablecer-contrasena#token="
    data = registra(
        texto=f"Abre el enlace:\n\n{enlace}{token}\n\nGracias.",
        callback=f"https://app.example/cb#access_token={token}&state=abc",
        url="https://app.example/docs#seccion=2&page=3",
    )
    # Lo que rodea al enlace se conserva, y el JSON no pasa otra vez por las
    # reglas de URL: lo rompería.
    assert data["texto"] == f"Abre el enlace:\n\n{enlace}{_REDACTADO}\n\nGracias."
    assert data["callback"] == f"https://app.example/cb#access_token={_REDACTADO}&state=abc"
    assert data["url"] == "https://app.example/docs#seccion=2&page=3"


@pytest.mark.parametrize("ruta", ["/compartido/", "/api/v1/pursuits/compartido/"])
def test_el_token_del_dossier_compartido_se_redacta_aunque_vaya_en_la_ruta(registra, ruta):
    assert f"{ruta}[REDACTED] " in _linea_de_acceso(f"{ruta}VALOR-SECRETO")
    assert registra(path=f"{ruta}VALOR-SECRETO")["path"] == f"{ruta}{_REDACTADO}"


def test_redacta_la_password_de_un_dsn_que_no_esta_en_el_entorno(registra):
    dsn = "postgresql://u:topsecretpw@h:5432/db"  # pragma: allowlist secret
    assert registra(error=f"fallo en {dsn}")["error"] == "fallo en postgresql://u:***@h:5432/db"


def test_el_evento_lleva_el_contexto_de_la_ejecucion(registra):
    assert bind_run_context(run_id="r1", module="tests") == "r1"
    data = registra(foo="bar")
    assert (data["event"], data["run_id"], data["module"], data["foo"]) == (
        "evento",
        "r1",
        "tests",
        "bar",
    )


# ── Las funciones sueltas ───────────────────────────────────────────────────


@pytest.mark.parametrize(
    "esquema", ["postgresql", "postgresql+psycopg", "postgresql+psycopg2", "postgres+asyncpg"]
)
def test_redact_dsn_solo_quita_la_password(esquema):
    """También en la forma con driver que construye SQLAlchemy."""
    resto = "@db.example:5432/postgres?sslmode=verify-full"
    dsn = f"fallo: {esquema}://app:s3cr3tPass{resto}"  # pragma: allowlist secret
    assert redact_dsn(dsn) == f"fallo: {esquema}://app:***{resto}"


def test_el_redactor_de_texto_libre_tambien_cubre_t_k_u():
    redactado = redact_text("https://x.example/baja?k=CLAVE-SECRETA&t=FIRMA-SECRETA&u=7")
    assert redactado == f"https://x.example/baja?k={_REDACTADO}&t={_REDACTADO}&u={_REDACTADO}"


def test_lo_que_no_es_credencial_queda_como_estaba():
    url = "/api/v1/licitaciones?postal_code=28001&estado=abierta&limit=5"
    assert redact_query_credentials(url) == url
    assert redact_dsn("no hay dsn aquí") == "no hay dsn aquí"


def test_instalar_el_redactor_dos_veces_no_apila_filtros():
    install_access_log_redactor()
    install_access_log_redactor()
    filtros = logging.getLogger("uvicorn.access").filters
    assert [type(f).__name__ for f in filtros].count("AccessLogQueryRedactor") == 1


def test_configurar_dos_veces_no_duplica_el_handler():
    for _ in range(2):
        configure_logging(level="INFO", json_logs=True)
    raiz = logging.getLogger()
    assert (raiz.level, len(raiz.handlers)) == (logging.INFO, 1)


# ── Las trazas que imprime `logging` ────────────────────────────────────────


@pytest.mark.parametrize(
    "logger",
    [
        pytest.param(get_logger("tests.traza"), id="structlog"),
        pytest.param(logging.getLogger("tests.tercero"), id="biblioteca-estandar"),
    ],
)
def test_la_traza_de_log_exception_sale_redactada(capsys, logger):
    """La imprime `logging`: ni la de structlog ni la de una dependencia pasan por
    los procesadores de structlog."""
    configure_logging(level="INFO", json_logs=True)
    correo, token = "ana.titular@empresa.es", "tok_-" + "z" * 38
    try:
        raise RuntimeError(f"no se pudo entregar a {correo}: https://app.example/r#token={token}")
    except RuntimeError:
        logger.exception("entrega_fallida")
    out = capsys.readouterr().err

    assert "entrega_fallida" in out
    assert "Traceback" in out  # si no saliera, el test no probaría nada
    assert "RuntimeError" in out
    assert correo not in out
    assert token not in out
    assert f"#token={_REDACTADO}" in out


# ── El log de un workflow es público ────────────────────────────────────────


def test_en_actions_el_log_no_dice_a_quien_se_escribe_ni_de_que(registra, monkeypatch):
    """El cierre de la pasada manda los correos de producto desde GitHub Actions."""
    dominios = ("to", "to_dominio", "recipient_dominio", "domain", "dominio")
    campos = {**dict.fromkeys(dominios, "cliente.example"), "subject": "Cambios en EXP-1"}
    monkeypatch.delenv("GITHUB_ACTIONS", raising=False)
    fuera = registra(**campos)
    assert {campo: fuera[campo] for campo in campos} == campos

    monkeypatch.setenv("GITHUB_ACTIONS", "true")
    dentro = registra(**campos, nifs=["B12345678"], enviado=True)
    assert {campo: dentro[campo] for campo in (*campos, "nifs")} == dict.fromkeys(
        (*campos, "nifs"), _REDACTADO
    )
    assert dentro["enviado"] is True
