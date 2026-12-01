"""v195: en la vista de canónicas, un anuncio previo no tapa a su licitación.

Revision ID: v195_mv_canonicas_anuncio_previo_al_final
Revises: v194_documentos_origen_retirado
Create Date: 2026-12-01

Qué falla hoy
-------------
La vista ``licitaciones_canonicas`` (superficie pública, sitemap y hubs) deja
una fila por grupo de órgano + CPV4 + año-mes + título, y elige la canónica por
fuente (PLACSP → resto → TED) y antigüedad. Un anuncio previo (``PRE``) o una
consulta preliminar (``CPM``, o cualquier fila de ``placsp_consultas``) se
publica antes que la licitación que anuncia: cuando los dos caen en el mismo mes
con el mismo título, la ficha pública era la del anuncio, sin plazo ni pliego,
y la licitación no tenía ninguna. Medido el 2026-12-01: en tres de los cinco
pares de producción que el detector había marcado así, anuncio y licitación son
de TED y del mismo mes.

Qué hace
--------
Reconstruye la vista con un criterio nuevo **delante** de los de ``v168``:
:func:`db.sql_fragments.anuncio_previo_sql` (``1`` si la fila anuncia, ``0`` si
licita). La clave del grupo no cambia, así que el índice ``idx_lic_clave_canonica``
tampoco; el ``WHERE`` tampoco. El anti-join de ``db/repositories/publico.py``
sale del mismo fragmento y ordena igual.

El detector de duplicados (``services.dedupe``) no lleva este criterio, a
propósito: sus marcas no se reescriben y un orden que cambia con el estado
dejaría pares recíprocos. Lo que hace es no escribir la marca que taparía a la
licitación. Ver ``anuncio_previo_sql``.

Cómo: construir y permutar, idéntico a ``v168``. ``DROP`` + ``CREATE`` dejaría
la superficie pública sin vista mientras se construye.

Qué cambia en las cifras
------------------------
Ninguna fila entra ni sale del universo publicable: solo cambia cuál representa
a su grupo cuando el grupo mezcla un anuncio y una licitación. La ficha del
anuncio deja de estar en el sitemap y la de la licitación entra; la del anuncio
sigue respondiendo en su URL, como cualquier fila que deja de ser canónica.

DIALECT-GUARDED: solo actúa en Postgres.
"""

from __future__ import annotations

from alembic import op

revision: str = "v195_mv_canonicas_anuncio_previo_al_final"
down_revision: str | None = "v194_documentos_origen_retirado"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

VISTA = "licitaciones_canonicas"
#: Nombre transitorio mientras se construye la vista nueva junto a la vieja.
VISTA_NUEVA = f"{VISTA}_v195"

# Cuerpo congelado, compuesto desde ``db/repositories/publico.py`` y
# ``db/sql_fragments.py`` al escribir la revisión. La única diferencia con
# ``v168`` es el primer criterio del ``ORDER BY`` tras la clave:
# ``CASE WHEN l.estado IN ('PRE', 'CPM') OR l.fuente = 'placsp_consultas' ...``.
_CUERPO = (
    "SELECT DISTINCT ON "
    "(coalesce(md5(nullif(lower(translate(btrim(coalesce(l.organo_contratacion, '')), "
    "'áàäâéèëêíìïîóòöôúùüûñçÁÀÄÂÉÈËÊÍÌÏÎÓÒÖÔÚÙÜÛÑÇ', "
    "'aaaaeeeeiiiioooouuuuncAAAAEEEEIIIIOOOOUUUUNC')), '') || chr(31) || CASE WHEN l.cpv "
    "~ '^[0-9]{4}' THEN substr(l.cpv, 1, 4) ELSE '' END || chr(31) || "
    "substr(coalesce(l.fecha_publicacion, l.primera_extraccion, l.fecha_extraccion, ''), "
    "1, 7) || chr(31) || lower(btrim(l.titulo))), 'r:' || l.id_externo)) l.id_externo, "
    "l.titulo, l.ccaa, l.cpv, l.fecha_publicacion, l.fecha_extraccion FROM licitaciones l"
    " WHERE l.titulo IS NOT NULL AND length(trim(l.titulo)) >= 25 AND (l.importe IS NOT "
    "NULL OR length(coalesce(l.descripcion, '')) >= 200) AND l.id_externo NOT IN (SELECT "
    "licitacion_id FROM licitaciones_duplicados WHERE status = 'confirmed') AND "
    "((COALESCE(l.analysis_universe, 'technology_observed') = 'technology_observed' OR "
    "l.analysis_universe IN ('galicia_rss_recent_technology_observed', "
    "'euskadi_rss_recent_technology_observed') OR (l.tecnologia IS NOT NULL AND "
    "l.tecnologia <> '') OR (l.ml_tecnologias IS NOT NULL AND l.ml_tecnologias <> '')) OR"
    " l.inclusion_reason = 'cpv_ti_universe') ORDER BY "
    "coalesce(md5(nullif(lower(translate(btrim(coalesce(l.organo_contratacion, '')), "
    "'áàäâéèëêíìïîóòöôúùüûñçÁÀÄÂÉÈËÊÍÌÏÎÓÒÖÔÚÙÜÛÑÇ', "
    "'aaaaeeeeiiiioooouuuuncAAAAEEEEIIIIOOOOUUUUNC')), '') || chr(31) || CASE WHEN l.cpv "
    "~ '^[0-9]{4}' THEN substr(l.cpv, 1, 4) ELSE '' END || chr(31) || "
    "substr(coalesce(l.fecha_publicacion, l.primera_extraccion, l.fecha_extraccion, ''), "
    "1, 7) || chr(31) || lower(btrim(l.titulo))), 'r:' || l.id_externo), CASE WHEN "
    "l.estado IN ('PRE', 'CPM') OR l.fuente = 'placsp_consultas' THEN 1 ELSE 0 END, CASE "
    "WHEN l.fuente = 'placsp' OR left(l.fuente, 5) = 'bulk_' THEN 0 WHEN l.fuente = 'ted'"
    " THEN 2 ELSE 1 END, coalesce(l.fecha_publicacion, '9999'), "
    "coalesce(l.primera_extraccion, l.fecha_extraccion, '9999'), l.id_externo"
)

# El de ``v168``, copiado literalmente: es lo que restaura el downgrade.
_CUERPO_ANTERIOR = (
    "SELECT DISTINCT ON "
    "(coalesce(md5(nullif(lower(translate(btrim(coalesce(l.organo_contratacion, '')), "
    "'áàäâéèëêíìïîóòöôúùüûñçÁÀÄÂÉÈËÊÍÌÏÎÓÒÖÔÚÙÜÛÑÇ', "
    "'aaaaeeeeiiiioooouuuuncAAAAEEEEIIIIOOOOUUUUNC')), '') || chr(31) || CASE WHEN l.cpv "
    "~ '^[0-9]{4}' THEN substr(l.cpv, 1, 4) ELSE '' END || chr(31) || "
    "substr(coalesce(l.fecha_publicacion, l.primera_extraccion, l.fecha_extraccion, ''), "
    "1, 7) || chr(31) || lower(btrim(l.titulo))), 'r:' || l.id_externo)) l.id_externo, "
    "l.titulo, l.ccaa, l.cpv, l.fecha_publicacion, l.fecha_extraccion FROM licitaciones l"
    " WHERE l.titulo IS NOT NULL AND length(trim(l.titulo)) >= 25 AND (l.importe IS NOT "
    "NULL OR length(coalesce(l.descripcion, '')) >= 200) AND l.id_externo NOT IN (SELECT "
    "licitacion_id FROM licitaciones_duplicados WHERE status = 'confirmed') AND "
    "((COALESCE(l.analysis_universe, 'technology_observed') = 'technology_observed' OR "
    "l.analysis_universe IN ('galicia_rss_recent_technology_observed', "
    "'euskadi_rss_recent_technology_observed') OR (l.tecnologia IS NOT NULL AND "
    "l.tecnologia <> '') OR (l.ml_tecnologias IS NOT NULL AND l.ml_tecnologias <> '')) OR"
    " l.inclusion_reason = 'cpv_ti_universe') ORDER BY "
    "coalesce(md5(nullif(lower(translate(btrim(coalesce(l.organo_contratacion, '')), "
    "'áàäâéèëêíìïîóòöôúùüûñçÁÀÄÂÉÈËÊÍÌÏÎÓÒÖÔÚÙÜÛÑÇ', "
    "'aaaaeeeeiiiioooouuuuncAAAAEEEEIIIIOOOOUUUUNC')), '') || chr(31) || CASE WHEN l.cpv "
    "~ '^[0-9]{4}' THEN substr(l.cpv, 1, 4) ELSE '' END || chr(31) || "
    "substr(coalesce(l.fecha_publicacion, l.primera_extraccion, l.fecha_extraccion, ''), "
    "1, 7) || chr(31) || lower(btrim(l.titulo))), 'r:' || l.id_externo), CASE WHEN "
    "l.fuente = 'placsp' OR left(l.fuente, 5) = 'bulk_' THEN 0 WHEN l.fuente = 'ted' THEN"
    " 2 ELSE 1 END, coalesce(l.fecha_publicacion, '9999'), coalesce(l.primera_extraccion,"
    " l.fecha_extraccion, '9999'), l.id_externo"
)


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _indices_secundarios() -> None:
    """Los mismos tres que puso v94, sobre el nombre definitivo."""
    op.execute(
        f"CREATE INDEX IF NOT EXISTS idx_{VISTA}_fecha_pub "
        f"ON {VISTA} (fecha_publicacion DESC NULLS LAST, id_externo)"
    )
    op.execute(f"CREATE INDEX IF NOT EXISTS idx_{VISTA}_ccaa ON {VISTA} (ccaa)")
    op.execute(f"CREATE INDEX IF NOT EXISTS idx_{VISTA}_cpv ON {VISTA} (cpv)")


def _permutar(cuerpo: str) -> None:
    """Construye la vista con ``cuerpo`` al lado de la actual y la sustituye."""
    # Construir recorre y ordena las filas publicables: por encima del límite
    # del rol de la API, dentro de lo que un despliegue espera una vez.
    op.execute("SET statement_timeout = 0")
    op.execute(f"DROP MATERIALIZED VIEW IF EXISTS {VISTA_NUEVA}")
    op.execute(f"CREATE MATERIALIZED VIEW {VISTA_NUEVA} AS {cuerpo}")
    # ÚNICO y no a secas: es el requisito de `REFRESH ... CONCURRENTLY`.
    op.execute(f"CREATE UNIQUE INDEX uq_{VISTA_NUEVA}_id_externo ON {VISTA_NUEVA} (id_externo)")
    # La permuta: de aquí al final son milisegundos.
    op.execute(f"DROP MATERIALIZED VIEW IF EXISTS {VISTA}")
    op.execute(f"ALTER MATERIALIZED VIEW {VISTA_NUEVA} RENAME TO {VISTA}")
    op.execute(f"ALTER INDEX uq_{VISTA_NUEVA}_id_externo RENAME TO uq_{VISTA}_id_externo")
    _indices_secundarios()
    op.execute(f"ANALYZE {VISTA}")
    op.execute("RESET statement_timeout")


def upgrade() -> None:
    if not _is_postgres():
        return
    _permutar(_CUERPO)


def downgrade() -> None:
    if not _is_postgres():
        return
    _permutar(_CUERPO_ANTERIOR)
