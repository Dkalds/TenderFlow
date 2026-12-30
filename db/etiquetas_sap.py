"""Licitaciones guardadas que dicen «SAP» y no llevan la etiqueta ``SAP``.

Solo la lectura: qué filas merecen la etiqueta lo decide
``scraper.reglas_guardadas.reetiquetada``. Las escriben ``scripts/reetiquetar_sap.py``
y ``scheduler/reprocesos.py`` por el upsert de la ingesta, el único escritor de
``licitaciones.tecnologia``.
"""

from __future__ import annotations

from db.connection import connect_read
from db.repositories.base import rows_to_dicts
from db.sql_fragments import tecnologia_tokens_sql
from db.upsert import _LIC_KEYS, Licitacion


def candidatas_sap() -> list[Licitacion]:
    """Filas ya etiquetadas, sin ``SAP``, con «sap» en lo que lee su conector.

    TED mira también la descripción; las demás fuentes, solo el título. Trae
    todas las columnas del upsert para que reescribir la fila no borre ninguna.
    """
    with connect_read() as c:
        filas = rows_to_dicts(
            c.execute(
                f"SELECT {', '.join(_LIC_KEYS)} FROM licitaciones "
                "WHERE tecnologia IS NOT NULL AND tecnologia <> '' "
                f"AND NOT ({tecnologia_tokens_sql('tecnologia')} && ARRAY['SAP']::text[]) "
                "AND (titulo ILIKE %s OR (fuente = 'ted' AND descripcion ILIKE %s)) "
                "ORDER BY id_externo",
                ("%sap%", "%sap%"),
            )
        )
    return [Licitacion(**fila) for fila in filas]
