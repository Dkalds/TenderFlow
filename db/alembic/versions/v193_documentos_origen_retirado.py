"""v193: ``documentos.origen`` y ``documentos.retirado_at``; identidad nueva de Navarra.

Revision ID: v193_documentos_origen_retirado
Revises: v192_api_keys_validar_dueno
Create Date: 2026-11-30

Qué falla hoy
-------------
Un pliego que la plataforma de origen retira o sustituye se sigue presentando
como vigente: ``upsert_meta`` solo inserta y refresca, nunca da de baja lo que
la fuente ya no lista. La ficha, el asistente y las citas leen entonces la
versión vieja de un pliego rectificado.

Dar de baja exige saber **quién escribió cada fila**: una pasada solo puede
retirar lo suyo. El host de la URI no sirve. El 2026-11-30, 58 licitaciones
agregadas tenían pliegos alojados en la PSCP llegados por el ATOM de PLACSP,
con otra identidad que la que da la ficha de la PSCP: decidir por host habría
retirado 251 pliegos vigentes al pasar la pasada de la PSCP.

Y en Navarra la identidad (``navarra-{cod}-{orden}``) es la posición del
adjunto: si el portal lo sustituye en el mismo hueco, no se ve.

Qué hace
--------
1. ``origen text``: la pasada que escribió la fila (``placsp``, ``pscp``,
   ``andalucia``, ``navarra``, ``ted``, ``tacrc``). ``NULL`` es «no se sabe» y
   una fila así **nunca se retira sola**. ``CHECK`` con la lista cerrada,
   ``NOT VALID`` y validado tras el relleno: una errata en un escritor
   cambiaría en silencio el alcance de la baja.
2. ``retirado_at timestamptz``: cuándo la fuente dejó de listarlo. Retirar es
   marcar: el texto, los fragmentos y el binario se conservan (ADR-029 §C
   rige igual), y la marca se quita si la fuente vuelve a listar el hash.
   Esta revisión solo crea la columna; quién la escribe y quién la filtra llega
   con el código que la usa.
3. Relleno de ``origen`` para las filas existentes, por la forma con la que
   cada pasada compone su identidad o su URI, en este orden:

   - ``ted-…`` → ``ted``; ``tacrc-…`` → ``tacrc``; ``navarra-…`` → ``navarra``
     (prefijos que solo ponen esas pasadas).
   - descarga del buscador de la Junta → ``andalucia``.
   - ``portal-api/descarrega-document`` en una fila ``pscp:`` o ``ted:`` →
     ``pscp``. En una agregada esa URI llegó por el ATOM.
   - cualquier otra fila ``placsp:``/``placsp_agregadas:`` → ``placsp`` (el
     ATOM es el único otro escritor de esas filas), y los pliegos de PLACSP
     que se copiaban a filas ``ted:`` hasta el 2026-11-04 → ``placsp``.
   - el resto queda ``NULL``.

   Solo toca filas con ``origen IS NULL``: reaplicar no cambia nada.
4. Navarra: ``source_hash`` pasa a ``navarra-{cod}-{orden}-{h}``, con ``h`` los
   doce primeros hex del sha256 del nombre del adjunto. El portal pone la hora
   de subida en el nombre (``Pliego regulador_20261112111731_CSV.pdf``), así
   que un adjunto sustituido cambia de identidad. ``filename`` es el mismo
   nombre que hashea ``scraper.documentos_plataforma.parse_detalle_navarra``,
   así que el relleno da el valor exacto. Solo filas en el formato viejo:
   reaplicar no cambia nada. Añadir un sufijo no rompe
   ``uq_documentos_lic_tipo_hash``.

Bloqueos
--------
Los dos ``ADD COLUMN`` sin valor por defecto son solo de catálogo. Los
``UPDATE`` toman cerrojo de fila sobre ~185 000 filas (producción,
2026-11-30): ``lock_timeout`` para no quedarse esperando detrás de una
ingesta. ``VALIDATE`` toma ``SHARE UPDATE EXCLUSIVE``, que no bloquea lecturas
ni escrituras.

Downgrade: quita el ``CHECK`` y las dos columnas (se pierden las marcas de
retirada) y devuelve los hashes de Navarra al formato viejo.

DIALECT-GUARDED: solo actúa en Postgres.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op

revision: str = "v193_documentos_origen_retirado"
down_revision: str | Sequence[str] | None = "v192_api_keys_validar_dueno"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ORIGENES = ("placsp", "pscp", "andalucia", "navarra", "ted", "tacrc")
RESTRICCION = "ck_documentos_origen"

_DESCARGA_JUNTA = (
    "https://www.juntadeandalucia.es/haciendayadministracionpublica/apl/"
    "pdc_sirec_documentacion/rest/descargar/documento/"
)
_DESCARGA_PSCP = "https://contractaciopublica.cat/portal-api/descarrega-document/"

RELLENO_ORIGEN = f"""
UPDATE documentos d SET origen = x.origen
FROM (
    SELECT id, CASE
        WHEN starts_with(source_hash, 'ted-') THEN 'ted'
        WHEN starts_with(source_hash, 'tacrc-') THEN 'tacrc'
        WHEN starts_with(source_hash, 'navarra-') THEN 'navarra'
        WHEN starts_with(uri, '{_DESCARGA_JUNTA}') THEN 'andalucia'
        WHEN starts_with(uri, '{_DESCARGA_PSCP}')
             AND (starts_with(licitacion_id, 'pscp:') OR starts_with(licitacion_id, 'ted:'))
            THEN 'pscp'
        WHEN starts_with(licitacion_id, 'placsp:')
             OR starts_with(licitacion_id, 'placsp_agregadas:') THEN 'placsp'
        WHEN starts_with(licitacion_id, 'ted:') AND strpos(uri, 'contrataciondelestado.es') > 0
            THEN 'placsp'
    END AS origen
    FROM documentos WHERE origen IS NULL
) x
WHERE x.id = d.id AND x.origen IS NOT NULL
"""

#: ``navarra-{cod}-{orden}``, el formato de antes de esta revisión.
_HASH_NAVARRA_VIEJO = "^navarra-[0-9A-Fa-f]{16,32}-[0-9]{1,4}$"
_HASH_NAVARRA_NUEVO = "^navarra-[0-9A-Fa-f]{16,32}-[0-9]{1,4}-[0-9a-f]{12}$"

REHASH_NAVARRA = f"""
UPDATE documentos
   SET source_hash = source_hash || '-'
       || left(encode(sha256(convert_to(coalesce(filename, ''), 'UTF8')), 'hex'), 12)
 WHERE source_hash ~ '{_HASH_NAVARRA_VIEJO}'
"""


def _is_postgres() -> bool:
    return op.get_bind().dialect.name == "postgresql"


def upgrade() -> None:
    if not _is_postgres():
        return
    op.add_column("documentos", sa.Column("origen", sa.Text(), nullable=True))
    op.add_column(
        "documentos", sa.Column("retirado_at", sa.TIMESTAMP(timezone=True), nullable=True)
    )
    # SET + RESET y no SET LOCAL: alembic aplica la cadena en una transacción,
    # y un SET LOCAL arrastraría el límite a las revisiones siguientes.
    op.execute("SET lock_timeout = '5s'")
    op.execute(RELLENO_ORIGEN)
    op.execute(REHASH_NAVARRA)
    valores = ", ".join(f"'{o}'" for o in ORIGENES)
    op.execute(
        f"ALTER TABLE documentos ADD CONSTRAINT {RESTRICCION} "
        f"CHECK (origen IN ({valores})) NOT VALID"
    )
    op.execute(f"ALTER TABLE documentos VALIDATE CONSTRAINT {RESTRICCION}")
    op.execute("RESET lock_timeout")


def downgrade() -> None:
    if not _is_postgres():
        return
    op.execute(
        "UPDATE documentos SET source_hash = regexp_replace(source_hash, '-[0-9a-f]{12}$', '') "
        f"WHERE source_hash ~ '{_HASH_NAVARRA_NUEVO}'"
    )
    op.execute(f"ALTER TABLE documentos DROP CONSTRAINT IF EXISTS {RESTRICCION}")
    op.drop_column("documentos", "retirado_at")
    op.drop_column("documentos", "origen")
