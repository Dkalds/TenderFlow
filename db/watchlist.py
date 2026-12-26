"""Lectura y matching de ``watchlist_cpv`` para las alertas por CPV.

Ningún endpoint escribe la tabla: aquí están las lecturas del job de instancia
y del despachador, la marca de última notificación y el matching. Desde v181
(ADR-030 fase 3) la fila es de un ``user_id`` o, si el backfill no pudo
resolverlo, de la clave legada ``user_key`` (opaca, hash del correo: no
almacenamos PII directa); retirar esa columna va por RFC.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from db.database import connect
from shared.types import JsonDict

#: Columnas que ``list_entries_por_clave`` devuelve.
_COLS_PROPIAS = (
    "id, cpv_prefix, keyword, min_importe, ccaa, email, "
    "created_at, last_notified_at, user_id, "
    "COALESCE(frequency, 'daily') AS frequency"
)


def list_entries_por_clave(user_key: str) -> list[JsonDict]:
    """Entradas guardadas bajo una ``user_key`` literal, sin resolver ningún usuario.

    Solo para el job de alertas de instancia (``scheduler/watchlist_alerts.py``),
    que corre sin sesión ni ``user_id``: su dueño es la clave de
    ``shared.user_key.user_key()`` (una sola persona, derivada de la
    configuración local) y no pertenece a ninguna fila de ``users``.
    """
    with connect() as c:
        cur = c.execute(
            f"SELECT {_COLS_PROPIAS} FROM watchlist_cpv WHERE user_key = %s "
            "ORDER BY created_at DESC",
            (user_key,),
        )
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row, strict=False)) for row in cur.fetchall()]


def entradas_por_id(ids: Sequence[int]) -> list[JsonDict]:
    """Entradas por id, con dueño, correo y frecuencia (las que sigan existiendo).

    La lee el despachador al repartir ``watchlist_match``: el correo no viaja
    en el evento, que se guarda para siempre.
    """
    if not ids:
        return []
    with connect() as c:
        cur = c.execute(
            "SELECT id, user_key, user_id, email, cpv_prefix, keyword, min_importe, ccaa, "
            "COALESCE(frequency, 'daily') AS frequency "
            "FROM watchlist_cpv WHERE id = ANY(%s) ORDER BY id",
            (list(ids),),
        )
        cols = [d[0] for d in cur.description]
        return [dict(zip(cols, row, strict=False)) for row in cur.fetchall()]


def update_last_notified(entry_id: int, ts: str) -> None:
    """Actualiza la marca de tiempo de última notificación para una entrada."""
    with connect() as c:
        c.execute(
            "UPDATE watchlist_cpv SET last_notified_at = %s WHERE id = %s",
            (ts, entry_id),
        )


def matches_licitacion(entry: dict[str, Any], licitacion: dict[str, Any]) -> bool:
    """True si la licitación encaja con la entrada de watchlist."""
    cpv = str(licitacion.get("cpv") or "")
    if entry.get("cpv_prefix") and not cpv.startswith(entry["cpv_prefix"]):
        return False
    kw = (entry.get("keyword") or "").strip().lower()
    if kw:
        blob = " ".join(str(licitacion.get(k) or "") for k in ("titulo", "descripcion")).lower()
        if kw not in blob:
            return False
    if entry.get("min_importe") is not None:
        imp = licitacion.get("importe") or 0
        try:
            if float(imp) < float(entry["min_importe"]):
                return False
        except (TypeError, ValueError):
            return False
    return not (
        entry.get("ccaa") and str(licitacion.get("ccaa") or "").lower() != entry["ccaa"].lower()
    )
