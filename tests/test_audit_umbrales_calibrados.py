"""Los umbrales de la auditoría de verdad del dato están calibrados.

El límite sale del valor medido, no de un número escrito a mano, y cada umbral
dice contra qué se comparó y cuándo.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import pytest

from db import sql_fragments
from scripts.audit_domain_truth import (
    TODOS_LOS_UMBRALES,
    UMBRAL_BAJAS_EXCLUIDAS,
    UMBRAL_FECHA_LIMITE_POR_DEFECTO,
    UMBRAL_FECHAS_IMPOSIBLES,
    UMBRAL_UTE,
    UMBRALES_FECHA_LIMITE,
    Umbral,
    evaluar,
)
from services import verdad_dominio
from services.verdad_dominio import Consecuencia
from shared.reparaciones import REPARACIONES

_VIGILAR = Consecuencia("vigilar", "es un umbral de prueba")


@pytest.mark.parametrize("umbral", TODOS_LOS_UMBRALES, ids=lambda u: u.nombre)
def test_cada_umbral_declara_su_procedencia(umbral: Umbral) -> None:
    """Valor medido, fecha y motivo. Sin los tres no se puede recalibrar."""
    assert umbral.medido >= 0
    assert date.fromisoformat(umbral.fecha).isoformat() == umbral.fecha
    assert umbral.motivo, f"{umbral.nombre} no dice qué mide ni por qué ese valor"
    assert umbral.unidad


@pytest.mark.parametrize("umbral", TODOS_LOS_UMBRALES, ids=lambda u: u.nombre)
def test_cada_umbral_declara_que_pasa_al_superarse(umbral: Umbral) -> None:
    """ADR-049: sin una de las tres, el aviso no cambia nada y nadie lo lee."""
    consecuencia = umbral.consecuencia
    if consecuencia.tipo == "reparar":
        assert consecuencia.detalle in REPARACIONES
    elif consecuencia.tipo == "excluir":
        assert isinstance(getattr(sql_fragments, consecuencia.detalle, None), str), (
            f"{umbral.nombre}: {consecuencia.detalle} no es una regla de db/sql_fragments.py"
        )
    else:
        assert consecuencia.tipo == "vigilar"
        assert len(consecuencia.detalle.split()) > 5, f"{umbral.nombre} no dice por qué se vigila"


def test_ningun_umbral_se_queda_fuera_de_la_lista() -> None:
    sueltos = {
        u.nombre
        for valor in vars(verdad_dominio).values()
        for u in (valor.values() if isinstance(valor, dict) else (valor,))
        if isinstance(u, Umbral)
    }
    assert sueltos == {u.nombre for u in TODOS_LOS_UMBRALES}


def test_el_limite_se_deriva_del_valor_medido() -> None:
    u = Umbral("prueba", 50.0, "2026-09-06", "%", "test", _VIGILAR, margen_pct=10.0)
    assert u.limite == 55.0
    assert u.supera(55.1)
    assert not u.supera(55.0)


def test_el_tope_recorta_los_porcentajes() -> None:
    """Sin él, un 96,6 % daría un límite de 106,3 %: un control desactivado sin decirlo."""
    u = Umbral("prueba", 96.6, "2026-09-06", "%", "test", _VIGILAR, tope=100.0)
    assert u.limite == 100.0


def test_margen_cero_significa_que_no_puede_crecer() -> None:
    """Las fechas imposibles se cortan en el origen: el histórico no crece."""
    assert UMBRAL_FECHAS_IMPOSIBLES.margen_pct == 0.0
    assert UMBRAL_FECHAS_IMPOSIBLES.limite == UMBRAL_FECHAS_IMPOSIBLES.medido
    assert UMBRAL_FECHAS_IMPOSIBLES.supera(UMBRAL_FECHAS_IMPOSIBLES.medido + 1)


def test_las_fuentes_medidas_estan_calibradas() -> None:
    """Un umbral global no detectaría nada (al 100 %) o alertaría siempre (al 65 %)."""
    assert set(UMBRALES_FECHA_LIMITE) == {"pscp", "placsp", "ted"}


def test_una_fuente_sin_calibrar_no_alerta() -> None:
    """Un `bulk_YYYYMM` nuevo no puede poner el cron en rojo el día que aparece."""
    assert UMBRAL_FECHA_LIMITE_POR_DEFECTO.limite == 100.0
    assert not UMBRAL_FECHA_LIMITE_POR_DEFECTO.supera(100.0)


def _sin_plazo(*fuentes: tuple[str, int, int, float]) -> dict[str, Any]:
    claves = ("fuente", "total", "sin_fecha_limite", "pct_sin_fecha_limite")
    return {"fecha_limite": {"por_fuente": [dict(zip(claves, f, strict=True)) for f in fuentes]}}


@pytest.mark.parametrize(
    ("datos", "violaciones"),
    [
        # Las cifras medidas en producción el 2026-09-18, con las que se recalibró.
        (
            _sin_plazo(
                ("pscp", 685_447, 662_022, 96.6),
                ("placsp", 7_839, 6_423, 81.9),
                ("ted", 2_367, 1_559, 65.9),
                ("bulk_202512", 1_269, 1_269, 100.0),
            )
            | {"fechas_imposibles": {"antes_de_1990": 50, "corte": "1990-01-01", "por_fuente": []}},
            [],
        ),
        # TED calibrado en 65,9: límite 72,49.
        (_sin_plazo(("ted", 2_015, 1_612, 80.0)), [("ted", "72.49")]),
        # 3 de 4 sin plazo es 75 % y no significa nada.
        (_sin_plazo(("ted", 4, 3, 75.0)), []),
        ({"fechas_imposibles": {"antes_de_1990": 51, "corte": "1990-01-01"}}, [("1990",)]),
        (
            {
                "ute": {
                    "pct_filas_afectadas": UMBRAL_UTE.limite + 1,
                    "filas_afectadas": 1,
                    "total_filas": 10,
                },
                "baja": {"pct_excluidas": UMBRAL_BAJAS_EXCLUIDAS.limite + 1},
            },
            [(), ()],
        ),
    ],
    ids=["realidad medida", "regresion", "fuente pequena", "fechas imposibles", "ute y baja"],
)
def test_evaluar(datos: dict[str, Any], violaciones: list[tuple[str, ...]]) -> None:
    """``violaciones``: los textos que tiene que llevar cada una."""
    obtenidas = evaluar(datos)
    assert len(obtenidas) == len(violaciones)
    for obtenida, textos in zip(obtenidas, violaciones, strict=True):
        assert all(texto in obtenida for texto in textos), obtenida
