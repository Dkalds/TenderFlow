"""v156: los importes son ``double precision``; en ``real`` se perdían los céntimos."""

from __future__ import annotations

from db.database import connect


def test_un_importe_con_centimos_vuelve_exacto(tmp_db) -> None:
    importe = 11_782_154.55
    with connect() as c:
        licitacion = c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fecha_extraccion, importe, duracion_valor) "
            "VALUES ('V156-1', 't', '2026-10-23T00:00:00+00:00', %s, %s) "
            "RETURNING importe, duracion_valor",
            [importe] * 2,
        ).fetchone()
        adjudicacion = c.execute(
            "INSERT INTO adjudicaciones (licitacion_id, nombre, fecha_extraccion, "
            " importe_adjudicado, importe_pagable, oferta_minima, oferta_maxima) "
            "VALUES ('V156-1', 'Empresa', '2026-10-23T00:00:00+00:00', %s, %s, %s, %s) "
            "RETURNING importe_adjudicado, importe_pagable, oferta_minima, oferta_maxima",
            [importe] * 4,
        ).fetchone()
    assert [*licitacion, *adjudicacion] == [importe] * 6
