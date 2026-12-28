"""RFC 242 contra Postgres: conceder, entrar, revocar y dejar rastro.

Lo que se decide sin tocar la tabla se prueba en ``tests/test_auth_dynamic_grants.py``,
``tests/test_services_access_grants.py`` y ``tests/test_routes_admin_solicitudes.py``.
"""

from __future__ import annotations

import asyncio
from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from db.access_grants import (
    ConcesionInvalida,
    grant_access_request,
    is_access_granted,
    list_access_grants,
    revoke_access,
)
from db.database import connect_read
from db.solicitudes_acceso import crear_solicitud, obtener_solicitud
from tests.concesiones import conceder
from tests.usuarios import autenticado_como, crear_usuario, principal_de_sesion

RUTA = "/api/v1/admin/solicitudes-acceso"


@pytest.fixture()
def admin(api_db) -> Iterator[int]:
    """Un usuario real (``granted_by`` y ``audit_log.user_id`` son FK) con la sesión puesta."""
    user_id = crear_usuario("admin-242@example.test", "Admin 242")
    with autenticado_como(principal_de_sesion(user_id, is_admin=True)):
        yield user_id


@pytest.fixture()
def avisar() -> Iterator[MagicMock]:
    with patch(
        "api.routes.admin_solicitudes.notificar_acceso_concedido", return_value=True
    ) as doble:
        yield doble


def _solicitud(email: str = "ana@example.com", *, empresa: str | None = None) -> int:
    return crear_solicitud(email=email, empresa=empresa, mensaje=None, origen="landing")


def _estado(solicitud_id: int) -> str:
    fila = obtener_solicitud(solicitud_id)
    assert fila is not None
    return str(fila["estado"])


def _login_permitido(email: str) -> bool:
    """Lo que decidiría el callback cuando la lista estática no tiene esa dirección."""
    from api.routes.auth.comun import _oauth_access_allowed

    with patch("services.access_grants.oauth_email_allowed", return_value=False):
        return asyncio.run(_oauth_access_allowed(email))


def _rastro(*acciones: str) -> list[tuple[Any, ...]]:
    with connect_read() as conn:
        return list(
            conn.execute(
                "SELECT action, user_id, user_key, detail FROM audit_log "
                "WHERE action = ANY(%s) ORDER BY id",
                (list(acciones),),
            ).fetchall()
        )


# ── El repositorio ──────────────────────────────────────────────────────────


def test_conceder_la_solicitud_escribe_la_concesion_y_la_atiende(admin):
    solicitud_id = _solicitud("Ana@Example.com", empresa="Empresa SL")

    concedido = grant_access_request(solicitud_id, "email", granted_by=admin)

    assert concedido is not None
    assert concedido["previous_state"] == "pendiente"
    assert concedido["email"] == "ana@example.com"
    assert concedido["empresa"] == "Empresa SL"
    grant = concedido["grant"]
    assert (grant["kind"], grant["value"]) == ("email", "ana@example.com")
    assert grant["active"] is True
    assert grant["granted_by"] == admin
    assert grant["revoked_at"] is None
    assert _estado(solicitud_id) == "atendida"
    assert is_access_granted("ANA@example.com") is True
    # Una concesión de email no abre el dominio.
    assert is_access_granted("otra@example.com") is False


def test_conceder_dos_veces_la_misma_solicitud_no_duplica_nada(api_db):
    solicitud_id = _solicitud()

    primera = grant_access_request(solicitud_id, "email", granted_by=None)
    segunda = grant_access_request(solicitud_id, "email", granted_by=None)

    assert primera is not None and segunda is not None
    assert segunda["grant"]["id"] == primera["grant"]["id"]
    # La ruta usa este campo para no escribirle dos veces a la misma persona.
    assert segunda["previous_state"] == "atendida"
    assert len(list_access_grants(include_inactive=True)) == 1
    assert _estado(solicitud_id) == "atendida"


def test_el_listado_resuelve_quien_concedio_y_deja_las_revocadas_al_final(admin):
    viva = conceder("email", "viva@example.com", granted_by=admin)
    anonima = conceder("email", "bea@example.com")
    muerta = conceder("email", "muerta@example.com")
    assert revoke_access(muerta["id"]) is not None

    nombres = {g["id"]: g["granted_by_name"] for g in list_access_grants()}
    assert nombres == {viva["id"]: "Admin 242", anonima["id"]: None}
    todas = list_access_grants(include_inactive=True)
    assert {g["id"] for g in todas[:2]} == {viva["id"], anonima["id"]}
    assert todas[2]["id"] == muerta["id"]
    assert todas[2]["revoked_at"] is not None


def test_conceder_una_solicitud_que_no_existe_no_escribe_nada(api_db):
    assert grant_access_request(999_999, "email", granted_by=None) is None
    assert list_access_grants(include_inactive=True) == []


def test_una_concesion_de_dominio_casa_con_ese_dominio_y_con_ningun_otro(api_db):
    concedido = grant_access_request(_solicitud("ana@example.com"), "domain", granted_by=None)

    assert concedido is not None
    assert (concedido["grant"]["kind"], concedido["grant"]["value"]) == ("domain", "example.com")
    assert is_access_granted("otra.persona@example.com") is True
    assert is_access_granted("OTRA@EXAMPLE.COM") is True
    ajenos = [
        "x@evil-example.com",
        "x@a.example.com",
        "x@example.com.evil.io",
        # «Lo que va tras el último @» sí sería `example.com`.
        "x@evil.com@example.com",
        "@example.com",
        # El dominio a secas no es la dirección de nadie.
        "example.com",
    ]
    assert [ajeno for ajeno in ajenos if is_access_granted(ajeno)] == []


def test_el_dominio_de_un_correo_publico_no_se_concede_y_no_deja_nada_a_medias(api_db):
    solicitud_id = _solicitud("quien-sea@gmail.com")

    with pytest.raises(ConcesionInvalida, match=r"gmail\.com"):
        grant_access_request(solicitud_id, "domain", granted_by=None)

    # La transacción se deshizo entera: ni concesión ni solicitud atendida.
    assert list_access_grants(include_inactive=True) == []
    assert _estado(solicitud_id) == "pendiente"
    assert is_access_granted("otro@gmail.com") is False

    # La alternativa que propone el mensaje sí funciona, y solo para esa persona.
    assert grant_access_request(solicitud_id, "email", granted_by=None) is not None
    assert is_access_granted("quien-sea@gmail.com") is True
    assert is_access_granted("otro@gmail.com") is False


def test_volver_a_conceder_tras_revocar_reactiva_la_misma_fila(admin):
    primera = grant_access_request(_solicitud(), "email", granted_by=None)
    assert primera is not None
    grant_id = primera["grant"]["id"]

    revocada = revoke_access(grant_id)

    assert revocada is not None
    assert revocada["active"] is False
    assert revocada["revoked_at"] is not None
    assert is_access_granted("ana@example.com") is False
    assert list_access_grants() == []
    # Revocar lo ya revocado no es un segundo evento.
    assert revoke_access(grant_id) is None

    # La persona vuelve a pedir acceso con una solicitud nueva.
    de_nuevo = grant_access_request(_solicitud(), "email", granted_by=admin)

    assert de_nuevo is not None
    assert de_nuevo["grant"]["id"] == grant_id
    assert de_nuevo["grant"]["active"] is True
    assert de_nuevo["grant"]["revoked_at"] is None
    assert de_nuevo["grant"]["granted_by"] == admin
    assert is_access_granted("ana@example.com") is True
    assert len(list_access_grants(include_inactive=True)) == 1


# ── La ruta, con el login de verdad detrás ──────────────────────────────────


def test_conceder_desde_la_ruta_abre_el_login_y_deja_rastro(client, admin, avisar):
    solicitud_id = _solicitud("ana@example.com", empresa="Empresa SL")
    assert _login_permitido("ana@example.com") is False

    resp = client.patch(
        f"{RUTA}/{solicitud_id}",
        json={"estado": "atendida", "conceder": "email", "notificar": True},
    )

    assert resp.status_code == 200, resp.text
    cuerpo = resp.json()
    assert cuerpo["notificado"] is True
    grant_id = cuerpo["grant_id"]
    assert grant_id is not None
    avisar.assert_called_once_with(email="ana@example.com", empresa="Empresa SL")

    assert _login_permitido("ana@example.com") is True
    assert _login_permitido("otra@example.com") is False

    rastro = _rastro("solicitud_acceso.estado", "access_grant.granted")
    # Quién lo hizo va en `user_id` (ADR-030 §D), no solo como texto.
    assert [fila[:3] for fila in rastro] == [
        ("solicitud_acceso.estado", admin, str(admin)),
        ("access_grant.granted", admin, str(admin)),
    ]
    assert f"resource=solicitud_acceso:{solicitud_id}" in rastro[0][3]
    assert f"resource=access_grant:{grant_id}" in rastro[1][3]
    # El rastro identifica la concesión por su id: la dirección no se copia.
    assert all("ana@example.com" not in str(detalle) for *_, detalle in rastro)


def test_revocar_desde_la_ruta_corta_los_logins_nuevos_y_deja_rastro(client, admin):
    concedido = grant_access_request(_solicitud(), "email", granted_by=admin)
    assert concedido is not None
    grant_id = concedido["grant"]["id"]
    assert _login_permitido("ana@example.com") is True

    resp = client.delete(f"{RUTA}/grants/{grant_id}")
    repetida = client.delete(f"{RUTA}/grants/{grant_id}")

    assert resp.status_code == 200, resp.text
    assert resp.json()["active"] is False
    assert repetida.status_code == 404
    assert client.get(f"{RUTA}/grants").json() == []
    assert _login_permitido("ana@example.com") is False

    # Una revocación, un evento: la repetida no añade otro.
    [(accion, user_id, user_key, detalle)] = _rastro("access_grant.revoked")
    assert (accion, user_id, user_key) == ("access_grant.revoked", admin, str(admin))
    assert f"resource=access_grant:{grant_id}" in detalle
    assert "ana@example.com" not in str(detalle)


def test_conceder_el_dominio_de_un_correo_publico_desde_la_ruta_es_422(client, admin, avisar):
    solicitud_id = _solicitud("quien-sea@gmail.com")

    resp = client.patch(
        f"{RUTA}/{solicitud_id}",
        json={"estado": "atendida", "conceder": "domain", "notificar": True},
    )

    assert resp.status_code == 422, resp.text
    detalle = resp.json()["detail"]
    assert "gmail.com" in detalle
    assert "email" in detalle.lower()
    avisar.assert_not_called()
    assert _estado(solicitud_id) == "pendiente"
    assert list_access_grants(include_inactive=True) == []
    assert _login_permitido("otro@gmail.com") is False
    assert _rastro("solicitud_acceso.estado", "access_grant.granted") == []


def test_avisar_sin_conceder_solo_escribe_a_quien_ya_puede_entrar(client, admin, avisar):
    """``notificar`` a secas no habilita a nadie: el correo depende del acceso real."""
    sin_acceso = _solicitud("nadie@example.com")
    con_acceso = _solicitud("ana@empresa.example", empresa="Empresa SL")
    # Esta dirección ya entra por una concesión de dominio anterior.
    assert conceder("domain", "empresa.example", granted_by=admin)["active"] is True

    with patch("services.access_grants.oauth_email_allowed", return_value=False):
        for solicitud_id, notificado in ((sin_acceso, False), (con_acceso, True)):
            resp = client.patch(
                f"{RUTA}/{solicitud_id}", json={"estado": "atendida", "notificar": True}
            )
            assert resp.status_code == 200, resp.text
            assert resp.json() == {"status": "ok", "notificado": notificado, "grant_id": None}
            assert _estado(solicitud_id) == "atendida"

    avisar.assert_called_once_with(email="ana@empresa.example", empresa="Empresa SL")


# ── ADR-039: la auditoría es condición de conceder y revocar ─────────────────


def test_si_no_se_puede_auditar_no_se_concede(api_db):
    solicitud_id = _solicitud()

    with (
        patch("db.access_grants.registrar_evento", side_effect=RuntimeError("audit caída")),
        pytest.raises(RuntimeError, match="audit caída"),
    ):
        grant_access_request(solicitud_id, "email", granted_by=None)

    assert list_access_grants(include_inactive=True) == []
    assert _estado(solicitud_id) == "pendiente"
    assert is_access_granted("ana@example.com") is False


def test_si_no_se_puede_auditar_no_se_revoca_y_revocar_guarda_quien(admin):
    grant_id = conceder("email", "ana@example.com", granted_by=admin)["id"]

    with (
        patch("db.access_grants.registrar_evento", side_effect=RuntimeError("audit caída")),
        pytest.raises(RuntimeError),
    ):
        revoke_access(grant_id, revoked_by=admin)
    assert is_access_granted("ana@example.com") is True

    assert revoke_access(grant_id, revoked_by=admin) is not None
    with connect_read() as conn:
        fila = conn.execute(
            "SELECT revoked_by FROM access_grants WHERE id = %s", (grant_id,)
        ).fetchone()
    assert fila is not None and fila[0] == admin
    assert [fila[:2] for fila in _rastro("access_grant.revoked")] == [
        ("access_grant.revoked", admin)
    ]
