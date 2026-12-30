"""Property-based tests using Hypothesis.

Targets:
  - scraper.codice_parser.parse_summary
  - services.normalization.normalize_company
  - scraper.filters.matches_sap
"""

from __future__ import annotations

from hypothesis import given, settings
from hypothesis import strategies as st

from scraper.codice_parser import parse_summary
from scraper.filters import matches_sap
from services.normalization import normalize_company

# ── shared strategies ─────────────────────────────────────────────────────────

_text = st.text(min_size=0, max_size=200)
_text_or_none = st.one_of(st.none(), _text)
_non_str = st.one_of(st.integers(), st.floats(allow_nan=False), st.booleans(), st.binary())

# Random text almost never contains a keyword, so the found list would always be empty.
_text_with_keywords = st.lists(
    st.sampled_from(["SAP", "ABAP", "S/4HANA", "Fiori", "obra", "carretera"]), max_size=6
).map(" ".join)

_VALID_KEYS = {"id_externo", "organo_contratacion", "estado", "moneda", "importe"}


# ── parse_summary ─────────────────────────────────────────────────────────────


class TestParseSummaryProperties:
    @given(_text_or_none)
    def test_keys_are_subset_of_expected(self, summary):
        """Output keys are always within the documented set."""
        result = parse_summary(summary)
        assert set(result.keys()) <= _VALID_KEYS

    @given(st.one_of(st.none(), st.just("")))
    def test_empty_or_none_returns_empty_dict(self, summary):
        """None and empty string always return {}."""
        assert parse_summary(summary) == {}

    @given(st.from_regex(r"[0-9.,]{1,12}", fullmatch=True))
    def test_unreadable_importe_does_not_drop_the_other_fields(self, importe):
        """An importe that is not a number is omitted; id and estado survive."""
        result = parse_summary(
            f"Id licitación: X-1; Órgano de Contratación: Org; Importe: {importe} EUR; Estado: PUB"
        )
        assert result.get("id_externo") == "X-1"
        assert result.get("estado") == "PUB"
        try:
            esperado = float(importe.replace(",", "."))
        except ValueError:
            assert "importe" not in result
        else:
            assert result["importe"] == esperado

    @given(
        id_=st.text(
            min_size=1, max_size=30, alphabet=st.characters(whitelist_categories=("Lu", "Ll", "Nd"))
        ),
        organo=st.text(
            min_size=1, max_size=50, alphabet=st.characters(whitelist_categories=("Lu", "Ll", "Zs"))
        ),
        importe=st.decimals(
            min_value=0, max_value=1_000_000_000, places=2, allow_nan=False, allow_infinity=False
        ),
        estado=st.sampled_from(["PUB", "ADJ", "RES", "ANU", "EV"]),
    )
    def test_well_formed_summary_parsed_correctly(self, id_, organo, importe, estado):
        """A correctly formatted summary string produces the expected keys."""
        importe_str = str(importe).replace("E+", "e+")  # avoid scientific notation issues
        summary = (
            f"Id licitación: {id_}; "
            f"Órgano de Contratación: {organo}; "
            f"Importe: {importe_str} EUR; "
            f"Estado: {estado}"
        )
        result = parse_summary(summary)
        assert result.get("id_externo") == id_.strip()
        assert result.get("organo_contratacion") == organo.strip()
        assert result.get("estado") == estado
        assert result.get("moneda") == "EUR"
        assert result["importe"] == float(importe)


# ── normalize_company ─────────────────────────────────────────────────────────


class TestNormalizeCompanyProperties:
    @given(_text_or_none)
    def test_returns_none_or_nonempty_string(self, name):
        """normalize_company never raises and returns None or non-empty str."""
        result = normalize_company(name)
        assert result is None or (isinstance(result, str) and result)

    @given(_text_or_none)
    def test_result_has_no_leading_trailing_whitespace(self, name):
        """The result must not have leading or trailing whitespace."""
        result = normalize_company(name)
        if result is not None:
            assert result == result.strip()

    @given(_text_or_none)
    def test_result_is_uppercase(self, name):
        """The result must be fully uppercase (accents already stripped)."""
        result = normalize_company(name)
        if result is not None:
            assert result == result.upper()

    @given(_text_or_none)
    @settings(max_examples=200)
    def test_idempotent(self, name):
        """normalize_company(normalize_company(x)) == normalize_company(x)."""
        first = normalize_company(name)
        second = normalize_company(first)
        assert first == second

    @given(st.one_of(st.none(), st.just(""), st.just("   ")))
    def test_empty_or_none_returns_none(self, name):
        """None, empty string, and whitespace-only string return None."""
        assert normalize_company(name) is None

    @given(_non_str)
    def test_non_string_returns_none(self, value):
        """Non-string inputs return None without raising."""
        assert normalize_company(value) is None  # type: ignore[arg-type]

    @given(
        st.text(
            min_size=1, max_size=60, alphabet=st.characters(whitelist_categories=("Lu", "Ll", "Zs"))
        )
    )
    def test_result_has_no_extra_internal_whitespace(self, name):
        """Result never has consecutive internal spaces."""
        result = normalize_company(name)
        if result is not None:
            assert "  " not in result


# ── matches_sap ───────────────────────────────────────────────────────────────


class TestMatchesSapProperties:
    @given(_text_or_none)
    def test_returns_bool_and_list(self, text):
        """matches_sap always returns (bool, list) without raising."""
        result = matches_sap(text)
        assert isinstance(result, tuple) and len(result) == 2
        matched, found = result
        assert isinstance(matched, bool)
        assert isinstance(found, list)

    @given(st.lists(_text_or_none, min_size=0, max_size=5))
    def test_variadic_never_raises(self, texts):
        """matches_sap accepts any number of str|None args without raising."""
        result = matches_sap(*texts)
        assert isinstance(result, tuple)

    @given(_text_with_keywords)
    def test_found_list_is_sorted(self, text):
        """The returned keyword list is always sorted."""
        _, found = matches_sap(text)
        assert found == sorted(found)

    @given(_text_with_keywords)
    def test_found_items_are_lowercase(self, text):
        """Each keyword in the found list is lowercase."""
        _, found = matches_sap(text)
        for kw in found:
            assert kw == kw.lower()

    @given(_text_with_keywords)
    def test_bool_consistent_with_list(self, text):
        """The bool return is True iff the found list is non-empty."""
        matched, found = matches_sap(text)
        assert matched == bool(found)

    @given(st.one_of(st.none(), st.just("")))
    def test_empty_or_none_returns_false_empty(self, text):
        """None and empty string always return (False, [])."""
        assert matches_sap(text) == (False, [])

    @given(st.just("SAP ERP"))
    def test_known_keyword_matches(self, text):
        """'SAP ERP' always triggers a match."""
        matched, found = matches_sap(text)
        assert matched is True
        assert "sap" in found
