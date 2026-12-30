"""Tests para services/gdpr.py — exportación, anonimización y gestión GDPR."""

from __future__ import annotations

import json
from datetime import date

from db.database import connect, now_utc_iso

#: Caducidad de las claves sembradas: una clave activa sin ella viola v183.
_CADUCA = "2099-01-01T00:00:00+00:00"


def _seed_user_and_key(db_mod, *, user_id: int = 1, key_id: int = 1, key_hash: str = "hash1"):
    """Inserta un usuario y una API key vinculada."""
    with connect() as c:
        c.execute(
            "INSERT INTO users (id, email, created_at) VALUES (%s, %s, %s)",
            (user_id, f"u{user_id}@test.com", now_utc_iso()),
        )
        # api_keys: check if user_id/scopes/prefix cols exist
        cols = db_mod.get_table_columns(c, "api_keys")
        base = "INSERT INTO api_keys (id, key_hash, name, created_at, is_active"
        vals = [key_id, key_hash, "test-key", now_utc_iso(), 1]
        if "scopes" in cols:
            base += ", scopes"
            vals.append("read,write")
        if "user_id" in cols:
            base += ", user_id"
            vals.append(user_id)
        if "prefix" in cols:
            base += ", prefix"
            vals.append("lsp_")
        if "expires_at" in cols:
            # v183: una clave activa necesita caducidad.
            base += ", expires_at"
            vals.append(_CADUCA)
        base += ") VALUES (" + ",".join("%s" for _ in vals) + ")"
        c.execute(base, vals)


def _organizacion_y_owner(nombre: str) -> tuple[int, int]:
    """Crea una organización real y devuelve ``(organization_id, owner_id)``.

    ``user_profiles.organization_id`` y ``user_notifications.organization_id``
    son FK contra ``organizations`` (v64), así que un id inventado revienta el
    INSERT con ``ForeignKeyViolation`` antes de llegar a ejercitar el borrado
    o el export, que es lo que estos tests miran.
    """
    from db.repositories.organizations import OrganizationRepository
    from db.users import create_user

    owner = create_user(
        email=f"{nombre}@example.test",
        password_hash="test-hash",  # pragma: allowlist secret -- literal de test
        display_name=nombre,
    )
    return int(OrganizationRepository().create_organization(nombre, owner)["id"]), int(owner)


# ---------------------------------------------------------------------------
# export_api_keys
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# export_feedback
# ---------------------------------------------------------------------------


def test_export_feedback(tmp_db):
    db_mod, _ = tmp_db
    _seed_user_and_key(db_mod, user_id=7, key_id=70, key_hash="feedback-key")
    _seed_user_and_key(db_mod, user_id=8, key_id=80, key_hash="feedback-key-otra")
    with connect() as c:
        for expediente, user_id in (("EXP-001", 7), ("EXP-002", 8)):
            c.execute(
                "INSERT INTO ml_feedback (expediente, relevante, nota, user_id, created_at) "
                "VALUES (%s, %s, %s, %s, %s)",
                (expediente, 1, "good", user_id, now_utc_iso()),
            )
    from services.gdpr import export_feedback

    # Lo de la otra persona no sale en la descarga.
    assert [r["expediente"] for r in export_feedback(7)] == ["EXP-001"]


# ---------------------------------------------------------------------------
# export_audit_log (export_watchlist: tests/test_gdpr_watchlist_cpv.py)
# ---------------------------------------------------------------------------


def test_export_audit_log(tmp_db):
    """Solo lo propio, tanto por clave como por id; quien no tiene nada, lista vacía."""
    db_mod, _ = tmp_db
    _seed_user_and_key(db_mod, user_id=7, key_id=70, key_hash="audit-key")
    _seed_user_and_key(db_mod, user_id=8, key_id=80, key_hash="audit-key-otra")
    with connect() as c:
        for user_key, user_id, action in (
            ("hash1", None, "login"),
            ("clave-nueva", 7, "logout"),
            ("hash2", 8, "ajena"),
        ):
            c.execute(
                "INSERT INTO audit_log (user_key, user_id, action, detail, created_at) "
                "VALUES (%s, %s, %s, %s, %s)",
                (user_key, user_id, action, "ok", now_utc_iso()),
            )
    from services.gdpr import export_audit_log

    assert [r["action"] for r in export_audit_log("hash1")] == ["login"]
    assert {r["action"] for r in export_audit_log("hash1", user_id=7)} == {"login", "logout"}
    assert export_audit_log("nope") == []


def test_el_export_lleva_las_llamadas_al_mcp_de_la_persona_y_de_nadie_mas(tmp_db):
    from db.audit import registrar_mcp
    from db.users import create_user
    from services.gdpr import export_account_data

    yo = create_user(email="yo-mcp@example.test", password_hash="x")
    otra = create_user(email="otra-mcp@example.test", password_hash="x")
    registrar_mcp(f"user:{yo}", "mcp.consultar_sql", "{}", user_id=yo)
    registrar_mcp(f"user:{otra}", "mcp.ficha_licitacion", "{}", user_id=otra)

    filas = export_account_data(yo)["auditoria_mcp"]
    assert [f["action"] for f in filas] == ["mcp.consultar_sql"]


# ---------------------------------------------------------------------------
# anonymize_user_data
# ---------------------------------------------------------------------------


def test_anonymize_user_data_revokes_key(tmp_db):
    db_mod, _ = tmp_db
    _seed_user_and_key(db_mod, key_id=5, key_hash="target")
    from services.gdpr import anonymize_user_data

    anonymize_user_data("target", 5)
    with connect() as c:
        row = c.execute("SELECT is_active FROM api_keys WHERE id = 5").fetchone()
    assert row[0] == 0


def test_anonymize_user_data_without_key_id_does_not_touch_keys(tmp_db):
    """Sesión OAuth (sin API key) -- key_id=None no debe tocar api_keys."""
    db_mod, _ = tmp_db
    _seed_user_and_key(db_mod, key_id=6, key_hash="untouched")
    from services.gdpr import anonymize_user_data

    anonymize_user_data("some-user-key")  # key_id omitido
    with connect() as c:
        row = c.execute("SELECT is_active FROM api_keys WHERE id = 6").fetchone()
    assert row[0] == 1


# ---------------------------------------------------------------------------
# F13·C3.2: export/anonymize de watchlist_rules, user_profiles, user_notifications
# ---------------------------------------------------------------------------


def test_export_watchlist_rules(tmp_db):
    _db_mod, _ = tmp_db
    from services.gdpr import export_watchlist_rules
    from services.watchlist_rules import WatchlistRule, create_rule

    _, titular = _organizacion_y_owner("gdpr-export-reglas")
    _, otro = _organizacion_y_owner("gdpr-export-reglas-otro")
    create_rule(
        titular, WatchlistRule(keyword="SAP", frequency="daily", cierre_hasta=date(2027, 3, 1))
    )
    rows = export_watchlist_rules(titular)
    assert len(rows) == 1
    assert rows[0]["keyword"] == "SAP"
    # El ZIP lo serializa sin `default`: una fecha sin convertir tumbaría el export.
    assert json.loads(json.dumps(rows))[0]["cierre_hasta"] == "2027-03-01"
    assert export_watchlist_rules(otro) == []


def test_export_user_profiles(tmp_db):
    """El export encuentra el perfil aunque viva dentro de una organización.

    ``upsert_user_profile`` dejó de aceptar ``organization_id=None`` (S4.3):
    escribir sin ámbito dejaba la fila invisible para la lectura con ámbito.
    El export, en cambio, sigue siendo ciego a la organización a propósito
    (``list_own_user_profiles``): la pregunta del Art. 15 es «qué guarda el
    sistema sobre esta persona», no «qué ve este equipo». Este test fija esa
    asimetría: se escribe CON organización y se exporta SIN pedirla.
    """
    _db_mod, _ = tmp_db
    from db.repositories.user_profiles import upsert_user_profile
    from services.gdpr import export_user_profiles

    organizacion, owner = _organizacion_y_owner("gdpr-export")

    assert export_user_profiles(owner) == []
    upsert_user_profile({"weights": {"importe": 100}}, organizacion, user_id=owner)
    (profile,) = export_user_profiles(owner)
    assert profile["weights"] == {"importe": 100}
    assert profile["organization_id"] == organizacion


def test_export_user_notifications(tmp_db):
    """Una alerta antigua sin ``user_id`` se exporta a quien tiene hoy su correo."""
    _db_mod, _ = tmp_db
    from shared.identity import user_key_from_email

    _, owner = _organizacion_y_owner("gdpr-export-alertas")
    _, otro = _organizacion_y_owner("gdpr-export-alertas-otro")
    clave = user_key_from_email("gdpr-export-alertas@example.test", owner)
    with connect() as c:
        c.execute(
            "INSERT INTO user_notifications (user_key, created_at, type, title) "
            "VALUES (%s, %s, 'rule_match', %s)",
            (clave, now_utc_iso(), "titulo"),
        )
    from services.gdpr import export_user_notifications

    rows = export_user_notifications(owner)
    assert len(rows) == 1
    assert rows[0]["title"] == "titulo"
    assert export_user_notifications(otro) == []


def test_anonymize_user_data_covers_rules_profile_and_notifications(tmp_db):
    """El borrado GDPR (F13·C3.2) cubre watchlist_rules/user_profiles/user_notifications.

    Las tres filas se siembran **con** organización, que es como las escribe el
    producto desde S4.3. Importa para lo que este test protege: el borrado del
    Art. 17 se hace por ``user_key`` y no por organización, así que una fila
    con ámbito no puede sobrevivirlo. Si el borrado empezara a filtrar por
    organización, aquí quedarían restos.
    """
    _db_mod, _ = tmp_db
    from db.repositories.user_profiles import upsert_user_profile
    from services.gdpr import anonymize_user_data
    from services.watchlist_rules import WatchlistRule, create_rule
    from shared.identity import user_key_from_email

    organizacion, owner = _organizacion_y_owner("gdpr-anonimizacion")

    create_rule(
        owner, WatchlistRule(keyword="SAP", frequency="daily"), organization_id=organizacion
    )
    upsert_user_profile({"weights": {"importe": 100}}, organizacion, user_id=owner)
    with connect() as c:
        c.execute(
            "INSERT INTO user_notifications (user_key, created_at, type, title, organization_id) "
            "VALUES (%s, %s, 'rule_match', %s, %s)",
            ("uk1", now_utc_iso(), "titulo", organizacion),
        )
    from db.notifications import mark_all_read

    # La marca de lectura también es dato personal (dice qué vio y cuándo).
    mark_all_read(["n-1", "n-2"], user_id=owner)

    anonymize_user_data("uk1", user_id=owner)

    with connect() as c:
        n_rules = c.execute(
            "SELECT COUNT(*) FROM watchlist_rules WHERE user_id = %s OR user_key = %s",
            (owner, user_key_from_email("gdpr-anonimizacion@example.test", owner)),
        ).fetchone()[0]
        n_profile = c.execute(
            "SELECT COUNT(*) FROM user_profiles WHERE user_id = %s", (owner,)
        ).fetchone()[0]
        n_notif = c.execute(
            "SELECT COUNT(*) FROM user_notifications WHERE user_key = %s", ("uk1",)
        ).fetchone()[0]
        n_reads = c.execute(
            "SELECT COUNT(*) FROM notification_reads WHERE user_id = %s OR user_key = %s",
            (owner, "uk1"),
        ).fetchone()[0]
    assert n_rules == 0
    assert n_profile == 0
    assert n_notif == 0
    assert n_reads == 0


def test_revoke_all_api_keys_for_user(tmp_db):
    db_mod, _ = tmp_db
    _seed_user_and_key(db_mod, user_id=20, key_id=20, key_hash="k20")
    with connect() as c:
        cols = db_mod.get_table_columns(c, "api_keys")
        base = "INSERT INTO api_keys (id, key_hash, name, created_at, is_active"
        vals: list[object] = [21, "k21", "second-key", now_utc_iso(), 1]
        if "user_id" in cols:
            base += ", user_id"
            vals.append(20)
        if "expires_at" in cols:
            base += ", expires_at"
            vals.append(_CADUCA)
        base += ") VALUES (" + ",".join("%s" for _ in vals) + ")"
        c.execute(base, vals)

    from services.gdpr import revoke_all_api_keys_for_user

    n = revoke_all_api_keys_for_user(20)
    assert n == 2
    with connect() as c:
        rows = c.execute("SELECT is_active FROM api_keys WHERE id IN (20, 21)").fetchall()
    assert all(r[0] == 0 for r in rows)


# ---------------------------------------------------------------------------
# list_user_keys / get_key_name_and_scopes / set_key_expiry
# ---------------------------------------------------------------------------


def test_set_key_expiry(tmp_db):
    db_mod, _ = tmp_db
    _seed_user_and_key(db_mod, user_id=11, key_id=11, key_hash="exp1")
    _seed_user_and_key(db_mod, user_id=12, key_id=12, key_hash="exp2")
    from services.gdpr import set_key_expiry

    set_key_expiry(11, "2030-01-01T00:00:00Z")
    with connect() as c:
        filas = c.execute("SELECT id, expires_at FROM api_keys").fetchall()
    assert {f[0]: f[1] for f in filas} == {11: "2030-01-01T00:00:00Z", 12: _CADUCA}
