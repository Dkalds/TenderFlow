"""Plan de una consulta contra Postgres, para comprobar que un índice le sirve."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any


def plan(sql: str, params: Sequence[Any] = (), *, sin: Sequence[str] = ()) -> str:
    """``EXPLAIN`` de ``sql`` sin escaneo secuencial ni los caminos de ``sin``.

    Con la tabla casi vacía el planificador elegiría el escaneo igualmente;
    apagarlo deja ver solo si la consulta casa con un índice, que es lo que se
    puede romper sin que falle nada.
    """
    from db.database import connect

    with connect() as c:
        for camino in ("seqscan", *sin):
            c.execute(f"SET LOCAL enable_{camino} = off")
        return "\n".join(str(f[0]) for f in c.execute("EXPLAIN " + sql, params).fetchall())
