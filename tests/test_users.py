"""``db.users`` contra Postgres: cuentas OAuth, listado, baja, anonimización y accesos."""

from __future__ import annotations

from typing import Any

import pytest

from db.database import connect, now_utc_iso
from db.sessions import create_session
from db.users import (
    anonymize_user,
    create_user,
    deactivate_user,
    get_or_create_oauth_user,
    get_user_by_email,
    get_user_by_id,
    is_admin,
    list_users,
    log_access,
    reactivate_user,
    set_admin,
    ultimo_uso,
)
from db.watchlist import list_entries_por_clave
from shared.identity import user_key_from_email

pytestmark = pytest.mark.usefixtures("tmp_db")


def _cuenta(nombre: str = "ana", display_name: str | None = None) -> int:
    return get_or_create_oauth_user(
        email=f"{nombre}@example.com",
        oauth_provider="google",
        oauth_sub=f"sub_{nombre}",
        display_name=display_name,
    )


def _accesos() -> list[tuple[Any, ...]]:
    with connect() as c:
        filas = c.execute(
            "SELECT user_id, auth_method, email, logged_in_at IS NOT NULL FROM access_log ORDER BY id"
        ).fetchall()
    return [tuple(f) for f in filas]


def test_cada_identidad_oauth_es_una_sola_cuenta():
    uid = _cuenta("alice", "Alice")
    assert _cuenta("alice", "Alice") == uid
    assert _cuenta("bob") != uid

    por_id, por_correo = get_user_by_id(uid), get_user_by_email("alice@example.com")
    assert por_id is not None
    assert por_correo is not None
    assert (por_id["email"], por_id["display_name"]) == ("alice@example.com", "Alice")
    assert (por_id["oauth_provider"], por_correo["oauth_sub"]) == ("google", "sub_alice")
    assert get_user_by_id(9999) is None
    assert get_user_by_email("nope@example.com") is None


def test_el_correo_tal_cual_gana_al_escrito_en_minusculas():
    """Dos cuentas heredadas pueden diferir solo en la capitalización."""
    heredada = create_user(email="Ana@Empresa.example", password_hash="x")
    nueva = create_user(email="ana@empresa.example", password_hash="x")

    def _cual(correo: str) -> int | None:
        cuenta = get_user_by_email(correo, o_en_minusculas=True)
        return cuenta["id"] if cuenta else None

    assert _cual("Ana@Empresa.example") == heredada
    assert _cual("ana@empresa.example") == nueva
    assert _cual("ANA@Empresa.example") == nueva
    assert get_user_by_email("ANA@Empresa.example") is None

    deactivate_user(heredada)
    assert _cual("Ana@Empresa.example") == nueva
    deactivate_user(nueva)
    assert _cual("Ana@Empresa.example") is None


def test_existing_email_links_oauth():
    with connect() as c:
        previa = c.execute(
            "INSERT INTO users (email, created_at) VALUES (%s, %s) RETURNING id",
            ("ana@example.com", now_utc_iso()),
        ).fetchone()[0]

    assert _cuenta("ana") == previa
    cuenta = get_user_by_id(previa)
    assert cuenta is not None
    assert (cuenta["oauth_provider"], cuenta["oauth_sub"]) == ("google", "sub_ana")


class TestListUsers:
    def test_lista_con_su_ultimo_acceso_y_respeta_el_limite(self):
        assert list_users() == []
        ids = [_cuenta(f"u{i}") for i in range(5)]
        log_access(auth_method="google", user_id=ids[4])

        usuarios = {u["id"]: u for u in list_users()}
        assert set(usuarios) == set(ids)
        assert usuarios[ids[4]]["email"] == "u4@example.com"
        assert usuarios[ids[4]]["last_access"] is not None
        assert usuarios[ids[0]]["last_access"] is None
        assert len(list_users(limit=2)) == 2

    def test_el_ultimo_uso_cuenta_la_sesion_que_se_renueva_sin_volver_a_entrar(self):
        renueva, entra_hoy = _cuenta("renueva"), _cuenta("entra")
        for uid in (renueva, entra_hoy):
            create_session(uid)
            log_access(auth_method="google", user_id=uid)
        with connect() as c:
            c.execute(
                "UPDATE access_log SET logged_in_at = '2026-11-01T09:00:00+00:00' "
                "WHERE user_id = %s",
                (renueva,),
            )
            c.execute(
                "UPDATE sessions SET last_seen_at = '2999-01-01T09:00:00+00:00' WHERE user_id = %s",
                (renueva,),
            )

        usuarios = list_users()

        assert [u["id"] for u in usuarios] == [renueva, entra_hoy]
        assert usuarios[0]["last_access"] == "2026-11-01T09:00:00+00:00"
        assert usuarios[0]["ultimo_uso"] == "2999-01-01T09:00:00+00:00"
        assert ultimo_uso(renueva) == usuarios[0]["ultimo_uso"]
        assert ultimo_uso(_cuenta("nunca")) is None


def test_la_baja_oculta_la_cuenta_conserva_sus_accesos_y_se_revierte():
    uid, otra = _cuenta(), _cuenta("otra")
    log_access(auth_method="google", user_id=uid)

    deactivate_user(uid)
    primera = get_user_by_id(uid, include_deactivated=True)
    deactivate_user(uid)  # ni repetirla ni darla sobre quien no existe es un error
    deactivate_user(9999)

    assert get_user_by_id(uid) is None
    assert [u["id"] for u in list_users()] == [otra]
    oculta = get_user_by_id(uid, include_deactivated=True)
    assert primera is not None and oculta is not None
    assert oculta["deactivated_at"] is not None
    assert oculta["deactivated_at"] == primera["deactivated_at"]
    assert len(_accesos()) == 1

    reactivate_user(uid)
    assert {u["id"] for u in list_users()} == {uid, otra}


def test_anonimizar_borra_la_pii_y_conserva_el_esqueleto_de_auditoria():
    uid = _cuenta(display_name="Ana")
    log_access(auth_method="google", user_id=uid)
    with connect() as c:  # las filas antiguas sí llevaban el correo
        c.execute("UPDATE access_log SET email = 'ana@example.com'")
        c.execute("UPDATE users SET password_hash = 'hash-de-prueba'")  # pragma: allowlist secret

    anonymize_user(uid)

    cuenta = get_user_by_id(uid, include_deactivated=True)
    assert cuenta is not None
    assert (cuenta["email"], cuenta["display_name"], cuenta["oauth_sub"]) == (None, None, None)
    assert cuenta["deactivated_at"] is not None
    with connect() as c:
        assert c.execute("SELECT password_hash FROM users").fetchone()[0] is None
    assert _accesos() == [(uid, "google", None, True)]


def test_dar_y_quitar_admin():
    uid = _cuenta()
    assert is_admin(uid) is False
    set_admin(uid, True)
    assert is_admin(uid) is True
    set_admin(uid, False)
    assert is_admin(uid) is False


def test_watchlist_with_user_id():
    """Quien lee por la clave literal, como el job de instancia, ve la fila del usuario.

    La columna ``user_key`` la deriva la base del correo (v181).
    """
    uid = _cuenta("wl")
    with connect() as c:
        c.execute(
            "INSERT INTO watchlist_cpv (user_key, cpv_prefix, keyword, user_id, created_at) "
            "VALUES (clave_legada_de_usuario(%s), %s, %s, %s, %s)",
            (uid, "72", "sap", uid, now_utc_iso()),
        )

    items = list_entries_por_clave(user_key_from_email("wl@example.com", uid))

    assert [(i["cpv_prefix"], i["keyword"]) for i in items] == [("72", "sap")]


def test_cada_acceso_es_una_fila_sin_correo():
    uid = _cuenta()
    log_access(auth_method="oauth", user_id=uid)
    log_access(auth_method="password")
    log_access(auth_method="password")

    password = (None, "password", None, True)
    assert _accesos() == [(uid, "oauth", None, True), password, password]
