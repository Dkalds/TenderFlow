"""Transporte de correo (``observability/mailer.py``) y sus cuatro backends.

Sin red ni SMTP: se parchea el transporte HTTPS fijado (``pinned_https_request``)
y ``smtplib.SMTP``, y se mira lo que cada backend habría enviado.
"""

from __future__ import annotations

import email
import json
import smtplib
import warnings
from collections.abc import Callable, Iterator
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
import requests
from pydantic import SecretStr

from config.settings import Settings
from observability import mailer
from observability.mailer import Mensaje, ResultadoEnvio, enviar, texto_desde_html

_HTML = (
    "<!DOCTYPE html><html><head><style>p{color:red}</style></head><body>"
    "<p>Hola <strong>Ana</strong>:</p>"
    '<p><a href="https://app.example/entrar?x=1">Entrar en Outvey</a></p>'
    "<script>alert(1)</script>"
    "<p>Hasta pronto &amp; gracias.</p></body></html>"
)
_BAJA = "https://app.example/api/v1/watchlist/rules/baja?k=abc&t=kid.sig"


def _a_ana(**campos: Any) -> Mensaje:
    return Mensaje(**{"to": "ana@example.com", "subject": "Hola", "text": "hola", **campos})


@pytest.fixture()
def ajustes(monkeypatch: pytest.MonkeyPatch) -> Callable[..., None]:
    """Sustituye ``config.settings`` por un namespace con los campos del mailer."""

    def _aplicar(backend: str = "smtp", **overrides: object) -> None:
        base: dict[str, object] = {
            "EMAIL_BACKEND": backend,
            "EMAIL_FROM": "",
            "EMAIL_FROM_NAME": "Outvey",
            "EMAIL_REPLY_TO": "",
            "EMAIL_API_KEY": SecretStr(""),
            "ALERT_SMTP_USER": "bot@outvey.example",
            "ALERT_SMTP_PASSWORD": SecretStr("clave-de-app"),
            "ALERT_SMTP_HOST": "smtp.example",
            "ALERT_SMTP_PORT": 587,
        }
        if backend in ("resend", "postmark"):
            base |= {"EMAIL_FROM": "no-reply@outvey.example", "EMAIL_API_KEY": SecretStr("k-esp")}
        monkeypatch.setattr("config.settings", SimpleNamespace(**{**base, **overrides}))

    return _aplicar


@pytest.fixture()
def transporte(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """``pinned_https_request`` sustituido; ``responder`` fija la respuesta del ESP."""
    doble = MagicMock()

    def _responder(status: int, cuerpo: dict[str, object]) -> None:
        respuesta = MagicMock(status_code=status)
        respuesta.iter_content.side_effect = lambda *_a, **_k: iter([json.dumps(cuerpo).encode()])
        respuesta.__enter__.return_value = respuesta
        doble.return_value = respuesta

    doble.responder = _responder
    monkeypatch.setattr(mailer, "pinned_https_request", doble)
    return doble


@pytest.fixture()
def smtp() -> Iterator[MagicMock]:
    """``smtplib.SMTP`` sustituido; ``smtp.servidor`` es la conexión abierta."""
    with patch("smtplib.SMTP") as clase:
        clase.servidor = clase.return_value
        clase.servidor.__enter__.return_value = clase.servidor
        yield clase


def _enviado(smtp: MagicMock) -> tuple[str, list[str], email.message.Message]:
    """Remitente y destinatarios del sobre, y el mensaje."""
    remitente, destinatarios, crudo = smtp.servidor.sendmail.call_args.args
    return remitente, destinatarios, email.message_from_string(crudo)


def test_texto_desde_html_conserva_enlaces_y_separa_bloques() -> None:
    texto = texto_desde_html(_HTML)
    assert "Hola Ana:" in texto
    assert "Entrar en Outvey (https://app.example/entrar?x=1)" in texto
    assert "Hasta pronto & gracias." in texto
    assert texto.count("\n") >= 3
    assert "color:red" not in texto
    assert "alert(1)" not in texto


def test_texto_desde_html_no_repite_el_enlace_si_el_texto_ya_es_la_url() -> None:
    texto = texto_desde_html('<a href="https://x.example/a">https://x.example/a</a>')
    assert texto.strip() == "https://x.example/a"


@pytest.mark.parametrize("campos", [{"to": "  "}, {"text": ""}], ids=["destinatario", "cuerpo"])
def test_sin_destinatario_o_sin_cuerpo_es_invalid(ajustes, smtp, campos) -> None:
    ajustes()
    resultado = enviar(_a_ana(**campos))
    smtp.assert_not_called()
    assert (resultado.ok, resultado.motivo) == (False, "invalid")


# ── Backend SMTP ─────────────────────────────────────────────────────────────


def test_smtp_envia_texto_y_html_con_message_id_y_date(ajustes, smtp) -> None:
    ajustes(EMAIL_REPLY_TO="soporte@outvey.example")
    resultado = enviar(_a_ana(html=_HTML))

    assert resultado.ok and resultado.backend == "smtp"
    smtp.assert_called_once_with("smtp.example", 587, timeout=15)
    smtp.servidor.starttls.assert_called_once()
    smtp.servidor.login.assert_called_once_with("bot@outvey.example", "clave-de-app")

    remitente, destinatarios, msg = _enviado(smtp)
    assert remitente == "bot@outvey.example"  # sin EMAIL_FROM, el remitente es la cuenta
    assert destinatarios == ["ana@example.com"]
    assert msg["From"] == "Outvey <bot@outvey.example>"
    assert msg["To"] == "ana@example.com"
    assert msg["Reply-To"] == "soporte@outvey.example"
    assert msg["Message-ID"].endswith("@outvey.example>")
    assert resultado.provider_id == msg["Message-ID"]
    assert msg["Date"]
    assert msg["List-Unsubscribe"] is None
    assert [p.get_content_type() for p in msg.get_payload()] == ["text/plain", "text/html"]


def test_smtp_deriva_el_texto_si_solo_llega_html(ajustes, smtp) -> None:
    ajustes()
    assert enviar(_a_ana(text="", html=_HTML)).ok
    texto = _enviado(smtp)[2].get_payload()[0]
    assert texto.get_content_type() == "text/plain"
    assert "Entrar en Outvey (https://app.example/entrar?x=1)" in texto.get_payload(
        decode=True
    ).decode("utf-8")


def test_smtp_usa_email_from_como_remitente_y_sobre(ajustes, smtp) -> None:
    ajustes(EMAIL_FROM="no-reply@outvey.example", EMAIL_FROM_NAME="")
    enviar(_a_ana())
    remitente, _, msg = _enviado(smtp)
    assert remitente == msg["From"] == "no-reply@outvey.example"


def test_list_unsubscribe_cuando_hay_url_de_baja(ajustes, smtp) -> None:
    ajustes()
    enviar(_a_ana(unsubscribe_url=_BAJA))
    msg = _enviado(smtp)[2]
    assert msg["List-Unsubscribe"] == f"<{_BAJA}>"
    assert msg["List-Unsubscribe-Post"] == "List-Unsubscribe=One-Click"


def test_smtp_sin_credenciales_no_conecta(ajustes, smtp) -> None:
    ajustes(ALERT_SMTP_USER="", ALERT_SMTP_PASSWORD=SecretStr(""))
    resultado = enviar(_a_ana())
    smtp.assert_not_called()
    assert resultado == ResultadoEnvio(
        ok=False,
        error="faltan ALERT_SMTP_USER, ALERT_SMTP_PASSWORD",
        backend="smtp",
        motivo="not_configured",
    )


def test_smtp_errores_devuelven_resultado_y_no_lanzan(ajustes, smtp) -> None:
    ajustes()
    smtp.servidor.login.side_effect = smtplib.SMTPAuthenticationError(535, b"auth failed")
    rechazo = enviar(_a_ana())
    smtp.side_effect = OSError("connection refused")
    red = enviar(_a_ana())
    assert (rechazo.ok, rechazo.motivo) == (False, "smtp")
    assert "auth failed" in (rechazo.error or "")
    assert (red.ok, red.motivo) == (False, "network")


def test_un_correo_que_no_sale_deja_su_tipo_y_su_motivo_y_nada_mas(
    ajustes, smtp, monkeypatch
) -> None:
    """Ni la dirección ni el asunto: ``ops_events`` lo lee cualquiera que opere."""
    eventos = MagicMock()
    monkeypatch.setattr(mailer, "record_event", eventos)
    ajustes()

    assert enviar(_a_ana(tipo="resumen")).ok
    with monkeypatch.context() as suprimida:
        suprimida.setattr(mailer, "_suprimido", lambda *_a: "rebote")
        assert enviar(_a_ana(tipo="resumen")).motivo == "suppressed"
    # Ni lo que salió ni lo que se decidió no enviar es un fallo.
    eventos.assert_not_called()

    enviar(_a_ana(tipo="aviso", text=""))
    smtp.side_effect = OSError("connection refused")
    enviar(_a_ana(tipo="resumen"))

    assert [(c.args, c.kwargs) for c in eventos.call_args_list] == [
        (("correo_fallido",), {"detail": "aviso:invalid"}),
        (("correo_fallido",), {"detail": "resumen:network"}),
    ]


# ── Backends HTTP (ESP) ──────────────────────────────────────────────────────


def test_resend_construye_la_peticion(ajustes, transporte) -> None:
    ajustes("resend", EMAIL_REPLY_TO="soporte@outvey.example")
    transporte.responder(200, {"id": "49a3999c"})

    resultado = enviar(
        _a_ana(
            html="<p>hola</p>",
            headers={"X-Entity-Ref-ID": "digest-1"},
            tags=["watchlist digest", "daily"],
            unsubscribe_url=_BAJA,
        )
    )

    assert resultado == ResultadoEnvio(ok=True, provider_id="49a3999c", backend="resend")
    transporte.assert_called_once()
    llamada = transporte.call_args
    assert llamada.args == ("POST", "https://api.resend.com/emails")
    assert llamada.kwargs["allowed_hosts"] == frozenset({"api.resend.com"})
    assert llamada.kwargs["timeout_seconds"] == 15.0
    assert llamada.kwargs["headers"]["Authorization"] == "Bearer k-esp"
    assert llamada.kwargs["headers"]["Content-Type"] == "application/json"
    assert json.loads(llamada.kwargs["body"]) == {
        "from": "Outvey <no-reply@outvey.example>",
        "to": ["ana@example.com"],
        "subject": "Hola",
        "text": "hola",
        "html": "<p>hola</p>",
        "headers": {
            "X-Entity-Ref-ID": "digest-1",
            "List-Unsubscribe": f"<{_BAJA}>",
            "List-Unsubscribe-Post": "List-Unsubscribe=One-Click",
        },
        "reply_to": "soporte@outvey.example",
        # Resend solo admite [A-Za-z0-9_-] en las etiquetas.
        "tags": [
            {"name": "category", "value": "watchlist-digest"},
            {"name": "category", "value": "daily"},
        ],
    }


def test_postmark_construye_la_peticion(ajustes, transporte) -> None:
    ajustes("postmark", EMAIL_REPLY_TO="soporte@outvey.example")
    transporte.responder(200, {"MessageID": "b7bc2f4a-e38e", "ErrorCode": 0, "Message": "OK"})
    html = "<p>hola <a href='https://x.example'>x</a></p>"

    resultado = enviar(
        _a_ana(
            text="",
            html=html,
            tags=["watchlist-digest", "daily"],
            reply_to="ana-responde@outvey.example",
            unsubscribe_url=_BAJA,
        )
    )

    assert resultado == ResultadoEnvio(ok=True, provider_id="b7bc2f4a-e38e", backend="postmark")
    transporte.assert_called_once()
    llamada = transporte.call_args
    assert llamada.args == ("POST", "https://api.postmarkapp.com/email")
    assert llamada.kwargs["allowed_hosts"] == frozenset({"api.postmarkapp.com"})
    assert llamada.kwargs["headers"]["X-Postmark-Server-Token"] == "k-esp"
    assert "Authorization" not in llamada.kwargs["headers"]
    cuerpo = json.loads(llamada.kwargs["body"])
    assert cuerpo["From"] == "Outvey <no-reply@outvey.example>"
    assert cuerpo["To"] == "ana@example.com"
    assert cuerpo["Subject"] == "Hola"
    assert cuerpo["HtmlBody"] == html
    assert cuerpo["TextBody"].strip() == "hola x (https://x.example)"  # derivado del HTML
    assert cuerpo["ReplyTo"] == "ana-responde@outvey.example"  # el del mensaje gana al global
    assert cuerpo["Tag"] == "watchlist-digest"  # Postmark admite una sola
    assert cuerpo["Headers"] == [
        {"Name": "List-Unsubscribe", "Value": f"<{_BAJA}>"},
        {"Name": "List-Unsubscribe-Post", "Value": "List-Unsubscribe=One-Click"},
    ]


@pytest.mark.parametrize("backend", ["resend", "postmark"])
def test_esp_sin_clave_ni_remitente_no_llama_al_transporte(ajustes, transporte, backend) -> None:
    ajustes(backend, EMAIL_FROM="", ALERT_SMTP_USER="", EMAIL_API_KEY=SecretStr(""))
    resultado = enviar(_a_ana())
    transporte.assert_not_called()
    assert (resultado.ok, resultado.backend, resultado.motivo) == (False, backend, "not_configured")
    assert resultado.error == "faltan EMAIL_API_KEY, EMAIL_FROM"


@pytest.mark.parametrize(
    ("backend", "status", "cuerpo", "error"),
    [
        ("resend", 422, {"message": "Invalid `from` field"}, "HTTP 422: Invalid `from` field"),
        # Postmark responde 200 con un ErrorCode distinto de cero.
        ("postmark", 200, {"ErrorCode": 300, "Message": "Invalid From"}, "HTTP 200: Invalid From"),
    ],
)
def test_un_rechazo_del_esp_es_provider_con_su_mensaje(
    ajustes, transporte, backend: str, status: int, cuerpo: dict[str, object], error: str
) -> None:
    ajustes(backend)
    transporte.responder(status, cuerpo)
    resultado = enviar(_a_ana())
    assert (resultado.ok, resultado.motivo, resultado.provider_id) == (False, "provider", None)
    assert resultado.error == f"{backend} {error}"


@pytest.mark.parametrize(
    "excepcion",
    [requests.RequestException("Pinned HTTPS request failed"), ValueError("DNS resolution failed")],
)
def test_esp_fallo_de_transporte_es_network_y_no_lanza(ajustes, transporte, excepcion) -> None:
    ajustes("resend")
    transporte.side_effect = excepcion
    resultado = enviar(_a_ana())
    assert (resultado.ok, resultado.motivo) == (False, "network")
    assert str(excepcion) in (resultado.error or "")


def test_la_clave_del_esp_no_llega_al_resultado_ni_al_log(ajustes, transporte) -> None:
    clave = "re_super_secreta_1234"
    ajustes("resend", EMAIL_API_KEY=SecretStr(clave))
    transporte.responder(401, {"message": "API key is invalid"})
    with patch("observability.mailer.log") as log:
        resultado = enviar(_a_ana())
    assert resultado.ok is False
    assert clave not in str(resultado)
    assert clave not in str(log.method_calls)


# ── Backend consola ──────────────────────────────────────────────────────────


def test_console_escribe_al_log_sin_la_direccion_completa(ajustes, smtp) -> None:
    ajustes("console")
    with patch("observability.mailer.log") as log:
        resultado = enviar(_a_ana(unsubscribe_url=_BAJA))
    smtp.assert_not_called()
    assert resultado.ok and resultado.backend == "console"
    assert resultado.provider_id and resultado.provider_id.startswith("<")
    (evento,), campos = log.info.call_args
    assert evento == "mailer_console"
    assert campos["to_dominio"] == "example.com"
    assert campos["subject"] == "Hola"
    assert campos["texto"] == "hola"
    assert campos["headers"]["List-Unsubscribe"] == f"<{_BAJA}>"
    assert "ana@example.com" not in str(campos)


def test_console_no_deja_en_el_log_el_token_del_enlace_de_recuperacion(
    ajustes, monkeypatch
) -> None:
    """``console`` vuelca el cuerpo, y el enlace lleva el token en el fragmento (``#token=``).

    Se comprueba sobre la línea que el backend escribe de verdad, pasada por el
    procesador que la redacta.
    """
    from observability.logging import _redact_secrets
    from services import app_urls
    from services.password_reset import send_password_reset_email

    ajustes("console")
    monkeypatch.setattr(app_urls.settings, "CORS_ALLOWED_ORIGINS", "https://app.example")
    token = "tok_-" + "x" * 38
    with patch("observability.mailer.log") as log:
        assert send_password_reset_email("ana@example.com", token) is True

    (evento,), campos = log.info.call_args
    assert evento == "mailer_console"
    # Premisa: lo que el backend entrega al log sí lleva el enlace entero.
    assert f"https://app.example/restablecer-contrasena#token={token}" in campos["texto"]

    linea = _redact_secrets(None, "info", {"event": evento, **campos})

    assert token not in json.dumps(linea, default=str)
    assert "https://app.example/restablecer-contrasena#token=***REDACTED***" in linea["texto"]
    assert "El enlace caduca en 30 minutos" in linea["texto"]


# ── Settings: obligatoriedad condicional en producción ───────────────────────


def _settings_prod(**kwargs: object) -> Settings:
    """Perfil sin HTTP: de los validadores de producción solo aplica el del correo."""
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return Settings(
            **{"ENV": "prod", **kwargs},
            APP_PROFILE="worker",
            DATABASE_URL="",
            ALERT_EMAIL_TO="",
        )


@pytest.mark.parametrize(
    ("clave", "remitente", "error"),
    [
        ("", "", "EMAIL_API_KEY y EMAIL_FROM"),
        ("k", "", "EMAIL_FROM: obligatorio"),
        ("", "x@outvey.example", "EMAIL_API_KEY: obligatorio"),
    ],
)
@pytest.mark.parametrize("backend", ["resend", "postmark"])
def test_prod_con_esp_exige_clave_y_remitente(backend, clave, remitente, error) -> None:
    with pytest.raises(ValueError, match=error):
        _settings_prod(EMAIL_BACKEND=backend, EMAIL_API_KEY=clave, EMAIL_FROM=remitente)


@pytest.mark.parametrize(
    ("env", "backend", "clave", "remitente"),
    [
        ("prod", "resend", "k", "x@outvey.example"),
        ("prod", "postmark", "k", "x@outvey.example"),
        ("prod", "smtp", "", ""),
        ("dev", "console", "", ""),
        ("dev", "resend", "", ""),
    ],
)
def test_configuraciones_de_correo_que_arrancan(env, backend, clave, remitente) -> None:
    s = _settings_prod(ENV=env, EMAIL_BACKEND=backend, EMAIL_API_KEY=clave, EMAIL_FROM=remitente)
    assert (backend, remitente) == (s.EMAIL_BACKEND, s.EMAIL_FROM)


@pytest.mark.parametrize("entorno", ["prod", "staging"])
def test_prod_no_arranca_con_el_backend_console(entorno) -> None:
    """Con `console` ningún correo sale y su cuerpo va al log."""
    with pytest.raises(ValueError, match="EMAIL_BACKEND=console"):
        _settings_prod(EMAIL_BACKEND="console", ENV=entorno)


def test_email_backend_solo_admite_los_cuatro_valores() -> None:
    with pytest.raises(ValueError, match="EMAIL_BACKEND"):
        Settings(ENV="dev", EMAIL_BACKEND="sendgrid")


# ── Integración con observability/alerts.py y el digest ──────────────────────


def test_enviar_email_transaccional_propaga_la_url_de_baja_y_las_etiquetas() -> None:
    from observability.alerts import enviar_email_transaccional

    campos = {
        "subject": "Digest",
        "html": "<p>t</p>",
        "unsubscribe_url": _BAJA,
        "tags": ["watchlist-digest"],
    }
    resultado = ResultadoEnvio(ok=True, provider_id="id-1", backend="console")
    with patch("observability.mailer.enviar", return_value=resultado) as envio:
        assert enviar_email_transaccional(to_addr="ana@example.com", texto="t", **campos)
    envio.assert_called_once_with(_a_ana(text="t", **campos))


def test_entregar_email_cuenta_el_motivo_del_fallo_del_proveedor() -> None:
    from observability.alerts import _entregar_email

    fallo = ResultadoEnvio(ok=False, error="HTTP 422", backend="resend", motivo="provider")
    with (
        patch("observability.mailer.enviar", return_value=fallo),
        patch("observability.alerts._contar_fallo_entrega") as contador,
        patch("observability.alerts.log") as log,
    ):
        assert (
            _entregar_email(recipient="ops@x.example", subject="s", texto="t", html="<p>t</p>")
            is False
        )
    contador.assert_called_once_with("provider")
    assert log.warning.call_args.args[0] == "alert_email_failed"
    assert log.warning.call_args.kwargs["motivo"] == "provider"


def _digest_diario(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """Envía los digests pendientes (uno) y devuelve con qué se llamó al transporte."""
    from scheduler.watchlist_alerts import send_pending_digests

    monkeypatch.setattr("services.app_urls.frontend_base_url", lambda: "https://app.example")
    with patch("scheduler.watchlist_alerts.enviar_email_transaccional", return_value=True) as envio:
        assert send_pending_digests("daily") == 1
    return envio.call_args.kwargs


def test_un_digest_solo_de_avisos_no_ofrece_pausar_las_reglas(tmp_db, monkeypatch) -> None:
    """La baja del cliente de correo es un POST automático: tiene que apagar el aviso."""
    from db.database import connect

    with connect() as c:
        user_id = c.execute(
            "INSERT INTO users (email, created_at) VALUES ('avisos@example.com', '2024-01-01') "
            "RETURNING id"
        ).fetchone()[0]
        evento = c.execute(
            "INSERT INTO domain_events "
            "(event_type, aggregate_type, aggregate_id, payload_json, created_at) VALUES "
            "('licitacion.cambiada', 'licitacion', 'LIC-AV-1', '{\"subtipo\": \"anulado\"}', "
            "'2024-01-01') "
            "RETURNING id"
        ).fetchone()[0]
        c.execute(
            "INSERT INTO pending_digests (user_key, user_id, recipient_email, entry_id, "
            "licitacion_id, frequency, matched_at) "
            "VALUES ('uk-av', %s, 'avisos@example.com', %s, 'LIC-AV-1', 'daily', '2024-01-01')",
            (user_id, -(evento * 100)),
        )

    digest = _digest_diario(monkeypatch)

    assert digest["unsubscribe_url"].startswith(
        f"https://app.example/api/v1/notifications/baja?u={user_id}&tipo="
    )
    assert "watchlist/rules/baja" not in digest["texto"]


def test_el_digest_sale_con_su_url_de_baja_en_list_unsubscribe(tmp_db, monkeypatch) -> None:
    """La URL del pie del digest es la misma que va en el encabezado RFC 8058."""
    from db.database import connect

    with connect() as c:
        entry_id = c.execute(
            "INSERT INTO watchlist_cpv (user_key, cpv_prefix, email, frequency, created_at) "
            "VALUES ('uk-baja-1', '48', 'dest@example.com', 'daily', '2024-01-01') RETURNING id"
        ).fetchone()[0]
        c.execute(
            "INSERT INTO pending_digests "
            "(user_key, recipient_email, entry_id, licitacion_id, frequency, matched_at) "
            "VALUES ('uk-baja-1', 'dest@example.com', %s, 'LIC-BAJA-01', 'daily', '2024-01-01')",
            (entry_id,),
        )

    digest = _digest_diario(monkeypatch)

    url = digest["unsubscribe_url"]
    assert url.startswith("https://app.example/api/v1/watchlist/rules/baja?k=uk-baja-1&t=")
    assert url in digest["texto"]
    assert digest["tags"] == ["watchlist-digest"]
