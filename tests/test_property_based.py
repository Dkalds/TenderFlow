"""Propiedades de ``parse_summary``, ``normalize_company`` y ``matches_sap``.

Los ejemplos concretos, vacíos y ``None`` incluidos, están en ``test_codice_parser.py``,
``test_normalize.py`` y ``test_filters.py``.
"""

from __future__ import annotations

from hypothesis import example, given, settings
from hypothesis import strategies as st

from scraper.codice_parser import parse_summary
from scraper.filters import matches_sap
from services.normalization import normalize_company

_texto_o_none = st.none() | st.text(max_size=200)


def _letras(*categorias: str, maximo: int) -> st.SearchStrategy[str]:
    alfabeto = st.characters(whitelist_categories=categorias)
    return st.text(min_size=1, max_size=maximo, alphabet=alfabeto)


@given(_texto_o_none)
def test_parse_summary_devuelve_solo_sus_claves(summary):
    claves = {"id_externo", "organo_contratacion", "estado", "moneda", "importe"}
    assert set(parse_summary(summary)) <= claves


@given(st.from_regex(r"[0-9.,]{1,12}", fullmatch=True))
@example("1.2.3")
def test_un_importe_ilegible_no_se_lleva_los_demas_campos(importe):
    result = parse_summary(
        f"Id licitación: X-1; Órgano de Contratación: Org; Importe: {importe} EUR; Estado: PUB"
    )
    assert (result.get("id_externo"), result.get("estado")) == ("X-1", "PUB")
    try:
        esperado = float(importe.replace(",", "."))
    except ValueError:
        assert "importe" not in result
    else:
        assert result["importe"] == esperado


@given(
    id_=_letras("Lu", "Ll", "Nd", maximo=30),
    organo=_letras("Lu", "Ll", "Zs", maximo=50),
    importe=st.decimals(min_value=0, max_value=1_000_000_000, places=2),
    estado=st.sampled_from(["PUB", "ADJ", "RES", "ANU", "EV"]),
)
def test_parse_summary_lee_un_summary_bien_formado(id_, organo, importe, estado):
    result = parse_summary(
        f"Id licitación: {id_}; Órgano de Contratación: {organo}; "
        f"Importe: {importe} EUR; Estado: {estado}"
    )
    assert result.get("id_externo") == id_.strip()
    assert result.get("organo_contratacion") == organo.strip()
    assert result.get("estado") == estado
    assert result.get("moneda") == "EUR"
    assert result["importe"] == float(importe)


@given(_texto_o_none | _letras("Lu", "Ll", "Zs", maximo=60))
@settings(max_examples=200)
def test_normalize_company_es_idempotente_y_limpia(nombre):
    result = normalize_company(nombre)
    assert normalize_company(result) == result
    if result is not None:
        assert result == result.strip().upper() != ""
        assert "  " not in result


@given(st.integers() | st.floats(allow_nan=False) | st.booleans() | st.binary())
def test_normalize_company_de_lo_que_no_es_texto_es_none(valor):
    assert normalize_company(valor) is None  # type: ignore[arg-type]  # es lo que se prueba


# Un texto al azar casi nunca trae una palabra clave, y la lista saldría siempre vacía.
_con_palabras_clave = st.lists(
    st.sampled_from(["SAP", "ABAP", "S/4HANA", "Fiori", "obra", "carretera"]), max_size=6
).map(" ".join)


@given(st.lists(_con_palabras_clave | _texto_o_none, max_size=5))
@example(["SAP ERP", None, "abap y Sap"])
def test_matches_sap_da_las_palabras_en_minusculas_y_en_orden(textos):
    matched, found = matches_sap(*textos)
    assert matched is bool(found)
    assert found == sorted(kw.lower() for kw in found)
