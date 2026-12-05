"""v197: estado de finalización, lease TTL y token de propiedad en ``domain_event_dispatches``.

Revision ID: v197_domain_event_dispatches_lease
Revises: v196_mv_canonicas_anuncio_previo_al_final
Create Date: 2026-12-01

Qué resuelve
------------
``claim_channel`` insertaba ``(event_id, canal)`` antes de entregar el canal y
solo lo borraba en el bloque ``except`` (``release_channel``). Si el proceso
moría en medio de una entrega (``SIGKILL``, reinicio de Render, corte de
runner), la fila quedaba reclamada para siempre sin haberse entregado nunca y
la siguiente pasada la interpretaba como entregada.

Orden de despliegue
-------------------
Aplicar ``v197`` **antes** de desplegar el código nuevo, con los despachadores
del outbox detenidos o drenados:

1. El código nuevo lee y escribe ``completed_at``, ``lease_until`` y
   ``lease_token``, por lo que la migración debe aplicarse primero.
2. El backfill marca como completadas las filas históricas sin ``lease_until``
   (``completed_at = created_at WHERE completed_at IS NULL AND lease_until IS
   NULL``); drenar o detener los despachadores evita que un reclamo legítimo en
   vuelo escrito por código anterior quede sellado prematuramente.

Cambios
-------
1. Añade ``completed_at TEXT``, ``lease_until TEXT`` y ``lease_token TEXT`` a
   ``domain_event_dispatches`` (``ADD COLUMN IF NOT EXISTS``, metadato puro en
   Postgres ≥ 11 con ``lock_timeout = '5s'``).
2. Entra en ``autocommit_block()`` inmediatamente después para confirmar el
   ``ALTER TABLE`` y liberar ``ACCESS EXCLUSIVE`` antes de ejecutar el backfill
   de filas históricas (``UPDATE`` en transacción independiente).
3. Crea índice parcial concurrente ``ix_domain_event_dispatches_en_vuelo``
   sobre ``(lease_until) WHERE completed_at IS NULL`` para localizar reclamos
   caducados en microsegundos.

DIALECT-GUARDED: solo actúa en Postgres.
"""

from __future__ import annotations

from alembic import op

revision: str = "v197_domain_event_dispatches_lease"
down_revision: str | None = "v196_mv_canonicas_anuncio_previo_al_final"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

INDICE = "ix_domain_event_dispatches_en_vuelo"


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if not _is_postgres():
        return
    # 1. Solo metadato (Postgres >= 11): al entrar en autocommit_block() abajo
    # Alembic confirma esta transacción y libera ACCESS EXCLUSIVE de inmediato,
    # sin retener el bloqueo durante el UPDATE backfill.
    op.execute("SET lock_timeout = '5s'")
    op.execute("ALTER TABLE domain_event_dispatches ADD COLUMN IF NOT EXISTS completed_at TEXT")
    op.execute("ALTER TABLE domain_event_dispatches ADD COLUMN IF NOT EXISTS lease_until TEXT")
    op.execute("ALTER TABLE domain_event_dispatches ADD COLUMN IF NOT EXISTS lease_token TEXT")
    op.execute("RESET lock_timeout")

    # 2. Backfill e índice concurrente en transacciones autocommit separadas.
    with op.get_context().autocommit_block():
        op.execute("SET statement_timeout = 0")
        op.execute("SET lock_timeout = '30s'")
        try:
            op.execute(
                "UPDATE domain_event_dispatches SET completed_at = created_at "
                "WHERE completed_at IS NULL AND lease_until IS NULL"
            )
            op.execute(
                f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {INDICE} "
                "ON domain_event_dispatches (lease_until) WHERE completed_at IS NULL"
            )
        finally:
            op.execute("RESET lock_timeout")
            op.execute("RESET statement_timeout")


def downgrade() -> None:
    if not _is_postgres():
        return
    with op.get_context().autocommit_block():
        op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {INDICE}")
    op.execute("SET lock_timeout = '5s'")
    op.execute("ALTER TABLE domain_event_dispatches DROP COLUMN IF EXISTS lease_token")
    op.execute("ALTER TABLE domain_event_dispatches DROP COLUMN IF EXISTS lease_until")
    op.execute("ALTER TABLE domain_event_dispatches DROP COLUMN IF EXISTS completed_at")
    op.execute("RESET lock_timeout")
