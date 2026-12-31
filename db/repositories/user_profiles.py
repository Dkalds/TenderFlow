"""Repositorio de perfiles de usuario para scoring personalizado (Feature B).

Cada usuario puede tener un perfil con pesos de scoring propios, keywords de
afinidad, filtros de CPV/CCAA y rango de importe ejecutable.

Almacenado en user_profiles (migracion v49), con columnas JSON.

Desde v135 (ADR-030 fase 3) toda fila tiene ``user_id`` y **la escritura ya no pone
``user_key``**. Las lecturas solo reciben ``user_id``: la mitad legacy del
predicado dual no encontraba nada que el id no encontrase ya. La columna
``user_key`` se sigue devolviendo porque ``GET /me/profile`` la publica
(``UserProfileOut.user_key``), y el borrado GDPR (:func:`delete_user_profile`)
sigue aceptando la clave.

Desde v203 la PK es ``(user_id, organization_id)``: una persona tiene un perfil
en cada una de sus organizaciones, y guardar en una no toca los demás. Solo el
export y el borrado GDPR los recorren todos.
"""

from __future__ import annotations

import json
from typing import Any

from db.database import connect, connect_read
from observability.logging import get_logger
from shared.tenant_context import tenant_scope

log = get_logger(__name__)

#: Predicado de identidad dual. Parámetros: ``(user_id, user_key, user_id)``.
#: Ver ``db/repositories/watchlist.py`` para el razonamiento.
_IDENT = "(user_id = %s OR (user_key = %s AND (user_id IS NULL OR %s::int IS NULL)))"

_PROFILE_COLS = (
    "SELECT user_key, weights_json, afinidad_keywords_json, "
    "cpvs_json, ccaa_json, importe_min, importe_max, updated_at, "
    "organization_id, visibility, user_id, excluidas_json FROM user_profiles "
)


def get_user_profile(organization_id: int, *, user_id: int) -> dict[str, Any] | None:
    """Perfil visible dentro de ``organization_id``. ``None`` si no hay.

    ``organization_id`` es obligatoria. Tenía default ``None`` y esa rama caía
    a ``WHERE user_key = %s``, sin ámbito: quien omitía el argumento no elegía
    esa semántica, la heredaba en silencio. El camino sin organización sigue
    existiendo, pero hay que pedirlo por su nombre
    (:func:`list_own_user_profiles`).

    El propio va antes que el compartido; entre compartidos, el más reciente.
    """
    with connect_read() as c:
        row = c.execute(
            _PROFILE_COLS + "WHERE organization_id = %s "
            "AND (visibility = 'organization' OR user_id = %s) "
            "ORDER BY CASE WHEN user_id = %s THEN 0 ELSE 1 END, updated_at DESC LIMIT 1",
            (organization_id, user_id, user_id),
        ).fetchone()
    return _row_to_profile(row)


def list_own_user_profiles(*, user_id: int) -> list[dict[str, Any]]:
    """Todos los perfiles del usuario, deliberadamente sin ámbito de organización.

    Es el camino del export GDPR (Art. 15/20): la pregunta ahí es «qué guarda el
    sistema sobre esta persona», no «qué ve este equipo».
    """
    with tenant_scope(None), connect_read() as c:
        rows = c.execute(
            _PROFILE_COLS + "WHERE user_id = %s ORDER BY organization_id", (user_id,)
        ).fetchall()
    return [perfil for row in rows if (perfil := _row_to_profile(row)) is not None]


def _row_to_profile(row: Any) -> dict[str, Any] | None:
    if row is None:
        return None
    cols = [
        "user_key",
        "weights_json",
        "afinidad_keywords_json",
        "cpvs_json",
        "ccaa_json",
        "importe_min",
        "importe_max",
        "updated_at",
        "organization_id",
        "visibility",
        "user_id",
        "excluidas_json",
    ]
    raw = dict(zip(cols, row, strict=False))
    # Deserializar JSON columns
    result: dict[str, Any] = {"user_key": raw["user_key"], "updated_at": raw["updated_at"]}
    for json_col in (
        "weights_json",
        "afinidad_keywords_json",
        "cpvs_json",
        "ccaa_json",
        "excluidas_json",
    ):
        key = json_col.replace("_json", "")
        try:
            result[key] = json.loads(raw[json_col]) if raw[json_col] else None
        except (json.JSONDecodeError, TypeError):
            result[key] = None
    result["importe_min"] = raw["importe_min"]
    result["importe_max"] = raw["importe_max"]
    result["organization_id"] = raw["organization_id"]
    result["visibility"] = raw["visibility"]
    result["user_id"] = raw["user_id"]
    return result


def upsert_user_profile(
    profile: dict[str, Any],
    organization_id: int,
    visibility: str = "private",
    *,
    user_id: int,
) -> None:
    """Crea o actualiza el perfil del usuario en esa organización.

    Desde v135 (ADR-030 fase 3) la columna ``user_key`` ya no se escribe. Las
    filas anteriores la conservan —nadie la borra— y el ``ON CONFLICT`` no la
    toca.
    """
    from db.database import now_utc_iso

    weights = profile.get("weights")
    afinidad = profile.get("afinidad_keywords")
    cpvs = profile.get("cpvs")
    ccaas = profile.get("ccaa")
    excluidas = profile.get("excluidas")
    importe_min = profile.get("importe_min")
    importe_max = profile.get("importe_max")
    valores = (
        json.dumps(weights) if weights is not None else None,
        json.dumps(afinidad) if afinidad is not None else None,
        json.dumps(cpvs) if cpvs is not None else None,
        json.dumps(ccaas) if ccaas is not None else None,
        json.dumps(excluidas) if excluidas is not None else None,
        importe_min,
        importe_max,
        now_utc_iso(),
        organization_id,
        visibility,
    )

    with connect() as c:
        c.execute(
            "INSERT INTO user_profiles "
            "(weights_json, afinidad_keywords_json, cpvs_json, ccaa_json, excluidas_json, "
            " importe_min, importe_max, updated_at, organization_id, visibility, user_id) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s) "
            "ON CONFLICT(user_id, organization_id) DO UPDATE SET "
            "weights_json = excluded.weights_json, "
            "afinidad_keywords_json = excluded.afinidad_keywords_json, "
            "cpvs_json = excluded.cpvs_json, "
            "ccaa_json = excluded.ccaa_json, "
            "excluidas_json = excluded.excluidas_json, "
            "importe_min = excluded.importe_min, "
            "importe_max = excluded.importe_max, "
            "updated_at = excluded.updated_at, "
            "visibility = excluded.visibility",
            (*valores, user_id),
        )
    log.info("user_profile_upserted", user_id=user_id, organization_id=organization_id)


def delete_own_user_profile(organization_id: int, *, user_id: int) -> None:
    """Elimina el perfil del usuario en esa organización; los de otras siguen."""
    with connect() as c:
        c.execute(
            "DELETE FROM user_profiles WHERE organization_id = %s AND user_id = %s",
            (organization_id, user_id),
        )


def delete_user_profile(user_key: str, *, user_id: int | None = None) -> bool:
    """Borrado GDPR: elimina los perfiles del usuario en todas sus organizaciones.

    Devuelve True si había alguno.
    """
    with tenant_scope(None), connect() as c:
        cur = c.execute(
            f"DELETE FROM user_profiles WHERE {_IDENT}",
            (user_id, user_key, user_id),
        )
        return bool(cur.rowcount > 0)
