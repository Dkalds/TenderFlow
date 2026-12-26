"""v204: una regla de alerta guarda importe máximo, provincia y ventana de cierre.

Revision ID: v204_watchlist_rules_ambito
Revises: v203_perfil_por_organizacion
Create Date: 2026-12-26

«Crear alerta» desde el Investigador lleva la búsqueda a una regla, y estos tres
filtros se perdían por el camino: la alerta de «hasta 500.000 € en Sevilla»
avisaba de cualquier importe y de cualquier sitio.

- ``max_importe``: pareja de ``min_importe``, con su mismo tipo.
- ``provincia``: nombre de la provincia o isla (clave de
  ``shared.geo.PROVINCIAS``). Vive aparte de ``ccaa`` porque se casa de otra
  forma: tres de cada cuatro expedientes no traen la columna.
- ``cierre_desde``/``cierre_hasta``: días entre los que acaba el plazo de
  presentación, los dos incluidos. ``DATE``: son días, no instantes.

Todas admiten ``NULL``, que es «este criterio no filtra»: las reglas que ya
existen no cambian de resultado.

**Antes del código.** Las reglas se leen con las cuatro columnas: desplegado sin
esta revisión, crear una regla falla y las lecturas con proyección de reserva
(``_RULE_COLS_LEGACY``) devuelven la regla sin sus criterios, o sea más ancha. Se
aplica con ``migrate.yml``; los preflight del deploy y de la ingesta paran si falta.

Coste: ``ADD COLUMN`` sin default no reescribe la tabla. ``lock_timeout`` para no
esperar detrás de una lectura larga y parar, mientras, a todas las demás.

Downgrade: borra las columnas y, con ellas, lo que las reglas guardaran ahí.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "v204_watchlist_rules_ambito"
down_revision: str | Sequence[str] | None = "v203_perfil_por_organizacion"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_COLUMNAS = (
    ("max_importe", "DOUBLE PRECISION"),
    ("provincia", "TEXT"),
    ("cierre_desde", "DATE"),
    ("cierre_hasta", "DATE"),
)


def upgrade() -> None:
    op.execute("SET lock_timeout = '30s'")
    for nombre, tipo in _COLUMNAS:
        op.execute(f"ALTER TABLE watchlist_rules ADD COLUMN IF NOT EXISTS {nombre} {tipo}")
    op.execute("RESET lock_timeout")


def downgrade() -> None:
    op.execute("SET lock_timeout = '30s'")
    for nombre, _tipo in _COLUMNAS:
        op.execute(f"ALTER TABLE watchlist_rules DROP COLUMN IF EXISTS {nombre}")
    op.execute("RESET lock_timeout")
