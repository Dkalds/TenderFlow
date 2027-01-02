"""Qué regla sale de una frase, y qué áreas del ámbito quedan sin vigilar."""

from __future__ import annotations

from datetime import date

import pytest

from config.keywords import TECH_CATEGORIAS
from services.regla_de_frase import _NOMBRES, regla_de_frase
from services.watchlist_rules import WatchlistRule, areas_sin_vigilar
from shared.dto import OrganizationSettings


@pytest.mark.parametrize(
    ("frase", "criterios"),
    [
        (
            "SAP en Cataluña de más de 100K",
            {"tecnologia": "SAP", "ccaa": "Cataluña", "min_importe": 100_000.0},
        ),
        (
            "SAP y Salesforce en Andalucía o Murcia",
            {"tecnologias": ["SAP", "SALESFORCE"], "ccaas": ["Andalucía", "Murcia"]},
        ),
        # Varias tecnologías son «o»: la categoría no se suma al fabricante.
        ("desarrollo Salesforce", {"tecnologia": "SALESFORCE", "keyword": "desarrollo"}),
        ("gestion documental", {"tecnologia": "GESTION_DOCUMENTAL"}),
        (
            "mantenimiento de fachadas en Sevilla",
            {"keyword": "mantenimiento fachadas", "provincia": "Sevilla"},
        ),
        # Con operadores se vigila lo escrito tal cual.
        ('"soporte SAP" -obra', {"keyword": '"soporte SAP" -obra'}),
        ("SAP y/o Oracle", {"tecnologias": ["SAP", "ORACLE"]}),
        ("soporte SAP, Oracle", {"tecnologias": ["SAP", "ORACLE"], "keyword": "soporte"}),
        # Las dos a la vez no son la una o la otra: se piden como palabras.
        ("migración SAP con Oracle", {"keyword": "migración sap oracle"}),
        ("en Sevilla, Andalucía", {"provincia": "Sevilla"}),
        ("SAP en plazo", {"tecnologia": "SAP", "plazo_min_dias": 0}),
        # No son una exclusión: lo primero ya lo hace una regla y lo otro es un procedimiento.
        ("SAP sin adjudicar", {"tecnologia": "SAP"}),
        ("licitaciones con poca competencia", {"max_ofertas_esperadas": 2}),
        (
            "SAP en Cataluña con una o dos ofertas",
            {"tecnologia": "SAP", "ccaa": "Cataluña", "max_ofertas_esperadas": 2},
        ),
        ("SAP sin competencia", {"tecnologia": "SAP", "max_ofertas_esperadas": 1}),
        (
            "SAP de más de 100K con menos de 4 licitadores",
            {"tecnologia": "SAP", "min_importe": 100_000.0, "max_ofertas_esperadas": 3},
        ),
        ("SAP máximo 3 ofertas esperadas", {"tecnologia": "SAP", "max_ofertas_esperadas": 3}),
        # La palabra sola no es el criterio.
        ("defensa de la competencia", {"keyword": "defensa competencia"}),
    ],
)
def test_la_frase_se_lee_como_criterios(frase: str, criterios: dict[str, object]) -> None:
    leida = regla_de_frase(frase)
    assert leida.regla is not None
    assert leida.regla.model_dump(exclude_defaults=True) == criterios
    assert leida.sin_guardar == []


def test_o_menos_pone_un_tope_y_no_niega_lo_que_sigue() -> None:
    leida = regla_de_frase("SAP de 100K o menos con poca competencia")
    assert leida.regla is not None
    assert leida.regla.max_ofertas_esperadas == 2
    assert leida.sin_guardar == []


@pytest.mark.parametrize("frase", ["licitaciones de la", "licitaciones en plazo"])
def test_una_frase_sin_criterios_no_es_una_regla_de_todo(frase: str) -> None:
    assert regla_de_frase(frase).regla is None


@pytest.mark.parametrize(
    ("frase", "sin_guardar"),
    [
        # Una regla exige comunidad y provincia a la vez; la frase pedía una u otra.
        ("SAP en Galicia o Sevilla", ["Galicia o Sevilla"]),
        # Lo que se descarta no se vigila: sería justo lo contrario de lo escrito.
        ("SAP sin Oracle ni Salesforce", ["sin oracle ni salesforce"]),
        ("SAP excepto Oracle", ["excepto oracle"]),
        ("SAP salvo en Castilla y León", ["salvo en castilla y leon"]),
        ("SAP sin gestión documental", ["sin gestion documental"]),
        # Guardada, la fecha caduca y la regla no avisaría nunca más.
        ("SAP que cierran esta semana", ["la fecha de cierre"]),
        # Negada, «poca competencia» pide lo contrario, y una regla no guarda un mínimo.
        ("SAP sin poca competencia", ["sin poca competencia"]),
        ("SAP no con poca competencia", ["no con poca competencia"]),
        ("SAP salvo poca competencia", ["salvo poca competencia"]),
        ("SAP excepto las de poca competencia", ["excepto las de poca competencia"]),
        ("SAP menos los de una sola oferta", ["menos los de una sola oferta"]),
        ("SAP que no tengan menos de 3 licitadores", ["no tengan menos de 3 licitadores"]),
        ("SAP sin Oracle ni poca competencia", ["ni poca competencia", "sin oracle"]),
        ("SAP no quiero poca competencia", ["no quiero poca competencia"]),
        (
            "SAP salvo las licitaciones con poca competencia",
            ["salvo las licitaciones con poca competencia"],
        ),
        ("SAP salvo contratos de poca competencia", ["salvo contratos de poca competencia"]),
        ("SAP excluyendo las de poca competencia", ["excluyendo las de poca competencia"]),
        ("SAP fuera las de poca competencia", ["fuera las de poca competencia"]),
        ("SAP tampoco poca competencia", ["tampoco poca competencia"]),
        ("SAP que no reciban una sola oferta", ["no reciban una sola oferta"]),
    ],
)
def test_dice_lo_que_no_sabe_guardar(frase: str, sin_guardar: list[str]) -> None:
    leida = regla_de_frase(frase, hoy=date(2026, 9, 1))
    assert leida.sin_guardar == sin_guardar
    assert leida.regla is not None
    assert leida.regla.model_dump(exclude_defaults=True) == {"tecnologia": "SAP"}


@pytest.mark.parametrize(
    ("frase", "criterios", "sin_guardar"),
    [
        (
            "SAP sin competencia ni Oracle",
            {"tecnologia": "SAP", "max_ofertas_esperadas": 1},
            ["sin oracle"],
        ),
        # De un negociado sin publicidad no hay estimación: con los dos no avisaría nunca.
        (
            "negociados sin publicidad con poca competencia",
            {"procedimiento": "3"},
            ["la poca competencia"],
        ),
    ],
)
def test_guarda_lo_que_puede_y_dice_el_resto(
    frase: str, criterios: dict[str, object], sin_guardar: list[str]
) -> None:
    leida = regla_de_frase(frase)
    assert leida.sin_guardar == sin_guardar
    assert leida.regla is not None
    assert leida.regla.model_dump(exclude_defaults=True) == criterios


def test_toda_tecnologia_del_catalogo_tiene_un_nombre_que_escribir() -> None:
    assert set(_NOMBRES) == set(TECH_CATEGORIAS)
    assert all(_NOMBRES.values())


def test_las_areas_sin_vigilar_no_cuentan_una_regla_en_pausa() -> None:
    vigiladas = ["SAP", "SAGE", "IBM", "CRM", "ERP"]
    ajustes = OrganizationSettings(tecnologias=[*vigiladas, "ORACLE"], ccaas=["Madrid"])
    en_pausa = WatchlistRule(tecnologias=vigiladas, active=False)

    (area,) = areas_sin_vigilar(ajustes, [en_pausa])
    assert (area.nombre, area.tecnologia, area.ccaa) == (None, "ORACLE", "Madrid")
    assert areas_sin_vigilar(ajustes, [en_pausa, area]) == []
    assert areas_sin_vigilar(OrganizationSettings(), []) == []


def test_un_cpv_dentro_de_otro_vigilado_no_se_ofrece() -> None:
    ajustes = OrganizationSettings(cpvs=["72260000", "48000000"])
    (area,) = areas_sin_vigilar(ajustes, [WatchlistRule(cpv="72")])
    assert area.cpv == "48000000"
