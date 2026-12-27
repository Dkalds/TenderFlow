"""Rebotes y quejas contra Postgres: suprimir, pausar, no enviar y volver.

La base es de verdad (fixtures ``api_db``/``client``); lo único sustituido es el
transporte: ``smtplib.SMTP`` y, en la ruta, el secreto del webhook.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import smtplib
import time
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from pydantic import SecretStr

from db.email_supresion import (
    esta_suprimida,
    levantar,
    motivo_de_supresion,
    recuento_de_eventos,
    registrar_incidencia,
)
from observability.mailer import Mensaje, enviar

_RESEND = "/api/v1/webhooks/email/resend"
_CLAVE = b"clave-de-prueba-del-webhook"


def _usuario(email: str) -> int:
    from db.users import create_user

    return create_user(email=email, password_hash="x")


def _regla(user_id: int, email: str | None = None) -> int:
    from db.repositories.watchlist_rules import set_rule_email
    from services.watchlist_rules import WatchlistRule, create_rule

    regla_id = create_rule(user_id, WatchlistRule(nombre="SAP", tecnologia="SAP"))
    if email:
        set_rule_email(user_id, regla_id, email)
    return regla_id


def _activa(regla_id: int) -> bool:
    return bool(_uno("SELECT active FROM watchlist_rules WHERE id = %s", regla_id))


def _uno(sql: str, *params: object) -> Any:
    from db.database import connect_read

    with connect_read() as c:
        fila = c.execute(sql, params).fetchone()
    return None if fila is None else fila[0]


def _auditoria(accion: str) -> list[tuple[str, str]]:
    from db.database import connect_read

    with connect_read() as c:
        return [
            (str(f[0]), str(f[1]))
            for f in c.execute(
                "SELECT user_key, detail FROM audit_log WHERE action = %s ORDER BY id", (accion,)
            ).fetchall()
        ]


# ── La lista ────────────────────────────────────────────────────────────────


def test_un_rebote_suprime_pausa_y_audita_sin_guardar_la_direccion(api_db):
    ana, eva = _usuario("Ana@cliente.example"), _usuario("eva@cliente.example")
    propia, ajena = _regla(ana, "ana@cliente.example"), _regla(eva, "eva@cliente.example")
    # Sin destino fijado, la regla escribe al correo de la cuenta.
    sin_destino = _regla(ana)

    assert registrar_incidencia(
        proveedor="resend", tipo="rebote", emails=["ANA@cliente.example "], evento_id="msg_1"
    )

    assert motivo_de_supresion("ana@cliente.example") == "rebote"
    assert not _activa(propia) and not _activa(sin_destino)
    assert _activa(ajena) and not esta_suprimida("eva@cliente.example")
    [(actor, detalle)] = _auditoria("email.suppressed")
    assert actor == "auto:correo_resend"
    assert f"resource=user:{ana}" in detalle and '"reglas_pausadas": 2' in detalle
    guardado = str(_uno("SELECT s::text FROM email_supresiones s")) + detalle
    assert "cliente.example" not in guardado.lower()


def test_el_mismo_evento_dos_veces_se_aplica_una(api_db):
    regla = _regla(_usuario("ana@cliente.example"), "ana@cliente.example")
    evento = {"proveedor": "resend", "emails": ["ana@cliente.example"], "evento_id": "msg_1"}
    assert registrar_incidencia(tipo="queja", **evento)
    levantar("ana@cliente.example")
    from db.database import connect

    with connect() as c:
        c.execute("UPDATE watchlist_rules SET active = 1")

    assert registrar_incidencia(tipo="queja", **evento) is False

    assert not esta_suprimida("ana@cliente.example")
    assert _activa(regla)
    assert recuento_de_eventos(24) == {"queja": 1}


def test_un_rebote_blando_solo_se_cuenta(api_db):
    regla = _regla(_usuario("ana@cliente.example"), "ana@cliente.example")

    registrar_incidencia(
        proveedor="resend", tipo="rebote_blando", emails=["ana@cliente.example"], evento_id="m"
    )

    assert _activa(regla) and not esta_suprimida("ana@cliente.example")
    assert recuento_de_eventos(24) == {"rebote_blando": 1}


def test_una_queja_no_rebaja_un_rebote_y_un_rebote_si_sube_una_queja(api_db):
    for tipo, esperado in (("queja", "queja"), ("rebote", "rebote"), ("queja", "rebote")):
        registrar_incidencia(proveedor="smtp", tipo=tipo, emails=["ana@cliente.example"])
        assert motivo_de_supresion("ana@cliente.example") == esperado


# ── El mailer ───────────────────────────────────────────────────────────────


@pytest.fixture()
def smtp(monkeypatch):
    """Backend SMTP configurado, con el servidor sustituido."""
    monkeypatch.setattr(
        "config.settings",
        SimpleNamespace(
            EMAIL_BACKEND="smtp",
            EMAIL_FROM="",
            EMAIL_FROM_NAME="TenderFlow",
            EMAIL_REPLY_TO="",
            EMAIL_API_KEY=SecretStr(""),
            ALERT_SMTP_USER="bot@tenderflow.example",
            ALERT_SMTP_PASSWORD=SecretStr("clave-de-app"),
            ALERT_SMTP_HOST="smtp.example",
            ALERT_SMTP_PORT=587,
        ),
    )
    servidor = MagicMock()
    servidor.__enter__ = lambda s: s
    servidor.__exit__ = MagicMock(return_value=False)
    with patch("smtplib.SMTP", return_value=servidor):
        yield servidor


def _correo(**extra: Any) -> Mensaje:
    return Mensaje(to="ana@cliente.example", subject="Hola", html="<p>Hola</p>", **extra)


@pytest.mark.parametrize(
    ("motivo", "respeto", "sale"),
    [
        ("rebote", "todo", False),
        ("queja", "todo", False),
        ("rebote", "rebote", False),
        ("queja", "rebote", True),
        ("rebote", "nada", True),
    ],
)
def test_el_mailer_consulta_la_lista_antes_de_enviar(api_db, smtp, motivo, respeto, sale):
    registrar_incidencia(proveedor="resend", tipo=motivo, emails=["ana@cliente.example"])

    resultado = enviar(_correo(supresion=respeto))

    assert resultado.ok is sale
    assert smtp.sendmail.called is sale
    if not sale:
        assert resultado.motivo == "suppressed"


def test_el_rechazo_en_firme_del_smtp_suprime_la_direccion(api_db, smtp):
    regla = _regla(_usuario("ana@cliente.example"), "ana@cliente.example")
    smtp.sendmail.side_effect = smtplib.SMTPRecipientsRefused(
        {"ana@cliente.example": (550, b"5.1.1 The email account does not exist")}
    )

    assert enviar(_correo()).motivo == "recipient_rejected"

    assert motivo_de_supresion("ana@cliente.example") == "rebote"
    assert not _activa(regla)
    smtp.sendmail.side_effect = None
    smtp.sendmail.reset_mock()
    assert enviar(_correo()).motivo == "suppressed"
    assert not smtp.sendmail.called


@pytest.mark.parametrize(
    "error",
    [
        smtplib.SMTPRecipientsRefused({"ana@cliente.example": (450, b"4.2.1 try later")}),
        smtplib.SMTPRecipientsRefused({"ana@cliente.example": (550, b"5.7.1 blocked by policy")}),
        smtplib.SMTPDataError(550, b"5.4.5 Daily user sending limit exceeded"),
        smtplib.SMTPAuthenticationError(535, b"5.7.8 bad credentials"),
    ],
)
def test_un_fallo_que_no_es_de_la_direccion_no_la_suprime(api_db, smtp, error):
    smtp.sendmail.side_effect = error
    assert enviar(_correo()).ok is False
    assert not esta_suprimida("ana@cliente.example")


def test_un_envio_aceptado_cuenta_en_la_tasa(api_db, smtp):
    assert enviar(_correo()).ok
    assert recuento_de_eventos(24) == {"enviado": 1}


# ── La alerta de tasa ───────────────────────────────────────────────────────


def _medir() -> tuple[list[str], dict[str, object], bool]:
    from scheduler.healthcheck import _incorporar_rebotes_de_correo

    checks: list[dict[str, object]] = []
    warnings: list[str] = []
    info: dict[str, object] = {}
    _incorporar_rebotes_de_correo(checks, warnings, info)
    return warnings, info, bool(checks[0]["ok"])


def test_la_tasa_de_rebote_avisa_a_partir_de_tres_y_del_dos_por_ciento(api_db):
    from db.email_supresion import registrar_envio

    for n in range(2):
        registrar_incidencia(proveedor="resend", tipo="rebote", emails=[f"{n}@x.example"])
    registrar_envio("resend")
    assert _medir() == ([], {}, True)  # dos no dicen nada, aunque sea el 200 %

    registrar_incidencia(proveedor="resend", tipo="queja", emails=["3@x.example"])
    warnings, info, ok = _medir()
    assert (warnings, ok) == (["correo_rebotes_altos"], False)
    assert info["correo_rebotes"] == "2 rebotes y 1 quejas sobre 1 envíos en 24 h"

    from db.database import connect

    with connect() as c:
        c.execute(
            "INSERT INTO email_eventos (proveedor, tipo) "
            "SELECT 'resend', 'enviado' FROM generate_series(1, 200)"
        )
    assert _medir() == ([], {}, True)  # 3 de 201


# ── La ruta ─────────────────────────────────────────────────────────────────


@pytest.fixture()
def secreto(monkeypatch):
    from config.settings import settings

    valor = "whsec_" + base64.b64encode(_CLAVE).decode()
    monkeypatch.setattr(settings, "EMAIL_WEBHOOK_SECRET", SecretStr(valor))


def _entrega(client: Any, cuerpo: bytes, *, evento: str = "msg_1", firma: str | None = None) -> Any:
    fecha = str(int(time.time()))
    calculada = base64.b64encode(
        hmac.new(_CLAVE, f"{evento}.{fecha}.".encode() + cuerpo, hashlib.sha256).digest()
    ).decode()
    return client.post(
        _RESEND,
        content=cuerpo,
        headers={
            "svix-id": evento,
            "svix-timestamp": fecha,
            "svix-signature": firma or f"v1,{calculada}",
            "content-type": "application/json",
        },
    )


_QUEJA = json.dumps(
    {"type": "email.complained", "data": {"to": ["ana@cliente.example"]}}, indent=1
).encode()


def test_la_ruta_procesa_una_queja_firmada_y_responde_igual_a_la_repetida(client, secreto):
    client.headers.pop("X-API-Key", None)

    primera, repetida = _entrega(client, _QUEJA), _entrega(client, _QUEJA)

    assert primera.status_code == repetida.status_code == 200, primera.text
    assert motivo_de_supresion("ana@cliente.example") == "queja"
    assert recuento_de_eventos(24) == {"queja": 1}


def test_un_envio_omitido_por_resend_no_convierte_la_queja_en_rebote(client, secreto):
    """Resend omite también por queja: el reset pedido después no puede cerrar el reset."""
    omitido = json.dumps(
        {"type": "email.suppressed", "data": {"to": ["ana@cliente.example"]}}
    ).encode()
    _entrega(client, _QUEJA)

    assert _entrega(client, omitido, evento="msg_2").status_code == 200

    assert motivo_de_supresion("ana@cliente.example") == "queja"
    assert levantar("ana@cliente.example", motivo="queja")
    # A quien no estaba en la lista sí lo apunta.
    assert _entrega(client, omitido, evento="msg_3").status_code == 200
    assert motivo_de_supresion("ana@cliente.example") == "rebote"


def test_la_ruta_no_procesa_nada_sin_firma_buena(client, secreto):
    assert _entrega(client, _QUEJA, firma="v1,AAAA").status_code == 401
    assert client.post(_RESEND, content=_QUEJA).status_code == 401
    assert _entrega(client, b"no es json").status_code == 400
    assert _entrega(client, b'{"type": "email.opened"}').status_code == 200
    assert recuento_de_eventos(24) == {}


def test_sin_secreto_o_con_el_del_otro_proveedor_la_ruta_no_existe(client, secreto):
    assert client.post("/api/v1/webhooks/email/postmark", content=_QUEJA).status_code == 404
    from config.settings import settings

    with patch.object(settings, "EMAIL_WEBHOOK_SECRET", SecretStr("")):
        assert _entrega(client, _QUEJA).status_code == 404
    assert recuento_de_eventos(24) == {}


def test_si_la_base_falla_el_proveedor_puede_reintentar(client, secreto):
    """Un 2xx con la supresión sin escribir la perdería para siempre."""
    from fastapi.testclient import TestClient

    from api.app import app

    with (
        patch("api.routes.webhooks_correo.registrar_incidencia", side_effect=RuntimeError("bd")),
        TestClient(app, raise_server_exceptions=False) as cliente,
    ):
        assert _entrega(cliente, _QUEJA).status_code >= 500


# ── Las salidas ─────────────────────────────────────────────────────────────


def test_volver_a_activar_una_alerta_retira_la_queja_pero_no_el_rebote(client):
    from tests.escenarios import abrir_sesion

    ana = abrir_sesion("ana@cliente.example", client)
    regla = {"nombre": "SAP", "tecnologia": "SAP", "frequency": "daily"}
    creada = ana.post("/watchlist/rules", json=regla)
    assert creada.status_code in (200, 201), creada.text
    ruta = f"/watchlist/rules/{creada.json()['id']}"

    registrar_incidencia(proveedor="resend", tipo="queja", emails=[ana.email])
    assert ana.put(ruta, json={**regla, "active": False}).status_code == 200
    assert esta_suprimida(ana.email), "editarla en pausa no es volver a pedir el correo"
    assert ana.put(ruta, json={**regla, "active": True}).status_code == 200
    assert not esta_suprimida(ana.email)

    registrar_incidencia(proveedor="resend", tipo="rebote", emails=[ana.email])
    assert ana.put(ruta, json={**regla, "active": True}).status_code == 200
    assert motivo_de_supresion(ana.email) == "rebote"


def test_un_administrador_ve_el_correo_suspendido_y_lo_restablece(client):
    from db.users import set_admin
    from tests.escenarios import abrir_sesion

    admin = abrir_sesion("operadora@tenderflow.example", client)
    set_admin(admin.user_id, True)
    ana = _usuario("Ana@cliente.example")
    registrar_incidencia(proveedor="resend", tipo="rebote", emails=["ana@cliente.example"])

    def _suspendidos() -> dict[int, str | None]:
        return {u["id"]: u["correo_suspendido"] for u in admin.get("/admin/users").json()}

    assert _suspendidos() == {admin.user_id: None, ana: "rebote"}

    ruta = f"/admin/users/{ana}/deactivate"
    hecho = admin.post(ruta, json={"action": "restore_email"})
    assert hecho.status_code == 200, hecho.text
    assert _suspendidos()[ana] is None
    [(actor, detalle)] = _auditoria("email.suppression_lifted")
    assert actor == str(admin.user_id) and f"resource=user:{ana}" in detalle

    assert admin.post(ruta, json={"action": "restore_email"}).status_code == 409


def test_verificar_de_nuevo_el_correo_levanta_la_supresion(api_db):
    from db.email_verification import consume_verification_token, register_unverified

    registrar_incidencia(proveedor="resend", tipo="rebote", emails=["ana@cliente.example"])
    register_unverified(
        email="ana@cliente.example",
        password_hash="hash",  # pragma: allowlist secret
        display_name=None,
        token_hash="t" * 64,
        expires_at="2999-01-01T00:00:00+00:00",
    )

    consume_verification_token("t" * 64, "hash-elegido")

    assert not esta_suprimida("ana@cliente.example")


def test_la_cuenta_de_la_regla_sale_de_la_lista_con_el_enlace_del_alta(
    api_db, request, monkeypatch
):
    """Su único correo de alta es el de elegir contraseña: si la lista lo corta, no hay salida."""
    from db.access_grants import resolver_por_regla
    from db.password_reset import consume_reset_token
    from db.solicitudes_acceso import crear_solicitud
    from services import password_reset
    from services.email_verification import process_registration

    monkeypatch.setattr(password_reset, "url_de_login", lambda: "https://app.example/login")
    tokens: list[str] = []
    monkeypatch.setattr(
        password_reset.secrets, "token_urlsafe", lambda _n: tokens.append("t" * 43) or "t" * 43
    )
    registrar_incidencia(proveedor="smtp", tipo="rebote", emails=["cris@cliente.example"])
    solicitud = crear_solicitud(
        email="cris@cliente.example", empresa=None, mensaje=None, origen=None
    )
    concedida = resolver_por_regla(
        solicitud, regla="auto:prueba", ya_entra=False, max_diarias=1, max_por_dominio=1
    )
    assert concedida == "concedida"

    # Después de conceder: sustituye los settings, y la concesión firma su auditoría.
    smtp = request.getfixturevalue("smtp")
    process_registration("cris@cliente.example", "La-de-Cris-2026", None)

    assert smtp.sendmail.called
    assert esta_suprimida("cris@cliente.example"), "enviar no basta: hay que abrirlo"
    assert consume_reset_token(password_reset.token_hash(tokens[-1]), "hash-nuevo") is not None
    assert not esta_suprimida("cris@cliente.example")


def test_la_retencion_mira_el_ultimo_rebote_y_no_el_primero(api_db):
    from db.database import connect
    from scheduler.retention import run_retention

    registrar_incidencia(proveedor="smtp", tipo="rebote", emails=["vieja@x.example"])
    registrar_incidencia(proveedor="smtp", tipo="rebote", emails=["reciente@x.example"])
    with connect() as c:
        c.execute("UPDATE email_supresiones SET created_at = NOW() - INTERVAL '400 days'")
        c.execute(
            "UPDATE email_supresiones SET updated_at = created_at WHERE email_hash = %s",
            (hashlib.sha256(b"vieja@x.example").hexdigest(),),
        )
        c.execute("UPDATE email_eventos SET created_at = NOW() - INTERVAL '31 days'")

    run_retention(apply=True)

    assert not esta_suprimida("vieja@x.example")
    assert esta_suprimida("reciente@x.example")
    assert _uno("SELECT count(*) FROM email_eventos") == 0
