"""Tests para scheduler/watchlist_alerts.py."""

from __future__ import annotations

import hashlib
from typing import Any
from unittest.mock import patch

import pytest

# ---------------------------------------------------------------------------
# _user_key
# ---------------------------------------------------------------------------


def test_user_key_uses_password(monkeypatch):
    monkeypatch.setenv("DASHBOARD_PASSWORD", "test_secret")

    from scheduler.watchlist_alerts import _user_key

    key = _user_key()
    expected = hashlib.sha256(b"test_secret").hexdigest()[:16]
    assert key == expected


def test_user_key_fallback_to_computername(monkeypatch):
    monkeypatch.setenv("DASHBOARD_PASSWORD", "")
    monkeypatch.setenv("COMPUTERNAME", "MYHOST")

    from scheduler.watchlist_alerts import _user_key

    key = _user_key()
    expected = hashlib.sha256(b"MYHOST").hexdigest()[:16]
    assert key == expected


# ---------------------------------------------------------------------------
# _build_body
# ---------------------------------------------------------------------------


def _make_entry(**kwargs: Any) -> dict[str, Any]:
    base: dict[str, Any] = {"cpv_prefix": "48", "keyword": None, "min_importe": None, "ccaa": None}
    base.update(kwargs)
    return base


def _make_lic(**kwargs: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "titulo": "Sistema ERP",
        "organo_contratacion": "Junta de Andalucía",
        "importe": 100000.0,
        "url": "https://example.com/123",
        "fecha_publicacion": "2024-01-15",
    }
    base.update(kwargs)
    return base


def test_build_body_contains_count():
    from scheduler.watchlist_alerts import _build_body

    entry = _make_entry()
    lics = [_make_lic(), _make_lic()]
    body = _build_body([(entry, lics)])
    assert body.startswith("Se han encontrado 2 licitación(es)")


def test_build_body_with_keyword_and_importe():
    from scheduler.watchlist_alerts import _build_body

    entry = _make_entry(keyword="SAP", min_importe=50000.0, ccaa="AND")
    lics = [_make_lic()]
    body = _build_body([(entry, lics)])
    assert "SAP" in body
    assert "50.000" in body or "50,000" in body
    assert "AND" in body


def test_build_body_truncates_at_10():
    from scheduler.watchlist_alerts import _build_body

    entry = _make_entry()
    lics = [_make_lic(titulo=f"Lic {i}") for i in range(15)]
    body = _build_body([(entry, lics)])
    assert "5 más" in body


def test_build_body_no_importe_shows_dash():
    from scheduler.watchlist_alerts import _build_body

    entry = _make_entry()
    lic = _make_lic(importe=None)
    body = _build_body([(entry, [lic])])
    assert "—" in body


# ---------------------------------------------------------------------------
# check_and_notify — empty watchlist
# ---------------------------------------------------------------------------


def test_check_and_notify_empty_watchlist_returns_zero(tmp_db):
    _, _ = tmp_db
    from scheduler import watchlist_alerts

    with patch("scheduler.watchlist_alerts.list_entries_por_clave", return_value=[]):
        result = watchlist_alerts.check_and_notify()
    assert result == 0


# ---------------------------------------------------------------------------
# check_and_notify — entries without email (no notification sent)
# ---------------------------------------------------------------------------


def test_check_and_notify_no_email_no_notify():
    """Aunque tenga coincidencias: sin correo no hay a quién avisar, solo se mueve la marca."""
    from scheduler import watchlist_alerts

    entry = {
        "id": 1,
        "cpv_prefix": "48",
        "keyword": None,
        "min_importe": None,
        "ccaa": None,
        "email": None,
        "last_notified_at": None,
    }

    with (
        patch("scheduler.watchlist_alerts.list_entries_por_clave", return_value=[entry]),
        patch(
            "scheduler.watchlist_alerts._query_licitaciones_batch",
            return_value={1: [{"id_externo": "LIC-1", "cpv": "48000000"}]},
        ),
        patch("scheduler.watchlist_alerts.update_last_notified") as mock_update,
        patch("scheduler.watchlist_alerts.append_domain_event") as mock_evento,
    ):
        result = watchlist_alerts.check_and_notify()

    assert result == 0
    mock_evento.assert_not_called()
    mock_update.assert_called_once()


# ---------------------------------------------------------------------------
# check_and_notify - entry with email, has matches -> evento en el outbox
# ---------------------------------------------------------------------------


def test_check_and_notify_with_matches_emite_el_evento(tmp_db):
    """El correo y el webhook los reparte el despachador; aquí sale el evento."""
    _, _ = tmp_db

    from scheduler import watchlist_alerts

    entry = {
        "id": 2,
        "cpv_prefix": "48",
        "keyword": "SAP",
        "min_importe": None,
        "ccaa": None,
        "email": "test@example.com",
        "last_notified_at": "2024-01-01",
        "frequency": "immediate",
    }
    lic = {
        "id_externo": "LIC-001",
        "titulo": "Sistema SAP",
        "descripcion": "SAP ABAP",
        "organo_contratacion": "Ayuntamiento",
        "cpv": "48000000",
        "importe": 200000.0,
        "ccaa": "AND",
        "estado": "EV",
        "fecha_publicacion": "2024-02-01",
        "url": "https://example.com/1",
    }

    with (
        patch("scheduler.watchlist_alerts.list_entries_por_clave", return_value=[entry]),
        patch("scheduler.watchlist_alerts._query_licitaciones_batch", return_value={2: [lic]}),
        patch("scheduler.watchlist_alerts.matches_licitacion", return_value=True),
        patch("scheduler.watchlist_alerts.update_last_notified") as mock_update,
        patch("scheduler.watchlist_alerts.append_domain_event") as mock_evento,
        patch("scheduler.watchlist_alerts.notify") as mock_notify,
    ):
        result = watchlist_alerts.check_and_notify()

    assert result == 1
    mock_notify.assert_not_called()
    mock_update.assert_called_once()
    tipo, _agregado_id, _agregado, payload = mock_evento.call_args.args
    assert tipo == "watchlist_match"
    assert mock_evento.call_args.kwargs.get("organization_id") is None
    assert payload == {
        "total_matches": 1,
        "entries": [{"entry_id": 2, "cpv_prefix": "48", "keyword": "SAP", "matches": ["LIC-001"]}],
    }
    # El correo no queda en `domain_events`: lo lee el despachador al repartir.
    assert "test@example.com" not in repr(payload)


def test_check_and_notify_with_email_no_matches_no_notify(tmp_db):
    _, _ = tmp_db

    from scheduler import watchlist_alerts

    entry = {
        "id": 3,
        "cpv_prefix": "48",
        "keyword": None,
        "min_importe": None,
        "ccaa": None,
        "email": "user@example.com",
        "last_notified_at": None,
    }

    with (
        patch("scheduler.watchlist_alerts.list_entries_por_clave", return_value=[entry]),
        patch("scheduler.watchlist_alerts.update_last_notified"),
        patch("scheduler.watchlist_alerts.append_domain_event") as mock_evento,
    ):
        result = watchlist_alerts.check_and_notify()

    assert result == 0
    mock_evento.assert_not_called()


def test_inmediatas_y_digest_van_en_eventos_separados_y_un_fallo_no_frena_al_otro():
    """El webhook sale solo con lo inmediato, así que cada modo es su evento.

    Si escribir uno falla, su ventana no se mueve y el otro sale igual.
    """
    from scheduler import watchlist_alerts

    def entrada(entry_id: int, frecuencia: str) -> dict[str, Any]:
        return {
            "id": entry_id,
            "cpv_prefix": "48",
            "keyword": None,
            "min_importe": None,
            "ccaa": None,
            "email": "op@example.com",
            "frequency": frecuencia,
        }

    lic = {"id_externo": "LIC-1", "titulo": "T"}
    emitidos: list[list[int]] = []

    def emitir(_tipo, _agregado_id, _agregado, payload, **_kw):
        ids = [e["entry_id"] for e in payload["entries"]]
        if ids == [1]:
            raise RuntimeError("outbox no disponible")
        emitidos.append(ids)
        return 1

    with (
        patch(
            "scheduler.watchlist_alerts.list_entries_por_clave",
            return_value=[entrada(1, "immediate"), entrada(2, "daily")],
        ),
        patch(
            "scheduler.watchlist_alerts._query_licitaciones_batch",
            return_value={1: [lic], 2: [lic]},
        ),
        patch("scheduler.watchlist_alerts.matches_licitacion", return_value=True),
        patch("scheduler.watchlist_alerts.update_last_notified") as mock_update,
        patch("scheduler.watchlist_alerts.append_domain_event", side_effect=emitir),
    ):
        assert watchlist_alerts.check_and_notify() == 1

    assert emitidos == [[2]]
    assert [c.args[0] for c in mock_update.call_args_list] == [2]


# ---------------------------------------------------------------------------
# El despachador encola el digest de la watchlist (antes `_store_pending_digests`)
# ---------------------------------------------------------------------------


def _entrada_diaria(user_key: str, email: str) -> int:
    from db.database import connect

    with connect() as c:
        c.execute(
            "INSERT INTO watchlist_cpv (user_key, cpv_prefix, keyword, min_importe, ccaa, email, frequency, created_at) "
            "VALUES (%s, '48', NULL, NULL, NULL, %s, 'daily', '2024-01-01')",
            (user_key, email),
        )
        return int(c.execute("SELECT MAX(id) FROM watchlist_cpv").fetchone()[0])


def _despachar_watchlist(entry_id: int, lic_id: str) -> int:
    from scheduler.jobs.event_dispatch import ResultadoDespacho, _digest_de_watchlist

    resultado = ResultadoDespacho()
    _digest_de_watchlist(
        {
            "id": 1,
            "payload": {
                "total_matches": 1,
                "entries": [{"entry_id": entry_id, "cpv_prefix": "48", "matches": [lic_id]}],
            },
        },
        resultado,
    )
    return resultado.digest


def test_store_pending_digests_inserts_rows(tmp_db):
    """El despachador persiste en pending_digests con el correo de la entrada."""
    from db.database import connect

    entry_id = _entrada_diaria("testkey", "u@example.com")

    assert _despachar_watchlist(entry_id, "LIC-STORE-01") == 1

    with connect() as c:
        row = c.execute(
            "SELECT recipient_email, frequency FROM pending_digests "
            "WHERE licitacion_id = 'LIC-STORE-01'"
        ).fetchone()
    assert tuple(row) == ("u@example.com", "daily")


def test_store_pending_digests_idempotent(tmp_db):
    """Despachar dos veces el mismo evento → ON CONFLICT, una sola fila."""
    from db.database import connect

    entry_id = _entrada_diaria("testkey2", "u2@example.com")

    _despachar_watchlist(entry_id, "LIC-DUP-01")
    _despachar_watchlist(entry_id, "LIC-DUP-01")

    with connect() as c:
        n = c.execute(
            "SELECT COUNT(*) FROM pending_digests WHERE licitacion_id = 'LIC-DUP-01'"
        ).fetchone()[0]
    assert n == 1


# ---------------------------------------------------------------------------
# send_pending_digests
# ---------------------------------------------------------------------------


def test_send_pending_digests_invalid_frequency():
    """Frecuencia no válida → ValueError."""
    from scheduler.watchlist_alerts import send_pending_digests

    with pytest.raises(ValueError, match="hourly"):
        send_pending_digests("hourly")


@pytest.mark.parametrize(("frecuencia", "otra"), [("daily", "weekly"), ("weekly", "daily")])
def test_send_pending_digests_sin_pendientes_no_envia(tmp_db, frecuencia, otra):
    """Lo que espera a la otra frecuencia no cuenta: ni sale ni manda un correo vacío."""
    from scheduler.watchlist_alerts import send_pending_digests

    _encolar("otra@x.com", frequency=otra, matched_at="2024-01-01")

    with patch("scheduler.watchlist_alerts.enviar_email_transaccional", return_value=True) as envio:
        assert send_pending_digests(frecuencia) == 0
    envio.assert_not_called()


def test_send_pending_digests_sends_and_marks_sent(tmp_db):
    """Con rows pendientes → envía email y marca sent=1."""
    from db.database import connect

    with connect() as c:
        c.execute(
            "INSERT INTO watchlist_cpv (user_key, cpv_prefix, keyword, min_importe, ccaa, email, frequency, created_at) "
            "VALUES ('uk1', '48', NULL, NULL, NULL, 'dest@example.com', 'daily', '2024-01-01')"
        )
        entry_id = c.execute("SELECT MAX(id) FROM watchlist_cpv").fetchone()[0]
        c.execute(
            "INSERT INTO pending_digests "
            "(user_key, recipient_email, entry_id, licitacion_id, frequency, matched_at) "
            "VALUES ('uk1', 'dest@example.com', %s, 'LIC-DIGEST-01', 'daily', '2024-01-01')",
            (entry_id,),
        )

    from scheduler.watchlist_alerts import send_pending_digests

    # Correo de producto (`enviar_email_transaccional`), no alerta de operación
    # (`notify`): el digest dejó de salir con la plantilla de monitorización.
    with (
        patch("scheduler.watchlist_alerts.enviar_email_transaccional", return_value=True) as envio,
        patch("scheduler.watchlist_alerts.notify") as mock_notify,
    ):
        result = send_pending_digests("daily")

    assert result == 1
    envio.assert_called_once()
    mock_notify.assert_not_called()
    kwargs = envio.call_args.kwargs
    assert kwargs["to_addr"] == "dest@example.com"
    assert "TenderFlow" in kwargs["subject"]
    assert "[INFO]" not in kwargs["subject"]
    assert "LIC-DIGEST-01" in kwargs["texto"]

    with connect() as c:
        row = c.execute(
            "SELECT sent FROM pending_digests WHERE licitacion_id = 'LIC-DIGEST-01'"
        ).fetchone()
    assert row[0] == 1


def test_send_pending_digests_multiple_recipients(tmp_db):
    """Múltiples destinatarios → un email por destinatario."""
    from db.database import connect

    with connect() as c:
        for i, email in enumerate(["a@x.com", "b@x.com"], start=1):
            c.execute(
                "INSERT INTO watchlist_cpv "
                "(user_key, cpv_prefix, keyword, min_importe, ccaa, email, frequency, created_at) "
                "VALUES (%s, '48', NULL, NULL, NULL, %s, 'daily', '2024-01-01')",
                (f"uk{i}", email),
            )
            entry_id = c.execute("SELECT MAX(id) FROM watchlist_cpv").fetchone()[0]
            c.execute(
                "INSERT INTO pending_digests "
                "(user_key, recipient_email, entry_id, licitacion_id, frequency, matched_at) "
                "VALUES (%s, %s, %s, %s, 'daily', '2024-01-01')",
                (f"uk{i}", email, entry_id, f"LIC-MULTI-{i:02d}"),
            )

    from scheduler.watchlist_alerts import send_pending_digests

    with patch("scheduler.watchlist_alerts.enviar_email_transaccional", return_value=True) as envio:
        result = send_pending_digests("daily")

    assert result == 2
    assert envio.call_count == 2
    assert {c.kwargs["to_addr"] for c in envio.call_args_list} == {"a@x.com", "b@x.com"}


def test_lo_que_cierra_pronto_se_ve_aunque_su_regla_sea_la_ultima(tmp_db):
    """El cupo del correo se reparte por regla: el asunto no anuncia lo que tapa."""
    from datetime import timedelta

    from db.database import connect
    from shared.dates import hoy_peninsular

    hoy = hoy_peninsular()
    with connect() as c:
        for regla, cuantas, dias in ((1, 10, 40), (2, 10, 40), (3, 10, 40), (4, 1, 2)):
            c.execute(
                "INSERT INTO watchlist_cpv (user_key, cpv_prefix, email, frequency, created_at) "
                "VALUES ('uk1', %s, 'dest@example.com', 'daily', '2024-01-01')",
                (f"4{regla}",),
            )
            entry_id = c.execute("SELECT MAX(id) FROM watchlist_cpv").fetchone()[0]
            for i in range(cuantas):
                lic = f"LIC-R{regla}-{i:02d}"
                c.execute(
                    "INSERT INTO licitaciones "
                    "(id_externo, titulo, fuente, estado, fecha_limite, fecha_extraccion) "
                    "VALUES (%s, %s, 'placsp', 'PUB', %s, '2024-01-01')",
                    (lic, f"Servicio {lic}", (hoy + timedelta(days=dias)).isoformat()),
                )
                c.execute(
                    "INSERT INTO pending_digests "
                    "(user_key, recipient_email, entry_id, licitacion_id, frequency, matched_at) "
                    "VALUES ('uk1', 'dest@example.com', %s, %s, 'daily', '2024-01-01')",
                    (entry_id, lic),
                )

    from scheduler.watchlist_alerts import send_pending_digests

    with patch("scheduler.watchlist_alerts.enviar_email_transaccional", return_value=True) as envio:
        send_pending_digests("daily")

    kwargs = envio.call_args.kwargs
    assert "1 cierra esta semana" in kwargs["subject"]
    assert "LIC-R4-00" in kwargs["texto"]


def test_send_pending_digests_immediate_se_drena(tmp_db):
    """Las reglas «inmediatas» encolaban filas que ninguna frecuencia drenaba."""
    from db.database import connect

    with connect() as c:
        c.execute(
            "INSERT INTO pending_digests "
            "(user_key, recipient_email, entry_id, licitacion_id, frequency, matched_at) "
            "VALUES ('uk9', 'ya@example.com', 999, 'LIC-INMEDIATA-01', 'immediate', '2024-01-01')"
        )

    from scheduler.watchlist_alerts import send_pending_digests

    with patch("scheduler.watchlist_alerts.enviar_email_transaccional", return_value=True) as envio:
        result = send_pending_digests("immediate")

    assert result == 1
    envio.assert_called_once()
    with connect() as c:
        row = c.execute(
            "SELECT sent FROM pending_digests WHERE licitacion_id = 'LIC-INMEDIATA-01'"
        ).fetchone()
    assert row[0] == 1


def _encolar(correo: str, *, frequency: str, matched_at: str, entry_id: int = 1) -> None:
    from db.database import connect

    with connect() as c:
        c.execute(
            "INSERT INTO pending_digests "
            "(user_key, recipient_email, entry_id, licitacion_id, frequency, matched_at) "
            "VALUES ('uk', %s, %s, %s, %s, %s)",
            (correo, entry_id, f"LIC-{correo}", frequency, matched_at),
        )


@pytest.mark.parametrize("excepcion", [False, True])
def test_un_resumen_que_falla_se_reintenta_y_los_demas_no_se_repiten(tmp_db, excepcion):
    """Antes se marcaban enviados todos, también el que no salió.

    El que falla vuelve a la pasada siguiente solo, por la cola de las
    inmediatas: reabrir la ventana semanal daría otro resumen a los demás.
    """
    from datetime import UTC, datetime, timedelta

    from scheduler.watchlist_alerts import send_pending_digests

    # Una coincidencia semanal puede llevar días esperando su primer intento.
    hace_seis_dias = (datetime.now(UTC) - timedelta(days=6)).isoformat()
    for correo in ("a@x.com", "b@x.com", "c@x.com"):
        _encolar(correo, frequency="weekly", matched_at=hace_seis_dias)
    enviados: list[str] = []

    def _enviar(*, to_addr: str, **_kw: object) -> bool:
        if to_addr == "b@x.com" and "b@x.com" not in intentados:
            intentados.append(to_addr)
            if excepcion:
                raise RuntimeError("mensaje imposible")
            return False
        enviados.append(to_addr)
        return True

    intentados: list[str] = []
    with patch("scheduler.watchlist_alerts.enviar_email_transaccional", side_effect=_enviar):
        assert send_pending_digests("weekly") == 2
        assert enviados == ["a@x.com", "c@x.com"]
        assert send_pending_digests("weekly") == 0
        assert send_pending_digests("immediate") == 1
        assert send_pending_digests("immediate") == 0

    assert enviados == ["a@x.com", "c@x.com", "b@x.com"]


def test_si_el_proceso_muere_a_mitad_los_ya_enviados_no_se_repiten(tmp_db):
    """La marca va justo tras cada envío, no al final de la pasada."""
    from scheduler.watchlist_alerts import send_pending_digests

    _encolar("a@x.com", frequency="daily", matched_at="2024-01-01")
    _encolar("b@x.com", frequency="daily", matched_at="2024-01-01")

    with (
        patch(
            "scheduler.watchlist_alerts.enviar_email_transaccional",
            side_effect=[True, KeyboardInterrupt],
        ),
        pytest.raises(KeyboardInterrupt),
    ):
        send_pending_digests("daily")

    with patch("scheduler.watchlist_alerts.enviar_email_transaccional", return_value=True) as envio:
        assert send_pending_digests("daily") == 1
    assert envio.call_args.kwargs["to_addr"] == "b@x.com"


def test_a_una_direccion_suprimida_no_se_le_reintenta_el_resumen(tmp_db):
    from db.email_supresion import registrar_incidencia
    from scheduler.watchlist_alerts import send_pending_digests

    registrar_incidencia(proveedor="smtp", tipo="rebote", emails=["s@x.com"])
    _encolar("s@x.com", frequency="daily", matched_at="2024-01-01")

    with patch("scheduler.watchlist_alerts.enviar_email_transaccional") as envio:
        assert send_pending_digests("daily") == 0
        assert send_pending_digests("immediate") == 0
    envio.assert_not_called()


def test_un_resumen_que_no_sale_se_da_por_perdido_a_los_tres_dias(tmp_db):
    """Un buzón imposible, o un entorno sin correo, no acumula filas para siempre."""
    from datetime import UTC, datetime, timedelta

    from scheduler.watchlist_alerts import send_pending_digests

    ahora = datetime.now(UTC)
    _encolar(
        "viejo@x.com",
        frequency="immediate",
        matched_at=(ahora - timedelta(days=4)).isoformat(),
        entry_id=1,
    )
    _encolar(
        "nuevo@x.com",
        frequency="immediate",
        matched_at=(ahora - timedelta(days=2)).isoformat(),
        entry_id=2,
    )

    with patch(
        "scheduler.watchlist_alerts.enviar_email_transaccional", return_value=False
    ) as envio:
        assert send_pending_digests("immediate") == 0
        assert envio.call_count == 2
        assert send_pending_digests("immediate") == 0

    assert envio.call_count == 3
    assert envio.call_args.kwargs["to_addr"] == "nuevo@x.com"
