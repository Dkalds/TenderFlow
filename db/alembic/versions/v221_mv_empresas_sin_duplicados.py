"""v221: ``empresas_agregados`` deja de sumar los duplicados confirmados.

Revision ID: v221_mv_empresas_sin_duplicados
Revises: v220_retirar_mat_clusters
Create Date: 2026-12-28

La vista (``v190``) ordena ``/empresas`` por importe o contratos y contaba también
las adjudicaciones de las licitaciones marcadas como copia confirmada, contra
ADR-026 §D23. Medido en producción el 2026-12-28: 3.997 de 134.583
adjudicaciones, en 1.314 empresas, 33 de ellas entre las 50 primeras por importe.

El listado (``db/repositories/empresas.py``) suma en vivo sin esas copias, así que
hasta aplicar esta revisión las cifras ya son las buenas y solo el orden es el de
antes. El código anterior también funciona con la vista nueva: sirve en cualquier
orden respecto al despliegue.

Cómo: Postgres no deja cambiar el cuerpo de una vista materializada, así que se
construye al lado y se permuta, como en ``v205``. Un ``DROP`` no es aditivo
(ADR-042): espera a una persona.

Downgrade: el cuerpo de ``v190``.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "v221_mv_empresas_sin_duplicados"
down_revision: str | Sequence[str] | None = "v220_retirar_mat_clusters"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

VISTA = "empresas_agregados"
#: Nombre transitorio mientras se construye la vista nueva junto a la vieja.
VISTA_NUEVA = f"{VISTA}_v221"

#: Cuerpo congelado: el agregado de ``db/repositories/empresas.py::_LISTA_SELECT``.
CUERPO = (
    "SELECT e.empresa_id, COUNT(a.id) AS n_adjudicaciones, "
    "COALESCE(SUM(a.importe_adjudicado), 0) AS importe_total "
    "FROM empresas e LEFT JOIN adjudicaciones a ON a.empresa_id = e.empresa_id "
    "AND a.licitacion_id NOT IN "
    "(SELECT licitacion_id FROM licitaciones_duplicados WHERE status = 'confirmed') "
    "GROUP BY e.empresa_id"
)
#: El de ``v190``: es lo que restaura el downgrade.
CUERPO_ANTERIOR = (
    "SELECT e.empresa_id, COUNT(a.id) AS n_adjudicaciones, "
    "COALESCE(SUM(a.importe_adjudicado), 0) AS importe_total "
    "FROM empresas e LEFT JOIN adjudicaciones a ON a.empresa_id = e.empresa_id "
    "GROUP BY e.empresa_id"
)


def _permutar(cuerpo: str) -> None:
    """Construye la vista con ``cuerpo`` al lado de la actual y la sustituye."""
    op.execute("SET statement_timeout = 0")
    op.execute("SET lock_timeout = '30s'")
    op.execute(f"DROP MATERIALIZED VIEW IF EXISTS {VISTA_NUEVA}")
    op.execute(f"CREATE MATERIALIZED VIEW {VISTA_NUEVA} AS {cuerpo}")
    # La permuta: de aquí al final, milisegundos (una fila por empresa, ~50.000).
    op.execute(f"DROP MATERIALIZED VIEW IF EXISTS {VISTA}")
    op.execute(f"ALTER MATERIALIZED VIEW {VISTA_NUEVA} RENAME TO {VISTA}")
    # ÚNICO y no a secas: es el requisito de `REFRESH ... CONCURRENTLY`.
    op.execute(f"CREATE UNIQUE INDEX uq_{VISTA}_empresa ON {VISTA} (empresa_id)")
    op.execute(f"CREATE INDEX idx_{VISTA}_importe ON {VISTA} (importe_total, empresa_id)")
    op.execute(f"CREATE INDEX idx_{VISTA}_contratos ON {VISTA} (n_adjudicaciones, empresa_id)")
    op.execute(f"ANALYZE {VISTA}")
    op.execute("RESET lock_timeout")
    op.execute("RESET statement_timeout")


def upgrade() -> None:
    _permutar(CUERPO)


def downgrade() -> None:
    _permutar(CUERPO_ANTERIOR)
