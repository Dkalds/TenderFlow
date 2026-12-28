"""Marcas de lectura por persona (``db/notifications.py``)."""

from __future__ import annotations

import pytest

from db.notifications import get_last_seen_ts, get_unread_ids, mark_all_read, mark_read
from tests.usuarios import crear_usuario


@pytest.fixture()
def ana(tmp_db) -> int:
    return crear_usuario("ana@notifications.test")


def test_sin_marcas_todo_esta_sin_leer(ana):
    assert set(get_unread_ids(["a", "b", "c"], user_id=ana)) == {"a", "b", "c"}
    assert get_unread_ids([], user_id=ana) == []
    assert get_last_seen_ts(user_id=ana) is None


def test_mark_read_es_de_esa_persona_y_de_ese_aviso(ana):
    bea = crear_usuario("bea@notifications.test")
    mark_read("n1", user_id=ana)
    mark_read("n1", user_id=ana)  # idempotente
    assert get_unread_ids(["n1", "n2"], user_id=ana) == ["n2"]
    assert get_unread_ids(["n1"], user_id=bea) == ["n1"]
    assert get_last_seen_ts(user_id=ana)


def test_mark_all_read(ana):
    ids = ["n1", "n2", "n3"]
    mark_all_read([], user_id=ana)
    assert len(get_unread_ids(ids, user_id=ana)) == 3
    mark_all_read(ids, user_id=ana)
    mark_all_read(ids, user_id=ana)  # idempotente
    assert get_unread_ids(ids, user_id=ana) == []
