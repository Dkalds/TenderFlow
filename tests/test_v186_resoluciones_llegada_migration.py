"""v186: ``resoluciones_recurso.llegada_en`` y ``vinculada_en``.

Lo que se fija: el relleno usa la medianoche UTC de ``fecha`` acotada por
``fecha_extraccion``, cae a ``epoch`` si ninguna se lee y no toca lo que ya
tenía valor.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from db.alembic.versions.v186_resoluciones_llegada import RELLENAR
from db.database import connect


@pytest.mark.schema_propio  # quita el NOT NULL de `llegada_en`
def test_el_relleno_usa_la_fecha_acotada_por_la_extraccion(tmp_db) -> None:
    # La BD de test ya está en head: se quita el NOT NULL para sembrar filas
    # como las que encuentra el relleno, recién añadida la columna.
    with connect() as c:
        c.execute("ALTER TABLE resoluciones_recurso ALTER COLUMN llegada_en DROP NOT NULL")
        c.execute(
            "INSERT INTO resoluciones_recurso "
            "(numero_resolucion, fecha, fecha_extraccion, llegada_en) VALUES "
            "('normal', '2026-10-01', '2026-11-16T10:00:00+00:00', NULL), "
            "('futura', '2062-10-01', '2026-11-16T10:00:00+00:00', NULL), "
            "('sin-fecha', NULL, '2026-11-02T09:30:00+00:00', NULL), "
            "('ilegible', '30/02/2026', 'ayer', NULL), "
            "('ya-tenia', '2026-10-01', '2026-11-16T10:00:00+00:00', "
            " '2026-10-05T12:00:00+00:00')"
        )
        for _ in range(2):  # la segunda pasada no cambia nada
            c.execute(RELLENAR)
        filas = dict(
            c.execute("SELECT numero_resolucion, llegada_en FROM resoluciones_recurso").fetchall()
        )

    assert filas == {
        "normal": datetime(2026, 10, 1, tzinfo=UTC),
        "futura": datetime(2026, 11, 16, 10, tzinfo=UTC),
        "sin-fecha": datetime(2026, 11, 2, 9, 30, tzinfo=UTC),
        "ilegible": datetime(1970, 1, 1, tzinfo=UTC),
        "ya-tenia": datetime(2026, 10, 5, 12, tzinfo=UTC),
    }
