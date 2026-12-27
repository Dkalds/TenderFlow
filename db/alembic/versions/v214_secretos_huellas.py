"""v214: la edad de cada secreto se mide sola, sin que nadie la apunte.

Qué corrige
-----------
``docs/SECURITY.md`` pide rotar a 90 días y nada sabía cuándo se rotó cada
credencial: el aviso era un ``::notice`` fijo de los lunes que decía lo mismo
con una clave de ayer que con una de hace un año.

Forma
-----
Una fila por secreto y plano (``actions``, ``api``). Cada plano comprueba los
que ve en su entorno contra ``huella``; si no casa, el valor es nuevo y
``vista_desde`` vuelve a empezar (``services/secretos_edad.py``).

``huella`` es la salida codificada de ``shared.auth_core.hash_password``
(Argon2id): lleva dentro su sal y sus parámetros, por eso no hay columna de sal.
Nunca el valor, ni su longitud, ni un prefijo.

``estrenada`` distingue la primera huella, cuya edad real se desconoce —el
secreto ya existía—, de una fecha medida tras ver cambiar el valor.

No lleva ``organization_id``: es material del servicio, no de un tenant. RLS
activa y política de ``tenderflow_app`` como en ``v150``, y oculta en el catálogo
del MCP: una huella permite probar valores sin límite de intentos.

Sin retención por fecha: hay como mucho una fila por secreto declarado y plano.

DIALECT-GUARDED: solo actúa en Postgres.

Revision ID: v214_secretos_huellas
Revises: v211_consenso_y_diccionario_auto
Create Date: 2026-12-26
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "v214_secretos_huellas"
down_revision: str | Sequence[str] | None = "v211_consenso_y_diccionario_auto"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLA = "secretos_huellas"


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if not _is_postgres():
        return
    op.execute(
        # Nombre literal: tests/test_tablas_citadas_existen.py lo busca en el texto.
        "CREATE TABLE IF NOT EXISTS secretos_huellas ("
        " plano TEXT NOT NULL CHECK (plano IN ('actions', 'api')),"
        " nombre TEXT NOT NULL,"
        " huella TEXT NOT NULL,"
        " vista_desde TIMESTAMPTZ NOT NULL DEFAULT now(),"
        " estrenada BOOLEAN NOT NULL DEFAULT true,"
        " comprobada_en TIMESTAMPTZ NOT NULL DEFAULT now(),"
        " PRIMARY KEY (plano, nombre)"
        ")"
    )
    op.execute(f"ALTER TABLE {_TABLA} ENABLE ROW LEVEL SECURITY")
    op.execute(
        "DO $$ BEGIN "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'anon') THEN "
        f"REVOKE ALL ON TABLE {_TABLA} FROM anon; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'authenticated') THEN "
        f"REVOKE ALL ON TABLE {_TABLA} FROM authenticated; "
        "END IF; "
        "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'tenderflow_app') THEN "
        f"GRANT SELECT, INSERT, UPDATE, DELETE ON TABLE {_TABLA} TO tenderflow_app; "
        f"DROP POLICY IF EXISTS tenderflow_app_full_access ON {_TABLA}; "
        f"CREATE POLICY tenderflow_app_full_access ON {_TABLA} "
        "FOR ALL TO tenderflow_app USING (true) WITH CHECK (true); "
        "END IF; END $$"
    )


def downgrade() -> None:
    if not _is_postgres():
        return
    op.execute(f"DROP TABLE IF EXISTS {_TABLA}")
