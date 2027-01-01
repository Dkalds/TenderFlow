"""Sesiones de ``db/sessions.py``: ventana deslizante, techo absoluto y revocación.

* ``expires_at`` es el plazo de inactividad: se renueva a ``now + ventana`` con cada
  petición validada que pase el throttle.
* ``created_at + SESSION_ABSOLUTE_DAYS`` es el techo que ninguna renovación supera.
* ``remember`` alarga la ventana con el mismo techo, sin columna propia.
* ``require_recent_session`` mira ``created_at`` y ``mfa_verified_at``, que la renovación
  no toca.

Quién es el principal y qué sesiones no valen: ``tests/test_sessions_principal.py``.
"""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import NamedTuple

import pytest
from fastapi import HTTPException

import db.sessions as sesiones
from api.routes.dual_auth import require_recent_session
from config.settings import settings
from db.database import connect
from db.users import deactivate_user
from tests.usuarios import crear_usuario

_VALID_PASSWORD = "P@ssw0rd1234"  # pragma: allowlist secret


class _Fila(NamedTuple):
    creada: datetime
    caduca: datetime
    vista: datetime
    revocada: int
    mfa: str | None


def _crear(email: str = "user@example.com", *, remember: bool = False) -> str:
    return sesiones.create_session(crear_usuario(email), remember=remember)


def _fila(token: str) -> _Fila:
    with connect() as c:
        fila = c.execute(
            "SELECT created_at, expires_at, last_seen_at, revoked, mfa_verified_at "
            "FROM sessions WHERE token_hash = %s",
            (sesiones._hash_token(token),),
        ).fetchone()
    assert fila is not None
    return _Fila(*(datetime.fromisoformat(marca) for marca in fila[:3]), *fila[3:])


def _envejecer(token: str, **marcas: datetime) -> None:
    """Reescribe esas marcas de tiempo, como las dejaría una sesión tras días de uso."""
    columnas = ", ".join(f"{columna} = %s" for columna in marcas)
    with connect() as c:
        c.execute(
            f"UPDATE sessions SET {columnas} WHERE token_hash = %s",  # noqa: S608 — columnas fijadas por el test
            (*(marca.isoformat() for marca in marcas.values()), sesiones._hash_token(token)),
        )


# ── La ventana con la que nace ───────────────────────────────────────────────


def test_nace_con_la_ventana_de_inactividad(tmp_db: object) -> None:
    fila = _fila(_crear())

    assert fila.caduca - fila.creada == timedelta(hours=settings.SESSION_IDLE_HOURS)
    assert fila.caduca < fila.creada + timedelta(days=settings.SESSION_ABSOLUTE_DAYS)
    assert fila.vista == fila.creada


@pytest.mark.parametrize(("recordar", "ventana"), [(90, 30), (7, 7)], ids=["techo", "cabe"])
def test_remember_alarga_la_ventana_hasta_el_techo(
    tmp_db: object, monkeypatch: pytest.MonkeyPatch, recordar: int, ventana: int
) -> None:
    monkeypatch.setattr(settings, "SESSION_REMEMBER_DAYS", recordar)
    monkeypatch.setattr(settings, "SESSION_ABSOLUTE_DAYS", 30)

    fila = _fila(_crear(remember=True))

    assert fila.caduca - fila.creada == timedelta(days=ventana)


# ── Renovación ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("creada_hace", "vista_hace", "caduca_en"),
    [
        (timedelta(minutes=10), timedelta(minutes=10), timedelta(hours=1)),
        # Las de antes de la ventana deslizante, con TTL fijo de 24 h, sin migración.
        (timedelta(hours=20), timedelta(hours=2), timedelta(hours=4)),
    ],
    ids=["deslizante", "con TTL fijo"],
)
def test_pasado_el_throttle_la_caducidad_vuelve_a_ahora_mas_la_ventana(
    tmp_db: object, creada_hace: timedelta, vista_hace: timedelta, caduca_en: timedelta
) -> None:
    token = _crear()
    ahora = datetime.now(UTC)
    _envejecer(
        token,
        created_at=ahora - creada_hace,
        last_seen_at=ahora - vista_hace,
        expires_at=ahora + caduca_en,
    )

    principal = sesiones.validate_session_principal(token)

    fila = _fila(token)
    assert fila.caduca >= ahora + timedelta(hours=settings.SESSION_IDLE_HOURS)
    assert fila.vista >= ahora
    # La respuesta lleva el plazo ya renovado, no el que se leyó.
    assert principal is not None
    assert datetime.fromisoformat(principal["expires_at"]) == fila.caduca


def test_dentro_del_throttle_no_se_escribe(tmp_db: object) -> None:
    token = _crear()
    antes = _fila(token)

    assert sesiones.validate_session_principal(token) is not None

    assert _fila(token) == antes


def test_renovacion_no_supera_el_techo(tmp_db: object) -> None:
    """A una hora del techo, ``now + 24 h`` se recorta a ``created_at + techo``."""
    token = _crear()
    ahora = datetime.now(UTC)
    creada = ahora - timedelta(days=settings.SESSION_ABSOLUTE_DAYS) + timedelta(hours=1)
    _envejecer(
        token,
        created_at=creada,
        last_seen_at=ahora - timedelta(minutes=10),
        expires_at=ahora + timedelta(minutes=30),
    )

    assert sesiones.validate_session_principal(token) is not None

    fila = _fila(token)
    assert fila.creada == creada
    assert fila.caduca == creada + timedelta(days=settings.SESSION_ABSOLUTE_DAYS)


def test_remember_renueva_con_su_propia_ventana(
    tmp_db: object, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Se reconoce en la fila: ``expires_at - last_seen_at`` sigue siendo de 7 días."""
    monkeypatch.setattr(settings, "SESSION_REMEMBER_DAYS", 7)
    monkeypatch.setattr(settings, "SESSION_ABSOLUTE_DAYS", 30)
    token = _crear(remember=True)
    ahora = datetime.now(UTC)
    _envejecer(token, last_seen_at=ahora - timedelta(days=1), expires_at=ahora + timedelta(days=6))

    assert sesiones.validate_session_principal(token) is not None

    assert _fila(token).caduca >= ahora + timedelta(days=7)


def test_renovacion_no_toca_created_at_ni_mfa_verified_at(tmp_db: object) -> None:
    token = _crear()
    sesiones.mark_session_mfa_verified(token)
    antes = _fila(token)
    assert antes.mfa
    _envejecer(token, last_seen_at=datetime.now(UTC) - timedelta(minutes=10))

    principal = sesiones.validate_session_principal(token)

    despues = _fila(token)
    assert (despues.creada, despues.mfa) == (antes.creada, antes.mfa)
    assert principal is not None
    assert datetime.fromisoformat(principal["authenticated_at"]) == antes.creada
    assert principal["mfa_verified_at"] == antes.mfa


# ── Lo que deja de valer ─────────────────────────────────────────────────────


def test_mas_alla_del_techo_se_revoca_aunque_este_fresca(tmp_db: object) -> None:
    token = _crear()
    ahora = datetime.now(UTC)
    _envejecer(
        token,
        created_at=ahora - timedelta(days=settings.SESSION_ABSOLUTE_DAYS + 1),
        last_seen_at=ahora - timedelta(seconds=5),
        expires_at=ahora + timedelta(hours=12),
    )

    assert sesiones.validate_session_principal(token) is None
    assert _fila(token).revocada


def test_require_recent_session_sigue_exigiendo_login_reciente(tmp_db: object) -> None:
    """Una sesión viva por renovación no es una sesión recién autenticada."""
    dependencia = require_recent_session()
    token = _crear()
    principal = sesiones.validate_session_principal(token)
    assert principal is not None
    ctx = asyncio.run(dependencia({**principal, "auth_method": "session"}))
    assert ctx["user_id"] == principal["user_id"]

    ahora = datetime.now(UTC)
    _envejecer(
        token,
        created_at=ahora - timedelta(seconds=settings.SENSITIVE_ACTION_MAX_AGE_SECONDS + 60),
        last_seen_at=ahora - timedelta(minutes=10),
        expires_at=ahora + timedelta(hours=1),
    )
    vieja = sesiones.validate_session_principal(token)
    assert vieja is not None, "sigue siendo una sesión válida"

    with pytest.raises(HTTPException) as excinfo:
        asyncio.run(dependencia({**vieja, "auth_method": "session"}))
    assert excinfo.value.status_code == 403
    assert "Reauthenticate" in str(excinfo.value.detail)


def test_purge_borra_sesiones_mas_alla_del_techo(tmp_db: object) -> None:
    ahora = datetime.now(UTC)
    _envejecer(
        _crear(),
        created_at=ahora - timedelta(days=settings.SESSION_ABSOLUTE_DAYS + 31),
        expires_at=ahora + timedelta(days=1),  # fecha retocada: el techo manda igual
    )

    assert sesiones.purge_expired_sessions() == 1
    with connect() as c:
        assert c.execute("SELECT 1 FROM sessions").fetchone() is None


@pytest.mark.parametrize("fin", ["expires_at", "revoked_at"])
def test_purge_borra_las_caducadas_y_las_revocadas_hace_mas_de_30_dias(
    tmp_db: object, fin: str
) -> None:
    viva, hace_29, hace_31 = (_crear(f"u{i}@example.com") for i in range(3))
    ahora = datetime.now(UTC)
    if fin == "revoked_at":
        sesiones.revoke_session(hace_29)
        sesiones.revoke_session(hace_31)
    _envejecer(hace_29, **{fin: ahora - timedelta(days=29)})
    _envejecer(hace_31, **{fin: ahora - timedelta(days=31)})

    assert sesiones.purge_expired_sessions() == 1
    with connect() as c:
        quedan = {fila[0] for fila in c.execute("SELECT token_hash FROM sessions").fetchall()}
    assert quedan == {sesiones._hash_token(viva), sesiones._hash_token(hace_29)}


def test_purge_cuenta_desde_el_alta_la_revocada_que_no_dice_cuando(tmp_db: object) -> None:
    reciente, antigua = (_crear(f"u{i}@example.com") for i in range(2))
    _envejecer(antigua, created_at=datetime.now(UTC) - timedelta(days=31))
    with connect() as c:
        c.execute("UPDATE sessions SET revoked = 1")

    assert sesiones.purge_expired_sessions() == 1
    assert _fila(reciente).revocada == 1


def test_purge_no_conserva_las_revocadas_de_una_cuenta_cerrada(tmp_db: object) -> None:
    """Su IP y su navegador ya no sirven para reconocer a nadie."""
    user_id = crear_usuario("cerrada@example.com")
    sesiones.create_session(user_id)
    deactivate_user(user_id)
    sesiones.revoke_all_sessions(user_id)

    assert sesiones.purge_expired_sessions() == 1


def test_revocar_es_idempotente_y_no_alcanza_a_otros_usuarios(tmp_db: object) -> None:
    ana, eva = crear_usuario("ana@example.com"), crear_usuario("eva@example.com")
    una, otra, de_eva = (sesiones.create_session(uid) for uid in (ana, ana, eva))
    assert len({una, otra, de_eva}) == 3

    def activas(user_id: int) -> set[str]:
        return {s["token_hash"] for s in sesiones.list_active_sessions(user_id)}

    # Se guarda el hash: con la tabla en la mano no se entra en ninguna cuenta.
    assert activas(ana) == {sesiones._hash_token(una), sesiones._hash_token(otra)}
    assert activas(ana).isdisjoint({una, otra})

    sesiones.revoke_session("no-existe")
    sesiones.revoke_session(una)
    sesiones.revoke_session(una)
    assert activas(ana) == {sesiones._hash_token(otra)}

    sesiones.create_session(ana)
    assert sesiones.revoke_all_sessions(ana) == 2
    assert activas(ana) == set()
    assert activas(eva) == {sesiones._hash_token(de_eva)}


# ── La cookie ────────────────────────────────────────────────────────────────


def test_session_max_age_seconds_es_el_techo(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "SESSION_ABSOLUTE_DAYS", 2)
    assert sesiones.session_max_age_seconds() == 2 * 86_400


def test_login_remember_alarga_la_sesion_y_la_cookie_dura_el_techo(client) -> None:
    credenciales = {"email": "recordar@example.com", "password": _VALID_PASSWORD}
    alta = client.post("/api/v1/auth/register", json=credenciales)
    assert alta.status_code == 201, alta.text

    def ventana(**campos: bool) -> timedelta:
        login = client.post("/api/v1/auth/login", json={**credenciales, **campos})
        assert login.status_code == 200, login.text
        # La cookie dura lo máximo que la sesión podría durar en ambos casos.
        (cookie,) = (c for c in login.headers.get_list("set-cookie") if c.startswith("session="))
        assert f"max-age={settings.SESSION_ABSOLUTE_DAYS * 86_400};" in f"{cookie.lower()};"
        fila = _fila(login.cookies["session"])
        return fila.caduca - fila.creada

    corta = timedelta(hours=settings.SESSION_IDLE_HOURS)
    assert ventana() == corta
    assert corta < ventana(remember=True) <= timedelta(days=settings.SESSION_ABSOLUTE_DAYS)
