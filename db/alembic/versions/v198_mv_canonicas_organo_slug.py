"""v198: la vista de canónicas lleva el órgano y su slug.

Revision ID: v198_mv_canonicas_organo_slug
Revises: v197_domain_event_dispatches_lease
Create Date: 2026-12-25

Qué falta
---------
``licitaciones_canonicas`` no lleva el órgano, así que las consultas públicas
que lo necesitan se unen a ``licitaciones`` por cada una de las ~116.000 filas
de la vista y calculan el slug con dos ``regexp_replace`` por fila. Medido en
producción el 2026-12-25: 3,0 s el índice de órganos (22.016 páginas leídas)
con la base en reposo y 5,8 s de media bajo carga, dentro de ``/publico/hubs``,
cuya mediana es de 5,6 s.

Qué hace
--------
Reconstruye la vista con dos columnas más: ``organo_contratacion`` y
``organo_slug``. El slug se calcula una vez por refresco y no una vez por
petición. El índice de órganos y los recuentos salen de la vista sin tocar
``licitaciones``.

El ``DISTINCT ON``, el ``WHERE`` y el ``ORDER BY`` son los de ``v196``: ninguna
fila entra, sale ni cambia de canónica.

``idx_licitaciones_canonicas_organo`` sirve la página de un órgano: filtra por
slug y devuelve ya ordenado por fecha. ``idx_lic_organo_slug`` (``v195``) servía
eso mismo sobre la tabla; se conserva porque el código anterior lo sigue usando
hasta que se despliega el nuevo.
shortcut: ``idx_lic_organo_slug`` queda sin lecturas, retirarlo en una revisión
posterior cuando el código nuevo esté en producción.

Cómo: construir y permutar, idéntico a ``v196``. El código anterior funciona con
la vista nueva, que solo tiene columnas de más.

DIALECT-GUARDED: solo actúa en Postgres.
"""

from __future__ import annotations

from alembic import op

revision: str = "v198_mv_canonicas_organo_slug"
down_revision: str | None = "v197_domain_event_dispatches_lease"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

VISTA = "licitaciones_canonicas"
#: Nombre transitorio mientras se construye la vista nueva junto a la vieja.
VISTA_NUEVA = f"{VISTA}_v198"
INDICE_ORGANO = f"idx_{VISTA}_organo"

# Piezas congeladas, copiadas de ``v196``. Aquí van sueltas y no en dos cuerpos
# completos porque entre las dos versiones solo cambian las columnas.
_CLAVE = (
    "coalesce(md5(nullif(lower(translate(btrim(coalesce(l.organo_contratacion, '')), "
    "'áàäâéèëêíìïîóòöôúùüûñçÁÀÄÂÉÈËÊÍÌÏÎÓÒÖÔÚÙÜÛÑÇ', "
    "'aaaaeeeeiiiioooouuuuncAAAAEEEEIIIIOOOOUUUUNC')), '') || chr(31) || CASE WHEN l.cpv "
    "~ '^[0-9]{4}' THEN substr(l.cpv, 1, 4) ELSE '' END || chr(31) || "
    "substr(coalesce(l.fecha_publicacion, l.primera_extraccion, l.fecha_extraccion, ''), "
    "1, 7) || chr(31) || lower(btrim(l.titulo))), 'r:' || l.id_externo)"
)
_PUBLICABLE = (
    "l.titulo IS NOT NULL AND length(trim(l.titulo)) >= 25 AND (l.importe IS NOT "
    "NULL OR length(coalesce(l.descripcion, '')) >= 200) AND l.id_externo NOT IN (SELECT "
    "licitacion_id FROM licitaciones_duplicados WHERE status = 'confirmed') AND "
    "((COALESCE(l.analysis_universe, 'technology_observed') = 'technology_observed' OR "
    "l.analysis_universe IN ('galicia_rss_recent_technology_observed', "
    "'euskadi_rss_recent_technology_observed') OR (l.tecnologia IS NOT NULL AND "
    "l.tecnologia <> '') OR (l.ml_tecnologias IS NOT NULL AND l.ml_tecnologias <> '')) OR"
    " l.inclusion_reason = 'cpv_ti_universe')"
)
_ORDEN = (
    "CASE WHEN l.estado IN ('PRE', 'CPM') OR l.fuente = 'placsp_consultas' THEN 1 ELSE 0 "
    "END, CASE WHEN l.fuente = 'placsp' OR left(l.fuente, 5) = 'bulk_' THEN 0 WHEN "
    "l.fuente = 'ted' THEN 2 ELSE 1 END, coalesce(l.fecha_publicacion, '9999'), "
    "coalesce(l.primera_extraccion, l.fecha_extraccion, '9999'), l.id_externo"
)
_COLUMNAS_V196 = "l.id_externo, l.titulo, l.ccaa, l.cpv, l.fecha_publicacion, l.fecha_extraccion"
#: Gemela congelada de ``db.repositories.publico._organo_slug_sql("l")``.
_ORGANO_SLUG = (
    "trim(both '-' from regexp_replace(regexp_replace(lower(translate("
    "coalesce(l.organo_contratacion, ''), "
    "'áàäâéèëêíìïîóòöôúùüûñçÁÀÄÂÉÈËÊÍÌÏÎÓÒÖÔÚÙÜÛÑÇ', "
    "'aaaaeeeeiiiioooouuuuncAAAAEEEEIIIIOOOOUUUUNC')), "
    "'[^a-z0-9]+', '-', 'g'), '-+', '-', 'g'))"
)


def _cuerpo(columnas: str) -> str:
    return (
        f"SELECT DISTINCT ON ({_CLAVE}) {columnas} FROM licitaciones l "
        f"WHERE {_PUBLICABLE} ORDER BY {_CLAVE}, {_ORDEN}"
    )


_CUERPO = _cuerpo(f"{_COLUMNAS_V196}, l.organo_contratacion, {_ORGANO_SLUG} AS organo_slug")
#: El de ``v196``: es lo que restaura el downgrade.
_CUERPO_ANTERIOR = _cuerpo(_COLUMNAS_V196)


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


def _permutar(cuerpo: str, *, con_organo: bool) -> None:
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
    if con_organo:
        op.execute(
            f"CREATE INDEX IF NOT EXISTS {INDICE_ORGANO} "
            f"ON {VISTA} (organo_slug, fecha_publicacion DESC NULLS LAST, id_externo)"
        )
    op.execute(f"ANALYZE {VISTA}")
    op.execute("RESET statement_timeout")


def upgrade() -> None:
    if not _is_postgres():
        return
    _permutar(_CUERPO, con_organo=True)


def downgrade() -> None:
    if not _is_postgres():
        return
    _permutar(_CUERPO_ANTERIOR, con_organo=False)
