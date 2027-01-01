"""RFC 242 contra Postgres: conceder, entrar, revocar y dejar rastro.

Lo que se decide sin tocar la tabla se prueba en ``tests/test_auth_dynamic_grants.py``,
``tests/test_services_access_grants.py`` y ``tests/test_routes_admin_solicitudes.py``.
"""

from __future__ import annotations

import asyncio
import contextlib
import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, call, patch

import pytest

from db import access_grants
from db.access_grants import (
    ConcesionInvalida,
    grant_access,
    grant_access_request,
    is_access_granted,
    list_access_grants,
    revoke_access,
)
from db.database import connect_read
from db.mcp_oauth import guardar_cliente, guardar_token, listar_sesiones_usuario
from db.repositories.organizations import OrganizationRepository
from db.sessions import create_session, validate_session_principal
from db.solicitudes_acceso import crear_solicitud, obtener_solicitud
from db.users import deactivate_user, set_admin
from services.rate_limiting import reset_rate_limiter
from tests.concesiones import conceder
from tests.recorridos import exigir
from tests.usuarios import (
    administrador_recien_entrado,
    autenticado_como,
    crear_usuario,
    principal_de_sesion,
)

RUTA = "/api/v1/admin/solicitudes-acceso"


@pytest.fixture()
def admin(api_db) -> Iterator[int]:
    """Un usuario real (``granted_by`` y ``audit_log.user_id`` son FK) con la sesión puesta."""
    user_id = crear_usuario("admin-242@example.test", "Admin 242")
    with autenticado_como(administrador_recien_entrado(user_id)):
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


@pytest.mark.parametrize("dominio", ["gmail.com", "hotmail.fr", "yopmail.com"])
def test_el_dominio_de_un_correo_publico_no_se_concede_y_no_deja_nada_a_medias(api_db, dominio):
    solicitud_id = _solicitud(f"quien-sea@{dominio}")

    with pytest.raises(ConcesionInvalida, match=dominio):
        grant_access_request(solicitud_id, "domain", granted_by=None)

    # La transacción se deshizo entera: ni concesión ni solicitud atendida.
    assert list_access_grants(include_inactive=True) == []
    assert _estado(solicitud_id) == "pendiente"
    assert is_access_granted(f"otro@{dominio}") is False

    # La alternativa que propone el mensaje sí funciona, y solo para esa persona.
    assert grant_access_request(solicitud_id, "email", granted_by=None) is not None
    assert is_access_granted(f"quien-sea@{dominio}") is True
    assert is_access_granted(f"otro@{dominio}") is False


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
    avisar.assert_called_once_with(email="ana@example.com")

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


def _entrar(email: str) -> tuple[int, str]:
    """Una cuenta con la sesión abierta y un asistente conectado por MCP."""
    user_id = crear_usuario(email)
    guardar_cliente("cliente", "cliente", [], {})
    guardar_token(
        f"mcp-{email}",
        kind="refresh",
        client_id="cliente",
        user_id=user_id,
        family_id=f"familia-{email}",
        scopes=[],
        datos=None,
        expires_at=datetime.now(UTC) + timedelta(days=1),
    )
    return user_id, create_session(user_id)


@pytest.mark.parametrize(
    ("kind", "value"), [("email", "ana@empresa.example"), ("domain", "empresa.example")]
)
def test_revocar_echa_a_quien_entraba_solo_por_esa_concesion(
    admin, monkeypatch: pytest.MonkeyPatch, kind, value
):
    monkeypatch.setattr(
        "db.access_grants.oauth_email_allowed", lambda email: email.startswith("fija@")
    )
    personas = ("ana", "concedida", "fija", "jefa")
    abiertas = {nombre: _entrar(f"{nombre}@empresa.example") for nombre in personas}
    abiertas["ajena"] = _entrar("ana@otra-empresa.example")
    set_admin(abiertas["jefa"][0], True)
    conceder("email", "concedida@empresa.example")
    grant_id = conceder(kind, value)["id"]

    assert revoke_access(grant_id, revoked_by=admin) is not None

    dentro = {n for n, (_, token) in abiertas.items() if validate_session_principal(token)}
    assert dentro == {"concedida", "fija", "jefa", "ajena"}
    conectadas = {n for n, (uid, _) in abiertas.items() if listar_sesiones_usuario(uid)}
    assert conectadas == dentro
    [(*_, detalle)] = _rastro("access_grant.revoked")
    assert '"cuentas_cerradas": 1' in detalle


def test_dos_revocaciones_a_la_vez_no_dejan_dentro_a_quien_entraba_por_las_dos(
    api_db, monkeypatch: pytest.MonkeyPatch
):
    monkeypatch.setattr("db.access_grants.oauth_email_allowed", lambda _email: False)
    _, token = _entrar("ana@empresa.example")
    concesiones = [
        conceder("email", "ana@empresa.example")["id"],
        conceder("domain", "empresa.example")["id"],
    ]
    cerrar = access_grants._cerrar_a_quien_ya_no_entra
    juntas = threading.Barrier(2)

    def cerrar_a_la_vez(connection, grant):
        # Espera a la otra antes y después de mirar; si van de una en una, no llega.
        resultado = None
        for paso in (lambda: cerrar(connection, grant), lambda: None):
            with contextlib.suppress(threading.BrokenBarrierError):
                juntas.wait(timeout=1)
            resultado = resultado if resultado is not None else paso()
        return resultado

    monkeypatch.setattr(access_grants, "_cerrar_a_quien_ya_no_entra", cerrar_a_la_vez)
    with ThreadPoolExecutor(2) as hilos:
        assert all(hilos.map(revoke_access, concesiones))

    assert validate_session_principal(token) is None


@pytest.mark.parametrize("sesion", ["antigua", "clave_de_api"])
def test_dar_acceso_pide_haber_entrado_hace_poco(client, api_db, avisar, sesion):
    user_id = crear_usuario("admin-242@example.test")
    solicitud_id = _solicitud("ana@empresa.example")
    campos = (
        {"auth_method": "api_key"}
        if sesion == "clave_de_api"
        else {"authenticated_at": "2026-01-01T00:00:00+00:00"}
    )
    with autenticado_como(principal_de_sesion(user_id, is_admin=True, **campos)):
        respuestas = [
            client.post(f"{RUTA}/grants", json={"kind": "email", "value": "ana@empresa.example"}),
            client.patch(
                f"{RUTA}/{solicitud_id}", json={"estado": "atendida", "conceder": "email"}
            ),
        ]
        # Descartar no abre nada: no lo pide.
        descartada = client.patch(f"{RUTA}/{solicitud_id}", json={"estado": "descartada"})

    assert [r.status_code for r in respuestas] == [403, 403]
    assert list_access_grants(include_inactive=True) == []
    avisar.assert_not_called()
    assert (descartada.status_code, _estado(solicitud_id)) == (200, "descartada")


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

    avisar.assert_called_once_with(email="ana@empresa.example")


@pytest.mark.parametrize("conceder_como", [None, "email"], ids=["solo-avisar", "conceder"])
def test_el_correo_de_acceso_no_lleva_nada_de_la_solicitud(client, admin, conceder_como):
    """El correo es igual para todos."""
    solicitud_id = _solicitud("ana@empresa.example", empresa="Empresa SL")
    assert conceder("domain", "empresa.example", granted_by=admin)["active"] is True
    assert _solicitud("ana@empresa.example", empresa="Otra Cosa") == solicitud_id

    with patch(
        "services.solicitudes_acceso.enviar_email_transaccional", return_value=True
    ) as enviar:
        resp = client.patch(
            f"{RUTA}/{solicitud_id}",
            json={"estado": "atendida", "conceder": conceder_como, "notificar": True},
        )

    assert resp.json()["notificado"] is True, resp.text
    correo = enviar.call_args.kwargs
    assert correo["to_addr"] == "ana@empresa.example"
    for parte in ("subject", "texto", "html"):
        assert "Otra Cosa" not in correo[parte], parte


# ── Dar acceso sin solicitud y volver a avisar ───────────────────────────────


@pytest.mark.parametrize("salio", [True, False], ids=["sale", "no_sale"])
def test_dar_acceso_a_un_correo_lo_concede_lo_audita_y_dice_si_aviso(client, admin, avisar, salio):
    avisar.return_value = salio

    resp = client.post(f"{RUTA}/grants", json={"kind": "email", "value": " Ana@Example.com "})

    cuerpo = exigir(resp, 201)
    [grant] = list_access_grants()
    assert (grant["value"], grant["granted_by"]) == ("ana@example.com", admin)
    assert cuerpo == {"status": "ok", "notificado": salio, "grant_id": grant["id"]}
    avisar.assert_called_once_with(email="ana@example.com")
    assert [fila[:2] for fila in _rastro("access_grant.granted")] == [
        ("access_grant.granted", admin)
    ]
    assert _login_permitido("ana@example.com") is True


def test_dar_acceso_atiende_la_solicitud_pendiente_de_esa_direccion(client, admin, avisar):
    suya = _solicitud("ana@example.com", empresa="Empresa SL")
    ajena = _solicitud("bea@example.com")

    exigir(client.post(f"{RUTA}/grants", json={"kind": "email", "value": "ana@example.com"}), 201)

    assert (_estado(suya), _estado(ajena)) == ("atendida", "pendiente")
    avisar.assert_called_once_with(email="ana@example.com")
    assert len(_rastro("solicitud_acceso.estado")) == 1


def test_dar_acceso_a_un_dominio_no_escribe_a_nadie_ni_atiende_la_cola(client, admin, avisar):
    """A quien lo pidió desde ese dominio nadie le ha dicho todavía que puede entrar."""
    solicitud_id = _solicitud("ana@empresa.example")

    resp = client.post(f"{RUTA}/grants", json={"kind": "domain", "value": "@Empresa.example"})

    assert exigir(resp, 201)["notificado"] is None
    avisar.assert_not_called()
    assert _estado(solicitud_id) == "pendiente"
    assert _login_permitido("otra@empresa.example") is True

    # Repetirlo no manda a «Reenviar aviso»: a un dominio no se le escribe.
    repetida = client.post(f"{RUTA}/grants", json={"kind": "domain", "value": "empresa.example"})
    assert (repetida.status_code, repetida.json()["detail"]) == (409, "Ya tiene acceso.")


@pytest.mark.parametrize(
    "cuerpo",
    [
        {"kind": "domain", "value": "gmail.com"},
        {"kind": "domain", "value": "hotmail.fr"},
        {"kind": "domain", "value": "x.yopmail.com"},
        {"kind": "domain", "value": "https://empresa.example"},
        {"kind": "email", "value": "ana@"},
    ],
    ids=[
        "correo_publico",
        "correo_publico_de_pais",
        "correo_desechable",
        "dominio_mal_escrito",
        "correo_incompleto",
    ],
)
def test_lo_que_no_se_puede_conceder_no_se_concede_sin_solicitud(client, admin, avisar, cuerpo):
    resp = client.post(f"{RUTA}/grants", json=cuerpo)

    assert resp.status_code == 422, resp.text
    # La consola solo enseña el motivo si es una frase.
    assert isinstance(resp.json()["detail"], str)
    avisar.assert_not_called()
    assert list_access_grants(include_inactive=True) == []


def test_dar_acceso_dos_veces_no_avisa_dos_veces(client, admin, avisar):
    cuerpo = {"kind": "email", "value": "ana@example.com"}
    primera = exigir(client.post(f"{RUTA}/grants", json=cuerpo), 201)

    repetida = client.post(f"{RUTA}/grants", json=cuerpo)
    assert repetida.status_code == 409, repetida.text
    assert "«Reenviar aviso»" in repetida.json()["detail"]
    assert avisar.call_count == 1

    # Revocada sí se vuelve a conceder, a propósito: es la misma fila, otra vez viva.
    assert revoke_access(primera["grant_id"], revoked_by=admin) is not None
    a_proposito = {**cuerpo, "volver_a_conceder": True}
    assert exigir(client.post(f"{RUTA}/grants", json=a_proposito), 201) == primera
    assert _login_permitido("ana@example.com") is True


@pytest.mark.parametrize(
    ("kind", "retirado", "pedido"),
    [
        ("email", "ana@example.com", "ana@example.com"),
        # La etiqueta llega al mismo buzón: no esquiva la decisión.
        ("email", "ana@example.com", "ana+equipo@example.com"),
        ("domain", "empresa.example", "empresa.example"),
    ],
    ids=["correo", "correo_con_etiqueta", "dominio"],
)
def test_lo_que_se_retiro_no_se_devuelve_sin_decirlo(client, admin, avisar, kind, retirado, pedido):
    assert revoke_access(conceder(kind, retirado)["id"]) is not None
    cuerpo = {"kind": kind, "value": pedido}

    resp = client.post(f"{RUTA}/grants", json=cuerpo)

    assert resp.status_code == 409, resp.text
    assert "se le retiró" in resp.json()["detail"]
    assert "«Volver a conceder»" in resp.json()["detail"]
    avisar.assert_not_called()
    assert list_access_grants() == []

    exigir(client.post(f"{RUTA}/grants", json={**cuerpo, "volver_a_conceder": True}), 201)
    assert [grant["value"] for grant in list_access_grants()] == [pedido]


def test_retirar_el_dominio_no_impide_dar_acceso_a_una_de_sus_personas(client, admin, avisar):
    assert revoke_access(conceder("domain", "empresa.example")["id"]) is not None

    exigir(
        client.post(f"{RUTA}/grants", json={"kind": "email", "value": "ana@empresa.example"}), 201
    )

    assert _login_permitido("ana@empresa.example") is True
    assert _login_permitido("bea@empresa.example") is False


@pytest.mark.parametrize("volver", [False, True])
def test_con_la_cuenta_desactivada_no_se_da_acceso_ni_se_escribe(client, admin, avisar, volver):
    """El alta y el login la rechazarían igual: el correo diría que ya puede entrar."""
    deactivate_user(crear_usuario("Ana@example.com"))

    resp = client.post(
        f"{RUTA}/grants",
        json={"kind": "email", "value": "ana@example.com", "volver_a_conceder": volver},
    )

    assert resp.status_code == 409, resp.text
    assert "reactívala" in resp.json()["detail"]
    avisar.assert_not_called()
    assert list_access_grants(include_inactive=True) == []


def test_reenviar_el_aviso_dice_si_salio_lo_audita_y_tiene_tope(client, admin, avisar):
    reset_rate_limiter()
    grant_id = conceder("email", "ana@example.com")["id"]
    ruta = f"{RUTA}/grants/{grant_id}/aviso"

    for salio in (False, True, True):
        avisar.return_value = salio
        assert exigir(client.post(ruta)) == {
            "status": "ok",
            "notificado": salio,
            "grant_id": grant_id,
        }
    agotado = client.post(ruta)
    assert agotado.status_code == 429
    # Cuentan también los que no salieron: no puede decir que se le ha escrito 3 veces.
    assert "se ha intentado 3 veces" in agotado.json()["detail"]

    assert avisar.call_args_list == [call(email="ana@example.com")] * 3
    rastro = _rastro("access_grant.notified")
    assert [fila[1] for fila in rastro] == [admin] * 3
    assert ["outcome=success" in fila[3] for fila in rastro] == [False, True, True]
    assert all(f"access_grant:{grant_id}" in fila[3] for fila in rastro)
    assert not any("ana@" in fila[3] for fila in rastro)


def test_solo_se_reenvia_el_aviso_de_un_correo_con_acceso(client, admin, avisar):
    dominio = conceder("domain", "empresa.example")["id"]
    revocada = conceder("email", "ana@example.com")["id"]
    assert revoke_access(revocada) is not None

    codigos = [
        client.post(f"{RUTA}/grants/{grant_id}/aviso").status_code
        for grant_id in (dominio, revocada, 999_999)
    ]

    assert codigos == [409, 409, 404]
    avisar.assert_not_called()


# ── Invitados que no pueden entrar ───────────────────────────────────────────


@pytest.fixture()
def equipo(api_db) -> tuple[int, int]:
    """``(organization_id, owner)`` de un equipo desde el que se invita."""
    owner = crear_usuario("duena@example.test", "Dueña")
    return int(OrganizationRepository().create_organization("Equipo", owner)["id"]), owner


def _invitar(equipo: tuple[int, int], email: str, *, dias: int = 7) -> int:
    fila = OrganizationRepository().create_invitation(
        equipo[0],
        email,
        "member",
        token_hash=f"digest-{email}",
        invited_by_user_id=equipo[1],
        expires_at=datetime.now(UTC) + timedelta(days=dias),
    )
    return int(fila["id"])


def test_salen_los_invitados_sin_acceso_y_las_invitaciones_que_caducaron(client, admin, equipo):
    organization_id, owner = equipo
    repo = OrganizationRepository()
    sin_acceso = _invitar(equipo, "sin@example.com")
    _invitar(equipo, "con@example.com")
    caducada = _invitar(equipo, "tarde@example.com", dias=-2)
    _invitar(equipo, "antigua@example.com", dias=-31)
    assert repo.revoke_invitation(organization_id, _invitar(equipo, "no@example.com"), owner)
    # Ya es del equipo: su invitación sigue abierta y no le hace falta.
    _invitar(equipo, "dentro@example.com")
    repo.add_membership(organization_id, crear_usuario("dentro@example.com"), "member")
    for email in ("con@example.com", "tarde@example.com"):
        conceder("email", email)

    with patch("services.access_grants.oauth_email_allowed", return_value=False):
        filas = exigir(client.get(f"{RUTA}/invitados"))

    assert [(f["id"], f["email"], f["caducada"], f["tiene_acceso"]) for f in filas] == [
        (sin_acceso, "sin@example.com", False, False),
        (caducada, "tarde@example.com", True, True),
    ]
    assert filas[0]["organization_id"] == organization_id
    assert filas[0]["organization_name"] == "Equipo"
    assert filas[0]["invited_by_name"] == "Dueña"
    assert not any("token" in campo or "hash" in campo for campo in filas[0])


def test_la_fila_del_invitado_dice_si_ya_hubo_una_decision_sobre_su_acceso(client, admin, equipo):
    for email in ("nueva@example.com", "ana+equipo@example.com", "baja@example.com"):
        _invitar(equipo, email)
    assert revoke_access(conceder("email", "ana@example.com")["id"]) is not None
    deactivate_user(crear_usuario("baja@example.com"))

    with patch("services.access_grants.oauth_email_allowed", return_value=False):
        filas = exigir(client.get(f"{RUTA}/invitados"))

    assert {f["email"]: f["decision_previa"] for f in filas} == {
        "nueva@example.com": None,
        "ana+equipo@example.com": "acceso_retirado",
        "baja@example.com": "cuenta_desactivada",
    }


# ── ADR-039: la auditoría es condición de conceder y revocar ─────────────────


def test_si_no_se_puede_auditar_no_se_concede_sin_solicitud(api_db):
    with (
        patch("db.access_grants.registrar_evento", side_effect=RuntimeError("audit caída")),
        pytest.raises(RuntimeError, match="audit caída"),
    ):
        grant_access("email", "ana@example.com", granted_by=None)

    assert list_access_grants(include_inactive=True) == []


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
