"""Propiedades de ``shared.dates.to_iso_date``."""

from __future__ import annotations

from datetime import date

from hypothesis import example, given
from hypothesis import strategies as st

from shared.dates import to_iso_date


@given(st.dates(), st.dates(date(1900, 1, 1), date(2100, 12, 31)))
def test_iso_se_queda_igual_y_dmy_pasa_a_iso(iso, dmy):
    assert to_iso_date(iso.isoformat()) == iso.isoformat()
    assert to_iso_date(f"{dmy.day:02d}/{dmy.month:02d}/{dmy.year}") == dmy.isoformat()


@given(
    st.none() | st.text(max_size=20) | st.from_regex(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", fullmatch=True)
)
@example("   ")
@example("2026-02-31")
@example("31/02/2026")
@example("0000-01-01")
@example("19-12-10")
def test_solo_sale_una_fecha_que_existe_o_none(texto):
    iso = to_iso_date(texto)
    assert iso is None or date.fromisoformat(iso).isoformat() == iso
