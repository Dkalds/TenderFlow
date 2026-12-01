"""v195: índice de expresión del slug de órgano (``idx_lic_organo_slug``).

Revision ID: v195_lic_organo_slug_indice
Revises: v194_documentos_origen_retirado
Create Date: 2026-11-30

Qué falta
---------
La página pública de un órgano (``/licitaciones/organo/{slug}``) filtra
``listar`` y ``contar`` por el slug del órgano, que se calcula por fila con dos
``regexp_replace`` (``db.repositories.publico._organo_slug_sql``). Sin índice,
cada una recorre ``licitaciones`` entera evaluando la regexp: medido el
2026-11-30, 3,7 s el escaneo solo, dos veces por página. Mientras la página
existía únicamente para los ~3.000 órganos con hub (``>= 3`` anuncios) se
toleraba; abrirla a los ~2.400 que tienen uno o dos anuncios la duplica.

Lo que hace
-----------
Indexa esa expresión. El listado de un órgano pasa a ``Bitmap Index Scan`` sobre
este índice y bucle anidado contra ``licitaciones_canonicas`` por su índice
único, en vez de un ``Seq Scan`` con la regexp como ``Filter``.

Por qué un índice de expresión y no una columna
-----------------------------------------------
Una columna generada ``STORED`` reescribe ``licitaciones`` con
``ACCESS EXCLUSIVE`` durante toda la reescritura (bloquea la ingesta y la API)
y además necesita este mismo índice. Llevar el slug al maestro ``organos``
(ADR-032) cambiaría qué identifica cada URL ya indexada: unas 250 fusionarían o
cambiarían de slug. Esa decisión es otra; esta conserva las URLs.

El índice solo se usa si la expresión de la consulta coincide **carácter a
carácter** con la de aquí, y una migración no importa código de la app:
``tests/test_v195_lic_organo_slug_indice_migration.py`` compara esta copia con
``_organo_slug_sql`` y comprueba en Postgres que el plan la recorre. Si algún día
divergen, la corrección es una revisión nueva, no editar esta.

``CONCURRENTLY`` en bloque autocommit, como ``v101`` y ``v189``. Si falla a
medias deja un índice ``INVALID``; el reintento lo tira antes de crearlo
(``_descartar_si_invalido``, como ``v143``). El ``ANALYZE``
recoge las estadísticas de la expresión, sin las que el planificador estima a
ciegas cuántas filas tiene un órgano.

DIALECT-GUARDED: solo actúa en Postgres.
"""

from __future__ import annotations

from collections.abc import Sequence

from alembic import op

revision: str = "v195_lic_organo_slug_indice"
down_revision: str | Sequence[str] | None = "v194_documentos_origen_retirado"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

INDICE = "idx_lic_organo_slug"

#: Gemela congelada de ``db.repositories.publico._organo_slug_sql("licitaciones")``.
ORGANO_SLUG_SQL = (
    "trim(both '-' from regexp_replace(regexp_replace(lower(translate("
    "coalesce(licitaciones.organo_contratacion, ''), "
    "'áàäâéèëêíìïîóòöôúùüûñçÁÀÄÂÉÈËÊÍÌÏÎÓÒÖÔÚÙÜÛÑÇ', "
    "'aaaaeeeeiiiioooouuuuncAAAAEEEEIIIIOOOOUUUUNC')), "
    "'[^a-z0-9]+', '-', 'g'), '-+', '-', 'g'))"
)


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def _descartar_si_invalido(nombre: str) -> None:
    """Tira ``nombre`` si existe como ``INVALID`` (un ``CONCURRENTLY`` fallido).

    Sin esto, el ``IF NOT EXISTS`` de un reintento daría por bueno el índice
    inválido y el filtro de órgano seguiría con el escaneo completo. Como ``v143``.
    """
    fila = (
        op.get_bind()
        .exec_driver_sql(
            "SELECT i.indisvalid FROM pg_index i "
            "JOIN pg_class c ON c.oid = i.indexrelid WHERE c.relname = %s",
            (nombre,),
        )
        .fetchone()
    )
    if fila is not None and not fila[0]:
        op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {nombre}")


def upgrade() -> None:
    if not _is_postgres():
        return
    with op.get_context().autocommit_block():
        op.execute("SET statement_timeout = 0")
        op.execute("SET lock_timeout = '30s'")
        _descartar_si_invalido(INDICE)
        op.execute(
            f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {INDICE} ON licitaciones (({ORGANO_SLUG_SQL}))"
        )
        op.execute("ANALYZE licitaciones")
        op.execute("RESET lock_timeout")
        op.execute("RESET statement_timeout")


def downgrade() -> None:
    if not _is_postgres():
        return
    with op.get_context().autocommit_block():
        op.execute(f"DROP INDEX CONCURRENTLY IF EXISTS {INDICE}")
