"""``services/gdpr.py`` contra Postgres: exportación, anonimización y claves."""

from __future__ import annotations

import json
from datetime import date

import pytest

from db import sessions
from db.audit import registrar_mcp
from db.database import connect, now_utc_iso
from db.notifications import mark_all_read
from db.repositories.user_profiles import upsert_user_profile
from services import gdpr
from services.watchlist_rules import WatchlistRule, create_rule
from shared.identity import user_key_from_email
from tests.claves import clave_de_prueba
from tests.usuarios import crear_usuario, crear_usuario_con_organizacion

pytestmark = pytest.mark.usefixtures("tmp_db")

_CORREO = "titular@example.test"


@pytest.fixture()
def titular(tmp_db) -> tuple[int, int]:
    """``(user_id, organization_id)``."""
    return crear_usuario_con_organizacion(_CORREO)


def _escribir(sql: str, *parametros: object) -> None:
    with connect() as c:
        c.execute(sql, parametros)


def _filas(sql: str, *parametros: object) -> list[tuple]:
    with connect() as c:
        return [tuple(fila) for fila in c.execute(sql, parametros).fetchall()]


def _clave(user_id: int) -> int:
    """Emite una clave para el usuario y devuelve su ``api_keys.id``."""
    clave_de_prueba("clave-gdpr", user_id=user_id)
    return _filas("SELECT MAX(id) FROM api_keys")[0][0]


def _vigilar_cpv(user_id: int) -> None:
    _escribir(
        "INSERT INTO watchlist_cpv (user_key, cpv_prefix, keyword, email, user_id, created_at) "
        "VALUES (clave_legada_de_usuario(%s), '72', 'sap', 'ana@example.com', %s, %s)",
        user_id,
        user_id,
        now_utc_iso(),
    )


def _alerta(user_key: str, organization_id: int | None = None) -> None:
    _escribir(
        "INSERT INTO user_notifications (user_key, created_at, type, title, organization_id) "
        "VALUES (%s, %s, 'rule_match', 'titulo', %s)",
        user_key,
        now_utc_iso(),
        organization_id,
    )


def test_export_feedback(titular):
    otra = crear_usuario("otra@example.test")
    for expediente, user_id in (("EXP-001", titular[0]), ("EXP-002", otra)):
        _escribir(
            "INSERT INTO ml_feedback (expediente, relevante, nota, user_id, created_at) "
            "VALUES (%s, 1, 'good', %s, %s)",
            expediente,
            user_id,
            now_utc_iso(),
        )
    # Lo de la otra persona no sale en la descarga.
    assert [f["expediente"] for f in gdpr.export_feedback(titular[0])] == ["EXP-001"]


def test_export_watchlist_cpv(titular):
    _vigilar_cpv(titular[0])
    _vigilar_cpv(crear_usuario("otra@example.test"))

    # Una sola: la entrada de la otra persona no sale en la descarga.
    (fila,) = gdpr.export_watchlist(titular[0])
    assert (fila["cpv_prefix"], fila["email"]) == ("72", "ana@example.com")
    # La columna la deriva la base del correo del usuario.
    assert fila["user_key"] == user_key_from_email(_CORREO, titular[0])
    assert gdpr.export_watchlist(999_999) == []


def test_anonimizar_la_watchlist_cpv_conserva_la_fila_sin_datos_personales(titular):
    _vigilar_cpv(titular[0])

    gdpr._watchlist_repo.anonymize_cpv(titular[0])

    assert gdpr.export_watchlist(titular[0]) == []
    assert _filas("SELECT user_key, email, user_id FROM watchlist_cpv") == [("DELETED", None, None)]


def test_export_audit_log(titular):
    """Solo lo propio, tanto por clave como por id; quien no tiene nada, lista vacía."""
    yo, otra = titular[0], crear_usuario("otra@example.test")
    for user_key, user_id, accion in (
        ("hash1", None, "login"),
        ("clave-nueva", yo, "logout"),
        ("hash2", otra, "ajena"),
    ):
        _escribir(
            "INSERT INTO audit_log (user_key, user_id, action, detail, created_at) "
            "VALUES (%s, %s, %s, 'ok', %s)",
            user_key,
            user_id,
            accion,
            now_utc_iso(),
        )
    assert [f["action"] for f in gdpr.export_audit_log("hash1")] == ["login"]
    propias = gdpr.export_audit_log("hash1", user_id=yo)
    assert {f["action"] for f in propias} == {"login", "logout"}
    assert gdpr.export_audit_log("nope") == []


def test_el_export_lleva_las_llamadas_al_mcp_de_la_persona_y_de_nadie_mas(titular):
    yo, otra = titular[0], crear_usuario("otra-mcp@example.test")
    registrar_mcp(f"user:{yo}", "mcp.consultar_sql", "{}", user_id=yo)
    registrar_mcp(f"user:{otra}", "mcp.ficha_licitacion", "{}", user_id=otra)

    filas = gdpr.export_account_data(yo)["auditoria_mcp"]
    assert [f["action"] for f in filas] == ["mcp.consultar_sql"]


def test_el_export_lleva_tambien_las_sesiones_cerradas_que_se_conservan(titular):
    user_id, _ = titular
    sessions.revoke_session(sessions.create_session(user_id, ip="192.0.2.1"))
    sessions.create_session(user_id, ip="192.0.2.2")

    exportadas = gdpr.export_account_data(user_id)["sesiones"]

    assert [(s["ip"], s["revoked_at"] is None) for s in exportadas] == [
        ("192.0.2.2", True),
        ("192.0.2.1", False),
    ]


@pytest.mark.parametrize("con_clave", [True, False], ids=["clave_de_api", "sesion"])
def test_anonimizar_solo_revoca_la_clave_que_se_le_pasa(titular, con_clave):
    clave = _clave(titular[0])
    gdpr.anonymize_user_data("some-user-key", clave if con_clave else None)
    assert _filas("SELECT is_active FROM api_keys") == [(0 if con_clave else 1,)]


def test_export_watchlist_rules(titular):
    regla = WatchlistRule(keyword="SAP", frequency="daily", cierre_hasta=date(2027, 3, 1))
    create_rule(titular[0], regla)

    # El ZIP lo serializa sin `default`: una fecha sin convertir tumbaría el export.
    (fila,) = json.loads(json.dumps(gdpr.export_watchlist_rules(titular[0])))
    assert (fila["keyword"], fila["cierre_hasta"]) == ("SAP", "2027-03-01")
    assert gdpr.export_watchlist_rules(crear_usuario("otro@example.test")) == []


def test_export_user_profiles(titular):
    """El perfil se escribe con organización y se exporta sin pedirla: el Art. 15
    pregunta qué guarda el sistema sobre la persona, no qué ve su equipo."""
    user_id, organizacion = titular
    assert gdpr.export_user_profiles(user_id) == []
    upsert_user_profile({"weights": {"importe": 100}}, organizacion, user_id=user_id)

    (perfil,) = gdpr.export_user_profiles(user_id)
    assert perfil["weights"] == {"importe": 100}
    assert perfil["organization_id"] == organizacion


def test_export_user_notifications(titular):
    """Una alerta antigua sin ``user_id`` se exporta a quien tiene hoy su correo."""
    _alerta(user_key_from_email(_CORREO, titular[0]))

    assert [f["title"] for f in gdpr.export_user_notifications(titular[0])] == ["titulo"]
    assert gdpr.export_user_notifications(crear_usuario("otro@example.test")) == []


def test_anonimizar_borra_reglas_perfil_alertas_y_marcas_de_lectura(titular):
    """Las filas van con organización, como las escribe el producto: si el borrado
    del Art. 17 empezara a filtrar por ella, aquí quedarían restos."""
    user_id, organizacion = titular
    create_rule(
        user_id, WatchlistRule(keyword="SAP", frequency="daily"), organization_id=organizacion
    )
    upsert_user_profile({"weights": {"importe": 100}}, organizacion, user_id=user_id)
    _alerta("uk1", organizacion)
    # La marca de lectura también es dato personal: dice qué vio y cuándo.
    mark_all_read(["n-1", "n-2"], user_id=user_id)

    gdpr.anonymize_user_data("uk1", user_id=user_id)

    restos = _filas(
        "SELECT 'regla' FROM watchlist_rules UNION ALL SELECT 'perfil' FROM user_profiles "
        "UNION ALL SELECT 'alerta' FROM user_notifications "
        "UNION ALL SELECT 'lectura' FROM notification_reads"
    )
    assert restos == []


def test_revoke_all_api_keys_for_user(titular):
    ajena = _clave(crear_usuario("otro@example.test"))
    _clave(titular[0])
    _clave(titular[0])

    assert gdpr.revoke_all_api_keys_for_user(titular[0]) == 2
    assert _filas("SELECT id FROM api_keys WHERE is_active = 1") == [(ajena,)]


def test_set_key_expiry(titular):
    clave = _clave(titular[0])
    ajena = _clave(crear_usuario("otra@example.test"))
    antes = dict(_filas("SELECT id, expires_at FROM api_keys"))

    gdpr.set_key_expiry(clave, "2030-01-01T00:00:00Z")

    despues = dict(_filas("SELECT id, expires_at FROM api_keys"))
    assert despues == {clave: "2030-01-01T00:00:00Z", ajena: antes[ajena]}
