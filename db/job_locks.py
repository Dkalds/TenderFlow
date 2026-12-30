"""Locks de exclusión mutua para jobs no idempotentes (ADR-012, ADR-022).

Respaldados por la tabla ``job_locks``. Un lock tiene TTL (``expires_at``); los
expirados se reemplazan de forma transparente en el siguiente ``acquire``.

**El holder es parte de la identidad del lock.** ``release`` solo borra el lock
si sigue siendo del holder que lo tomó: hasta 2026-08 borraba por nombre, así
que un job que se pasaba de su TTL —momento en el que otro proceso adquiere el
lock legítimamente— al terminar borraba el lock ajeno y habilitaba una tercera
ejecución simultánea. Es exactamente el escenario del que este módulo protege.
Para jobs que puedan exceder su ventana, ``renew`` extiende el TTL sin soltarlo.

**Qué NO sustituye a esto: la cola de trabajo** (``services/jobs.py``, tabla
``jobs``, revisión ``v106``). S5.1 del plan de arquitectura 2026-09 v2 dejaba
abierta la retirada de este módulo «si la cola lo cubre», y se comprobó que no
lo cubre. Son dos primitivas distintas:

- ``jobs`` modela **unidades de trabajo**: una fila por cosa que hacer, con
  estado, reintentos y resultado. Su lock es por fila y se suelta al terminar.
- ``job_locks`` modela **exclusión con nombre**, y sobre todo lo que
  ``scheduler/pipeline_pasos_impl.py::_run_periodic`` necesita: una **ventana
  temporal**. Ahí el lock *no se libera* al terminar bien: se extiende con
  ``renew`` hasta completar el periodo, y ese es el mecanismo — mientras dure
  el TTL, las pasadas siguientes se saltan el paso (es lo que impide que el
  digest «diario» salga seis veces al día con la pipeline corriendo cada 4 h).
  Mientras el paso corre el TTL es corto, para que un proceso matado a mitad
  no deje la ventana entera bloqueada.

Expresar «no hacer nada durante 24 h y que eso sea correcto» con filas de
``jobs`` exigiría inventar un vocabulario nuevo para un problema que este
módulo ya resuelve en cuatro funciones. Además ``scheduler/healthcheck.py``
publica los locks vivos como diagnóstico. Se queda.

Uso::

    from db.job_locks import acquire, release

    if acquire("retention_cleanup", ttl_seconds=600, holder="scheduler:loop"):
        try:
            do_retention()
        finally:
            release("retention_cleanup", holder="scheduler:loop")
    else:
        log.info("retention_cleanup already locked, skipping")
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime, timedelta

from db.connection import connect
from observability.alerts import register_cooldown_locks
from observability.logging import get_logger

log = get_logger(__name__)


def acquire(name: str, ttl_seconds: int = 600, holder: str = "") -> bool:
    """Intenta adquirir un lock con nombre y TTL.

    Devuelve True si se adquirió, False si otro holder lo tiene y no ha expirado.

    Un solo statement atómico (``INSERT … ON CONFLICT DO UPDATE … WHERE``):
    hasta 2026-08 era un SELECT seguido de INSERT/UPDATE sin bloqueo, y dos
    procesos arrancando a la vez (p. ej. los dos workflows de scrape que
    coincidían a las 06:00 UTC) podían adquirir el mismo lock. ``ON CONFLICT``
    toma el row lock del conflicto, y el ``WHERE`` solo cede el lock si el
    existente ya expiró; ``rowcount`` distingue adquirido (1) de rechazado (0).
    """
    now = datetime.now(UTC)
    expires_at = now + timedelta(seconds=ttl_seconds)
    now_iso = now.isoformat()
    expires_iso = expires_at.isoformat()

    with connect() as conn:
        cursor = conn.execute(
            "INSERT INTO job_locks (name, acquired_at, expires_at, holder) "
            "VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (name) DO UPDATE SET "
            "acquired_at = excluded.acquired_at, "
            "expires_at = excluded.expires_at, "
            "holder = excluded.holder "
            "WHERE job_locks.expires_at <= %s",
            (name, now_iso, expires_iso, holder, now_iso),
        )
        acquired = cursor.rowcount > 0

    if not acquired:
        log.debug("job_lock_already_held", name=name)
        return False

    log.info("job_lock_acquired", name=name, holder=holder, ttl_seconds=ttl_seconds)
    return True


def release(name: str, holder: str = "") -> bool:
    """Libera el lock **solo si sigue siendo de ``holder``**.

    Devuelve True si se borró. False significa que el lock ya no era nuestro
    (expiró y lo tomó otro proceso) o que ya no existía: en el primer caso
    borrarlo habría dejado correr a un tercero en paralelo.
    """
    with connect() as conn:
        cursor = conn.execute(
            "DELETE FROM job_locks WHERE name = %s AND holder = %s",
            (name, holder),
        )
        deleted: bool = cursor.rowcount > 0

    if deleted:
        log.info("job_lock_released", name=name, holder=holder)
    else:
        log.debug("job_lock_release_noop", name=name, holder=holder)
    return deleted


def release_many(names: Sequence[str], holder: str = "") -> int:
    """Libera de una vez los locks de ``names`` que sigan siendo de ``holder``.

    Mismo contrato que :func:`release` —el holder es parte de la identidad— en
    un solo viaje a la BD. Lo usa el cierre de la pasada para cerrar las
    ventanas de aviso de todos los pasos que terminaron bien: uno por paso
    serían una veintena de idas y vueltas por pasada desde un runner que está a
    ~100 ms de la base.

    Devuelve cuántos se borraron.
    """
    if not names:
        return 0
    with connect() as conn:
        cursor = conn.execute(
            "DELETE FROM job_locks WHERE holder = %s AND name = ANY(%s)",
            (holder, list(names)),
        )
        borrados: int = cursor.rowcount

    log.debug("job_locks_released", pedidos=len(names), borrados=borrados, holder=holder)
    return borrados


def renew(name: str, holder: str = "", ttl_seconds: int = 600) -> bool:
    """Extiende el TTL de un lock que seguimos teniendo (heartbeat).

    Devuelve False si el lock ya no es nuestro — señal de que otro proceso lo
    tomó y esta ejecución debería abortar en vez de seguir escribiendo.
    """
    now = datetime.now(UTC)
    expires_iso = (now + timedelta(seconds=ttl_seconds)).isoformat()

    with connect() as conn:
        cursor = conn.execute(
            "UPDATE job_locks SET expires_at = %s WHERE name = %s AND holder = %s",
            (expires_iso, name, holder),
        )
        renewed: bool = cursor.rowcount > 0

    if renewed:
        log.debug("job_lock_renewed", name=name, holder=holder, ttl_seconds=ttl_seconds)
    else:
        log.warning("job_lock_renew_lost", name=name, holder=holder)
    return renewed


def visto_desde(name: str, *, ttl_seconds: int, holder: str = "") -> str:
    """Cuándo se vio por primera vez ``name``, que sigue viéndose (``acquired_at`` ISO).

    Memoria de «esto ya estaba así», no exclusión: cada llamada renueva el TTL,
    y la marca se pierde ``ttl_seconds`` después de la última vez que se vio;
    si vuelve a aparecer, cuenta como nuevo. La usa el healthcheck para que un
    fallo avise durante un plazo desde que apareció y después deje de avisar.
    """
    now = datetime.now(UTC)
    now_iso = now.isoformat()
    expires_iso = (now + timedelta(seconds=ttl_seconds)).isoformat()
    with connect() as conn:
        fila = conn.execute(
            "INSERT INTO job_locks (name, acquired_at, expires_at, holder) "
            "VALUES (%s, %s, %s, %s) "
            "ON CONFLICT (name) DO UPDATE SET "
            "acquired_at = CASE WHEN job_locks.expires_at <= %s "
            "THEN excluded.acquired_at ELSE job_locks.acquired_at END, "
            "expires_at = excluded.expires_at "
            "RETURNING acquired_at",
            (name, now_iso, expires_iso, holder, now_iso),
        ).fetchone()
    return str(fila[0])


def _acquire_dinamico(name: str, ttl_seconds: int = 600, holder: str = "") -> bool:
    return acquire(name, ttl_seconds=ttl_seconds, holder=holder)


def _release_dinamico(name: str, holder: str = "") -> bool:
    return release(name, holder=holder)


def _release_many_dinamico(names: Sequence[str], holder: str = "") -> int:
    return release_many(names, holder=holder)


register_cooldown_locks(
    acquire=_acquire_dinamico,
    release=_release_dinamico,
    release_many=_release_many_dinamico,
)
