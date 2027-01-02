"""v244: quien escribe un lote de scores puede derivar el resumen una sola vez.

Revision ID: v244_derivar_ml_por_lote
Revises: v243_perfil_y_entrega
Create Date: 2027-01-02

``trg_lts_derivar_ml`` (``v136``) recalcula el resumen ``ml_*`` de una licitación por
cada fila suya que cambia: un lote de 400 con 21 tecnologías lo hacía 8.400 veces. Con
``app.lts_en_lote = 'on'`` la función del trigger no hace nada, y quien fijó la marca
(``db.repositories.tecnologia_pliego.guardar_scores``, con ``SET LOCAL``) llama a
``lts_derivar_ml`` con todo el lote. Quien no la fija sigue como estaba.

Solo cambia el cuerpo de la función: sin tocar el trigger no hay bloqueo de la tabla.
El código anterior no fija la marca y el nuevo funciona también sin esta revisión, así
que da igual qué llega antes.

Downgrade: el cuerpo de ``v136``.

DIALECT-GUARDED: solo actúa en Postgres.
"""

from __future__ import annotations

from alembic import op

revision: str = "v244_derivar_ml_por_lote"
down_revision: str | None = "v243_perfil_y_entrega"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

#: No quita nada: el código funciona con esta función cambiada desde que existe.
PREPARADA_POR = "v136_tecnologia_verdad_unica"

_EN_LOTE = """
    IF current_setting('app.lts_en_lote', true) = 'on' THEN
        RETURN NULL;
    END IF;"""


def _funcion(guardia: str) -> str:
    return f"""
CREATE OR REPLACE FUNCTION lts_derivar_ml_trg() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN{guardia}
    IF TG_OP = 'DELETE' THEN
        PERFORM lts_derivar_ml(ARRAY[OLD.licitacion_id]);
    ELSIF TG_OP = 'UPDATE' AND OLD.licitacion_id IS DISTINCT FROM NEW.licitacion_id THEN
        PERFORM lts_derivar_ml(ARRAY[OLD.licitacion_id, NEW.licitacion_id]);
    ELSE
        PERFORM lts_derivar_ml(ARRAY[NEW.licitacion_id]);
    END IF;
    RETURN NULL;
END
$$
"""


def upgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute(_funcion(_EN_LOTE))


def downgrade() -> None:
    if op.get_bind().dialect.name == "postgresql":
        op.execute(_funcion(""))
