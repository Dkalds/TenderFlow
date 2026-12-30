"""ADR-030: cambiar de correo no pierde los datos.

Por la API con sesión real, porque la clave ``user_key`` se deriva del correo de
la sesión y es esa derivación la que cambia. La paridad de la clave entre SQL y
Python está en ``tests/test_identidad_user_id_integration.py``.
"""

from __future__ import annotations

import io
import json
import zipfile
from dataclasses import replace

import pytest

from db.database import connect, now_utc_iso
from db.notifications import insert_user_notification
from db.repositories.watchlist import WatchlistRepository
from db.saved_filters import list_saved_filters
from db.watchlist_empresas import WatchlistEmpresaEntry, add_entry, list_entries, remove_entry
from services.gdpr import anonymize_user_data
from services.notifications import modo_email_de
from shared.identity import user_key_from_email
from tests.escenarios import PASSWORD, Sesion, abrir_sesion
from tests.follows_comun import crear_empresa
from tests.usuarios import crear_usuario, crear_usuario_con_organizacion

_EMAIL_VIEJO = "Persona.Antes@Example.com"
_EMAIL_NUEVO = "persona.despues@example.com"


@pytest.fixture()
def sesion(client) -> Sesion:
    return abrir_sesion(_EMAIL_VIEJO, client)


def _cambiar_email(user_id: int) -> None:
    """La API no tiene ese flujo (``tests/test_user_email_change_guard.py``)."""
    with connect() as c:
        c.execute("UPDATE users SET email = %s WHERE id = %s", (_EMAIL_NUEVO, user_id))


def _con_correo_nuevo(sesion: Sesion) -> Sesion:
    _cambiar_email(sesion.user_id)
    login = sesion.client.post(
        "/api/v1/auth/login", json={"email": _EMAIL_NUEVO, "password": PASSWORD}
    )
    assert login.status_code == 200, login.text
    return replace(sesion, csrf=str(login.cookies["csrf_token"]), email=_EMAIL_NUEVO)


def _contar(tabla: str, user_id: int) -> int:
    with connect() as c:
        row = c.execute(
            f"SELECT COUNT(*) FROM {tabla} WHERE user_id = %s",  # noqa: S608
            (user_id,),
        ).fetchone()
    return int(row[0])


def test_lectura_dual_sirve_filas_sin_user_id_solo_a_su_dueno(tmp_db):
    """Una fila sin ``user_id`` es de quien tiene hoy el correo de su clave. Una con id no
    la hereda quien registra después el correo que su dueño dejó."""
    correo = "ñandú@example.es"
    user_id, org = crear_usuario_con_organizacion(correo)
    clave = user_key_from_email(correo, user_id)
    with connect() as c:
        c.execute(
            "INSERT INTO watchlist_items (user_key, id_externo, created_at, organization_id, "
            "visibility) VALUES (%s, 'LIC-LEGACY', %s, %s, 'private')",
            (clave, now_utc_iso(), org),
        )
        c.execute(
            "INSERT INTO saved_filters (user_key, name, filters_json, created_at, "
            "organization_id, visibility) VALUES (%s, 'Vista legacy', '{}', %s, %s, 'private')",
            (clave, now_utc_iso(), org),
        )

    repo = WatchlistRepository()
    assert [i["id_externo"] for i in repo.list_items(user_id, org)] == ["LIC-LEGACY"]
    assert [f["name"] for f in list_saved_filters(org, user_id=user_id)] == ["Vista legacy"]

    with connect() as c:
        c.execute("UPDATE watchlist_items SET user_id = %s WHERE user_key = %s", (user_id, clave))
    _cambiar_email(user_id)
    heredero = crear_usuario(correo)
    assert user_key_from_email(correo, heredero) == clave
    assert repo.list_items(heredero, org) == []


def test_watchlist_empresas_sobrevive_al_cambio_de_correo(tmp_db):
    """Escrita con el correo antiguo, se lee, no se duplica y se borra después del cambio."""
    user_id, org = crear_usuario_con_organizacion(_EMAIL_VIEJO)
    empresa_id = crear_empresa("BETA")
    entrada = WatchlistEmpresaEntry(user_id=user_id, empresa_id=empresa_id, organization_id=org)

    assert add_entry(entrada) is not None
    _cambiar_email(user_id)
    assert add_entry(entrada) is None
    assert [e["empresa_id"] for e in list_entries(user_id, org)] == [empresa_id]
    # Otro usuario del mismo equipo no la ve (es privada) ni la borra.
    otro = crear_usuario("otra.persona@example.com")
    assert list_entries(otro, org) == []
    assert remove_entry(otro, empresa_id, org) is False
    assert remove_entry(user_id, empresa_id, org) is True


def test_cambiar_de_email_conserva_todo(sesion):
    user_id = sesion.user_id
    clave_vieja = user_key_from_email(_EMAIL_VIEJO, user_id)
    pesos = {"afinidad": 50, "importe": 30, "plazo": 20}

    for respuesta, esperado in (
        (sesion.post("/watchlist/items", json={"id_externo": "LIC-1"}), 201),
        (sesion.post("/watchlist/rules", json={"keyword": "sap", "nombre": "R"}), 201),
        (sesion.post("/saved-filters", json={"name": "Mi vista", "filters_json": "{}"}), 201),
        (sesion.put("/me/profile", json={"weights": pesos}), 200),
        (sesion.post("/radar/dismissals", json={"id_externo": "LIC-2"}), 201),
    ):
        assert respuesta.status_code == esperado, respuesta.text
    # La alerta la escribe un job, no una ruta, con las dos identidades.
    assert insert_user_notification(
        user_key=clave_vieja,
        user_id=user_id,
        type_="rule_match",
        title="Alerta",
        body=None,
        licitacion_id="LIC-3",
        organization_id=sesion.organization_id,
    )
    # Sin escritor en la app: la preferencia se siembra por SQL.
    with connect() as c:
        c.execute(
            "INSERT INTO user_event_prefs (user_key, user_id, event_type, modo, updated_at) "
            "VALUES (%s, %s, 'pursuit.assigned', 'off', %s)",
            (clave_vieja, user_id, now_utc_iso()),
        )

    nueva = _con_correo_nuevo(sesion)
    assert user_key_from_email(_EMAIL_NUEVO, user_id) != clave_vieja

    def items(ruta: str, campo: str) -> list[str]:
        return [i[campo] for i in nueva.get(ruta).json()["items"]]

    assert items("/watchlist/items", "id_externo") == ["LIC-1"]
    assert items("/watchlist/rules", "nombre") == ["R"]
    assert items("/saved-filters", "name") == ["Mi vista"]
    perfil = nueva.get("/me/profile").json()
    assert perfil["weights"] == pesos
    assert perfil["inherited"] is False
    assert nueva.get("/radar/dismissals").json()["ids"] == ["LIC-2"]
    alertas = nueva.get("/notifications").json()["alerts"]
    assert [a["licitacion_id"] for a in alertas] == ["LIC-3"]
    assert modo_email_de("pursuit.assigned", user_id=user_id) == "off"

    # El export GDPR también cubre lo guardado bajo el correo anterior.
    export = nueva.get("/me/data")
    assert export.status_code == 200, export.text
    with zipfile.ZipFile(io.BytesIO(export.content)) as zf:
        assert [i["id_externo"] for i in json.loads(zf.read("watchlist_items.json"))] == ["LIC-1"]
        (perfil_exportado,) = json.loads(zf.read("perfiles_scoring.json"))
        assert perfil_exportado["importe_min"] is None
        assert len(json.loads(zf.read("notificaciones.json"))) == 1


def test_escribir_tras_el_cambio_no_duplica(sesion):
    """Repetir una escritura con la clave nueva actualiza la fila, no la clona."""
    user_id = sesion.user_id
    tablas = ("watchlist_items", "saved_filters", "user_profiles", "radar_dismissals")

    def escribir(s: Sesion, filtros: str, importe_min: int) -> None:
        for respuesta in (
            s.post("/watchlist/items", json={"id_externo": "LIC-1"}),
            s.post("/saved-filters", json={"name": "Mi vista", "filters_json": filtros}),
            s.put("/me/profile", json={"importe_min": importe_min}),
            s.post("/radar/dismissals", json={"id_externo": "LIC-2"}),
        ):
            assert respuesta.is_success, respuesta.text

    escribir(sesion, "{}", 1)
    nueva = _con_correo_nuevo(sesion)
    escribir(nueva, '{"q": "x"}', 2)

    assert {t: _contar(t, user_id) for t in tablas} == dict.fromkeys(tablas, 1)
    assert nueva.get("/me/profile").json()["importe_min"] == 2
    assert nueva.get("/saved-filters").json()["items"][0]["filters_json"] == '{"q": "x"}'

    # Y el borrado GDPR se lleva lo de las dos claves.
    anonymize_user_data(user_key_from_email(_EMAIL_NUEVO, user_id), user_id=user_id)
    assert {t: _contar(t, user_id) for t in tablas} == dict.fromkeys(tablas, 0)


def test_cambiar_de_email_conserva_seguimientos_y_digest_pendiente(sesion):
    """CU-03 (seguir un expediente) y el digest de CU-04 (ADR-030, v181).

    Seguir otra vez lo mismo no lo duplica —antes la clave nueva no chocaba con el
    ``UNIQUE`` por la antigua— y el digest que encoló el job con la clave antigua
    sigue saliendo con los criterios de su regla.
    """
    user_id = sesion.user_id
    seguir = {"target_type": "licitacion", "target_id": "LIC-9"}
    assert sesion.post("/follows", json=seguir).status_code == 201
    regla = sesion.post("/watchlist/rules", json={"keyword": "sap", "nombre": "R"})
    assert regla.status_code == 201, regla.text
    regla_id = int(regla.json()["id"])

    # El job de reglas encola con la clave guardada en la regla.
    with connect() as c:
        fila = c.execute("SELECT user_key FROM watchlist_rules WHERE id = %s", (regla_id,))
        clave_regla = str(fila.fetchone()[0])
    assert clave_regla == user_key_from_email(_EMAIL_VIEJO, user_id)
    repo = WatchlistRepository()
    assert repo.store_pending_digest(
        user_key=clave_regla,
        user_id=user_id,
        recipient=_EMAIL_VIEJO,
        entry_id=regla_id,
        licitacion_id="LIC-9",
        frequency="daily",
        matched_at=now_utc_iso(),
    )

    nueva = _con_correo_nuevo(sesion)

    assert nueva.post("/follows", json=seguir).status_code == 201
    assert [f["target_id"] for f in nueva.get("/follows").json()["items"]] == ["LIC-9"]
    assert _contar("follows", user_id) == 1
    pendientes = [d for d in repo.load_pending_digests("daily") if d["entry_id"] == regla_id]
    assert [(d["licitacion_id"], d["rule_nombre"], d["keyword"]) for d in pendientes] == [
        ("LIC-9", "R", "sap")
    ]
