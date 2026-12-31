"""Los filtros del listado de licitaciones, por offset, por cursor y con texto libre.

Los tres caminos tienen que devolver el mismo universo con los mismos filtros:
``list_cursor`` tuvo sus propias cláusulas y enseñaba otro que el listado al que
decía sustituir, y la rama FTS reescribe el WHERE en SQL crudo.
"""

from __future__ import annotations

from types import ModuleType
from typing import Any

import pytest
from sqlalchemy import select

from db.models import compile_query, licitaciones
from db.repositories.licitaciones import LicitacionRepository
from db.repositories.licitaciones.filtros import _codigo_en
from db.sql_fragments import normaliza_codigo
from shared.dto import FiltrosLicitacion
from tests.analitica_comun import dia, sembrar
from tests.dedupe_comun import marcar

_repo = LicitacionRepository()


@pytest.mark.parametrize(
    ("codigo", "normalizado"),
    [
        ("01", "1"),
        (" 009 ", "9"),
        ("ABC", "ABC"),
        # `ltrim('0','0')` deja cadena vacía, que no es ningún código.
        ("0", "0"),
        ("000", "0"),
    ],
)
def test_normaliza_codigo(codigo: str, normalizado: str) -> None:
    assert normaliza_codigo(codigo) == normalizado


def test_una_lista_de_codigos_vacia_no_filtra_nada() -> None:
    """Un multi-valor con solo espacios no puede vaciar el listado."""
    sql, _ = compile_query(
        select(licitaciones.c.id_externo).where(
            _codigo_en(licitaciones.c.procedimiento, ["", "  "])
        )
    )
    assert "1=1" in sql


@pytest.fixture()
def corpus(db: ModuleType) -> None:
    alcala = {"organo_contratacion": "Ayuntamiento de Alcalá", "provincia": "Madrid"}
    sembrar(
        {
            **alcala,
            "id_externo": "E1",
            "titulo": "Mantenimiento SAP",
            "importe": 250_000.0,
            "cpv": "72220000",
            "procedimiento": "1",
            "tramitacion": "1",
            "tipo_contrato": "2",
            "fecha_limite": dia(10),
        },
        {
            "id_externo": "E2",
            "titulo": "Licencias SAP y soporte",
            "importe": 900_000.0,
            "cpv": "48000000",
            "organo_contratacion": "Diputación de Cádiz",
            "provincia": "Cádiz",
            "procedimiento": "9",
            "tramitacion": "2",
            # Como lo escribe la PSCP: el texto, no el código «2».
            "tipo_contrato": "Serveis",
            "fecha_limite": dia(40),
        },
        {
            **alcala,
            "id_externo": "E3",
            "titulo": "Obra menor",
            "importe": 50_000.0,
            "cpv": "45000000",
            "procedimiento": "01",
            "tramitacion": "1",
            "tipo_contrato": "3",
            "fecha_limite": dia(90),
        },
        {"id_externo": "SIN-IMPORTE", "titulo": "Sin importe"},
        {"id_externo": "VENCIDA", "titulo": "Cerró ayer", "fecha_limite": dia(-1)},
        {"id_externo": "ADJ", "titulo": "Terminal", "fecha_limite": dia(10), "estado": "ADJ"},
        tecnologia="SAP",
        fecha_publicacion=dia(-5),
        estado="PUB",
    )


def _ids(filas: list[Any]) -> set[str]:
    return {str(f["id_externo"]) for f in filas}


@pytest.mark.parametrize(
    ("filtros", "esperados"),
    [
        ({}, {"E1", "E2", "E3", "SIN-IMPORTE", "VENCIDA", "ADJ"}),
        # Un importe nulo queda fuera de cualquier rango.
        ({"importe_min": 0}, {"E1", "E2", "E3"}),
        ({"importe_min": 100_000}, {"E1", "E2"}),
        ({"importe_max": 100_000}, {"E3"}),
        ({"importe_min": 100_000, "importe_max": 500_000}, {"E1"}),
        # El CPV es un prefijo, no una igualdad, y admite varios.
        ({"cpv": "72"}, {"E1"}),
        ({"cpv": "722"}, {"E1"}),
        ({"cpv": "72,48"}, {"E1", "E2"}),
        # El plegado de tildes va en los dos lados.
        ({"organo": "alcala"}, {"E1", "E3"}),
        ({"organo": "ALCALÁ"}, {"E1", "E3"}),
        ({"provincia": "Madrid"}, {"E1", "E3"}),
        # E3 está guardado como `01`.
        ({"procedimiento": "1"}, {"E1", "E3"}),
        ({"tramitacion": "2"}, {"E2"}),
        # E2 dice «Serveis» y E1 «2»: los dos son servicios.
        ({"tipo_contrato": "2"}, {"E1", "E2"}),
        ({"tipo_contrato": "3"}, {"E3"}),
        # Ni lo que ya venció ni lo adjudicado «vence en 30 días».
        ({"dias_restantes_max": 30}, {"E1"}),
        ({"cpv": "72", "importe_min": 100_000, "procedimiento": "1"}, {"E1"}),
        # Cuáles de estos caen dentro del resto de filtros; sin ninguno, ninguno.
        ({"ids": ("E1", "E2", "NO-ESTA"), "provincia": "Madrid"}, {"E1"}),
        ({"ids": ()}, set()),
    ],
)
def test_offset_y_cursor_devuelven_lo_mismo(
    corpus: None, filtros: dict[str, Any], esperados: set[str]
) -> None:
    dto = FiltrosLicitacion(**filtros)
    assert _ids(_repo.list_paginated(dto, limit=200)[0]) == esperados
    assert _ids(_repo.list_cursor(dto, limit=200)) == esperados


def test_pedida_por_su_id_una_republicacion_no_se_esconde(corpus: None) -> None:
    """Tu oportunidad puede ir sobre la copia: el Resumen pregunta si cae en el ámbito, no si es única."""
    marcar("E1", "E3")
    assert "E1" not in _ids(_repo.list_cursor(FiltrosLicitacion(), limit=200))
    dto = FiltrosLicitacion(ids=("E1", "E2"), importe_max=500_000)
    assert _ids(_repo.list_cursor(dto, limit=200)) == {"E1"}


def test_pedida_por_su_id_una_de_fuera_del_universo_tampoco(corpus: None) -> None:
    """Una oportunidad se puede abrir desde la ficha de cualquier expediente."""
    sembrar({"id_externo": "OBRA"}, analysis_universe="pscp_observed", estado="PUB")
    assert "OBRA" not in _ids(_repo.list_cursor(FiltrosLicitacion(), limit=200))
    assert _ids(_repo.list_cursor(FiltrosLicitacion(ids=("OBRA",)), limit=200)) == {"OBRA"}


@pytest.mark.parametrize(
    ("filtros", "esperados"),
    [
        ({"importe_min": 500_000}, {"E2"}),
        ({"tipo_contrato": "2"}, {"E1", "E2"}),
        ({"ids": ("E1", "E3")}, {"E1"}),
    ],
)
def test_el_texto_libre_no_descarta_los_filtros(
    corpus: None, filtros: dict[str, Any], esperados: set[str]
) -> None:
    filas, _total = _repo.list_paginated(FiltrosLicitacion(q="SAP", **filtros), limit=200)
    assert _ids(filas) == esperados
