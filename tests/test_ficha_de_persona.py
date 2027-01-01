"""La ficha de una persona y las acciones del administrador sobre su cuenta, contra Postgres."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from config import settings
from db.audit import log_event
from db.database import connect, connect_read
from db.email_supresion import registrar_incidencia
from db.events import append_domain_event, registrar_entrega
from db.rate_limits import is_mfa_locked_out, record_failed_login, record_failed_mfa
from db.repositories.organizations import OrganizationRepository
from db.repositories.watchlist import WatchlistRepository
from db.totp import has_confirmed_totp
from db.users import deactivate_user, get_user_by_id, set_admin
from services import password_reset
from services.watchlist_rules import WatchlistRule, create_rule
from shared.audit_events import AUTH_LOGIN_FAILED
from tests.claves import clave_de_prueba
from tests.escenarios import PASSWORD, Sesion, abrir_sesion, codigo_totp, sembrar_licitacion
from tests.recorridos import abrir_oportunidad
from tests.usuarios import crear_usuario


@pytest.fixture()
def admin(api_db) -> Sesion:
    from api.app import app

    sesion = abrir_sesion("operadora@outvey.example", TestClient(app), nombre="Olga")
    set_admin(sesion.user_id, True)
    return sesion


@pytest.fixture()
def correos(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """El transporte de correo, con la URL de la consola puesta."""
    envio = MagicMock(return_value=True)
    monkeypatch.setattr(password_reset, "enviar_email_transaccional", envio)
    monkeypatch.setattr(password_reset, "url_de_login", lambda: "https://app.example/login")
    monkeypatch.setattr(password_reset, "url_absoluta", lambda ruta: f"https://app.example{ruta}")
    return envio


@pytest.fixture()
def con_acceso(monkeypatch: pytest.MonkeyPatch) -> set[str]:
    """Los correos con concesión; la lista estática de desarrollo deja pasar a cualquiera."""
    concedidos: set[str] = set()
    monkeypatch.setattr("services.access_grants.oauth_email_allowed", lambda email: False)
    monkeypatch.setattr("db.access_grants.is_access_granted", lambda email: email in concedidos)
    return concedidos


def _accion(admin: Sesion, user_id: int, accion: str) -> Any:
    return admin.post(f"/admin/users/{user_id}/deactivate", json={"action": accion})


def _auditoria(tipo: str) -> list[dict[str, Any]]:
    with connect_read() as c:
        filas = c.execute(
            "SELECT user_id, detail FROM audit_log WHERE action = %s ORDER BY id", (tipo,)
        ).fetchall()
    return [
        {"actor": f[0], "resource": f[1], **json.loads(f[1].rpartition(" | ")[2])} for f in filas
    ]


def test_la_ficha_reune_lo_que_tiene_y_lo_que_se_le_mando(admin, con_acceso):
    con_acceso.add("ana@cliente.example")
    ana = abrir_sesion("ana@cliente.example", nombre="Ana")
    con_acceso.clear()
    OrganizationRepository().update_settings(ana.organization_id, {"tecnologias": ["SAP"]})
    create_rule(ana.user_id, WatchlistRule(nombre="SAP"), organization_id=ana.organization_id)
    create_rule(ana.user_id, WatchlistRule(nombre="Vieja", active=False))
    sembrar_licitacion("EXP-1", "Renovación SAP")
    abrir_oportunidad(ana, "EXP-1")
    log_event(
        event_type=AUTH_LOGIN_FAILED,
        user_id=ana.user_id,
        outcome="failure",
        resource=f"user:{ana.user_id}",
        detail={"reason": "email_not_allowed", "provider": "google"},
    )
    evento = append_domain_event(
        "pursuit.assigned",
        "EXP-1",
        "pursuit",
        {
            "pursuit_id": 1,
            "licitacion_id": "EXP-1",
            "responsible_user_id": ana.user_id,
            "actor_user_id": admin.user_id,
        },
        organization_id=ana.organization_id,
    )
    registrar_entrega(evento, "digest", f"{ana.organization_id}:{ana.user_id}")
    registrar_entrega(evento, "digest", f"{ana.organization_id}:{admin.user_id}")
    ayer = (datetime.now(UTC) - timedelta(days=1)).isoformat()
    # Las 23:30 en UTC ya son del día siguiente en Madrid.
    enero = "2026-01-01T23:30:00+00:00"
    repo = WatchlistRepository()
    # EXP-1 casa con dos reglas: dos filas, un expediente.
    for lic, regla, cuando in (
        ("EXP-1", 7, ayer),
        ("EXP-1", 8, ayer),
        ("EXP-2", 7, ayer),
        ("EXP-3", 7, enero),
    ):
        repo.store_pending_digest(
            user_key="",
            recipient=ana.email,
            entry_id=regla,
            licitacion_id=lic,
            frequency="daily",
            matched_at=cuando,
            user_id=ana.user_id,
        )
    with connect() as c:
        c.execute("UPDATE pending_digests SET sent = 1 WHERE licitacion_id = 'EXP-1'")
        c.execute("UPDATE sessions SET ip = '203.0.113.7'")

    respuesta = admin.get(f"/admin/users/{ana.user_id}")

    assert respuesta.status_code == 200, respuesta.text
    datos = respuesta.json()
    assert datos["ultimo_uso"] is not None
    ficha = datos["ficha"]
    # Sin concesión no entra: es la misma función que decide el login.
    assert ficha["entrada"]["puede_entrar"] is False
    assert [m["codigo"] for m in ficha["entrada"]["motivos"]] == ["sin_acceso"]
    [intento] = ficha["intentos_fallidos"]
    assert intento["texto"] == "Sin acceso concedido (con Google)"
    assert ficha["verificacion_dos_pasos"] is False
    assert (ficha["sesiones_abiertas"], ficha["conexiones_mcp"]) == (2, 0)
    [org] = ficha["organizaciones"]
    assert (org["rol"], org["personal"]) == ("owner", True)
    assert (org["tiene_tecnologias"], org["tiene_cpv"]) == (True, False)
    assert (ficha["reglas_activas"], ficha["reglas_en_pausa"]) == (1, 1)
    assert ficha["oportunidades"] == {"identified": 1}
    assert len(ficha["ultimos_correos"]) == 1
    # Lo atascado sale aunque sea de hace meses.
    assert [(r["expedientes"], r["pendientes"]) for r in ficha["resumenes"]] == [(2, 1), (1, 1)]
    assert ficha["resumenes"][-1]["dia"] == "2026-01-02"
    assert ficha["avisos_pendientes"] == 2
    # Ni la IP de la sesión, ni el título de lo que sigue, ni credenciales.
    for secreto in ("203.0.113.7", "Renovación SAP", "password_hash", "token_hash"):
        assert secreto not in respuesta.text

    con_acceso.add(ana.email)
    entrada = admin.get(f"/admin/users/{ana.user_id}").json()["ficha"]["entrada"]
    assert entrada == {"puede_entrar": True, "motivos": []}

    [primera, _] = _auditoria("user.viewed")
    assert primera["actor"] == admin.user_id
    assert f"resource=user:{ana.user_id}" in primera["resource"]


def test_la_ficha_de_quien_nunca_ha_hecho_nada_no_inventa_fechas(admin):
    nadie = crear_usuario("nadie@cliente.example")

    datos = admin.get(f"/admin/users/{nadie}").json()

    assert datos["ultimo_uso"] is None
    ficha = datos["ficha"]
    for campo in ("ultimo_uso_de_sesion", "ultimo_aviso_en_campana"):
        assert ficha[campo] is None
    for campo in ("organizaciones", "intentos_fallidos", "ultimos_correos", "resumenes"):
        assert ficha[campo] == []


def test_solo_un_administrador_abre_la_ficha_y_actua(admin):
    ana = abrir_sesion("ana@cliente.example")
    ruta = f"/admin/users/{admin.user_id}"

    assert ana.get(ruta).status_code == 403
    assert ana.get(f"{ruta}/aviso", params={"expediente": "EXP-1"}).status_code == 403
    for accion in ("send_password_link", "revoke_sessions", "unlock_login", "remove_totp"):
        assert _accion(ana, admin.user_id, accion).status_code == 403
    assert admin.get("/admin/users/9999").status_code == 404
    assert _auditoria("user.viewed") == []


@pytest.mark.parametrize(
    "accion", ["send_password_link", "revoke_sessions", "unlock_login", "remove_totp"]
)
def test_un_administrador_no_se_aplica_las_acciones_a_si_mismo(admin, accion):
    assert _accion(admin, admin.user_id, accion).status_code == 400
    assert admin.get("/auth/me").status_code == 200


@pytest.mark.parametrize("sale", [True, False])
def test_mandar_el_enlace_de_contrasena_dice_si_salio_y_no_lo_ensena(
    admin, correos, con_acceso, capfd, sale
):
    """CU-20 — desde la ficha le manda el enlace, y con él la persona entra."""
    correos.return_value = sale
    ana = crear_usuario("ana@cliente.example")
    con_acceso.add("ana@cliente.example")

    respuesta = _accion(admin, ana, "send_password_link")

    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.json() == {
        "status": "ok",
        "action": "send_password_link",
        "correo_enviado": sale,
    }
    enviado = correos.call_args.kwargs
    assert enviado["to_addr"] == "ana@cliente.example"
    assert "administrador de Outvey" in enviado["texto"]
    token = enviado["texto"].split("#token=")[1].split()[0]
    [rastro] = _auditoria("user.password_link_sent")
    assert (rastro["actor"], rastro["email_sent"]) == (admin.user_id, sale)
    salida = capfd.readouterr()
    for sitio in (respuesta.text, str(rastro), salida.out, salida.err):
        assert token not in sitio
        assert "ana@cliente.example" not in sitio

    # El enlace vale: con él se entra.
    nuevo = TestClient(admin.client.app)
    cambio = nuevo.post(
        "/api/v1/auth/password-reset/confirm", json={"token": token, "password": PASSWORD}
    )
    assert cambio.status_code == 200, cambio.text


def test_mandar_otro_enlace_de_contrasena_anula_el_anterior(admin, correos, con_acceso):
    ana = crear_usuario("ana@cliente.example")
    con_acceso.add("ana@cliente.example")
    for _ in range(2):
        assert _accion(admin, ana, "send_password_link").status_code == 200
    tokens = [c.kwargs["texto"].split("#token=")[1].split()[0] for c in correos.call_args_list]

    cliente = TestClient(admin.client.app)
    estados = [
        cliente.post(
            "/api/v1/auth/password-reset/confirm", json={"token": token, "password": PASSWORD}
        ).status_code
        for token in tokens
    ]

    assert estados == [400, 200]


def test_el_enlace_de_contrasena_solo_va_a_quien_podria_entrar(admin, correos, con_acceso):
    sin_acceso, de_baja = crear_usuario("a@cliente.example"), crear_usuario("b@cliente.example")
    con_acceso.add("b@cliente.example")
    deactivate_user(de_baja)

    respuestas = [_accion(admin, u, "send_password_link") for u in (sin_acceso, de_baja)]

    assert [r.status_code for r in respuestas] == [409, 409]
    assert "«Dar acceso sin solicitud», en Accesos y claves" in respuestas[0].json()["detail"]
    correos.assert_not_called()
    assert _auditoria("user.password_link_sent") == []


def test_cerrar_sesiones_echa_a_la_persona_y_no_toca_nada_mas(admin):
    ana = abrir_sesion("ana@cliente.example")

    assert _accion(admin, ana.user_id, "revoke_sessions").json()["correo_enviado"] is None

    assert ana.get("/auth/me").status_code == 401
    [rastro] = _auditoria("user.sessions_revoked")
    assert (rastro["sessions_revoked"], rastro["mcp_tokens_revoked"]) == (2, 0)
    assert "api_keys_revoked" not in rastro
    # La contraseña sigue siendo la suya.
    otra = ana.client.post("/api/v1/auth/login", json={"email": ana.email, "password": PASSWORD})
    assert otra.status_code == 200


def test_quitar_el_bloqueo_olvida_los_fallos_de_contrasena_y_de_codigo(admin):
    from api.routes.auth.login import _LOGIN_CUENTA_BUCKET, _login_account_key

    ana = _con_dos_pasos("ana@cliente.example").user_id
    # Quien falla el código al darse de alta no tiene aún nada que lo deje fuera.
    bea = crear_usuario("bea@cliente.example")
    for _ in range(25):
        record_failed_login(
            _login_account_key("ana@cliente.example"),
            bucket=_LOGIN_CUENTA_BUCKET,
            window_seconds=3600,
        )
    for _ in range(settings.MFA_MAX_FAILURES):
        record_failed_mfa(ana)
        record_failed_mfa(bea)

    def _codigos(persona: int = ana) -> set[str]:
        entrada = admin.get(f"/admin/users/{persona}").json()["ficha"]["entrada"]
        return {m["codigo"] for m in entrada["motivos"]}

    assert "segundo_factor_bloqueado" not in _codigos(bea)

    assert _codigos() >= {"en_pausa", "segundo_factor_bloqueado"}

    assert _accion(admin, ana, "unlock_login").status_code == 200

    assert not _codigos() & {"en_pausa", "segundo_factor_bloqueado"}
    assert not is_mfa_locked_out(ana, max_attempts=settings.MFA_MAX_FAILURES)[0]
    assert len(_auditoria("user.login_unlocked")) == 1


def _con_dos_pasos(email: str) -> Sesion:
    sesion = abrir_sesion(email)
    alta = sesion.post("/auth/totp/setup")
    assert alta.status_code == 200, alta.text
    confirmada = sesion.post(
        "/auth/totp/confirm", json={"code": codigo_totp(alta.json()["otpauth_uri"])}
    )
    assert confirmada.status_code == 200, confirmada.text
    return sesion


@pytest.mark.parametrize("sale", [True, False])
def test_quitar_los_dos_pasos_cierra_sus_sesiones_y_avisa_al_titular(admin, correos, sale):
    correos.return_value = sale
    ana = _con_dos_pasos("ana@cliente.example")

    respuesta = _accion(admin, ana.user_id, "remove_totp")

    assert respuesta.status_code == 200, respuesta.text
    assert respuesta.json()["correo_enviado"] is sale
    assert not has_confirmed_totp(ana.user_id)
    assert ana.get("/auth/me").status_code == 401
    aviso = correos.call_args.kwargs
    assert aviso["to_addr"] == ana.email
    assert "verificación en dos pasos" in aviso["subject"]
    assert aviso["tipo"] == "contrasena", "si falla, Correos no lo enseña como «Otro»"
    # Sin enlace con token: lo leería también quien controle el buzón.
    assert "token" not in aviso["texto"] + aviso["html"]
    [rastro] = _auditoria("user.totp_removed")
    # Dos: el alta abre una y el inicio de sesión, otra.
    assert (rastro["sessions_revoked"], rastro["email_sent"]) == (2, sale)

    # Ya no hay nada que quitar, y no se vuelve a avisar.
    assert _accion(admin, ana.user_id, "remove_totp").status_code == 409
    assert correos.call_count == 1


def test_si_quitar_los_dos_pasos_falla_a_mitad_se_puede_repetir(admin, correos, monkeypatch):
    """Lo irreversible va lo último: sin sesiones cerradas no se queda sin segundo factor."""
    ana = _con_dos_pasos("ana@cliente.example")
    with monkeypatch.context() as m:
        m.setattr(
            "api.routes.admin_users.revoke_all_sessions", MagicMock(side_effect=OSError("corte"))
        )
        with pytest.raises(OSError, match="corte"):
            _accion(admin, ana.user_id, "remove_totp")
    assert has_confirmed_totp(ana.user_id)
    correos.assert_not_called()

    assert _accion(admin, ana.user_id, "remove_totp").status_code == 200
    assert not has_confirmed_totp(ana.user_id)
    assert (correos.call_count, len(_auditoria("user.totp_removed"))) == (1, 1)


@pytest.mark.parametrize(
    "accion", ["remove_totp", "send_password_link", "unlock_login", "anonymize", "admin"]
)
def test_lo_mas_delicado_pide_haber_entrado_hace_poco(admin, correos, con_acceso, accion):
    con_acceso.add("ana@cliente.example")
    ana = _con_dos_pasos("ana@cliente.example")
    hace_mucho = datetime.now(UTC) - timedelta(
        seconds=settings.SENSITIVE_ACTION_MAX_AGE_SECONDS + 60
    )
    with connect() as c:
        c.execute(
            "UPDATE sessions SET created_at = %s WHERE user_id = %s",
            (hace_mucho.isoformat(), admin.user_id),
        )

    if accion == "admin":
        respuesta = admin.put(f"/admin/users/{ana.user_id}/admin", json={"is_admin": True})
    else:
        respuesta = _accion(admin, ana.user_id, accion)

    assert respuesta.status_code == 403
    assert respuesta.json()["type"].endswith("/errors/reauthentication-required")
    assert has_confirmed_totp(ana.user_id)
    cuenta = get_user_by_id(ana.user_id)
    assert cuenta is not None
    assert (cuenta["email"], bool(cuenta["is_admin"])) == ("ana@cliente.example", False)
    correos.assert_not_called()
    # Las demás no lo piden.
    assert _accion(admin, ana.user_id, "revoke_sessions").status_code == 200


@pytest.mark.parametrize("accion", ["remove_totp", "send_password_link", "unlock_login"])
def test_una_clave_de_api_de_administrador_no_ayuda_a_entrar_en_una_cuenta(
    admin, correos, con_acceso, accion
):
    con_acceso.add("ana@cliente.example")
    ana = _con_dos_pasos("ana@cliente.example")
    clave = clave_de_prueba("ops", scopes="*", user_id=admin.user_id)

    respuesta = TestClient(admin.client.app).post(
        f"/api/v1/admin/users/{ana.user_id}/deactivate",
        json={"action": accion},
        headers={"X-API-Key": clave},
    )

    assert respuesta.status_code == 403
    assert has_confirmed_totp(ana.user_id)
    correos.assert_not_called()


def test_una_clave_de_api_no_nombra_administradores_ni_anonimiza(admin):
    """Lo primero sobrevive a revocar la clave; lo segundo no se deshace."""
    ana = crear_usuario("ana@cliente.example")
    con_clave = TestClient(admin.client.app)
    con_clave.headers["X-API-Key"] = clave_de_prueba("ops", scopes="*", user_id=admin.user_id)
    ruta = f"/api/v1/admin/users/{ana}"

    for respuesta in (
        con_clave.put(f"{ruta}/admin", json={"is_admin": True}),
        con_clave.post(f"{ruta}/deactivate", json={"action": "anonymize"}),
    ):
        assert respuesta.status_code == 403
        assert "sesión de una persona" in respuesta.json()["detail"]
    cuenta = get_user_by_id(ana)
    assert cuenta is not None
    assert (cuenta["email"], bool(cuenta["is_admin"])) == ("ana@cliente.example", False)

    # Con su sesión sí, y una clave sigue valiendo para lo que se deshace.
    assert admin.put(f"/admin/users/{ana}/admin", json={"is_admin": True}).status_code == 200
    baja = con_clave.post(f"{ruta}/deactivate", json={"action": "deactivate"})
    assert baja.status_code == 200


def test_reactivar_pide_haber_entrado_hace_poco_y_dar_de_baja_no(admin):
    ana = crear_usuario("ana@cliente.example")
    clave = clave_de_prueba("ops", scopes="*", user_id=admin.user_id)
    hace_mucho = datetime.now(UTC) - timedelta(
        seconds=settings.SENSITIVE_ACTION_MAX_AGE_SECONDS + 60
    )
    with connect() as c:
        c.execute(
            "UPDATE sessions SET created_at = %s WHERE user_id = %s",
            (hace_mucho.isoformat(), admin.user_id),
        )

    assert _accion(admin, ana, "deactivate").status_code == 200

    antigua = _accion(admin, ana, "reactivate")
    con_clave = TestClient(admin.client.app).post(
        f"/api/v1/admin/users/{ana}/deactivate",
        json={"action": "reactivate"},
        headers={"X-API-Key": clave},
    )
    assert (antigua.status_code, con_clave.status_code) == (403, 403)
    assert antigua.json()["type"].endswith("/errors/reauthentication-required")
    assert get_user_by_id(ana) is None


def test_no_se_anonimiza_a_la_unica_propietaria_de_un_equipo(admin):
    ana, bea = (crear_usuario(f"{quien}@cliente.example") for quien in ("ana", "bea"))
    repo = OrganizationRepository()
    equipo = int(repo.create_organization("Equipo Norte", ana)["id"])
    repo.add_membership(equipo, bea, "member")

    respuesta = _accion(admin, ana, "anonymize")

    assert respuesta.status_code == 409
    # El panel no traspasa: dice de qué organización se trata y quién puede hacerlo.
    assert "«Equipo Norte»" in respuesta.json()["detail"]
    assert "traspas" in respuesta.json()["detail"].lower()
    cuenta = get_user_by_id(ana)
    assert cuenta is not None
    assert cuenta["email"] == "ana@cliente.example"

    assert repo.traspasar_propiedad(equipo, de_user_id=ana, a_user_id=bea)
    assert _accion(admin, ana, "anonymize").status_code == 200


def test_la_ficha_dice_que_su_correo_esta_suspendido_y_una_accion_que_no_existe_se_rechaza(admin):
    ana = crear_usuario("ana@cliente.example")
    registrar_incidencia(proveedor="resend", tipo="rebote", emails=["ana@cliente.example"])

    assert _accion(admin, ana, "borrarlo_todo").status_code == 400
    assert admin.get(f"/admin/users/{ana}").json()["correo_suspendido"] == "rebote"
