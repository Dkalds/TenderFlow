"""Tests para scraper/filters.py — detección de keywords SAP."""

from __future__ import annotations

import pytest

from scraper.filters import matches_sap


class TestMatchesSap:
    # ── Casos positivos básicos ──────────────────────────────────────────
    def test_keyword_sap_basico(self):
        found, kws = matches_sap("Contrato de mantenimiento SAP")
        assert found is True
        # El regex puede capturar la keyword con contexto (ej. "mantenimiento sap")
        # si la keyword en config incluye esa frase; lo importante es que found=True
        assert any("sap" in k for k in kws)

    @pytest.mark.parametrize(
        ("textos", "keyword"),
        [
            pytest.param(("Migración a S/4HANA en el Ministerio",), "s/4hana", id="s4hana"),
            pytest.param(("Implantación Fiori en ayuntamiento",), "fiori", id="fiori"),
            pytest.param((None, "Proyecto SAP S/4HANA completo"), "s/4hana", id="en-el-summary"),
            pytest.param((None, "SAP ERP implantación"), "sap", id="primero-none"),
            pytest.param(("sistema sap hana",), "sap", id="en-minusculas"),
        ],
    )
    def test_encuentra_la_keyword(self, textos, keyword):
        found, kws = matches_sap(*textos)
        assert found is True
        assert keyword in kws

    def test_keyword_abap(self):
        found, kws = matches_sap("Desarrollo ABAP para módulo FI")
        assert found is True
        assert "abap" in kws

    def test_multiples_keywords_devuelve_todas(self):
        found, kws = matches_sap("Soporte SAP ABAP y Fiori")
        assert found is True
        assert any("sap" in k for k in kws)
        assert any("abap" in k for k in kws)
        assert any("fiori" in k for k in kws)

    # ── Falsos positivos — palabras que contienen 'sap' pero no son SAP ──
    def test_no_falso_positivo_desaparecer(self):
        found, _ = matches_sap("El proyecto desapareció del portal")
        assert found is False

    def test_no_falso_positivo_saping(self):
        assert matches_sap("saping is not a product") == (False, [])

    def test_no_match_texto_irrelevante(self):
        found, kws = matches_sap("Mantenimiento de instalaciones eléctricas")
        assert found is False
        assert kws == []

    # ── Entradas vacías / None ───────────────────────────────────────────
    @pytest.mark.parametrize(
        "textos", [(None,), ("",), (None, None, None)], ids=["none", "vacio", "varios-none"]
    )
    def test_sin_texto_no_hay_keywords(self, textos):
        assert matches_sap(*textos) == (False, [])

    # ── Retorno: lista ordenada de keywords ─────────────────────────────
    def test_keywords_devueltas_en_minusculas(self):
        _, kws = matches_sap("SAP ABAP")
        assert all(k == k.lower() for k in kws)

    def test_keywords_devueltas_sin_duplicados(self):
        _, kws = matches_sap("SAP sap SAP")
        assert kws.count("sap") == 1
