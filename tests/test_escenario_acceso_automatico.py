"""Escenario del acceso que se concede solo, con el titular y con un intruso.

Recorrido por la API con la cola y la base de verdad; se sustituyen el DNS, el
envío del correo y, para Google, la firma del ``id_token``. Ver
``tests/escenarios.py``, ``docs/casos-de-uso.md`` y el RFC
2026-12-26-conceder-acceso-automatico: lo que se fija aquí es que conceder una
dirección no deja entrar a nadie más que a quien controla ese buzón.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any
from unittest.mock import patch
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient

from tests.escenarios import abrir_sesion

pytestmark = pytest.mark.usefixtures("kdf_barato")

_ANA = "ana@cliente.example"
_OPERADORA = "operadora@tenderflow.example"
_DE_ANA = "-".join(("La", "de", "Ana", "2026"))
_DEL_INTRUSO = "-".join(("La", "del", "Intruso", "2026"))


class _Buzon:
    def __init__(self) -> None:
        self.enviados: list[dict[str, Any]] = []

    def __call__(self, **kwargs: Any) -> bool:
        self.enviados.append(kwargs)
        return True

    def enlace(self, patron: str) -> str:
        for correo in reversed(self.enviados):
            if m := re.search(patron, correo["texto"]):
                return m.group(0)
        raise AssertionError(f"ningún correo con {patron!r}: {self.enviados}")


@pytest.fixture()
def buzon(client: TestClient) -> Iterator[_Buzon]:
    """El alta de producción: cerrada, con la cola en marcha y solo la operadora en la lista."""
    from config import settings

    registro = _Buzon()
    with (
        patch("api.routes.auth.registro._registro_abierto", return_value=False),
        patch("api.routes.publico_solicitudes.jobs_consumidor_en_api", return_value=True),
        patch("services.access_grants.oauth_email_allowed", new=lambda email: email == _OPERADORA),
        patch("services.concesion_automatica._motivo_para_no_conceder", return_value=None),
        patch("services.solicitudes_acceso.enviar_email_transaccional", new=registro),
        patch("services.email_verification.enviar_email_transaccional", new=registro),
        patch("services.password_reset.enviar_email_transaccional", new=registro),
        patch.object(settings, "CORS_ALLOWED_ORIGINS", "https://app.example"),
    ):
        yield registro


def _navegador() -> TestClient:
    from api.app import app

    return TestClient(app)


def _pedir_acceso(quien: TestClient, email: str = _ANA) -> None:
    pedida = quien.post(
        "/api/v1/publico/solicitudes-acceso",
        data={"email": email, "empresa": "Cliente SL", "consentimiento": "1"},
        follow_redirects=False,
    )
    assert pedida.status_code == 303, pedida.text
    from scheduler.worker import Worker

    Worker().procesar_tanda(maximo=10, worker_id="test")


def _alta(quien: TestClient, clave: str, email: str = _ANA) -> int:
    return quien.post("/api/v1/auth/register", json={"email": email, "password": clave}).status_code


def _login(quien: TestClient, clave: str) -> int:
    return quien.post("/api/v1/auth/login", json={"email": _ANA, "password": clave}).status_code


def _elegir_contrasena(quien: TestClient, buzon: _Buzon, clave: str) -> None:
    enlace = buzon.enlace(r"https://app\.example/restablecer-contrasena#token=\S+")
    token = unquote(enlace.split("#token=")[1])
    hecho = quien.post(
        "/api/v1/auth/password-reset/confirm", json={"token": token, "password": clave}
    )
    assert hecho.status_code == 200, hecho.text


def test_cu31_un_correo_corporativo_entra_sin_que_nadie_le_conceda_el_acceso(
    client: TestClient, buzon: _Buzon
) -> None:
    """CU-31 — pide acceso, le llega concedido, elige su contraseña desde el buzón y entra."""
    from db.users import set_admin

    ana = _navegador()
    _pedir_acceso(ana)
    alta_url = buzon.enlace(r"https://app\.example/login\?modo=registro&email=\S+")
    assert unquote(alta_url.split("email=")[1]) == _ANA

    assert _alta(ana, _DE_ANA) == 202
    assert _login(ana, _DE_ANA) == 401, "todavía no ha demostrado el buzón"
    _elegir_contrasena(ana, buzon, _DE_ANA)
    assert _login(ana, _DE_ANA) == 200
    assert ana.get("/api/v1/auth/me").json()["email"] == _ANA

    # La operadora ve qué concedió la regla, y la revoca.
    with patch("api.routes.auth.registro._registro_abierto", return_value=True):
        operadora = abrir_sesion(_OPERADORA, client)
    set_admin(operadora.user_id, True)
    [grant] = operadora.get("/admin/solicitudes-acceso/grants").json()
    assert (grant["kind"], grant["value"]) == ("email", _ANA)
    assert grant["granted_by_rule"] == "auto:correo_corporativo"
    acciones = operadora.get("/admin/auditoria").json()["items"]
    assert "auto:correo_corporativo" in {a["actor"] for a in acciones}
    assert operadora.delete(f"/admin/solicitudes-acceso/grants/{grant['id']}").status_code == 200
    ana.cookies.clear()
    assert _login(ana, _DE_ANA) == 403

    # Y la regla no la vuelve a conceder por mucho que lo pida.
    _pedir_acceso(ana)
    assert _login(ana, _DE_ANA) == 403


def test_cu31_quien_entra_por_la_regla_recibe_la_invitacion_de_su_equipo(
    client: TestClient, buzon: _Buzon
) -> None:
    """CU-31 — la invitaron antes de tener acceso: al elegir su contraseña ya está en el equipo.

    El enlace de esa contraseña es el único paso que demuestra su buzón, y la
    invitación se quedaba pendiente.
    """
    from db.database import connect_read

    with patch("api.routes.auth.registro._registro_abierto", return_value=True):
        duena = abrir_sesion(_OPERADORA, client)
    equipo = duena.post("/organizations", json={"name": "Cliente SL"}).json()["id"]
    invitada = duena.post(
        f"/organizations/{equipo}/members", json={"email": _ANA, "role": "member"}
    )
    assert invitada.status_code == 201, invitada.text

    ana = _navegador()
    _pedir_acceso(ana)
    assert _alta(ana, _DE_ANA) == 202
    assert equipo not in _equipos_de(_ANA), "el alta sin demostrar el buzón no acepta nada"
    _elegir_contrasena(ana, buzon, _DE_ANA)

    assert equipo in _equipos_de(_ANA)
    correo = next(c for c in buzon.enviados if "/restablecer-contrasena" in c["texto"])
    assert "La que se escribió en el formulario no se ha guardado" in correo["texto"]
    with connect_read() as c:
        [veces] = c.execute(
            "SELECT count(*) FROM audit_log WHERE action = 'auth.email_verified'"
        ).fetchone()
    assert veces == 1


def _equipos_de(email: str) -> set[int]:
    from db.database import connect_read

    with connect_read() as c:
        return {
            int(f[0])
            for f in c.execute(
                "SELECT m.organization_id FROM organization_memberships m "
                "JOIN users u ON u.id = m.user_id WHERE u.email = %s AND m.status = 'active'",
                (email,),
            ).fetchall()
        }


def test_quien_pide_acceso_con_el_correo_de_otra_persona_no_entra(
    client: TestClient, buzon: _Buzon
) -> None:
    """El intruso manda la solicitud y el alta; Ana pulsa el enlace que le llega.

    Con el enlace de activación normal, ese clic activaba la cuenta con la
    contraseña del intruso.
    """
    intruso, ana = _navegador(), _navegador()
    _pedir_acceso(intruso)
    assert _alta(intruso, _DEL_INTRUSO) == 202
    assert _login(intruso, _DEL_INTRUSO) == 401

    _elegir_contrasena(ana, buzon, _DE_ANA)

    assert _login(intruso, _DEL_INTRUSO) == 401
    assert intruso.get("/api/v1/auth/me").status_code == 401
    assert _login(ana, _DE_ANA) == 200
    assert not any("/verificar-correo" in c["texto"] for c in buzon.enviados)


def test_conceder_una_direccion_no_abre_a_otra_del_mismo_dominio(
    client: TestClient, buzon: _Buzon
) -> None:
    """Ni por contraseña ni por OAuth, que pregunta a la misma función."""
    from services.access_grants import acceso_oauth_permitido

    _pedir_acceso(_navegador())

    assert acceso_oauth_permitido(_ANA)
    for otra in ("eva@cliente.example", "ana@sub.cliente.example", "ana+x@cliente.example"):
        assert not acceso_oauth_permitido(otra)
        assert _alta(_navegador(), _DEL_INTRUSO, otra) == 403
