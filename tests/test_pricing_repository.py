"""``PricingRepository.load_history``: qué bajas entran en la cohorte y sobre qué presupuesto."""

from __future__ import annotations

from typing import Any

import pytest

from db.repositories.pricing import PricingRepository
from db.upsert import (
    Adjudicacion,
    Licitacion,
    Lote,
    replace_adjudicaciones_batch,
    replace_lotes,
    upsert_licitaciones,
)
from tests.ml_comun import marcar_duplicado

pytestmark = pytest.mark.usefixtures("tmp_db")


def _sembrar_lote(lic_id: str, importe: float, importe_tipo: str | None) -> int:
    lote = Lote(licitacion_id=lic_id, numero="1", importe=importe, importe_tipo=importe_tipo)
    return replace_lotes(lic_id, [lote])["1"]


def _sembrar(
    lic_id: str,
    *adjudicados: float,
    fuente: str = "placsp",
    lote: float | None = None,
    limite: str | None = "2025-05-20T14:00:00+00:00",
) -> None:
    """Un expediente de 90.000 € con una adjudicación por importe; ``lote``, su presupuesto."""
    upsert_licitaciones(
        [
            Licitacion(
                id_externo=lic_id,
                titulo=f"Expediente {lic_id}",
                importe=90_000.0,
                importe_tipo="sin_iva",
                importe_base_sin_iva=90_000.0,
                organo_contratacion="Ministerio X",
                cpv="72000000",
                fecha_publicacion="2025-05-01",
                fecha_limite=limite,
                analysis_universe="technology_observed",
                fuente=fuente,
            )
        ]
    )
    lote_id = None
    if lote is not None:
        lote_id = _sembrar_lote(lic_id, lote, "sin_iva")
    adjs = [
        Adjudicacion(
            licitacion_id=lic_id,
            nombre=f"Empresa {i} SL",
            nif=f"B0000000{i}",
            importe_adjudicado=importe,
            fecha_adjudicacion="2025-06-01",
            lote_id=lote_id,
        )
        for i, importe in enumerate(adjudicados)
    ]
    assert replace_adjudicaciones_batch({lic_id: adjs})[2] == 0  # ninguna fallida


def _historia() -> list[tuple[Any, ...]]:
    filas = PricingRepository().load_history()
    return [
        (f["licitacion_id"], f["importe_licitacion"], f["importe_adjudicado"])
        for f in sorted(filas, key=lambda f: f["licitacion_id"])
    ]


@pytest.mark.parametrize(
    ("adjudicados", "lote", "presupuesto", "adjudicado"),
    [
        # Contra el presupuesto del expediente, el lote se descartaría como outlier.
        pytest.param([18_000.0], 20_000.0, 20_000.0, 18_000.0, id="el_del_lote"),
        pytest.param([40_000.0], None, 90_000.0, 40_000.0, id="sin_lote_el_del_expediente"),
        # Fila a fila, cada tercio del presupuesto se leería como una baja del 67 %.
        pytest.param([29_000.0] * 3, None, 90_000.0, 87_000.0, id="sin_lote_es_un_solo_precio"),
    ],
)
def test_cada_precio_se_compara_con_su_presupuesto(adjudicados, lote, presupuesto, adjudicado):
    _sembrar("PRICE", *adjudicados, lote=lote)
    assert _historia() == [("PRICE", pytest.approx(presupuesto), pytest.approx(adjudicado))]


def test_cada_fila_dice_que_contrato_es_y_como_se_llama():
    _sembrar("PRICE", 18_000.0, lote=20_000.0)
    _sembrar("SIN-LOTES", 80_000.0)

    filas = PricingRepository().load_history()

    assert {f["licitacion_id"]: f["lote_numero"] for f in filas} == {
        "PRICE": "1",
        "SIN-LOTES": None,
    }
    assert PricingRepository().nombres(["PRICE", "NO-ESTA"]) == {
        "PRICE": ("Expediente PRICE", "Ministerio X")
    }


@pytest.mark.parametrize("importe_tipo", ["con_iva", "desconocido", None])
def test_un_lote_sin_base_sin_iva_acreditada_no_entra(importe_tipo):
    """Ni entra ni cae al presupuesto del expediente (ADR-032)."""
    _sembrar("PRICE", 18_000.0, lote=20_000.0)
    _sembrar_lote("PRICE", 20_000.0, importe_tipo)
    assert _historia() == []


def test_ni_los_duplicados_confirmados_ni_ted_entran_en_la_cohorte(db):
    """Un contrato de dos fuentes pesaría doble, y TED no publica presupuesto base."""
    _sembrar("PRICE-CANON", 80_000.0)
    _sembrar("PRICE-DUP", 80_000.0)
    _sembrar("ted:PRICE-1", 80_000.0, fuente="ted")
    with db.connect() as c:
        marcar_duplicado(c, "PRICE-DUP", "PRICE-CANON")

    assert [fila[0] for fila in _historia()] == ["PRICE-CANON"]


def test_solo_entra_lo_que_tuvo_un_plazo_de_ofertas_cerrado_antes_de_adjudicar():
    """Una prórroga no es una puja, y arrastraría la baja hacia 0."""
    _sembrar("CONCURSO", 80_000.0)
    _sembrar("PRORROGA", 90_000.0, limite=None)
    _sembrar("PLAZO-DESPUES", 90_000.0, limite="2025-07-01T14:00:00+00:00")

    assert [fila[0] for fila in _historia()] == ["CONCURSO"]
    assert PricingRepository().load_history(desde="2025-06-02") == []
