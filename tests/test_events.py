"""Tests for db/events.py — domain event sourcing functions."""

from __future__ import annotations

from db.events import (
    append_cache_invalidation_event,
    append_event,
    get_events,
    get_events_by_type,
    get_latest_cache_invalidation_timestamp,
)


def test_append_event_stores_the_actor(tmp_db):
    db_mod, _ = tmp_db

    event_id = append_event("login", "user1", "user", {}, actor_id=42)

    with db_mod.connect_read() as c:
        rows = c.execute("SELECT id, actor_id FROM domain_events").fetchall()
    assert rows == [(event_id, 42)]


def test_get_events_returns_the_aggregate_in_order(tmp_db):
    append_event("item.created", "100", "licitacion", {"foo": "bar", "count": 42})
    append_event("item.updated", "100", "licitacion", {})
    append_event("item.created", "100", "licitacion", {})
    append_event("item.created", "101", "licitacion", {})

    events = get_events("licitacion", "100")
    assert [e["event_type"] for e in events] == ["item.created", "item.updated", "item.created"]
    assert events[0]["payload"] == {"foo": "bar", "count": 42}

    creados = get_events("licitacion", "100", event_type="item.created")
    assert [e["event_type"] for e in creados] == ["item.created"] * 2
    assert get_events("licitacion", "nonexistent") == []


def test_get_events_by_type_spans_aggregates(tmp_db):
    append_event("feedback.submitted", "1", "user", {"expediente": "E-001"})
    append_event("feedback.submitted", "2", "user", {"expediente": "E-002"})
    append_event("other.event", "3", "user", {})

    events = get_events_by_type("feedback.submitted")
    assert [e["event_type"] for e in events] == ["feedback.submitted"] * 2


def test_cache_invalidation_event_is_visible_to_a_new_read(tmp_db):
    """La señal persistida se observa desde otra conexión del pool."""
    assert get_latest_cache_invalidation_timestamp() == 0.0
    assert append_cache_invalidation_event() > 0
    assert get_latest_cache_invalidation_timestamp() > 0.0
