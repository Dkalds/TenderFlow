"""v203: ``user_profiles`` tiene un perfil por persona **y organización** (ADR-030 §D).

Revision ID: v203_perfil_por_organizacion
Revises: v202_retirar_feature_store
Create Date: 2026-12-26

Con la PK en ``user_id`` (v135) cada persona tenía una sola fila, mientras que
la lectura pide el perfil de la organización activa. Guardar en una organización
movía esa fila y borraba los pesos, palabras clave y CPV de la otra, sin aviso.

La PK pasa a ``(user_id, organization_id)``. Ninguna fila cambia de contenido:
con una sola por persona, la clave nueva no puede chocar. Una fila sin
organización —en producción no hay ninguna, medido el 2026-12-26— va a la
personal de su dueño, igual que hace ``claim_legacy_rows``; si no la tuviera, el
``SET NOT NULL`` aborta y no se modifica nada.

Orden de despliegue
-------------------
Esta revisión, y a continuación la API. El código anterior guarda con ``ON
CONFLICT (user_id)``, que deja de existir aquí: entre los dos pasos, guardar el
perfil o aplicar los pesos propuestos responde 500 sin perder nada; leer y
puntuar siguen igual. No hay índice de transición como en v135 porque un único
por ``user_id`` impediría justo el segundo perfil. Por lo mismo, volver a la
versión anterior de la API pide el ``downgrade``: sin él no guarda, y su
«Eliminar perfil», que solo filtra por persona, borraría los de todas sus
organizaciones.

Downgrade: vuelve a la PK por ``user_id``. Si alguien ya tiene perfil en dos
organizaciones, falla y no toca nada: cuál se conserva lo decide una persona.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "v203_perfil_por_organizacion"
down_revision: str | Sequence[str] | None = "v202_retirar_feature_store"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_LOCK_TIMEOUT = "SET LOCAL lock_timeout = '30s'"


def upgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute(_LOCK_TIMEOUT)
    op.execute(
        "UPDATE user_profiles AS p SET organization_id = o.id FROM organizations AS o "
        "WHERE p.organization_id IS NULL AND o.is_personal "
        "AND o.personal_owner_user_id = p.user_id"
    )
    op.execute("ALTER TABLE user_profiles ALTER COLUMN organization_id SET NOT NULL")
    op.execute(
        "ALTER TABLE user_profiles DROP CONSTRAINT pk_user_profiles, "
        "ADD CONSTRAINT pk_user_profiles PRIMARY KEY (user_id, organization_id)"
    )


def downgrade() -> None:
    if op.get_bind().dialect.name != "postgresql":
        return
    op.execute(_LOCK_TIMEOUT)
    op.execute(
        "ALTER TABLE user_profiles DROP CONSTRAINT pk_user_profiles, "
        "ADD CONSTRAINT pk_user_profiles PRIMARY KEY (user_id)"
    )
    op.execute("ALTER TABLE user_profiles ALTER COLUMN organization_id DROP NOT NULL")
