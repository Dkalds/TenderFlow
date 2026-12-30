"""CU-41 — una integración del equipo no depende de quien la montó.

RFC 2026-12-26 de claves de organización. Lo que se fija aquí es la frontera:
qué alcanza la clave, quién la gestiona y qué le pasa cuando su autor se va.
"""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from shared.dto import OrganizationSettings
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion

pytestmark = pytest.mark.usefixtures("kdf_barato")

_LECTURA = ["pursuits:read", "licitaciones:read", "exports:read", "analytics:read"]


def _maquina(token: str) -> TestClient:
    from api.app import app

    return TestClient(app, raise_server_exceptions=True, headers={"X-API-Key": token})


def _equipo(duena: Sesion, nombre: str) -> int:
    creada = duena.post("/organizations", json={"name": nombre})
    assert creada.status_code == 201, creada.text
    return int(creada.json()["id"])


def _sumar(duena: Sesion, oid: int, persona: Sesion, rol: str) -> None:
    alta = duena.post(f"/organizations/{oid}/members", json={"email": persona.email, "role": rol})
    assert alta.status_code == 201, alta.text


def _crear(sesion: Sesion, oid: int, scopes: list[str] | None = None) -> tuple[int, str]:
    creada = sesion.post(
        f"/organizations/{oid}/api-keys",
        json={"name": "Volcado al CRM", "scopes": scopes or _LECTURA},
    )
    assert creada.status_code == 201, creada.text
    assert creada.json()["organization_id"] == oid
    return int(creada.json()["id"]), str(creada.json()["api_key"])


def _listado(sesion: Sesion, oid: int) -> dict[int, dict[str, object]]:
    resp = sesion.get(f"/organizations/{oid}/api-keys")
    assert resp.status_code == 200, resp.text
    assert "api_key" not in resp.text.replace("api_keys", "")
    return {int(fila["id"]): fila for fila in resp.json()["items"]}


def test_cu41_la_clave_del_equipo_sobrevive_a_quien_la_creo(client, api_db):
    sembrar_licitacion("EXP-CLAVE-1", "Soporte del ERP")
    duena = abrir_sesion("claves-duena@example.com", client)
    tecnico = abrir_sesion("claves-tecnico@example.com", nombre="Tomás Técnico")
    oid = _equipo(duena, "Equipo de integraciones")
    _sumar(duena, oid, tecnico, "admin")
    pursuit = duena.post("/pursuits", json={"licitacion_id": "EXP-CLAVE-1", "organization_id": oid})
    assert pursuit.status_code == 201, pursuit.text

    key_id, token = _crear(tecnico, oid)
    maquina = _maquina(token)

    # Sin decir organización, entra en la suya y no en la personal del técnico.
    vistas = maquina.get("/api/v1/pursuits")
    assert vistas.status_code == 200, vistas.text
    assert "EXP-CLAVE-1" in vistas.text

    # Es del equipo: la ve quien gestiona, y no sale entre las del técnico.
    assert _listado(duena, oid)[key_id]["created_by_name"] == "Tomás Técnico"
    assert tecnico.get("/me/keys").json()["items"] == []

    # El técnico se va y el volcado sigue.
    fuera = duena.put(
        f"/organizations/{oid}/members/{tecnico.user_id}",
        json={"user_id": tecnico.user_id, "role": "admin", "status": "revoked"},
    )
    assert fuera.status_code == 200, fuera.text
    assert "EXP-CLAVE-1" in maquina.get("/api/v1/pursuits").text
    fila = _listado(duena, oid)[key_id]
    assert fila["is_active"] is True
    assert fila["creator_left"] is True

    # Pudo quedarse con el secreto: rotarla la renueva sin esperar.
    rotada = duena.post(f"/organizations/{oid}/api-keys/{key_id}/rotate", params={"grace_days": 0})
    assert rotada.status_code == 201, rotada.text
    assert maquina.get("/api/v1/pursuits").status_code == 401
    nueva = _maquina(rotada.json()["new_token"])
    assert "EXP-CLAVE-1" in nueva.get("/api/v1/pursuits").text
    (sustituta,) = [f for i, f in _listado(duena, oid).items() if i != key_id]
    assert sustituta["name"] == "Volcado al CRM (rotada)"
    assert sustituta["scopes"] == sorted(_LECTURA)

    # Y revocarla la apaga al momento.
    assert duena.delete(f"/organizations/{oid}/api-keys/{sustituta['id']}").status_code == 204
    assert nueva.get("/api/v1/pursuits").status_code == 401

    # Todo queda en el rastro de la organización.
    rastro = duena.get(f"/organizations/{oid}/audit").text
    for evento in ("api_key.created", "api_key.rotated", "api_key.revoked"):
        assert evento in rastro


def test_la_clave_no_alcanza_otra_organizacion_ni_lo_personal(client, api_db):
    """Su responsable pertenece a las dos: la clave, solo a una."""
    sembrar_licitacion("EXP-AJENO", "Contrato del otro equipo")
    duena = abrir_sesion("claves-dos-orgs@example.com", client)
    propia, ajena = _equipo(duena, "La de la clave"), _equipo(duena, "La otra")
    duena.post("/pursuits", json={"licitacion_id": "EXP-AJENO", "organization_id": ajena})
    _, token = _crear(duena, propia)
    maquina = _maquina(token)

    assert "EXP-AJENO" not in maquina.get("/api/v1/pursuits").text
    otra = maquina.get("/api/v1/pursuits", params={"organization_id": ajena})
    assert otra.status_code == 403, otra.text
    # Ni sabe que su responsable tiene otras.
    assert [o["id"] for o in maquina.get("/api/v1/organizations").json()] == [propia]

    for personal in (
        "/api/v1/exports/calendario/enlace",
        "/api/v1/analytics/resumen/desde-mi-ultima-visita",
        "/api/v1/analytics/resumen/novedades",
        "/api/v1/analytics/scoring",
        "/api/v1/pursuits/weights-proposal",
        # Ni el recuento de borrado, que es solo del propietario.
        f"/api/v1/organizations/{ajena}/deletion-preview",
        f"/api/v1/organizations/{propia}/deletion-preview",
        "/api/v1/me/account",
        "/api/v1/me/keys",
        f"/api/v1/organizations/{propia}/api-keys",
    ):
        assert maquina.get(personal).status_code == 403, personal


def test_el_coste_y_los_documentos_de_la_oferta_solo_con_sesion(client, api_db):
    """Ni la del equipo ni la personal, aunque puedan leer y escribir la oportunidad."""
    sembrar_licitacion("EXP-COSTE-CLAVE", "Contrato con margen")
    duena = abrir_sesion("claves-coste@example.com", client)
    oid = _equipo(duena, "Equipo con márgenes")
    creada = duena.post(
        "/pursuits", json={"licitacion_id": "EXP-COSTE-CLAVE", "organization_id": oid}
    )
    pursuit = f"/api/v1/pursuits/{creada.json()['id']}"
    _, del_equipo = _crear(duena, oid, ["pursuits:read", "pursuits:write"])
    personal = duena.post(
        "/me/keys", json={"name": "Mía", "scopes": "pursuits:read,pursuits:write"}
    )
    assert personal.status_code == 201, personal.text

    suyo = {"organization_id": oid}
    lineas = {"expected_version": creada.json()["version"], "lineas": []}
    for token in (del_equipo, personal.json()["api_key"]):
        maquina = _maquina(token)
        assert maquina.get(pursuit, params=suyo).status_code == 200
        vetadas = [
            maquina.get(f"{pursuit}/costes", params=suyo),
            maquina.put(f"{pursuit}/costes", params=suyo, json=lineas),
            maquina.get(f"{pursuit}/kit/control", params=suyo),
            maquina.put(f"{pursuit}/kit/control", params=suyo, json={}),
            maquina.get(f"{pursuit}/kit/documentos/deuc", params=suyo),
            maquina.get(f"{pursuit}/kit/documentos/deuc.docx", params=suyo),
            maquina.get(f"/api/v1/organizations/{oid}/documentos"),
            maquina.post(f"{pursuit}/adjuntos/desde-biblioteca", json={"documento_id": 1}),
        ]
        for resp in vetadas:
            assert resp.status_code == 403, resp.request.url
            assert "sesión de una persona" in resp.json()["detail"]

    cuadro = (
        _maquina(personal.json()["api_key"]).get("/api/v1/pursuits/direccion", params=suyo).json()
    )
    assert cuadro["preventa"] is None
    assert cuadro["margen_ponderado_eur"] is None
    assert cuadro["retrospectiva"] == []
    for ruta in ("costes", "kit/control", "kit/documentos/deuc", "kit/documentos/deuc.docx"):
        con_sesion = duena.get(f"/pursuits/{creada.json()['id']}/{ruta}", params=suyo)
        assert con_sesion.status_code == 200, con_sesion.text


def test_quien_firma_no_sale_en_los_ajustes_que_lee_una_clave_ni_se_borra(client, api_db):
    """La clave sigue leyendo y escribiendo el ámbito; el contacto, solo con sesión."""
    duena = abrir_sesion("claves-firma@example.com", client)
    oid = _equipo(duena, "Equipo que firma")
    ruta = f"/organizations/{oid}/settings"
    firma = {"firmante_nombre": "Persona Firmante"}
    assert duena.put(ruta, json={"ccaas": [], "datos_licitador": firma}).status_code == 200
    creada = duena.post(
        "/me/keys", json={"name": "Mía", "scopes": "pursuits:read,organizations:manage"}
    )
    assert creada.status_code == 201, creada.text
    maquina = _maquina(creada.json()["api_key"])

    leido = maquina.get(f"/api/v1{ruta}")
    assert leido.status_code == 200, leido.text
    assert leido.json()["datos_licitador"] is None and "Firmante" not in leido.text
    vuelta = {k: v for k, v in leido.json().items() if k in OrganizationSettings.model_fields}
    escrito = maquina.put(f"/api/v1{ruta}", json={**vuelta, "cpvs": ["72"]})
    assert escrito.status_code == 200, escrito.text
    assert "Firmante" not in escrito.text
    guardado = duena.get(ruta).json()
    assert guardado["cpvs"] == ["72"]
    assert guardado["datos_licitador"]["firmante_nombre"] == "Persona Firmante"


def test_competidores_no_ensena_lo_que_vigila_una_persona(client, api_db):
    duena = abrir_sesion("claves-vigila@example.com", client)
    _, token = _crear(duena, _equipo(duena, "Equipo que vigila"), ["competitive:read"])
    for ruta in ("/api/v1/competitive/watchlist", "/api/v1/competitive/watchlist/movimientos"):
        assert _maquina(token).get(ruta).status_code == 403, ruta


def test_rotar_conserva_la_duracion(client, api_db):
    """La de un año volvía con 90 días, y la integración se cortaba sin avisar."""
    duena = abrir_sesion("claves-duracion@example.com", client)
    oid = _equipo(duena, "Equipo de un año")
    creada = duena.post(
        f"/organizations/{oid}/api-keys",
        json={"name": "CRM", "scopes": ["data:read"], "expires_days": 365},
    ).json()
    assert duena.post(f"/organizations/{oid}/api-keys/{creada['id']}/rotate").status_code == 201
    (nueva,) = [f for i, f in _listado(duena, oid).items() if i != creada["id"]]
    assert str(nueva["expires_at"])[:10] >= str(creada["expires_at"])[:10]


def test_una_cuenta_desactivada_tambien_pide_rotar(client, api_db):
    """Las dos llamadas de `POST /admin/users/{id}/deactivate`."""
    from db.users import deactivate_user
    from services.gdpr import revoke_all_api_keys_for_user

    duena = abrir_sesion("claves-baja-duena@example.com", client)
    admin = abrir_sesion("claves-baja-admin@example.com")
    oid = _equipo(duena, "Equipo con baja")
    _sumar(duena, oid, admin, "admin")
    key_id, token = _crear(admin, oid)

    deactivate_user(admin.user_id)
    revoke_all_api_keys_for_user(admin.user_id)

    assert _maquina(token).get("/api/v1/pursuits").status_code == 200
    assert _listado(duena, oid)[key_id]["creator_left"] is True


def test_una_invitacion_vieja_que_baja_de_rol_traspasa_las_claves(client, api_db):
    from db.database import connect
    from db.repositories.organizations import OrganizationRepository
    from services.organizations import create_invitation

    duena = abrir_sesion("claves-invita@example.com", client)
    persona = abrir_sesion("claves-invitada@example.com")
    oid = _equipo(duena, "Equipo con invitación")
    create_invitation(duena.user_id, oid, persona.email, "member")
    _sumar(duena, oid, persona, "admin")
    key_id, _ = _crear(persona, oid)

    OrganizationRepository().accept_invitations_for_email(persona.email, persona.user_id)

    with connect() as c:
        fila = c.execute("SELECT user_id FROM api_keys WHERE id = %s", (key_id,)).fetchone()
    assert fila[0] == duena.user_id


def test_el_script_de_rotacion_no_toca_la_del_equipo(client, api_db):
    from db.repositories.api_keys import ApiKeyRepository

    duena = abrir_sesion("claves-script@example.com", client)
    _, token = _crear(duena, _equipo(duena, "Equipo del script"))
    assert ApiKeyRepository().expirar_por_nombre(
        "Volcado al CRM", duena.user_id, "2020-01-01T00:00:00+00:00"
    ) == (None, 0)
    assert _maquina(token).get("/api/v1/pursuits").status_code == 200


def test_la_clave_no_hereda_el_rol_de_quien_la_creo(client, api_db):
    """La creó la dueña, pero trabaja como un miembro: no gestiona el equipo."""
    from services.organizations import resolve_organization
    from shared.tenant_context import limitar_a_organizacion

    duena = abrir_sesion("claves-rol@example.com", client)
    oid = _equipo(duena, "Equipo con rol")
    assert resolve_organization(duena.user_id, oid) == (oid, "owner")

    try:
        limitar_a_organizacion(oid)
        assert resolve_organization(duena.user_id, None) == (oid, "member")
    finally:
        limitar_a_organizacion(None)


def test_cambiar_la_contrasena_no_corta_la_integracion(client, api_db):
    from db.database import connect
    from db.password_reset import _revocar_credenciales

    duena = abrir_sesion("claves-contrasena@example.com", client)
    oid = _equipo(duena, "Equipo que sigue")
    _, del_equipo = _crear(duena, oid)
    personal = duena.post("/me/keys", json={"name": "Mía"}).json()["api_key"]

    with connect() as conn:
        _revocar_credenciales(conn, duena.user_id)

    assert _maquina(personal).get("/api/v1/licitaciones").status_code == 401
    assert _maquina(del_equipo).get("/api/v1/licitaciones").status_code == 200


def test_sin_nadie_que_la_gestione_la_clave_se_apaga(client, api_db):
    from db.database import connect
    from db.repositories.api_keys import traspasar_claves_de_organizacion

    duena = abrir_sesion("claves-sola@example.com", client)
    miembro = abrir_sesion("claves-miembro@example.com")
    oid = _equipo(duena, "Equipo sin relevo")
    _sumar(duena, oid, miembro, "member")
    _, token = _crear(duena, oid)

    with connect() as conn:
        assert traspasar_claves_de_organizacion(conn, duena.user_id) == 1

    assert _maquina(token).get("/api/v1/licitaciones").status_code == 401


def test_solo_owner_y_admin_gestionan_y_solo_las_suyas(client, api_db):
    duena = abrir_sesion("claves-gestora@example.com", client)
    miembro = abrir_sesion("claves-lector@example.com")
    ajena = abrir_sesion("claves-ajena@example.com")
    oid = _equipo(duena, "Equipo cerrado")
    otra = _equipo(ajena, "Equipo ajeno")
    _sumar(duena, oid, miembro, "member")
    key_id, _ = _crear(duena, oid)

    cuerpo = {"name": "Intento", "scopes": ["data:read"]}
    for intrusa in (miembro, ajena):
        assert intrusa.get(f"/organizations/{oid}/api-keys").status_code == 403
        assert intrusa.post(f"/organizations/{oid}/api-keys", json=cuerpo).status_code == 403
        assert intrusa.delete(f"/organizations/{oid}/api-keys/{key_id}").status_code == 403
    # Con su propia organización en la ruta tampoco alcanza la de otra.
    assert ajena.delete(f"/organizations/{otra}/api-keys/{key_id}").status_code == 404
    assert ajena.post(f"/organizations/{otra}/api-keys/{key_id}/rotate").status_code == 404
    # Ni la dueña por la puerta de las personales.
    assert duena.delete(f"/me/keys/{key_id}").status_code == 404
    assert duena.post("/me/keys/rotate", params={"key_id": key_id}).status_code == 404


def test_lo_que_no_se_puede_crear(client, api_db):
    duena = abrir_sesion("claves-limites@example.com", client)
    oid = _equipo(duena, "Equipo con límites")

    for scopes in ([], ["*"], ["account:read"], ["organizations:manage"], ["admin:write"]):
        resp = duena.post(f"/organizations/{oid}/api-keys", json={"name": "X", "scopes": scopes})
        assert resp.status_code == 422, (scopes, resp.text)

    personal = duena.post(
        f"/organizations/{duena.organization_id}/api-keys",
        json={"name": "X", "scopes": ["data:read"]},
    )
    assert personal.status_code == 403, personal.text
    assert "Ajustes" in personal.json()["detail"]
