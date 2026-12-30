"""Procedimiento, tramitación y peso del precio: del CODICE a las features del modelo de baja.

``peso_precio_pct`` es el único que deduce algo: CODICE publica los pesos sin decir en
qué escala están y el parser la infiere de la suma. Donde deja de ser deducible, el
campo queda NULL en vez de inventar un porcentaje.
"""

from __future__ import annotations

from datetime import datetime
from unittest.mock import patch

import pytest

from db.models import licitaciones
from db.repositories import ml_dataset
from db.upsert import _LIC_KEYS, _LIC_UPDATES
from scraper.codice_parser import parse_peso_precio
from services.ml.features import (
    CATEGORICAL_COLUMNS,
    FEATURE_COLUMNS,
    _como_lote,
    _features_estaticas,
    features_procedimiento,
)
from tests.codice_comun import LOS_DOS_PARSERS, entry
from tests.test_codice_parser_condiciones import _criterio, _criterios, _terminos

_COLUMNAS = ("procedimiento", "tramitacion", "peso_precio_pct")


@LOS_DOS_PARSERS
@pytest.mark.parametrize(
    ("cfs", "esperado"),
    [
        pytest.param(
            "<cac:TenderingProcess><cbc:ProcedureCode>6</cbc:ProcedureCode>"
            "<cbc:UrgencyCode>2</cbc:UrgencyCode></cac:TenderingProcess>"
            + _terminos(_criterios(_criterio("Precio", "100"))),
            ("6", "2", 100.0),
            id="codigos-crudos",
        ),
        pytest.param(
            "<cac:TenderingProcess><cbc:ProcedureCode>1</cbc:ProcedureCode></cac:TenderingProcess>",
            ("1", None, None),
            id="procedimiento-sin-tramitacion",
        ),
        # Los expedientes en fase de adjudicación dejan de publicar el bloque: es None, no "".
        pytest.param("", (None, None, None), id="sin-tendering-process"),
    ],
)
def test_procedimiento_tramitacion_y_peso(
    parse, cfs: str, esperado: tuple[str | None, str | None, float | None]
) -> None:
    lic = parse(entry(cfs))

    assert (lic.procedimiento, lic.tramitacion, lic.peso_precio_pct) == esperado


def _con_subcriterios(tag: str) -> str:
    return _criterio(
        "Oferta económica",
        "60",
        hijos=_criterio("Precio hora junior", "30", tag=tag)
        + _criterio("Precio hora senior", "70", tag=tag),
    )


_UBL = "AwardingCriterion"


@pytest.mark.parametrize(
    ("criterios", "peso"),
    [
        pytest.param([("Precio", "0.6"), ("Memoria", "0.4")], 60.0, id="fraccion"),
        pytest.param([("Precio", "51,5"), ("Calidad", "48,5")], 51.5, id="coma-decimal"),
        pytest.param(
            [
                ("Precio de la hora de consultoría", "40"),
                ("Oferta económica de licencias", "25"),
                ("Solvencia técnica", "35"),
            ],
            65.0,
            id="los-criterios-economicos-se-suman",
        ),
        # Adjudicar solo por juicio de valor es un dato, no una ausencia de dato.
        pytest.param([("Calidad técnica", "70"), ("Plazo", "30")], 0.0, id="ninguno-economico"),
        pytest.param([("Proposición Económica", "70"), ("Memoria", "30")], 70.0, id="acentos"),
        pytest.param([("PRECIO OFERTADO", "70"), ("Memoria", "30")], 70.0, id="mayusculas"),
        pytest.param([("Coste del ciclo de vida", "70"), ("Memoria", "30")], 70.0, id="coste"),
        pytest.param([("criterios economicos", "70"), ("Memoria", "30")], 70.0, id="sin-acentos"),
        pytest.param([("Precio", "60"), ("Calidad", "40"), ("Ruido", "-10")], 60.0, id="negativo"),
        pytest.param([("Precio", "100")], 100.0, id="subasta-pura"),
        pytest.param([("Precio", "60")], None, id="publicados-a-medias"),
        pytest.param([("Precio", None), ("Calidad", None)], None, id="sin-pesos"),
    ],
)
def test_peso_del_precio(criterios: list[tuple[str, str | None]], peso: float | None) -> None:
    terminos = _terminos(_criterios(*(_criterio(*criterio) for criterio in criterios)))

    assert parse_peso_precio(entry(terminos)) == peso


@pytest.mark.parametrize(
    ("criterios", "peso"),
    [
        pytest.param(
            [
                _criterio("Oferta", "55", tag=_UBL, tipo="PRICE"),
                _criterio("Memoria", "45", tag=_UBL),
            ],
            55.0,
            id="el-tipo-price-basta-sin-la-descripcion",
        ),
        pytest.param(
            [_criterio("Precio", "80", tag=_UBL), _criterio("Calidad", "20", tag=_UBL)],
            80.0,
            id="grafia-ubl",
        ),
        # El subcriterio reparte el peso de su padre: sumarlo daría 200 y saldría NULL.
        pytest.param(
            [_con_subcriterios("SubordinateAwardingCriteria"), _criterio("Calidad", "40")],
            60.0,
            id="subcriterios",
        ),
        pytest.param(
            [_con_subcriterios("AwardingCriteria"), _criterio("Calidad", "40")],
            60.0,
            id="subcriterios-anidados-con-el-tag-del-padre",
        ),
    ],
)
def test_peso_del_precio_segun_la_forma_del_xml(criterios: list[str], peso: float) -> None:
    assert parse_peso_precio(entry(_terminos(_criterios(*criterios)))) == peso


# Las cuatro cuelgan de bloques que desaparecen al adjudicar: sin COALESCE, la re-ingesta
# borraría el dato. De las tres del modelo lo exige `test_s2_linaje_coalesce.py`.
def test_el_sistema_de_contratacion_no_se_nulea_al_reingerir() -> None:
    columna = "sistema_contratacion"
    assert columna in _LIC_KEYS
    assert f"{columna}=COALESCE(excluded.{columna}, licitaciones.{columna})" in _LIC_UPDATES


@pytest.mark.parametrize("columna", [*_COLUMNAS, "sistema_contratacion"])
def test_la_columna_existe_en_la_tabla_sqlalchemy(columna: str) -> None:
    """`db/models.py` compila queries: una columna que falte ahí es invisible."""
    assert columna in licitaciones.c


def test_las_tres_columnas_estan_en_el_contrato_del_modelo() -> None:
    assert set(_COLUMNAS) <= set(FEATURE_COLUMNS)
    assert set(_COLUMNAS) & set(CATEGORICAL_COLUMNS) == {"procedimiento", "tramitacion"}


_AUSENTES = {"procedimiento": "na", "tramitacion": "na", "peso_precio_pct": None}


@pytest.mark.parametrize(
    ("fila", "esperado"),
    [
        ({}, _AUSENTES),
        (
            {"procedimiento": "1", "tramitacion": "2", "peso_precio_pct": 60},
            {"procedimiento": "1", "tramitacion": "2", "peso_precio_pct": 60.0},
        ),
    ],
)
def test_features_procedimiento_normaliza_ausencias(
    fila: dict[str, object], esperado: dict[str, object]
) -> None:
    assert features_procedimiento(fila) == esperado


def test_las_tres_columnas_llegan_igual_por_expediente_que_por_lote() -> None:
    ancla = datetime(2026, 5, 1)
    publicadas = {"procedimiento": "2", "tramitacion": "1", "peso_precio_pct": 55.5}
    fila = {"cpv": "72000000", "importe": 500_000.0, "importe_lote": 80_000.0, **publicadas}

    agregado = _features_estaticas(fila, ancla)
    por_lote = _features_estaticas(_como_lote(fila), ancla)
    ausentes = _features_estaticas(_como_lote({"importe": 50_000.0, "importe_lote": None}), ancla)

    assert {c: agregado[c] for c in _COLUMNAS} == publicadas
    assert {c: por_lote[c] for c in _COLUMNAS} == publicadas
    assert {c: ausentes[c] for c in _COLUMNAS} == _AUSENTES
    # `_como_lote` sí reescribió el importe.
    assert agregado["banda_importe"] != por_lote["banda_importe"]


@pytest.mark.parametrize("columna", _COLUMNAS)
def test_el_dataset_y_las_abiertas_seleccionan_la_columna(columna: str) -> None:
    """Agregado y por lote, en entrenamiento y en scoring."""
    repo = ml_dataset.MlDatasetRepository()
    with (
        patch.object(ml_dataset, "connect_read") as connect_read,
        patch.object(ml_dataset, "rows_to_dicts", return_value=[]),
    ):
        repo.licitaciones_abiertas(estados_cerrados=("ADJ",))
        repo.licitaciones_abiertas_por_lote(estados_cerrados=("ADJ",))
    execute = connect_read.return_value.__enter__.return_value.execute
    abiertas, abiertas_por_lote = [llamada.args[0] for llamada in execute.call_args_list]

    assert f"l.{columna}" in ml_dataset._sql_agregado(None)[0]
    assert f"l.{columna}" in ml_dataset._sql_por_lote(None)[0]
    assert f"l.{columna}" in abiertas
    assert f"l.{columna}" in abiertas_por_lote
