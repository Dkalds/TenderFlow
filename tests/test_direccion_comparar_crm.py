"""F4.2 (cuadro de dirección), F2.8 (comparar fichas) y F6.3 (export a CRM).

La idea común: no publicar lo que no se sostiene. Por debajo del mínimo la celda
va vacía, la familia sin datos se enseña vacía y al CRM solo sale el pipeline.
"""

from __future__ import annotations

from typing import Any

import pytest

from services.comparador_fichas import MAX_EXPEDIENTES, ComparacionFichas, FilaComparacion, comparar
from services.direccion import MINIMO_POR_CORTE, corte_con_minimo
from services.exports_crm import CABECERAS_CSV, ETAPAS_CRM, PayloadCRM, payload_de_pursuit
from shared.tender_facts import EvidenceRef, TenderFactSheet, WeightedCriterion


def _cierres(n: int, tecnologia: str | None, outcome: str = "won") -> list[dict[str, Any]]:
    return [{"tender_tecnologia": tecnologia, "outcome": outcome}] * n


@pytest.mark.parametrize(
    ("filas", "esperado"),
    [
        # Un win rate del 100 % sobre pocos cierres se cree; el hueco se pregunta.
        pytest.param(
            _cierres(MINIMO_POR_CORTE - 1, "SAP"),
            [("SAP", MINIMO_POR_CORTE - 1, None)],
            id="escasa-sin-valor-pero-presente",
        ),
        pytest.param(
            _cierres(3, "SAP") + _cierres(2, "SAP", "lost"), [("SAP", 5, 0.6)], id="con-el-minimo"
        ),
        pytest.param(
            _cierres(5, "SAP") + _cierres(10, "SAP", "pending"),
            [("SAP", 5, 1.0)],
            id="las-abiertas-no-cuentan",
        ),
        pytest.param(_cierres(5, None), [("sin clasificar", 5, 1.0)], id="sin-clave"),
        pytest.param(
            _cierres(6, "SAP") + _cierres(6, "ORACLE"),
            [("ORACLE", 6, 1.0), ("SAP", 6, 1.0)],
            id="orden-determinista",
        ),
    ],
)
def test_corte_con_minimo(filas: Any, esperado: list[tuple[str, int, float | None]]) -> None:
    corte = corte_con_minimo(filas, clave="tender_tecnologia")
    assert [(c.clave, c.n, c.valor) for c in corte] == esperado


def _ficha(criterios: int) -> TenderFactSheet:
    return TenderFactSheet(
        award_criteria=[
            WeightedCriterion(
                description="Precio",
                confidence=0.9,
                evidence=[EvidenceRef(documento_id=1, page_number=1, quote="precio")],
                name=f"Precio {i}",
            )
            for i in range(criterios)
        ]
    )


def _familia(comparacion: ComparacionFichas, familia: str) -> FilaComparacion:
    return next(f for f in comparacion.filas if f.familia == familia)


def test_el_comparador_ensena_lo_que_falta() -> None:
    """Que un pliego no diga nada es lo que hay que ver, y no es lo mismo que no tener ficha."""
    comparacion = comparar({"Z": _ficha(10), "A": TenderFactSheet(), "B": None})

    assert comparacion.licitacion_ids == ["Z", "A", "B"]  # el orden de quien pregunta
    assert comparacion.sin_ficha == ["B"]
    criterios = _familia(comparacion, "award_criteria")
    assert [c.n for c in criterios.celdas] == [10, 0, 0]
    assert criterios.vacia_en_todos is False
    assert len(criterios.celdas[0].ejemplos) == 3
    assert criterios.celdas[0].ejemplos[0].startswith("Precio 0")
    assert _familia(comparacion, "penalties").vacia_en_todos is True
    assert {"price_formula", "required_documents", "rate_cards", "budget_breakdown"} <= {
        f.familia for f in comparacion.filas
    }


def test_el_comparador_recorta_al_maximo() -> None:
    fichas = {str(i): TenderFactSheet() for i in range(10)}
    assert len(comparar(fichas).licitacion_ids) == MAX_EXPEDIENTES


def _payload(
    titulo: str | None = "x", status: str = "identified", fecha_limite: str | None = None
) -> PayloadCRM:
    return payload_de_pursuit(
        licitacion_id="EXP-1",
        titulo=titulo,
        organo=None,
        importe=None,
        status=status,
        fecha_limite=fecha_limite,
        responsable=None,
        url=None,
    )


def test_la_fecha_de_cierre_es_el_dia_peninsular_del_plazo() -> None:
    assert _payload(fecha_limite="2026-09-30T23:00:00Z").close_date == "2026-10-01"


# Un CRM con lista cerrada rechazaría el registro entero por una etapa desconocida.
@pytest.mark.parametrize(
    ("estado", "etapa"), [*ETAPAS_CRM.items(), ("etapa_del_futuro", "Prospecting")]
)
def test_todas_las_etapas_se_traducen(estado: str, etapa: str) -> None:
    assert _payload(status=estado).stage == etapa


@pytest.mark.parametrize(
    ("titulo", "nombre"), [("Servicios SAP", "Servicios SAP"), (None, "EXP-1")]
)
def test_sin_titulo_la_oportunidad_se_llama_como_el_expediente(
    titulo: str | None, nombre: str
) -> None:
    assert _payload(titulo).opportunity_name == nombre


def test_csv_y_webhook_llevan_lo_mismo_y_ninguna_prediccion() -> None:
    campos = set(PayloadCRM.model_fields)
    assert set(CABECERAS_CSV) == campos
    assert not {"score", "prediccion_baja", "explicacion", "risk_flags"} & campos
