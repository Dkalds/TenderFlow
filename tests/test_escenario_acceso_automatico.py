"""Escenario del acceso que se concede solo, con el titular y con un intruso.

Se sustituyen el DNS y el envío del correo. Lo que se fija (RFC
2026-12-26-conceder-acceso-automatico y 2026-12-31-la-invitacion-da-acceso) es que
conceder una dirección no deja entrar a nadie más que a quien controla ese buzón.
"""

from __future__ import annotations

from collections.abc import Iterator
from unittest.mock import patch
from urllib.parse import unquote

import pytest
from fastapi.testclient import TestClient

from tests.escenarios import Sesion, abrir_sesion
from tests.recorridos import Buzon, crear_equipo, exigir, navegador

pytestmark = pytest.mark.usefixtures("kdf_barato")

_ANA = "ana@cliente.example"
_OPERADORA = "operadora@outvey.example"
_DE_ANA = "-".join(("La", "de", "Ana", "2026"))
_DEL_INTRUSO = "-".join(("La", "del", "Intruso", "2026"))


@pytest.fixture()
def buzon(client: TestClient) -> Iterator[Buzon]:
    """El alta de producción: cerrada, con la cola en marcha y solo la operadora en la lista."""
    from config import settings

    registro = Buzon()
    with (
        patch("api.routes.auth.registro._registro_abierto", return_value=False),
        patch("api.routes.publico_solicitudes.jobs_consumidor_en_api", return_value=True),
        patch("services.organizations.jobs_consumidor_en_api", return_value=True),
        patch("services.access_grants.oauth_email_allowed", new=lambda email: email == _OPERADORA),
        patch("services.concesion_automatica._motivo_para_no_conceder", return_value=None),
        patch("observability.alerts.enviar_email_transaccional", new=registro),
        patch("services.solicitudes_acceso.enviar_email_transaccional", new=registro),
        patch("services.email_verification.enviar_email_transaccional", new=registro),
        patch.object(settings, "CORS_ALLOWED_ORIGINS", "https://app.example"),
    ):
        yield registro


@pytest.fixture()
def operadora(client: TestClient, buzon: Buzon) -> Sesion:
    with patch("api.routes.auth.registro._registro_abierto", return_value=True):
        return abrir_sesion(_OPERADORA, client)


def _procesar_la_cola() -> None:
    from scheduler.worker import Worker

    Worker().procesar_tanda(maximo=10, worker_id="test")


def _pedir_acceso(quien: TestClient) -> None:
    pedida = quien.post(
        "/api/v1/publico/solicitudes-acceso",
        data={"email": _ANA, "empresa": "Cliente SL", "consentimiento": "1"},
        follow_redirects=False,
    )
    assert pedida.status_code == 303, pedida.text
    _procesar_la_cola()


def _alta(quien: TestClient, clave: str, email: str = _ANA) -> int:
    return quien.post("/api/v1/auth/register", json={"email": email, "password": clave}).status_code


def _login(quien: TestClient, clave: str) -> int:
    return quien.post("/api/v1/auth/login", json={"email": _ANA, "password": clave}).status_code


def _elegir_contrasena(quien: TestClient, buzon: Buzon, clave: str) -> None:
    enlace = buzon.enlace(r"https://app\.example/verificar-correo#token=\S+")
    token = unquote(enlace.split("#token=")[1])
    exigir(quien.post("/api/v1/auth/verify-email", json={"token": token, "password": clave}))


def test_cu31_un_correo_corporativo_entra_sin_que_nadie_le_conceda_el_acceso(
    buzon: Buzon, operadora: Sesion
) -> None:
    """CU-31 — pide acceso, le llega concedido, elige su contraseña desde el buzón y entra."""
    from db.users import set_admin

    ana = navegador()
    _pedir_acceso(ana)
    alta_url = buzon.enlace(r"https://app\.example/login\?modo=registro&email=\S+")
    assert unquote(alta_url.split("email=")[1]) == _ANA

    assert _alta(ana, _DE_ANA) == 202
    assert _login(ana, _DE_ANA) == 403, "todavía no ha demostrado el buzón"
    _elegir_contrasena(ana, buzon, _DE_ANA)
    assert _login(ana, _DE_ANA) == 200
    assert ana.get("/api/v1/auth/me").json()["email"] == _ANA

    # La operadora ve qué concedió la regla, y la revoca.
    set_admin(operadora.user_id, True)
    [grant] = operadora.get("/admin/solicitudes-acceso/grants").json()
    assert (grant["kind"], grant["value"]) == ("email", _ANA)
    assert grant["granted_by_rule"] == "auto:correo_corporativo"
    acciones = operadora.get("/admin/auditoria").json()["items"]
    assert "auto:correo_corporativo" in {a["actor"] for a in acciones}
    exigir(operadora.delete(f"/admin/solicitudes-acceso/grants/{grant['id']}"))
    ana.cookies.clear()
    assert _login(ana, _DE_ANA) == 403

    # Y la regla no la vuelve a conceder por mucho que lo pida.
    _pedir_acceso(ana)
    assert _login(ana, _DE_ANA) == 403


def test_cu31_quien_entra_por_la_regla_recibe_la_invitacion_de_su_equipo(
    buzon: Buzon, operadora: Sesion
) -> None:
    """CU-31 — la invitación no le dio acceso y lo pide: con su contraseña ya está en el equipo.

    El enlace de esa contraseña es el único paso que demuestra su buzón.
    """
    from config import settings
    from db.database import connect_read

    equipo = crear_equipo(operadora, "Cliente SL")
    invitacion = {"email": _ANA, "role": "member"}
    with patch.object(settings, "ACCESO_AUTO_INVITACION", False):
        exigir(operadora.post(f"/organizations/{equipo}/members", json=invitacion), 201)

    ana = navegador()
    _pedir_acceso(ana)
    assert _alta(ana, _DE_ANA) == 202
    assert equipo not in _equipos_de_ana(), "el alta sin demostrar el buzón no acepta nada"
    _elegir_contrasena(ana, buzon, _DE_ANA)

    assert equipo in _equipos_de_ana()
    with connect_read() as c:
        [veces] = c.execute(
            "SELECT count(*) FROM audit_log WHERE action = 'auth.email_verified'"
        ).fetchone()
    assert veces == 1


def test_cu12_a_quien_invita_su_equipo_entra_sin_pedir_acceso(
    buzon: Buzon, operadora: Sesion
) -> None:
    """CU-12 — la invitan, abre el enlace, elige su contraseña y ya está en el equipo.

    Es el recorrido de ``test_cu20_un_invitado_sin_acceso_entra_cuando_se_lo_dan``
    sin que la operadora tenga que hacer nada.
    """
    from db.users import set_admin

    equipo = crear_equipo(operadora, "Cliente SL")
    invitacion = {"email": _ANA, "role": "member"}
    exigir(operadora.post(f"/organizations/{equipo}/members", json=invitacion), 201)
    _procesar_la_cola()

    buzon.enlace(r"https://app\.example/login\?invitacion=\S+")
    ana, intruso = navegador(), navegador()
    assert _alta(intruso, _DEL_INTRUSO) == 202
    _elegir_contrasena(ana, buzon, _DE_ANA)
    assert equipo in _equipos_de_ana()
    assert _login(intruso, _DEL_INTRUSO) == 401, "entra quien controla el buzón, no quien prueba"

    # La operadora no tiene nada que hacer, ve quién lo concedió y lo puede quitar.
    set_admin(operadora.user_id, True)
    assert operadora.get("/admin/solicitudes-acceso/invitados").json() == []
    [grant] = operadora.get("/admin/solicitudes-acceso/grants").json()
    assert (grant["value"], grant["granted_by_rule"]) == (_ANA, "auto:invitacion")
    exigir(operadora.delete(f"/admin/solicitudes-acceso/grants/{grant['id']}"))
    ana.cookies.clear()
    assert _login(ana, _DE_ANA) == 403


def _equipos_de_ana() -> set[int]:
    from db.database import connect_read

    with connect_read() as c:
        filas = c.execute(
            "SELECT m.organization_id FROM organization_memberships m "
            "JOIN users u ON u.id = m.user_id WHERE u.email = %s AND m.status = 'active'",
            (_ANA,),
        ).fetchall()
    return {int(f[0]) for f in filas}


def test_quien_pide_acceso_con_el_correo_de_otra_persona_no_entra(buzon: Buzon) -> None:
    """El intruso manda la solicitud y el alta; Ana pulsa el enlace que le llega.

    Ese clic activaba la cuenta con la contraseña del intruso.
    """
    intruso, ana = navegador(), navegador()
    _pedir_acceso(intruso)
    assert _alta(intruso, _DEL_INTRUSO) == 202
    assert _login(intruso, _DEL_INTRUSO) == 403

    _elegir_contrasena(ana, buzon, _DE_ANA)

    assert _login(intruso, _DEL_INTRUSO) == 401
    assert intruso.get("/api/v1/auth/me").status_code == 401
    assert _login(ana, _DE_ANA) == 200


def test_conceder_una_direccion_no_abre_a_otra_del_mismo_dominio(buzon: Buzon) -> None:
    """Ni por contraseña ni por OAuth, que pregunta a la misma función."""
    from services.access_grants import acceso_oauth_permitido

    _pedir_acceso(navegador())

    assert acceso_oauth_permitido(_ANA)
    for otra in ("eva@cliente.example", "ana@sub.cliente.example", "ana+x@cliente.example"):
        assert not acceso_oauth_permitido(otra)
        assert _alta(navegador(), _DEL_INTRUSO, otra) == 403


def test_el_correo_de_acceso_no_repite_lo_escrito_en_el_formulario(buzon: Buzon) -> None:
    """Lo concede una regla: sale sin que nadie haya leído la solicitud."""
    _pedir_acceso(navegador())

    [correo] = buzon.enviados
    assert correo["to_addr"] == _ANA
    assert "Ya tienes acceso a Outvey." in correo["texto"]
    for parte in ("subject", "texto", "html"):
        assert "Cliente SL" not in correo[parte], parte
