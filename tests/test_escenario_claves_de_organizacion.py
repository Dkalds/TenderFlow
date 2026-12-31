"""CU-41 — una integración del equipo no depende de quien la montó.

RFC 2026-12-26 de claves de organización. Lo que se fija aquí es la frontera:
qué alcanza la clave, quién la gestiona y qué le pasa cuando su autor se va.
"""

from __future__ import annotations

from typing import Any

import pytest

from db.repositories.api_keys import MAX_CLAVES_VIVAS
from shared.dto import OrganizationSettings
from tests.escenarios import Sesion, abrir_sesion, sembrar_licitacion
from tests.recorridos import (
    abrir_oportunidad,
    crear_equipo,
    declarar_nif,
    exigir,
    invitar,
    maquina,
    sembrar_adjudicacion,
)

pytestmark = pytest.mark.usefixtures("kdf_barato")

_LECTURA = ["pursuits:read", "licitaciones:read", "exports:read", "analytics:read"]


@pytest.fixture
def duena(client, api_db) -> Sesion:
    return abrir_sesion("claves-duena@example.com", client)


def _crear(sesion: Sesion, oid: int, scopes: list[str] | None = None) -> tuple[int, str]:
    cuerpo = {"name": "Volcado al CRM", "scopes": scopes or _LECTURA}
    creada = exigir(sesion.post(f"/organizations/{oid}/api-keys", json=cuerpo), 201)
    assert creada["organization_id"] == oid
    return int(creada["id"]), str(creada["api_key"])


def _listado(sesion: Sesion, oid: int) -> dict[int, dict[str, Any]]:
    resp = sesion.get(f"/organizations/{oid}/api-keys")
    assert "api_key" not in resp.text.replace("api_keys", "")
    return {int(fila["id"]): fila for fila in exigir(resp)["items"]}


def test_cu41_la_clave_del_equipo_sobrevive_a_quien_la_creo(duena):
    sembrar_licitacion("EXP-CLAVE-1", "Soporte del ERP")
    tecnico = abrir_sesion("claves-tecnico@example.com", nombre="Tomás Técnico")
    oid = crear_equipo(duena, "Equipo de integraciones", admin=tecnico)
    abrir_oportunidad(duena, "EXP-CLAVE-1", oid)
    claves = f"/organizations/{oid}/api-keys"

    key_id, token = _crear(tecnico, oid)
    volcado = maquina(token)

    # Sin decir organización, entra en la suya y no en la personal del técnico.
    assert "EXP-CLAVE-1" in volcado.get("/api/v1/pursuits").text

    # Es del equipo: la ve quien gestiona, y no sale entre las del técnico.
    assert _listado(duena, oid)[key_id]["created_by_name"] == "Tomás Técnico"
    assert tecnico.get("/me/keys").json()["items"] == []

    # El técnico se va y el volcado sigue.
    baja = {"user_id": tecnico.user_id, "role": "admin", "status": "revoked"}
    exigir(duena.put(f"/organizations/{oid}/members/{tecnico.user_id}", json=baja))
    assert "EXP-CLAVE-1" in volcado.get("/api/v1/pursuits").text
    fila = _listado(duena, oid)[key_id]
    assert (fila["is_active"], fila["creator_left"]) == (True, True)

    # Pudo quedarse con el secreto: rotarla la renueva sin esperar.
    rotada = exigir(duena.post(f"{claves}/{key_id}/rotate", params={"grace_days": 0}), 201)
    assert volcado.get("/api/v1/pursuits").status_code == 401
    nueva = maquina(rotada["new_token"])
    assert "EXP-CLAVE-1" in nueva.get("/api/v1/pursuits").text
    (sustituta,) = [f for i, f in _listado(duena, oid).items() if i != key_id]
    assert sustituta["name"] == "Volcado al CRM (rotada)"
    assert sustituta["scopes"] == sorted(_LECTURA)

    # Y revocarla la apaga al momento.
    exigir(duena.delete(f"{claves}/{sustituta['id']}"), 204)
    assert nueva.get("/api/v1/pursuits").status_code == 401

    # Todo queda en el rastro de la organización.
    rastro = duena.get(f"/organizations/{oid}/audit").text
    for evento in ("api_key.created", "api_key.rotated", "api_key.revoked"):
        assert evento in rastro


def test_la_clave_no_alcanza_otra_organizacion_ni_lo_personal(duena):
    """Su responsable pertenece a las dos: la clave, solo a una."""
    sembrar_licitacion("EXP-AJENO", "Contrato del otro equipo")
    propia, ajena = crear_equipo(duena, "La de la clave"), crear_equipo(duena, "La otra")
    abrir_oportunidad(duena, "EXP-AJENO", ajena)
    volcado = maquina(_crear(duena, propia)[1])

    assert "EXP-AJENO" not in volcado.get("/api/v1/pursuits").text
    exigir(volcado.get("/api/v1/pursuits", params={"organization_id": ajena}), 403)
    # Ni sabe que su responsable tiene otras.
    assert [o["id"] for o in volcado.get("/api/v1/organizations").json()] == [propia]

    for personal in (
        "exports/calendario/enlace",
        "analytics/resumen/desde-mi-ultima-visita",
        "analytics/resumen/novedades",
        "analytics/scoring",
        "pursuits/weights-proposal",
        # Ni el recuento de borrado, que es solo del propietario.
        f"organizations/{ajena}/deletion-preview",
        f"organizations/{propia}/deletion-preview",
        "me/account",
        "me/keys",
        f"organizations/{propia}/api-keys",
    ):
        assert volcado.get(f"/api/v1/{personal}").status_code == 403, personal


def test_la_agenda_de_la_clave_no_lleva_las_alertas_privadas_de_su_responsable(duena):
    oid = crear_equipo(duena, "Equipo con alertas")
    for nombre, visibilidad in (("Solo mía", "private"), ("Del equipo", "organization")):
        regla = {"nombre": nombre, "keyword": nombre, "visibility": visibilidad}
        exigir(duena.post("/watchlist/rules", json=regla | {"organization_id": oid}), 201)
        sembrar_licitacion(
            f"EXP-{visibilidad}", f"Servicio {nombre}", fecha_limite="2099-01-01", estado="PUB"
        )

    def senales(agenda: dict[str, Any]) -> tuple[int, set[str]]:
        return agenda["reglas_activas"], {i["licitacion_id"] for i in agenda["items"]}

    volcado = maquina(_crear(duena, oid)[1])
    assert senales(exigir(volcado.get("/api/v1/pursuits/agenda"))) == (1, {"EXP-organization"})
    # Ella, con su sesión, ve las dos.
    propia = exigir(duena.get("/pursuits/agenda", params={"organization_id": oid}))
    assert senales(propia) == (2, {"EXP-organization", "EXP-private"})


def test_sin_leer_oportunidades_una_clave_no_las_ve_por_otra_ruta(duena):
    """Ni la del equipo ni la personal: el permiso lo pide el dato, no la ruta que lo enseña."""
    abierto = {"fecha_limite": "2099-01-01", "estado": "PUB"}
    sembrar_licitacion("EXP-RODEO", "Contrato que ya seguimos", **abierto)
    oid = crear_equipo(duena, "Equipo con tablero")
    creada = abrir_oportunidad(duena, "EXP-RODEO", oid)
    suyo = {"organization_id": oid}
    etiqueta = exigir(duena.post("/etiquetas", params=suyo, json={"nombre": "Clave"}), 201)["id"]
    mercado = ["licitaciones:read", "competitive:read", "analytics:read"]
    _, del_equipo = _crear(duena, oid, mercado)
    mia = {"name": "Mía", "scopes": ",".join(mercado)}
    personal = exigir(duena.post("/me/keys", json=mia), 201)["api_key"]

    def denegada(resp: Any) -> None:
        assert resp.status_code == 403, (resp.request.url, resp.text)

    for token in (del_equipo, personal):
        volcado = maquina(token)
        exigir(volcado.get("/api/v1/licitaciones", params=suyo))
        denegada(volcado.get("/api/v1/licitaciones", params=suyo | {"etiqueta": etiqueta}))
        denegada(volcado.get("/api/v1/licitaciones/cursor", params=suyo | {"etiqueta": etiqueta}))
        denegada(volcado.get("/api/v1/competitive/empresas/B12345674/contra-mi", params=suyo))

    # Lo personal que solo abre la clave de una persona: sin organización, lo suyo.
    volcado = maquina(personal)
    visita = "/analytics/resumen/desde-mi-ultima-visita"
    exigir(volcado.get(f"/api/v1{visita}"))
    denegada(volcado.get(f"/api/v1{visita}", params=suyo))
    exigir(duena.get(visita, params=suyo))

    # La respuesta con sesión se guarda en caché: a la clave no le llega esa.
    ranking = suyo | {"ids": "EXP-RODEO"}
    (con_sesion,) = exigir(duena.get("/analytics/scoring", params=ranking))["opportunities"]
    assert con_sesion["pursuit_id"] == creada["id"]
    (con_clave,) = exigir(volcado.get("/api/v1/analytics/scoring", params=ranking))["opportunities"]
    assert (con_clave["pursuit_id"], con_clave["pursuit_status"]) == (None, None)
    for filtro in ("solo_elegibles", "de_mis_alertas", "exclude_con_oportunidad"):
        denegada(volcado.get("/api/v1/analytics/scoring", params=suyo | {filtro: True}))


def test_sin_leer_oportunidades_el_marco_no_dice_cual_de_los_admitidos_eres(duena):
    """Los admitidos los publica la fuente; cuál es la organización, no."""
    nif = "B11223344"  # pragma: allowlist secret -- NIF de prueba
    sembrar_licitacion("AM-CLAVE", "Acuerdo marco", estado="RES", sistema_contratacion="marco")
    for nombre, suyo in (("Rival Uno SA", "A28000001"), ("Zeta Mi Empresa SL", nif)):
        sembrar_adjudicacion("AM-CLAVE", nombre, nif=suyo, fecha_adjudicacion="2026-03-01")
    oid = crear_equipo(duena, "Equipo homologado")
    declarar_nif(duena, nif, oid)
    propias = {"name": "Mía", "scopes": "licitaciones:read"}
    personal = exigir(duena.post("/me/keys", json=propias), 201)["api_key"]
    con_tablero = _crear(duena, oid, ["licitaciones:read", "pursuits:read"])[1]

    def marco(token: str) -> dict[str, Any]:
        ruta = "/api/v1/licitaciones/AM-CLAVE/marco"
        return exigir(maquina(token).get(ruta, params={"organization_id": oid}))

    for token in (_crear(duena, oid, ["licitaciones:read"])[1], personal):
        sin_tablero = marco(token)
        assert sin_tablero["admitidos_total"] == 2
        assert (sin_tablero["identidad_conocida"], sin_tablero["organizacion_admitida"]) == (
            False,
            None,
        )
        # Ni marcada ni por el orden: la propia iría la primera.
        assert [(a["nombre"], a["es_tu_organizacion"]) for a in sin_tablero["admitidos"]] == [
            ("Rival Uno SA", False),
            ("Zeta Mi Empresa SL", False),
        ]

    entero = marco(con_tablero)
    assert entero["organizacion_admitida"] is True
    assert entero["admitidos"][0]["es_tu_organizacion"] is True


def test_el_coste_y_los_documentos_de_la_oferta_solo_con_sesion(duena):
    """Ni la del equipo ni la personal, aunque puedan leer y escribir la oportunidad."""
    sembrar_licitacion("EXP-COSTE-CLAVE", "Contrato con margen")
    oid = crear_equipo(duena, "Equipo con márgenes")
    creada = abrir_oportunidad(duena, "EXP-COSTE-CLAVE", oid)
    pursuit = f"/api/v1/pursuits/{creada['id']}"
    _, del_equipo = _crear(duena, oid, ["pursuits:read", "pursuits:write"])
    mia = {"name": "Mía", "scopes": "pursuits:read,pursuits:write"}
    personal = exigir(duena.post("/me/keys", json=mia), 201)["api_key"]

    suyo = {"organization_id": oid}
    lineas = {"expected_version": creada["version"], "lineas": []}
    for token in (del_equipo, personal):
        volcado = maquina(token)
        exigir(volcado.get(pursuit, params=suyo))
        vetadas = [
            volcado.get(f"{pursuit}/costes", params=suyo),
            volcado.put(f"{pursuit}/costes", params=suyo, json=lineas),
            volcado.get(f"{pursuit}/kit/control", params=suyo),
            volcado.put(f"{pursuit}/kit/control", params=suyo, json={}),
            volcado.get(f"{pursuit}/kit/documentos/deuc", params=suyo),
            volcado.get(f"{pursuit}/kit/documentos/deuc.docx", params=suyo),
            volcado.get(f"/api/v1/organizations/{oid}/documentos"),
            volcado.post(f"{pursuit}/adjuntos/desde-biblioteca", json={"documento_id": 1}),
        ]
        for resp in vetadas:
            assert resp.status_code == 403, resp.request.url
            assert "sesión de una persona" in resp.json()["detail"]

    cuadro = exigir(maquina(personal).get("/api/v1/pursuits/direccion", params=suyo))
    assert cuadro["preventa"] is None
    assert cuadro["margen_ponderado_eur"] is None
    assert cuadro["retrospectiva"] == []
    assert cuadro["gasto_preventa"] is None
    for ruta in ("costes", "kit/control", "kit/documentos/deuc", "kit/documentos/deuc.docx"):
        con_sesion = duena.client.get(f"{pursuit}/{ruta}", params=suyo)
        assert con_sesion.status_code == 200, con_sesion.text


def test_un_enlace_que_abre_sin_credencial_solo_lo_crea_una_persona(duena):
    """Sobreviviría a la clave que lo pidió: revocarla no lo cerraría."""
    sembrar_licitacion("EXP-ENLACE", "Contrato para el comité")
    oid = crear_equipo(duena, "Equipo con comité")
    creada = abrir_oportunidad(duena, "EXP-ENLACE", oid)
    enlaces = f"/pursuits/{creada['id']}/enlaces-compartidos"
    scopes = ["exports:read", "pursuits:read", "pursuits:write"]
    _, del_equipo = _crear(duena, oid, scopes)
    mia = {"name": "Mía", "scopes": ",".join(scopes)}
    personal = exigir(duena.post("/me/keys", json=mia), 201)["api_key"]

    suyo = {"organization_id": oid}
    for token in (del_equipo, personal):
        volcado = maquina(token)
        for resp in (
            volcado.post(f"/api/v1{enlaces}", params=suyo, json={}),
            volcado.get("/api/v1/exports/calendario/enlace"),
        ):
            assert resp.status_code == 403, resp.request.url
            assert "sesión de una persona" in resp.json()["detail"]

    exigir(duena.get("/exports/calendario/enlace"))
    enlace = exigir(duena.post(enlaces, params=suyo, json={}), 201)
    rastro = duena.get(f"/organizations/{oid}/audit").text
    assert "export.share_link_created" in rastro
    assert enlace["token"] not in rastro


def test_una_clave_lista_y_revoca_los_enlaces_de_comite(duena):
    """Con el scope de la oportunidad, y sin que la lista enseñe el enlace."""
    sembrar_licitacion("EXP-REVOCA", "Contrato con enlaces")
    oid = crear_equipo(duena, "Equipo que cierra enlaces")
    creada = abrir_oportunidad(duena, "EXP-REVOCA", oid)
    enlaces = f"/pursuits/{creada['id']}/enlaces-compartidos"
    suyo = {"organization_id": oid}
    enlace = exigir(duena.post(enlaces, params=suyo, json={}), 201)
    _, solo_lee = _crear(duena, oid, ["pursuits:read"])
    _, escribe = _crear(duena, oid, ["pursuits:read", "pursuits:write"])

    lista = maquina(solo_lee).get(f"/api/v1{enlaces}", params=suyo)
    assert [e["id"] for e in exigir(lista)["items"]] == [enlace["id"]]
    assert enlace["token"] not in lista.text

    uno = f"/api/v1{enlaces}/{enlace['id']}"
    assert maquina(solo_lee).delete(uno, params=suyo).status_code == 403
    exigir(maquina(escribe).delete(uno, params=suyo))
    [revocado] = exigir(duena.get(enlaces, params=suyo))["items"]
    assert revocado["revoked_at"] is not None


def test_quien_firma_no_sale_en_los_ajustes_que_lee_una_clave_ni_se_borra(duena):
    """La clave sigue leyendo y escribiendo el ámbito; el contacto, solo con sesión."""
    oid = crear_equipo(duena, "Equipo que firma")
    ruta = f"/organizations/{oid}/settings"
    firma = {"firmante_nombre": "Persona Firmante"}
    exigir(duena.put(ruta, json={"ccaas": [], "datos_licitador": firma}))
    mia = {"name": "Mía", "scopes": "pursuits:read,organizations:manage"}
    volcado = maquina(exigir(duena.post("/me/keys", json=mia), 201)["api_key"])

    leido = volcado.get(f"/api/v1{ruta}")
    assert exigir(leido)["datos_licitador"] is None and "Firmante" not in leido.text
    vuelta = {k: v for k, v in leido.json().items() if k in OrganizationSettings.model_fields}
    escrito = volcado.put(f"/api/v1{ruta}", json={**vuelta, "cpvs": ["72"]})
    assert escrito.status_code == 200, escrito.text
    assert "Firmante" not in escrito.text
    guardado = duena.get(ruta).json()
    assert guardado["cpvs"] == ["72"]
    assert guardado["datos_licitador"]["firmante_nombre"] == "Persona Firmante"


def test_competidores_no_ensena_lo_que_vigila_una_persona(duena):
    _, token = _crear(duena, crear_equipo(duena, "Equipo que vigila"), ["competitive:read"])
    for ruta in ("/api/v1/competitive/watchlist", "/api/v1/competitive/watchlist/movimientos"):
        assert maquina(token).get(ruta).status_code == 403, ruta


def test_rotar_conserva_la_duracion(duena):
    """La de un año volvía con 90 días, y la integración se cortaba sin avisar."""
    oid = crear_equipo(duena, "Equipo de un año")
    claves = f"/organizations/{oid}/api-keys"
    cuerpo = {"name": "CRM", "scopes": ["data:read"], "expires_days": 365}
    creada = duena.post(claves, json=cuerpo).json()
    exigir(duena.post(f"{claves}/{creada['id']}/rotate"), 201)
    (nueva,) = [f for i, f in _listado(duena, oid).items() if i != creada["id"]]
    assert str(nueva["expires_at"])[:10] >= str(creada["expires_at"])[:10]


def test_una_cuenta_desactivada_tambien_pide_rotar(duena):
    """Las dos llamadas de `POST /admin/users/{id}/deactivate`."""
    from db.users import deactivate_user
    from services.gdpr import revoke_all_api_keys_for_user

    admin = abrir_sesion("claves-baja-admin@example.com")
    oid = crear_equipo(duena, "Equipo con baja", admin=admin)
    key_id, token = _crear(admin, oid)

    deactivate_user(admin.user_id)
    revoke_all_api_keys_for_user(admin.user_id)

    assert maquina(token).get("/api/v1/pursuits").status_code == 200
    assert _listado(duena, oid)[key_id]["creator_left"] is True


def test_una_invitacion_vieja_que_baja_de_rol_traspasa_las_claves(duena):
    from db.database import connect
    from db.repositories.organizations import OrganizationRepository
    from services.organizations import create_invitation

    persona = abrir_sesion("claves-invitada@example.com")
    oid = crear_equipo(duena, "Equipo con invitación")
    create_invitation(duena.user_id, oid, persona.email, "member")
    invitar(duena, oid, persona, "admin")
    key_id, _ = _crear(persona, oid)

    OrganizationRepository().accept_invitations_for_email(persona.email, persona.user_id)

    with connect() as c:
        fila = c.execute("SELECT user_id FROM api_keys WHERE id = %s", (key_id,)).fetchone()
    assert fila[0] == duena.user_id


def test_el_script_de_rotacion_no_toca_la_del_equipo(duena):
    from db.repositories.api_keys import ApiKeyRepository

    _, token = _crear(duena, crear_equipo(duena, "Equipo del script"))
    repo, clave = ApiKeyRepository(), ("Volcado al CRM", duena.user_id)
    assert repo.scopes_por_nombre(*clave) is None
    assert repo.expirar_por_nombre(*clave, "2020-01-01T00:00:00+00:00", salvo_hash="otra") == 0
    assert maquina(token).get("/api/v1/pursuits").status_code == 200


def test_la_clave_no_hereda_el_rol_de_quien_la_creo(duena):
    """La creó la dueña, pero trabaja como un miembro: no gestiona el equipo."""
    from services.organizations import resolve_organization
    from shared.tenant_context import limitar_a_organizacion

    oid = crear_equipo(duena, "Equipo con rol")
    assert resolve_organization(duena.user_id, oid) == (oid, "owner")

    try:
        limitar_a_organizacion(oid)
        assert resolve_organization(duena.user_id, None) == (oid, "member")
    finally:
        limitar_a_organizacion(None)


def test_cambiar_la_contrasena_no_corta_la_integracion(duena):
    from db.database import connect
    from db.password_reset import _revocar_credenciales

    _, del_equipo = _crear(duena, crear_equipo(duena, "Equipo que sigue"))
    personal = duena.post("/me/keys", json={"name": "Mía"}).json()["api_key"]

    with connect() as conn:
        _revocar_credenciales(conn, duena.user_id)

    assert maquina(personal).get("/api/v1/licitaciones").status_code == 401
    assert maquina(del_equipo).get("/api/v1/licitaciones").status_code == 200


def test_sin_nadie_que_la_gestione_la_clave_se_apaga(duena):
    from db.database import connect
    from db.repositories.api_keys import traspasar_claves_de_organizacion

    miembro = abrir_sesion("claves-miembro@example.com")
    _, token = _crear(duena, crear_equipo(duena, "Equipo sin relevo", member=miembro))

    with connect() as conn:
        assert traspasar_claves_de_organizacion(conn, duena.user_id) == 1

    assert maquina(token).get("/api/v1/licitaciones").status_code == 401


def test_solo_owner_y_admin_gestionan_y_solo_las_suyas(duena):
    miembro = abrir_sesion("claves-lector@example.com")
    ajena = abrir_sesion("claves-ajena@example.com")
    oid = crear_equipo(duena, "Equipo cerrado", member=miembro)
    otra = crear_equipo(ajena, "Equipo ajeno")
    key_id, _ = _crear(duena, oid)

    cuerpo = {"name": "Intento", "scopes": ["data:read"]}
    for intrusa in (miembro, ajena):
        exigir(intrusa.get(f"/organizations/{oid}/api-keys"), 403)
        exigir(intrusa.post(f"/organizations/{oid}/api-keys", json=cuerpo), 403)
        exigir(intrusa.delete(f"/organizations/{oid}/api-keys/{key_id}"), 403)
    # Con su propia organización en la ruta tampoco alcanza la de otra.
    exigir(ajena.delete(f"/organizations/{otra}/api-keys/{key_id}"), 404)
    exigir(ajena.post(f"/organizations/{otra}/api-keys/{key_id}/rotate"), 404)
    # Ni la dueña por la puerta de las personales.
    exigir(duena.delete(f"/me/keys/{key_id}"), 404)
    exigir(duena.post("/me/keys/rotate", params={"key_id": key_id}), 404)


def test_lo_que_no_se_puede_crear(duena):
    oid = crear_equipo(duena, "Equipo con límites")

    for scopes in ([], ["*"], ["account:read"], ["organizations:manage"], ["admin:write"]):
        resp = duena.post(f"/organizations/{oid}/api-keys", json={"name": "X", "scopes": scopes})
        assert resp.status_code == 422, (scopes, resp.text)

    ruta = f"/organizations/{duena.organization_id}/api-keys"
    personal = duena.post(ruta, json={"name": "X", "scopes": ["data:read"]})
    assert "Mi perfil" in exigir(personal, 403)["detail"]


def test_hay_un_tope_de_claves_vivas(duena):
    """Por persona y por organización; al llegar, se revoca una para crear otra."""
    oid = crear_equipo(duena, "Equipo con muchas claves")
    del_equipo = f"/organizations/{oid}/api-keys"
    for ruta, cuerpo, rotar in (
        ("/me/keys", {"name": "X"}, "/me/keys/rotate?key_id={}"),
        (del_equipo, {"name": "X", "scopes": ["data:read"]}, del_equipo + "/{}/rotate"),
    ):
        una, *_ = [
            exigir(duena.post(ruta, json=cuerpo), 201)["id"] for _ in range(MAX_CLAVES_VIVAS)
        ]
        assert "Revoca" in exigir(duena.post(ruta, json=cuerpo), 409)["detail"]
        # Rotar deja dos vivas durante la gracia: también cuenta.
        exigir(duena.post(rotar.format(una)), 409)
        exigir(duena.delete(f"{ruta}/{una}"), 204)
        exigir(duena.post(ruta, json=cuerpo), 201)
