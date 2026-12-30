"""La reingesta corrige el ``fecha_publicacion`` que se guardó con hora.

Hasta el 2026-10-25 se guardaba el ``<updated>`` entero si faltaba
``ValidNoticeInfo``, y comparado como texto solo cedía ante una fecha del mismo
día. Sin BD: es la regla de fusión, no la escritura.
"""

from __future__ import annotations

import pytest

from db.upsert import _dia_iso, _earliest_iso_date

_CON_HORA = "2026-05-22T10:11:12.155+02:00"


@pytest.mark.parametrize(
    ("guardada", "nueva", "esperada"),
    [
        (_CON_HORA, "2026-05-22", "2026-05-22"),
        (_CON_HORA, "2026-06-03", "2026-05-22"),
        (_CON_HORA, "2026-05-20", "2026-05-20"),
        ("2026-05-22 10:11:12", "2026-06-03", "2026-05-22"),
        ("2026-05-22", "2026-06-03", "2026-05-22"),
        ("2026-06-03", "2026-05-22", "2026-05-22"),
        # Un nulo no borra la fecha, que también se recorta al día.
        ("2026-05-22", None, "2026-05-22"),
        (_CON_HORA, None, "2026-05-22"),
        (None, "2026-05-22", "2026-05-22"),
        (None, None, None),
    ],
)
def test_la_fecha_mas_temprana_se_compara_y_se_guarda_como_dia(
    guardada: str | None, nueva: str | None, esperada: str | None
) -> None:
    assert _earliest_iso_date(guardada, nueva) == esperada


@pytest.mark.parametrize("valor", ["22/05/2026 10:00", "2026-05-22"])
def test_lo_que_no_es_iso_con_hora_no_se_recorta(valor: str) -> None:
    """Un formato no ISO lo atrapa el CHECK de la columna, no se esconde aquí."""
    assert _dia_iso(valor) == valor
