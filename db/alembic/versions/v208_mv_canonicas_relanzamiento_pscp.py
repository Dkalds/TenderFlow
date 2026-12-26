"""v208: en la vista de canónicas, un expediente cerrado de PSCP no tapa a su relanzamiento.

Revision ID: v208_mv_canonicas_relanzamiento_pscp
Revises: v207_adj_nif_normalizado_indice
Create Date: 2026-12-26

Qué falla hoy
-------------
``v205`` puso detrás el expediente cerrado de PLACSP para que su relanzamiento
del mismo mes tenga ficha pública. En PSCP no podía ir igual: la plataforma
abre una ficha por fase del mismo expediente y la de la fase anterior se queda
en ``PUB``, así que «cerrado detrás» publicaría la ficha atrasada en vez de la
adjudicada (``139/2023/CMSERV2``, dos fichas del mismo día). Medido el
2026-12-26: un grupo PSCP con relanzamiento real tapado, el del Consorci del
Parc Natural de la Serra de Collserola (``X2026000761`` anulado,
``X2026000761.1`` publicado cuatro días después).

Qué hace
--------
Reconstruye la vista con el tercer criterio ampliado
(:func:`db.sql_fragments.cerrada_relanzada_sql`): una fila PSCP cerrada va
detrás solo si su grupo tiene otra ficha PSCP con **otro** ``codi_expedient``,
abierta, publicada un día posterior, no confirmada como duplicada y cuyo
expediente no tenga ya otra ficha cerrada (si la tiene, es una ficha de fase
atrasada, no un relanzamiento). La gemela se busca por
``idx_lic_clave_canonica_v101`` y solo para las filas PSCP cerradas. La
clave del grupo, el ``WHERE`` y el resto del orden son los de ``v205``.

Cómo: construir y permutar, idéntico a ``v205``. ``v206`` y ``v207`` no tocan
la vista, así que el downgrade restaura el cuerpo de ``v205``.

Qué cambia en las cifras
------------------------
Ninguna fila entra ni sale del universo publicable: el 2026-12-26 cambia el
representante de un grupo, el de Collserola. La ficha del cerrado sigue
respondiendo en su URL.

El detector de duplicados aplica la misma regla en PSCP
(``services.dedupe._relanza_una_cerrada``).

DIALECT-GUARDED: solo actúa en Postgres.
"""

from __future__ import annotations

from alembic import op

revision: str = "v208_mv_canonicas_relanzamiento_pscp"
down_revision: str | None = "v207_adj_nif_normalizado_indice"
branch_labels: str | tuple[str, ...] | None = None
depends_on: str | tuple[str, ...] | None = None

VISTA = "licitaciones_canonicas"
#: Nombre transitorio mientras se construye la vista nueva junto a la vieja.
VISTA_NUEVA = f"{VISTA}_v208"
INDICE_ORGANO = f"idx_{VISTA}_organo"

# Piezas congeladas, copiadas de ``v205``. Entre las dos versiones solo cambia
# el tercer criterio: ``_CERRADA_RELANZADA`` sustituye a ``_CERRADA_EN_PLACSP``.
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
#: El de ``v205``: es lo que restaura el downgrade.
_CERRADA_EN_PLACSP = (
    "CASE WHEN (l.fuente = 'placsp' OR left(l.fuente, 5) = 'bulk_') "
    "AND l.estado IN ('RES', 'ADJ', 'ANUL', 'AGR', 'EJEC') THEN 1 ELSE 0 END"
)


def _huella(a: str) -> str:
    """La expresión de ``idx_lic_clave_canonica_v101`` sobre el alias ``a``."""
    return (
        f"md5(nullif(lower(translate(btrim(coalesce({a}.organo_contratacion, '')), "
        "'áàäâéèëêíìïîóòöôúùüûñçÁÀÄÂÉÈËÊÍÌÏÎÓÒÖÔÚÙÜÛÑÇ', "
        "'aaaaeeeeiiiioooouuuuncAAAAEEEEIIIIOOOOUUUUNC')), '') || chr(31) || "
        f"CASE WHEN {a}.cpv ~ '^[0-9]{{4}}' THEN substr({a}.cpv, 1, 4) ELSE '' END "
        f"|| chr(31) || substr(coalesce({a}.fecha_publicacion, {a}.primera_extraccion, "
        f"{a}.fecha_extraccion, ''), 1, 7) || chr(31) || lower(btrim({a}.titulo)))"
    )


_CERRADA_RELANZADA = (
    "CASE WHEN (l.fuente = 'placsp' OR left(l.fuente, 5) = 'bulk_') "
    "AND l.estado IN ('RES', 'ADJ', 'ANUL', 'AGR', 'EJEC') THEN 1 "
    "WHEN l.fuente = 'pscp' AND l.estado IN ('RES', 'ADJ', 'ANUL', 'AGR', 'EJEC') "
    f"AND EXISTS (SELECT 1 FROM licitaciones r WHERE {_huella('r')} = {_huella('l')} "
    "AND r.fuente = 'pscp' AND substring(r.id_externo from '^pscp:[^:]+:(.*)$') "
    "<> substring(l.id_externo from '^pscp:[^:]+:(.*)$') "
    "AND coalesce(r.estado, '') NOT IN ('RES', 'ADJ', 'ANUL', 'AGR', 'EJEC', 'PRE', 'CPM') "
    "AND left(nullif(r.fecha_publicacion, ''), 10) > left(nullif(l.fecha_publicacion, ''), 10) "
    "AND r.id_externo NOT IN (SELECT licitacion_id FROM licitaciones_duplicados "
    "WHERE status = 'confirmed') "
    f"AND NOT EXISTS (SELECT 1 FROM licitaciones s WHERE {_huella('s')} = {_huella('r')} "
    "AND s.fuente = 'pscp' AND substring(s.id_externo from '^pscp:[^:]+:(.*)$') "
    "= substring(r.id_externo from '^pscp:[^:]+:(.*)$') "
    "AND s.estado IN ('RES', 'ADJ', 'ANUL', 'AGR', 'EJEC'))) THEN 1 ELSE 0 END"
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


_CUERPO = _cuerpo(f"{_ANUNCIO_Y_FUENTE}, {_CERRADA_RELANZADA}, {_ANTIGUEDAD}")
#: El de ``v205``: es lo que restaura el downgrade.
_CUERPO_ANTERIOR = _cuerpo(f"{_ANUNCIO_Y_FUENTE}, {_CERRADA_EN_PLACSP}, {_ANTIGUEDAD}")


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
