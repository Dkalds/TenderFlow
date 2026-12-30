"""Vista ``licitaciones_unicas``: ``licitaciones`` sin los duplicados confirmados.

Quien escribe SQL a mano o por el MCP tenía que acordarse de excluir
``licitaciones_duplicados`` (ADR-026), y 831 de 1.184 agregados sobre
``licitaciones`` no lo hacían (auditoría del MCP, 2026-12-30). La regla pasa a
estar en el objeto que se consulta.

Es una vista corriente, no materializada: siempre al día. Aplica la regla de las
métricas (fuera solo ``confirmed``); los avisos ``AGR`` siguen dentro, porque son
contratos y no duplicados. ``licitaciones_canonicas`` es otra cosa: el universo de
la web pública, colapsado además por clave.

``security_invoker``: manda la RLS de quien consulta y no la del dueño, así que la
Data API de Supabase no gana nada con ella.

Una columna nueva de ``licitaciones`` no aparece sola aquí: se añade con otra
revisión si interesa para analizar. Fuera quedan las del pipeline
(``raw_keywords``, ``filter_version``, ``classifier_model_version``,
``documentos_comprobado_at``).

Revision ID: v231_licitaciones_unicas
Revises: v230_mcp_audit_log
"""

from __future__ import annotations

from alembic import op

revision = "v231_licitaciones_unicas"
down_revision = "v230_mcp_audit_log"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute(
        "CREATE VIEW licitaciones_unicas WITH (security_invoker = true) AS "
        "SELECT l.id_externo, l.titulo, l.descripcion, l.organo_contratacion, l.organo_id, "
        "l.organo_ref_fuente, l.fuente, l.estado, l.url, "
        "l.importe, l.importe_num, l.importe_tipo, l.importe_base_sin_iva, l.importe_con_iva, "
        "l.valor_estimado, l.moneda, "
        "l.cpv, l.tipo_contrato, l.procedimiento, l.tramitacion, l.sistema_contratacion, "
        "l.marco_ref, l.tipos_anuncio, l.peso_precio_pct, "
        "l.provincia, l.ccaa, l.nuts_code, "
        "l.fecha_publicacion, l.fecha_publicacion_ts, l.fecha_pub_d, "
        "l.fecha_limite, l.fecha_limite_ts, "
        "l.fecha_inicio, l.fecha_inicio_ts, l.fecha_fin, l.fecha_fin_ts, "
        "l.duracion_valor, l.duracion_valor_num, l.duracion_unidad, l.prorroga_descripcion, "
        "l.fecha_actualizacion_fuente, l.fecha_actualizacion_fuente_ts, "
        "l.fecha_extraccion, l.fecha_extraccion_ts, "
        "l.primera_extraccion, l.primera_extraccion_ts, "
        "l.tecnologia, l.ml_tecnologias, l.ml_tech_principal, l.ml_proba, l.ml_proba_max, "
        "l.analysis_universe, l.inclusion_reason, l.search_vector "
        "FROM licitaciones l "
        "WHERE NOT EXISTS (SELECT 1 FROM licitaciones_duplicados d "
        "WHERE d.licitacion_id = l.id_externo AND d.status = 'confirmed')"
    )


def downgrade() -> None:
    op.execute("DROP VIEW IF EXISTS licitaciones_unicas")
