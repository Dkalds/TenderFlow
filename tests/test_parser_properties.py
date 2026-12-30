"""``parse_summary`` con textos que parecen importes.

Las propiedades con texto arbitrario están en ``test_property_based.py``.
"""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from scraper.codice_parser import parse_summary


@given(
    importe=st.one_of(
        st.text(alphabet="0123456789.,€ ", max_size=20),
        st.from_regex(r"\d{1,8}([.,]\d{1,3})*", fullmatch=True),
    )
)
@settings(deadline=None)
def test_parse_summary_handles_arbitrary_amounts(importe: str) -> None:
    result = parse_summary(f"Importe: {importe} EUR")
    assert isinstance(result.get("importe", 0.0), float)
