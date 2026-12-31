"""Feature flags helpers — CRUD sobre tabla ``feature_flags``.

La tabla ya está en el SCHEMA de db/database.py:

    feature_flags(id, name UNIQUE, enabled, rollout_pct, user_emails,
                  description, updated_at)

Uso:
    from db.feature_flags import is_enabled, set_flag

    if is_enabled("nueva_comparacion", user_email="user@example.com"):
        ...
"""

from __future__ import annotations

from typing import Any

from db.database import connect, connect_read, now_utc_iso
from db.repositories.base import rows_to_dicts
from observability.logging import get_logger

log = get_logger(__name__)

#: Búsqueda por significado del Investigador (``POST /search/semantic``):
#: completa la lista del texto con la fusión vectorial sobre los pliegos. La
#: lee ``services.investigador.busqueda.semantica_activa``.
FLAG_BUSQUEDA_SEMANTICA = "busqueda_semantica"

#: El Investigador entiende la pregunta y responde con filtros
#: (``services.investigador.preguntas``).
FLAG_PREGUNTAS_INVESTIGADOR = "investigador_preguntas"

#: Encendida, no se llama a ningún modelo de lenguaje: la mira
#: ``llm.budget.BudgetGuard.check``, por donde pasan todas las llamadas.
FLAG_IA_APAGADA = "ia_apagada"

#: Flags que el código consulta, con la descripción que ve Administración.
#: Una flag sin fila está apagada (``is_enabled`` → False), pero sin fila
#: tampoco aparecía en la lista de Administración, así que no había forma de
#: encenderla sin SQL a mano. ``GET /feature-flags`` añade las de aquí que aún
#: no tengan fila, apagadas, y ``PUT`` guarda esta descripción al crearla.
FLAGS_DECLARADAS: dict[str, str] = {
    FLAG_BUSQUEDA_SEMANTICA: (
        "Investigador: completa la búsqueda por texto con lo que se parece por "
        "significado en los pliegos en plazo, con oportunidad o favoritos. Necesita el "
        "modelo de embeddings en la API; sin él responde por texto. Se mide cada semana y se apaga sola si "
        "empeora la lista."
    ),
    FLAG_PREGUNTAS_INVESTIGADOR: (
        "Investigador: la IA convierte la pregunta en filtros y la respuesta sale de la base "
        "(contratos, rankings o cifras). Apagada, busca por palabras. No encender hasta que "
        "se cumplan las condiciones de «Acciones del propietario» del backlog."
    ),
    "follows_lectura": (
        "Seguimiento: favoritos, empresas vigiladas y descartes del Radar se leen de "
        "la tabla única. Se enciende y apaga sola según la comprobación diaria."
    ),
    "fechas_ts_lectura": (
        "Fechas: novedades, historial y avisos se ordenan por las columnas de fecha "
        "nuevas. Se enciende y apaga sola según la comprobación diaria."
    ),
    "nucleo_tipado_lectura": (
        "Licitaciones: listado, Radar y páginas públicas leen fechas e importe de las "
        "columnas nuevas. Se enciende y apaga sola según la comprobación diaria."
    ),
    FLAG_IA_APAGADA: (
        "Apaga la IA en toda la plataforma: con esto activo, ni el asistente ni los trabajos "
        "automáticos la usan. Solo cuenta al 100 % y tarda hasta un minuto en notarse. El "
        "botón y el gasto están en Ejecuciones."
    ),
}


def is_enabled(name: str, user_email: str | None = None) -> bool:
    """Devuelve True si el flag está activo para el usuario/porcentaje dado.

    Lógica de resolución:
    1. Si el flag no existe → False.
    2. Si ``enabled=0`` → False siempre.
    3. Si ``user_emails`` no está vacío y el email está en la lista → True.
    4. Si ``rollout_pct == 100`` → True.
    5. Si ``rollout_pct > 0``: determinista basado en hash(name+email) % 100.
    6. En otro caso → False.
    """
    row = _get_flag_row(name)
    if row is None or not row["enabled"]:
        return False

    # Explicit user allowlist
    user_emails_raw = row.get("user_emails") or ""
    if user_email and user_emails_raw:
        allowed = [e.strip().lower() for e in user_emails_raw.split(",") if e.strip()]
        if user_email.lower() in allowed:
            return True

    pct = int(row.get("rollout_pct") or 0)
    if pct >= 100:
        return True
    if pct > 0 and user_email:
        import hashlib

        digest = int(hashlib.sha256(f"{name}:{user_email}".encode()).hexdigest(), 16)
        return (digest % 100) < pct
    return False


def set_flag(
    name: str,
    *,
    enabled: bool = True,
    rollout_pct: int = 100,
    user_emails: str = "",
    description: str = "",
) -> None:
    """Crea o actualiza un flag."""
    with connect() as c:
        c.execute(
            "INSERT INTO feature_flags (name, enabled, rollout_pct, user_emails, description, updated_at) "
            "VALUES (%s, %s, %s, %s, %s, %s) "
            "ON CONFLICT(name) DO UPDATE SET "
            "enabled=excluded.enabled, rollout_pct=excluded.rollout_pct, "
            "user_emails=excluded.user_emails, description=excluded.description, "
            "updated_at=excluded.updated_at",
            (name, int(enabled), rollout_pct, user_emails, description, now_utc_iso()),
        )
    log.info("feature_flag.set", name=name, enabled=enabled, rollout_pct=rollout_pct)


def list_flags() -> list[dict[str, Any]]:
    """Lista todos los flags con sus metadatos.

    Por el pool de escritura a propósito: Administración vuelve a pedir la lista
    justo después de guardar, y ``PUT /feature-flags`` la lee para conservar lo
    que el toggle no toca; ambos tienen que ver lo recién escrito.
    """
    with connect() as c:
        cur = c.execute(
            "SELECT id, name, enabled, rollout_pct, user_emails, description, updated_at "
            "FROM feature_flags ORDER BY name"
        )
        return rows_to_dicts(cur)


# ── Internal ──────────────────────────────────────────────────────────────────


def _get_flag_row(name: str) -> dict[str, Any] | None:
    # Pool de lectura: ``is_enabled`` corre en las peticiones, y tras un ``set_flag``
    # nadie relee el flag en la misma petición.
    with connect_read() as c:
        cur = c.execute(
            "SELECT id, name, enabled, rollout_pct, user_emails, description, updated_at "
            "FROM feature_flags WHERE name=%s",
            (name,),
        )
        return next(iter(rows_to_dicts(cur)), None)
