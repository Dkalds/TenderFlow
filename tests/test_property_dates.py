"""Propiedades de ``shared.dates.to_iso_date``."""

from __future__ import annotations

import re
from datetime import date

from hypothesis import assume, example, given
from hypothesis import strategies as st

from shared.dates import to_iso_date


@given(st.dates(), st.dates(date(1900, 1, 1), date(2100, 12, 31)))
def test_iso_se_queda_igual_y_dmy_pasa_a_iso(iso, dmy):
    assert to_iso_date(iso.isoformat()) == iso.isoformat()
    assert to_iso_date(f"{dmy.day:02d}/{dmy.month:02d}/{dmy.year}") == dmy.isoformat()


@given(st.none() | st.text(max_size=20))
@example("   ")
def test_lo_que_no_es_fecha_pasa_sin_espacios_y_lo_vacio_es_none(texto):
    limpio = (texto or "").strip()
    assume(not re.match(r"^\d{4}-\d{2}-\d{2}$", limpio))
    assume("/" not in limpio)  # sería un DD/MM/AAAA
    assert to_iso_date(texto) == (limpio or None)
