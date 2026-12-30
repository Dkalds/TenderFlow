"""v151: las fechas en texto que rellena la base salen en ISO con ``T``, como las de la aplicación."""

from __future__ import annotations

import re

from db.database import connect
from tests.escenarios import sembrar_licitacion

#: Lo que escribe ``db.connection.now_utc_iso()``.
_ISO_APP = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}\.\d{6}\+00:00$")


def test_ninguna_columna_de_texto_queda_con_default_now(tmp_db) -> None:
    """El ratchet: una migración futura que declare ``text DEFAULT now()``
    vuelve a escribir fechas con espacio, y las comparaciones de texto contra
    un corte ISO vuelven a dejar fuera lo del mismo día."""
    with connect() as c:
        filas = c.execute(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND data_type = 'text' "
            "  AND column_default ~* '^\\(?now\\(\\)\\)?$' "
            "ORDER BY 1, 2"
        ).fetchall()
    assert [tuple(f) for f in filas] == []


def test_un_insert_que_omite_la_fecha_la_escribe_como_la_aplicacion(tmp_db) -> None:
    sembrar_licitacion("V151-DEF", "t")
    with connect() as c:
        creado, actualizado = c.execute(
            "INSERT INTO documentos (licitacion_id, tipo, uri) "
            "VALUES ('V151-DEF', 'technical', 'https://placsp.test/v151.pdf') "
            "RETURNING created_at, updated_at"
        ).fetchone()
    assert _ISO_APP.match(creado), creado
    assert _ISO_APP.match(actualizado), actualizado
