"""Hacer que los pools de la app conecten como otro rol (sin ``BYPASSRLS``)."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from contextlib import contextmanager
from typing import Any

import pytest


@contextmanager
def pools_como_rol(rol: str) -> Iterator[None]:
    """Los pools de ``db.connection`` hacen ``SET ROLE rol`` en cada conexión nueva."""
    import db.connection as conn_mod
    from db.database import close_pool

    original = conn_mod._make_pg_configure

    def _configure_como_sonda(*, read_only: bool) -> Callable[[Any], None]:
        base = original(read_only=read_only)

        def _configure(conn: Any) -> None:
            base(conn)
            conn.execute(f'SET ROLE "{rol}"')
            if not getattr(conn, "autocommit", False):
                conn.commit()

        return _configure

    close_pool()
    with pytest.MonkeyPatch.context() as parche:
        parche.setattr(conn_mod, "_make_pg_configure", _configure_como_sonda)
        try:
            yield
        finally:
            close_pool()
