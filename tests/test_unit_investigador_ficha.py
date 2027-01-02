"""La ficha de filtros que rellena la IA y que la persona corrige (spec 2026-12-30, §4)."""

from __future__ import annotations

from datetime import date
from typing import get_args

import pytest
from pydantic import ValidationError

from services.organos_adscripcion import SECTORES
from shared.dto import Ficha, PreguntaIn, Sector


def test_los_sectores_son_los_que_se_guardan() -> None:
    assert set(get_args(Sector)) == set(SECTORES)


@pytest.mark.parametrize(
    "mala",
    [
        {"tecnologia": ["SAP"]},  # campo desconocido
        {"tecnologias": ["COBOL"]},
        {"baja_min": 40, "baja_max": 20},
        {"publicada_desde": "2026-02-30"},
        {"vence_desde": "2027-01-01", "vence_hasta": "2026-01-01"},
        {"ccaa": ["Narnia"]},
        {"provincia": ["Madrid"]},  # es comunidad, no provincia
        {"procedimiento": ["77"]},
        {"presupuesto_min": -1},
        {"presupuesto_min": float("inf")},
        {"empresas": ["  "]},
        {"empresas": ["x" * 121]},
        {"texto": ["x"] * 21},
        {"organos": ["INTA\x00"]},
        {"cpv": ["informática"]},
        {"cpv": ["7"]},
        {"duracion_min": 36, "duracion_max": 12},
    ],
)
def test_ficha_rechaza(mala: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        Ficha.model_validate(mala)


def test_ficha_acepta_lo_que_escribe_la_ia() -> None:
    ficha = Ficha.model_validate(
        {
            "tecnologias": ["SAP"],
            "ministerio": "Ministerio de Defensa",
            "baja_min": "20",
            "baja_max": None,
            "empresas": None,
            "adjudicada_desde": "2025-01-01",
        }
    )
    assert (ficha.tecnologias, ficha.baja_min, ficha.empresas) == (("SAP",), 20.0, ())
    assert ficha.adjudicada_desde == date(2025, 1, 1)
    assert (ficha.salida, ficha.orden, ficha.medida) == ("listado", "recientes", "contratos")


def test_un_cpv_se_queda_en_su_grupo() -> None:
    assert Ficha(cpv=("72000000-5", "72212000", "30", "90000000")).cpv == (
        "72",
        "72212",
        "30",
        "90",
    )


def test_el_minimo_puede_ser_igual_al_maximo() -> None:
    assert Ficha(
        baja_min=20, baja_max=20, cierra_desde=date(2026, 1, 1), cierra_hasta=date(2026, 1, 1)
    )


def test_la_ia_ve_las_opciones_cerradas() -> None:
    propiedades = Ficha.model_json_schema()["properties"]
    assert "SAP" in propiedades["tecnologias"]["items"]["enum"]
    assert "Madrid" in propiedades["ccaa"]["items"]["enum"]
    assert all(p.get("description") for p in propiedades.values())


@pytest.mark.parametrize(
    "mala", [{}, {"frase": "ab"}, {"frase": "x" * 501}, {"frase": "sap", "anteriores": ["a"] * 6}]
)
def test_pregunta_rechaza(mala: dict[str, object]) -> None:
    with pytest.raises(ValidationError):
        PreguntaIn.model_validate(mala)


def test_pregunta_admite_frase_o_ficha() -> None:
    assert PreguntaIn(frase="  licitaciones SAP ").frase == "licitaciones SAP"
    assert PreguntaIn(ficha=Ficha(tecnologias=("SAP",))).frase is None
