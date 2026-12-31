"""Escenario del acceso de punta a punta: pedirlo, concederlo y crearse la cuenta.

El alta va en **modo cerrado** —el de producción— y sin lista estática, así que
solo cuenta la concesión que escribe el panel
(RFC 2026-10-21-alta-con-contrasena-tras-concesion).
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch
from urllib.parse import unquote

import pytest

from tests.escenarios import abrir_sesion
from tests.recorridos import Buzon, exigir, maquina, navegador

pytestmark = pytest.mark.usefixtures("kdf_barato")

_ANA = "ana@cliente.example"
_PASSWORD = "Recorrido2026Seguro"  # pragma: allowlist secret # gitleaks:allow
_ELEGIDA = "ElegidaDesdeElCorreo2026"  # pragma: allowlist secret # gitleaks:allow


def test_cu31_pedir_acceso_recibirlo_y_crearse_la_cuenta(client, api_db):
    """CU-31 — pide acceso, se le concede, se crea la cuenta, entra; al revocar, ya no."""
    from config import settings
    from db.users import set_admin

    # La administradora entra antes de cerrar el alta: es la cuenta del panel.
    admin = abrir_sesion("operadora@outvey.example", client)
    set_admin(admin.user_id, True)

    buzon = Buzon()
    persona = navegador()

    def auth(ruta: str, clave: str, codigo: int) -> Any:
        """El alta o el login de Ana; devuelve la respuesta, que trae las cookies."""
        r = persona.post(f"/api/v1/auth/{ruta}", json={"email": _ANA, "password": clave})
        assert r.status_code == codigo, r.text
        return r

    with (
        patch("api.routes.auth.registro._registro_abierto", return_value=False),
        patch("services.access_grants.oauth_email_allowed", return_value=False),
        patch("services.solicitudes_acceso.enviar_email_transaccional", new=buzon),
        patch("services.email_verification.enviar_email_transaccional", new=buzon),
        patch.object(settings, "CORS_ALLOWED_ORIGINS", "https://app.example"),
    ):
        # Sin concesión, el alta no entra.
        assert auth("register", _PASSWORD, 403).json()["detail"] == "access_not_granted"

        # Pide acceso desde la portada.
        pedida = persona.post(
            "/api/v1/publico/solicitudes-acceso",
            data={"email": _ANA, "empresa": "Cliente SL", "consentimiento": "1"},
            follow_redirects=False,
        )
        assert pedida.status_code == 303, pedida.text

        # La operadora la ve en la cola y la concede por correo.
        cola = admin.get("/admin/solicitudes-acceso", params={"estado": "pendiente"}).json()
        solicitud = next(s for s in cola if s["email"] == _ANA)
        concedida = admin.patch(
            f"/admin/solicitudes-acceso/{solicitud['id']}",
            json={"estado": "atendida", "conceder": "email"},
        )
        assert exigir(concedida)["notificado"] is True

        # El correo de acceso abre «Crear cuenta» con su dirección puesta.
        alta_url = buzon.enlace(r"https://app\.example/login\?modo=registro&email=\S+")
        assert unquote(alta_url.split("email=")[1]) == _ANA

        # Se da de alta: no entra todavía, le llega el enlace de activación.
        auth("register", _PASSWORD, 202)
        assert persona.get("/api/v1/auth/me").status_code == 401
        assert auth("login", _PASSWORD, 403).json()["detail"] == "email_not_verified"

        enlace = buzon.enlace(r"https://app\.example/verificar-correo#token=\S+")
        token = unquote(enlace.split("#token=")[1])
        # Al abrirlo elige la contraseña: la del formulario no abre la cuenta.
        verificada = persona.post(
            "/api/v1/auth/verify-email", json={"token": token, "password": _ELEGIDA}
        )
        exigir(verificada)
        assert persona.get("/api/v1/auth/me").json()["email"] == _ANA

        # Sale y vuelve a entrar con la que eligió desde el correo.
        csrf = {"X-CSRF-Token": str(verificada.cookies["csrf_token"])}
        exigir(persona.post("/api/v1/auth/logout", headers=csrf))
        auth("login", _PASSWORD, 401)
        csrf = {"X-CSRF-Token": str(auth("login", _ELEGIDA, 200).cookies["csrf_token"])}
        clave = persona.post("/api/v1/me/keys", json={"name": "Volcado"}, headers=csrf)
        volcado = maquina(clave.json()["api_key"])
        assert volcado.get("/api/v1/licitaciones").status_code == 200

        # La operadora revoca la concesión: ni la contraseña ni la clave abren ya.
        grants = admin.get("/admin/solicitudes-acceso/grants").json()
        grant = next(g for g in grants if g["value"] == _ANA)
        exigir(admin.delete(f"/admin/solicitudes-acceso/grants/{grant['id']}"))
        persona.cookies.clear()
        assert auth("login", _ELEGIDA, 403).json()["detail"] == "access_not_granted"
        assert volcado.get("/api/v1/licitaciones").status_code == 401


def test_cu20_un_invitado_sin_acceso_entra_cuando_se_lo_dan(client, api_db):
    """CU-20 — la consola ve a quien invitaron sin acceso; al dárselo, entra en su equipo."""
    from config import settings
    from db.users import set_admin

    admin = abrir_sesion("operadora@outvey.example", client)
    set_admin(admin.user_id, True)
    duena = abrir_sesion("duena@cliente.example")
    equipo = int(exigir(duena.post("/organizations", json={"name": "Cliente SL"}), 201)["id"])

    buzon = Buzon()
    persona = navegador()

    with (
        patch("api.routes.auth.registro._registro_abierto", return_value=False),
        patch("services.access_grants.oauth_email_allowed", return_value=False),
        patch("observability.alerts.enviar_email_transaccional", new=buzon),
        patch("services.solicitudes_acceso.enviar_email_transaccional", new=buzon),
        patch("services.email_verification.enviar_email_transaccional", new=buzon),
        patch.object(settings, "CORS_ALLOWED_ORIGINS", "https://app.example"),
    ):
        invitada = duena.post(
            f"/organizations/{equipo}/members", json={"email": _ANA, "role": "member"}
        )
        assert exigir(invitada, 201)["email_sent"] is True

        # El enlace le ha llegado, pero la regla no le ha dado acceso (aquí no corre la cola).
        alta = {"email": _ANA, "password": _PASSWORD}
        assert persona.post("/api/v1/auth/register", json=alta).status_code == 403

        [fila] = exigir(admin.get("/admin/solicitudes-acceso/invitados"))
        assert (fila["email"], fila["organization_id"]) == (_ANA, equipo)
        concedida = admin.post(
            "/admin/solicitudes-acceso/grants", json={"kind": "email", "value": fila["email"]}
        )
        assert exigir(concedida, 201)["notificado"] is True
        assert exigir(admin.get("/admin/solicitudes-acceso/invitados")) == []

        exigir(persona.post("/api/v1/auth/register", json=alta), 202)
        enlace = buzon.enlace(r"https://app\.example/verificar-correo#token=\S+")
        token = unquote(enlace.split("#token=")[1])
        exigir(
            persona.post("/api/v1/auth/verify-email", json={"token": token, "password": _ELEGIDA})
        )
        organizaciones = exigir(persona.get("/api/v1/organizations"))
        assert equipo in {o["id"] for o in organizaciones}
