"""Diario de las reparaciones masivas: tabla ``diario_reparaciones`` (``v230``).

Los triggers de ``v230`` anotan cada fila que toca una transacción, pero solo si
esa transacción llamó a :func:`activar`. ``scheduler/reparacion_protegida.py`` lo
usa para comprobar cada lote antes de confirmarlo y para deshacer los ya hechos.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Final, Literal

if TYPE_CHECKING:
    from db.connection import _PgConnAdapter

#: Tablas anotadas que nombran a personas (autónomos en sus nombres y NIF). Lo que
#: el diario guarda de ellas caduca siempre; lo borrado de las demás se conserva.
TABLAS_PERSONALES: Final = (
    "adjudicaciones",
    "empresa_aliases",
    "empresa_review_queue",
    "empresas",
    "ute_miembros",
)


@dataclass(frozen=True)
class Cambio:
    """Una fila creada (``I``), cambiada (``U``) o borrada (``D``)."""

    id: int
    tabla: str
    op: Literal["I", "U", "D"]
    antes: dict[str, object] | None
    despues: dict[str, object] | None

    def columnas(self) -> frozenset[str]:
        """Las columnas que difieren entre antes y después de una ``U``."""
        antes, despues = self.antes or {}, self.despues or {}
        return frozenset(c for c in antes | despues if antes.get(c) != despues.get(c))


def activar(conn: _PgConnAdapter, corrida: str) -> None:
    """Empieza a anotar, hasta que acabe esta transacción."""
    conn.execute("SELECT set_config('tenderflow.reparacion', %s, true)", (corrida,))


def cambios(conn: _PgConnAdapter) -> list[Cambio]:
    """Lo anotado por esta transacción, en orden."""
    return [
        Cambio(*fila)
        for fila in conn.execute(
            "SELECT id, tabla, op, antes, despues FROM diario_reparaciones "
            "WHERE tx = txid_current() ORDER BY id"
        ).fetchall()
    ]
