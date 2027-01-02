"""Lo que una pregunta pide y la ficha no lleva se dice, y no se avisa de más."""

from __future__ import annotations

from datetime import date
from typing import Any, get_args

import pytest

from services.investigador.sin_cubrir import sin_cubrir
from shared.dto import Ficha, SinCubrir


@pytest.mark.parametrize(
    ("frase", "aviso"),
    [
        ("licitaciones abiertas que exijan el ENS en categoría alta", "requisitos"),
        ("concursos de SAP que pidan certificación ISO 27001", "requisitos"),
        ("licitaciones con ENS alto", "requisitos"),
        ("UTEs que han ganado contratos de SAP", "ute"),
        ("pymes que ganan contratos de ciberseguridad", "pymes"),
        ("contratos para pequeñas y medianas empresas", "pymes"),
        ("licitaciones divididas en lotes", "lotes"),
        ("quién es la competencia de Accenture en sanidad", "competidores"),
        ("empresas que han ganado a Indra", "competidores"),
        ("cuota de mercado de NTT Data en SAP", "cuota"),
        ("¿qué porcentaje de los contratos gana Indra?", "cuota"),
        ("oportunidades para mí esta semana", "mi_empresa"),
        ("licitaciones que encajen con nuestro perfil", "mi_empresa"),
        ("ayuntamientos de más de 100.000 habitantes", "poblacion"),
        ("contratos de SAP con prórroga posible", "prorrogas"),
        ("contratos de Oracle modificados al alza", "modificados"),
        ("licitaciones con fondos europeos Next Generation", "fondos_europeos"),
        ("contratos que permitan subcontratación", "subcontratacion"),
        ("licitaciones desiertas de ciberseguridad", "desiertas"),
        ("contratos de SAP de más de tres años", "duracion"),
        ("cuánto duran los contratos de SAP", "duracion"),
        ("importe medio de los contratos de Salesforce", "media"),
        ("tarifa media de un consultor SAP", "media"),
        ("presupuesto medio de las licitaciones de SAP", "media"),
        ("licitaciones con CPV 72000000", "cpv"),
    ],
)
def test_avisa(frase: str, aviso: str) -> None:
    assert sin_cubrir(frase, (), Ficha()) == [aviso]


def test_cada_aviso_sale_con_alguna_frase() -> None:
    probados = {m.args[1][i][1] for m in test_avisa.pytestmark for i in range(len(m.args[1]))}
    assert probados == set(get_args(SinCubrir))


@pytest.mark.parametrize(
    "frase",
    [
        "licitaciones SAP en defensa",
        "contratos ganados a partir de enero",
        "contratos que ganó Indra a través de Renfe",
        "qué porcentaje de baja hay en ciberseguridad",
        "últimas licitaciones con una tarifa de más de 60 €/hora",
        "suministro de certificados digitales",
        "consultoría del ENS",
        "contratos de la Comisión Nacional de los Mercados y la Competencia",
        "plataforma de competencias digitales",
        "contratos del Ministerio de Medio Ambiente",
        "mantenimiento de medios audiovisuales",
        "contratos que me interesan de SAP",
    ],
)
def test_no_avisa_de_mas(frase: str) -> None:
    assert sin_cubrir(frase, (), Ficha()) == []


@pytest.mark.parametrize(
    ("frase", "lleva"),
    [
        ("contratos de SAP de más de tres años", {"duracion_min": 36}),
        ("contratos que vencen en menos de 6 meses", {"vence_hasta": date(2027, 7, 1)}),
        ("importe medio de Salesforce", {"salida": "media_adjudicado"}),
        ("cuántas ofertas se presentan de media", {"salida": "media_ofertas"}),
        ("baja media de media en SAP", {"salida": "baja_media"}),
        ("licitaciones con CPV 72000000", {"cpv": ("72000000",)}),
        ("contratos sin competencia", {"ofertas_max": 1}),
        ("compras de la Agencia Vasca de la Competencia", {"organos": ("Competencia",)}),
    ],
)
def test_no_avisa_de_lo_que_la_ficha_lleva(frase: str, lleva: dict[str, Any]) -> None:
    assert sin_cubrir(frase, (), Ficha.model_validate(lleva)) == []


def test_ganar_a_una_empresa_no_es_que_gane_ella() -> None:
    ficha = Ficha(empresas=("Indra",))
    assert sin_cubrir("empresas que han ganado a Indra", (), ficha) == ["competidores"]


def test_de_las_frases_anteriores_solo_lo_que_no_se_puede_filtrar() -> None:
    """«De más de tres años» se ha podido quitar; «para pymes» sigue sin tenerse en cuenta."""
    antes = ["contratos de SAP para pymes de más de tres años"]
    assert sin_cubrir("¿y en Madrid?", antes, Ficha()) == ["pymes"]
    assert sin_cubrir(None, antes, Ficha()) == ["pymes"]
