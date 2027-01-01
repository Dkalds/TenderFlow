"""La prórroga prevista: se lee de la ficha del pliego y se suma al fin del contrato."""

from __future__ import annotations

import json

import pytest

from services.competitive.renovaciones import enriquecer_renovaciones
from services.renovaciones_prorroga import (
    admite_prorroga,
    meses_de_prorroga,
    meses_de_prorroga_en_texto,
    sumar_meses,
)


@pytest.mark.parametrize(
    ("texto", "meses"),
    [
        ("Prórroga de 12 meses", 12),
        ("prorrogable por 2 años", 24),
        ("Podrá prorrogarse hasta un máximo de 24 meses adicionales", 24),
        ("Dos prórrogas anuales", 24),
        ("prórroga de un año", 12),
        ("Prórroga de 6 (seis) meses", 6),
        ("Prórroga de 12 meses, hasta un máximo de 36", 36),
        # En los pliegos «en total» es contrato más prórrogas («12 meses con hasta
        # 3 prórrogas […], máximo 48 meses total»), no la prórroga.
        ("Prórroga de 12 meses, hasta un máximo de 36 meses en total", 12),
        ("No se contempla prórroga", None),
        ("", None),
        ("Prórroga de 500 años", None),
        # La duración del contrato no es la de la prórroga.
        ("Duración de 4 años, con una prórroga de 1 año", 12),
        ("Prórroga de 1 año sobre una duración inicial de 4 años", 12),
        ("Una posible prórroga de 12 meses, duración máxima del contrato 36 meses.", 12),
        ("1 prórroga de 1 año; duración total máxima 4 años", 12),
        ("Para un periodo de tres años, más un año de prórroga", 12),
        ("Prórroga hasta 24 meses (máximo 48 meses total)", 24),
        ("Prorrogable por dos años más, hasta una duración máxima de 4 años", 24),
        ("prorrogable por un plazo máximo de treinta y seis (36) meses", 36),
        ("la duración máxima incluidas las prórrogas será de 5 años", None),
        ("Preaviso de 2 meses; máximo 5 años incluyendo prórrogas", None),
        ("sin posibilidad de prórroga", None),
        ("Contrato de 3 años sin posibilidad de prórroga", None),
        ("Contrato no susceptible de prórroga, duración máxima 8 meses", None),
        # Se multiplica por el número de prórrogas.
        ("dos prórrogas de 12 meses", 24),
        ("prórrogas: 2 x 12 meses", 24),
        ("Lote 2: hasta tres (3) prórrogas sucesivas de doce meses cada una.", 36),
        ("hasta un máximo de dos prórrogas anuales", 24),
        ("Prórroga de 1 año, hasta un máximo de dos prórrogas", 24),
        ("prórrogas: sí, número de prórrogas 3, duración 12 meses cada una", 36),
        ("prorrogable por dos períodos sucesivos de un año cada uno", 24),
        ("prorrogable por periodos de 12 meses hasta un máximo de 24", 24),
        ("prorrogable anualmente hasta 2 años", 24),
        ("Dos prórrogas de un año cada una, hasta máximo 5 años (3+1+1)", 24),
        ("Posibilidad de dos prórrogas de 12 meses cada una (máximo 24 meses adicionales)", 24),
        ("dos (2) prórrogas de dos (2) años la primera y un (1) año la segunda", 36),
        ("Prórroga hasta dos años más (dos prórrogas anuales)", 24),
        ("Prórrogas: 2 anualidades", 24),
        ("Dos prórrogas de 1 año (2 años)", 24),
        ("Prórroga de 24 meses en dos periodos de 12 meses", 24),
        ("Prórroga por un total de 2 años", 24),
        ("Prórroga 3 anualidades", 36),
        ("2 prórrogas de 12 meses (24 meses)", 24),
        ("Prórroga por 2 años en 2 periodos de 1 año cada uno", 24),
        ("Se contemplan prórrogas por un total de 24 meses", 24),
        # Ni el preaviso ni la continuidad son prórroga.
        ("Prórroga obligatoria para el contratista con preaviso de 2 meses", None),
        ("Obligatoria la prórroga si se notifica con 2 meses de antelación", None),
        ("Una prórroga de 12 meses, preaviso de 2 meses; precio ofertado se mantiene", 12),
        # Art. 29.4 LCSP: solo cabe con la relicitación ya publicada.
        ("Prórroga forzosa hasta 9 meses si no se formaliza nuevo contrato", None),
        ("Prórroga de 24 meses; prórroga excepcional hasta 9 meses por interés público", 24),
        ("Prórroga de 9 meses, obligatoria para el empresario", 9),
        # Lo ambiguo no se inventa. ¿Los 4 años cuentan el inicial?
        ("Duración de 1 año, prorrogable hasta un máximo de 4 años", None),
        # Cuánto dura cada una, pero no cuántas caben.
        ("Una o varias prórrogas de 12 meses cada una", None),
        ("prorrogable por periodos de 12 meses", None),
        ("Posibles prórrogas: 1 + 1 años", None),
        ("Dos prórrogas de 12 meses o de 6 meses", None),
        ("Prórroga de treinta y nueve meses", None),
        # Un importe máximo no es un tope de meses.
        ("Eventual prórroga de un año con importe máximo de 20.000 euros", 12),
    ],
)
def test_meses_de_prorroga_en_texto(texto: str, meses: int | None) -> None:
    assert meses_de_prorroga_en_texto(texto) == meses


@pytest.mark.parametrize(
    ("texto", "admite"),
    [
        ("Dos prórrogas de 12 meses", True),
        ("Lote 1: se podrá prorrogar 12 meses. Lote 2: No se contemplan prórrogas", True),
        ("No se contemplan prórrogas", False),
        ("No se contempla la posibilidad de prórroga", False),
        ("Expediente con 0 prórrogas", False),
        ("no proceden prórrogas", False),
        ("No hay posibilidad de prórroga", False),
        ("Contrato no sujeto a prórrogas", False),
        ("No es prorrogable", False),
        ("No susceptible de prórroga, duración máxima 8 meses", False),
        ("No existen previstas prórrogas", False),
        ("no podrá ser prorrogado", False),
        ("no se admite prórroga", False),
        ("sin posibilidad de prórroga", False),
        ("el procedimiento no contempla opcion de prorroga", False),
        ("Este contrato non é susceptible de prórroga.", False),
        ("Ver apartado letra D. del PCAP, no se admite prórroga.", False),
        ("La prórroga no está prevista", False),
        ("Prórrogas: No", False),
        ("No procede", False),
        # Hay un «no», pero no es a la prórroga.
        ("El contratista no podrá negarse a la prórroga", True),
        ("No más de dos prórrogas", True),
        ("El plazo no podrá ser prorrogado más de dos veces", True),
        ("No se contemplan más prórrogas que la de 12 meses", True),
        # Lo dice sin decir los meses, o sin decir «prórroga», que es el nombre del campo.
        ("Con posibilidad de 2 prórrogas previa comunicación", True),
        ("El contrato podrá prorrogarse", True),
        ("Prorrogable", True),
        ("Un año más", True),
        ("Máximo 24 meses adicionales", True),
        ("Se prevé, por un plazo de 12 meses y un importe de 143.252,00 €", True),
        # No lo dice, o manda a leerlo en otro sitio.
        ("Ver PCAP", None),
        ("Consultar detalle de las prórrogas en el pliego", None),
        ("El contrato tendrá una duración de 24 meses.", None),
        ("Se prevé la modificación del contrato", None),
        ("El precio no se revisará en la prórroga", None),
        ("La duración, incluidas las prórrogas, no puede exceder los 4 años", None),
        ("no podrá superar, incluidas las prórrogas, cinco años", None),
        ("Conforme a la cláusula 10 del pliego", None),
        ("", None),
        (None, None),
    ],
)
def test_admite_prorroga(texto: str | None, admite: bool | None) -> None:
    assert admite_prorroga(texto) is admite


_DOS_PRORROGAS = {
    "extensions": [
        {"description": "Prórroga de 12 meses", "confidence": 0.9},
        {"description": "Segunda prórroga de otros 12 meses", "confidence": 0.7},
    ]
}


@pytest.mark.parametrize(
    ("ficha", "meses"),
    [
        (_DOS_PRORROGAS, 12),
        (json.dumps(_DOS_PRORROGAS), 12),
        (None, None),
        ({}, None),
        ({"extensions": []}, None),
        ("{no es json", None),
        ("[]", None),
        ({"extensions": [{"description": None}, "texto suelto"]}, None),
    ],
)
def test_meses_de_prorroga_lee_la_ficha_y_tolera_las_corruptas(ficha, meses: int | None) -> None:
    assert meses_de_prorroga(ficha) == meses


@pytest.mark.parametrize(
    ("fecha", "meses", "esperado"),
    [
        ("2026-01-31", 1, "2026-02-28"),  # recorta al último día del mes
        ("2026-11-30", 3, "2027-02-28"),
        ("2026-06-15T00:00:00", 12, "2027-06-15"),
        (None, 12, None),
        ("2026-06-15", None, None),
        ("no-fecha", 1, None),
    ],
)
def test_sumar_meses(fecha: str | None, meses: int | None, esperado: str | None) -> None:
    assert sumar_meses(fecha, meses) == esperado


def test_enriquecer_calcula_el_fin_con_prorroga_y_no_saca_la_ficha_al_contrato() -> None:
    ficha = json.dumps({"extensions": [{"description": "Prórroga de hasta 12 meses adicionales"}]})
    original = {"licitacion_id": "L1", "fecha_fin_efectiva": "2026-12-31", "ficha_json": ficha}

    (fila,) = enriquecer_renovaciones([original])

    assert fila["prorroga_meses"] == 12
    assert fila["fecha_fin_con_prorroga"] == "2027-12-31"
    assert fila["fecha_fin_origen"] is None  # la fila no lo traía: se declara
    assert "ficha_json" not in fila
    assert "ficha_json" in original  # no muta la entrada


def test_enriquecer_sin_ficha_no_inventa_meses() -> None:
    (fila,) = enriquecer_renovaciones(
        [{"licitacion_id": "L2", "fecha_fin_efectiva": "2026-12-31", "fecha_fin_origen": "real"}]
    )
    assert fila["prorroga_meses"] is None
    assert fila["fecha_fin_con_prorroga"] is None
    assert fila["fecha_fin_origen"] == "real"
