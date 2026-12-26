"""v205: en la vista de canónicas, un expediente cerrado no tapa a su relanzamiento.

Revision ID: v205_mv_canonicas_relanzamiento
Revises: v204_watchlist_rules_ambito
Create Date: 2026-12-26

Qué falla hoy
-------------
``licitaciones_canonicas`` (sitemap, hubs, listado público) deja una fila por
órgano + CPV4 + año-mes + título y, dentro de la misma fuente, elige la más
antigua. Cuando un órgano resuelve o anula un expediente y lo relanza el mismo
mes con el mismo título, la ficha pública es la del cerrado y la licitación en
plazo no tiene ninguna. Medido el 2026-12-26: cuatro grupos de PLACSP así, uno
de ellos el de Teguise (2026/6486 resuelto, 2026/7738 relanzado). El detector
ya no marca el relanzamiento como duplicado (``services.dedupe``,
``_relanza_una_cerrada``); faltaba la proyección.

Qué hace
--------
Reconstruye la vista con un criterio nuevo detrás del de fuente:
:func:`db.sql_fragments.cerrada_en_placsp_sql` (``1`` para un expediente de
PLACSP cerrado, ``0`` para el resto). La clave del grupo y el ``WHERE`` son los
de ``v198``, así que ``idx_lic_clave_canonica`` no cambia. El anti-join de
``db/repositories/publico.py`` sale del mismo fragmento y ordena igual.

Cómo: construir y permutar, idéntico a ``v198``.

Qué cambia en las cifras
------------------------
Ninguna fila entra ni sale del universo publicable: solo cambia cuál representa
a un grupo de PLACSP que mezcla un expediente cerrado y uno abierto, y solo
cuando el cerrado ganaba por antigüedad (fecha, extracción e id, empates del
mismo día incluidos): cuatro grupos el 2026-12-26, ninguno por empate. La ficha
del cerrado sigue respondiendo en su URL.

El detector de duplicados aplica la misma regla dentro de PLACSP
(``services.dedupe._relanza_una_cerrada``), para que el Radar no esconda la
fila que el sitemap publica.

DIALECT-GUARDED: solo actúa en Postgres.
"""

from __future__ import annotations

from alembic import op

revision: str = "v205_mv_canonicas_relanzamiento"
down_revision: str | None = "v204_watchlist_rules_ambito"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

VISTA = "licitaciones_canonicas"
#: Nombre transitorio mientras se construye la vista nueva junto a la vieja.
VISTA_NUEVA = f"{VISTA}_v205"
INDICE_ORGANO = f"idx_{VISTA}_organo"

# Piezas congeladas, copiadas de ``v198``. Entre las dos versiones solo cambia
# el orden: ``_CERRADA_EN_PLACSP`` entra detrás del rango de fuente.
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
_ANUNCIO_Y_FUENTE = (
    "CASE WHEN l.estado IN ('PRE', 'CPM') OR l.fuente = 'placsp_consultas' THEN 1 ELSE 0 "
    "END, CASE WHEN l.fuente = 'placsp' OR left(l.fuente, 5) = 'bulk_' THEN 0 WHEN "
    "l.fuente = 'ted' THEN 2 ELSE 1 END"
)
_CERRADA_EN_PLACSP = (
    "CASE WHEN (l.fuente = 'placsp' OR left(l.fuente, 5) = 'bulk_') "
    "AND l.estado IN ('RES', 'ADJ', 'ANUL', 'AGR', 'EJEC') THEN 1 ELSE 0 END"
)
_ANTIGUEDAD = (
    "coalesce(l.fecha_publicacion, '9999'), "
    "coalesce(l.primera_extraccion, l.fecha_extraccion, '9999'), l.id_externo"
)
_COLUMNAS = (
    "l.id_externo, l.titulo, l.ccaa, l.cpv, l.fecha_publicacion, l.fecha_extraccion, "
    "l.organo_contratacion, "
    "trim(both '-' from regexp_replace(regexp_replace(lower(translate("
    "coalesce(l.organo_contratacion, ''), "
    "'áàäâéèëêíìïîóòöôúùüûñçÁÀÄÂÉÈËÊÍÌÏÎÓÒÖÔÚÙÜÛÑÇ', "
    "'aaaaeeeeiiiioooouuuuncAAAAEEEEIIIIOOOOUUUUNC')), "
    "'[^a-z0-9]+', '-', 'g'), '-+', '-', 'g')) AS organo_slug"
)


def _cuerpo(orden: str) -> str:
    return (
        f"SELECT DISTINCT ON ({_CLAVE}) {_COLUMNAS} FROM licitaciones l "
        f"WHERE {_PUBLICABLE} ORDER BY {_CLAVE}, {orden}"
    )


_CUERPO = _cuerpo(f"{_ANUNCIO_Y_FUENTE}, {_CERRADA_EN_PLACSP}, {_ANTIGUEDAD}")
#: El de ``v198``: es lo que restaura el downgrade.
_CUERPO_ANTERIOR = _cuerpo(f"{_ANUNCIO_Y_FUENTE}, {_ANTIGUEDAD}")


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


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
    # Los cuatro índices secundarios de `v198`, sobre el nombre definitivo.
    op.execute(
        f"CREATE INDEX IF NOT EXISTS idx_{VISTA}_fecha_pub "
        f"ON {VISTA} (fecha_publicacion DESC NULLS LAST, id_externo)"
    )
    op.execute(f"CREATE INDEX IF NOT EXISTS idx_{VISTA}_ccaa ON {VISTA} (ccaa)")
    op.execute(f"CREATE INDEX IF NOT EXISTS idx_{VISTA}_cpv ON {VISTA} (cpv)")
    op.execute(
        f"CREATE INDEX IF NOT EXISTS {INDICE_ORGANO} "
        f"ON {VISTA} (organo_slug, fecha_publicacion DESC NULLS LAST, id_externo)"
    )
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
