"""Tests unitarios para services/watchlist.py — Bloque 4 Phase 2."""

from __future__ import annotations

from contextlib import nullcontext
from unittest.mock import patch

# Module-level _repo for patching (delegates to WatchlistRepository)
_REPO_PATH = "services.watchlist._repo"


# ── query_licitaciones_batch ──────────────────────────────────────────────────


def test_query_licitaciones_batch_groups_by_entry():
    """query_licitaciones_batch devuelve dict keyed por id de la entrada."""
    from services.watchlist import query_licitaciones_batch

    entries = [
        {"id": 1, "cpv_prefix": "7221", "last_notified_at": "2026-01-01"},
        {"id": 2, "cpv_prefix": "4800", "last_notified_at": "2026-01-01"},
    ]
    expected = {
        1: [{"id_externo": "L1", "titulo": "Tit1", "cpv": "72210000"}],
        2: [{"id_externo": "L2", "titulo": "Tit2", "cpv": "48000000"}],
    }

    with patch(_REPO_PATH) as mock_repo:
        mock_repo.query_licitaciones_batch.return_value = expected
        result = query_licitaciones_batch(entries, default_since="2026-01-01")

    assert result[1][0]["id_externo"] == "L1"
    assert result[2][0]["id_externo"] == "L2"
    mock_repo.query_licitaciones_batch.assert_called_once_with(entries, "2026-01-01")


def test_query_licitaciones_batch_empty_entries():
    """query_licitaciones_batch con lista vacía devuelve dict vacío."""
    from services.watchlist import query_licitaciones_batch

    with patch(_REPO_PATH) as mock_repo:
        mock_repo.query_licitaciones_batch.return_value = {}
        result = query_licitaciones_batch([], default_since="2026-01-01")

    assert result == {}


# ── mark_digests_sent ─────────────────────────────────────────────────────────


def test_mark_digests_sent_executes_update():
    """mark_digests_sent delega al repo con los ids correctos."""
    from services.watchlist import mark_digests_sent

    with patch(_REPO_PATH) as mock_repo:
        mark_digests_sent([1, 2, 3])

    mock_repo.mark_digests_sent.assert_called_once_with([1, 2, 3])


def test_mark_digests_sent_noop_for_empty_list():
    """mark_digests_sent delega lista vacía al repo (repo maneja internamente)."""
    from services.watchlist import mark_digests_sent

    with patch(_REPO_PATH) as mock_repo:
        mark_digests_sent([])

    mock_repo.mark_digests_sent.assert_called_once_with([])


# ── store_pending_digest ──────────────────────────────────────────────────────


def test_store_pending_digest_returns_true_on_success():
    """store_pending_digest devuelve True cuando la inserción funciona."""
    from services.watchlist import store_pending_digest

    with patch(_REPO_PATH) as mock_repo:
        mock_repo.store_pending_digest.return_value = True
        result = store_pending_digest(
            "user_key_1", "test@example.com", 1, "LIC-001", "daily", "2026-01-01"
        )

    assert result is True
    mock_repo.store_pending_digest.assert_called_once_with(
        user_key="user_key_1",
        recipient="test@example.com",
        entry_id=1,
        licitacion_id="LIC-001",
        frequency="daily",
        matched_at="2026-01-01",
        # v129: la fachada propaga siempre la identidad interna (None si el
        # productor no la conoce) para que el repositorio escriba las dos.
        user_id=None,
    )


def test_store_pending_digest_returns_false_on_exception():
    """store_pending_digest devuelve False cuando el repo falla."""
    from services.watchlist import store_pending_digest

    with patch(_REPO_PATH) as mock_repo:
        mock_repo.store_pending_digest.return_value = False
        result = store_pending_digest("key", "email", 1, "lic", "daily", "2026-01-01")

    assert result is False


def test_store_pending_digests_usa_una_sola_conexion():
    """El job de reglas encola todas las coincidencias de una regla de una vez."""
    from unittest.mock import MagicMock

    from db.repositories.watchlist import WatchlistRepository

    conexion = MagicMock()
    with patch("db.repositories.watchlist.connect") as connect:
        connect.return_value.__enter__.return_value = conexion
        ok = WatchlistRepository().store_pending_digests(
            user_key="k",
            recipient="a@example.test",
            entry_id=7,
            licitacion_ids=["L1", "L2"],
            frequency="daily",
            matched_at="2026-01-01",
        )

    assert ok is True
    assert connect.call_count == 1
    ((_, filas),) = [c.args for c in conexion.executemany.call_args_list]
    assert [f[4] for f in filas] == ["L1", "L2"]


def test_store_pending_digests_sin_coincidencias_no_abre_conexion():
    from db.repositories.watchlist import WatchlistRepository

    with patch("db.repositories.watchlist.connect") as connect:
        assert WatchlistRepository().store_pending_digests(
            user_key="k",
            recipient="a@example.test",
            entry_id=7,
            licitacion_ids=[],
            frequency="daily",
            matched_at="2026-01-01",
        )
    connect.assert_not_called()


# ── generate_atom_feed ────────────────────────────────────────────────────────


def test_generate_atom_feed_empty_watchlist_returns_valid_xml():
    """generate_atom_feed sin reglas activas devuelve XML Atom válido con feed vacío."""
    from services.watchlist import generate_atom_feed

    with patch("services.watchlist_rules.list_rules", return_value=[]):
        xml = generate_atom_feed(7)

    assert '<?xml version="1.0"' in xml
    assert "<feed" in xml
    assert "<id>urn:watchlist:7</id>" in xml
    assert "<entry>" not in xml
    assert "sin alertas activas" in xml


def test_generate_atom_feed_with_licitaciones_returns_entries():
    """generate_atom_feed lista lo que casa cada regla activa, sin repetir expedientes."""
    from services.watchlist import generate_atom_feed
    from services.watchlist_rules import WatchlistRule

    lic = {
        "id_externo": "LIC-001",
        "titulo": "SAP S/4HANA",
        "organo_contratacion": "AEAT",
        "importe": 100000.0,
        "ccaa": "Madrid",
        "estado": "PUB",
        "fecha_publicacion": "2026-01-15T00:00:00",
        "url": "https://example.com/lic-001",
        "cpv": "72210000",
    }
    reglas = [
        WatchlistRule(id=1, cpv="7221"),
        WatchlistRule(id=2, cpv="72"),
        WatchlistRule(id=3, cpv="45", active=False),
    ]
    consultadas: list[int | None] = []

    def _matches(regla: WatchlistRule, *, limit: int) -> list[dict[str, object]]:
        consultadas.append(regla.id)
        return [lic]

    with (
        patch("services.watchlist_rules.list_rules", return_value=reglas),
        patch("services.watchlist_rules.list_matches", side_effect=_matches),
        patch("db.connection.lecturas_agrupadas", nullcontext),
    ):
        xml = generate_atom_feed(7)

    assert xml.count("<entry>") == 1, "dos reglas que casan lo mismo no lo duplican"
    assert "LIC-001" in xml
    assert "SAP S/4HANA" in xml
    assert consultadas == [1, 2], "una regla pausada no alimenta el feed"
