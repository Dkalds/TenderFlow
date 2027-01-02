"""Escenarios de precio del expediente: cohorte relajada, base del IVA y expediente ausente.

La respuesta completa con una muestra robusta la fija el golden de
``test_s3_1_predicciones_lote.py``.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import Mock

import pytest

from services.ml.pricing_scenarios import PriceScenariosResult, get_price_scenarios

_EXPEDIENTE = {
    "id_externo": "TARGET",
    "titulo": "Migración ERP",
    "organo_contratacion": "Órgano A",
    "cpv": "72000000",
    "importe": 100_000.0,
    "importe_tipo": "sin_iva",
    "importe_base_sin_iva": 100_000.0,
}


def _escenarios(expediente: dict[str, Any] | None) -> PriceScenariosResult | None:
    """Sobre un histórico de tres bajas de otro órgano."""
    historico = [
        {
            "licitacion_id": f"H-{i}",
            "organo_contratacion": "Otro órgano",
            "cpv": "72000000",
            "importe_licitacion": 100_000.0,
            "importe_adjudicado": 90_000.0 - i * 1_000,
            "n_ofertas_recibidas": 3,
        }
        for i in range(3)
    ]
    repo = Mock()
    repo.get_target.return_value = expediente
    repo.load_history.return_value = historico
    repo.nombres.return_value = {}
    return get_price_scenarios("TARGET", expected_competition=3, repository=repo)


def test_price_scenarios_relax_cohort_and_flag_small_sample() -> None:
    result = _escenarios(_EXPEDIENTE)

    assert result is not None
    assert result.sample_quality == "insuficiente"
    assert result.cohort == ["global", "competencia"]
    assert result.distribution is not None
    assert result.distribution.n == 3
    payload = result.model_dump()
    assert payload["win_probability_gate"]["available"] is False
    assert "win_probability" not in payload
    assert all("probability" not in scenario for scenario in payload["scenarios"])


@pytest.mark.parametrize(
    ("importe_tipo", "base"),
    [
        ("sin_iva", "sin_iva"),
        ("con_iva", "con_iva"),
        ("desconocido", "desconocido"),
        (None, "desconocido"),
    ],
)
def test_price_scenarios_declaran_la_base_del_presupuesto(importe_tipo, base) -> None:
    """El presupuesto conserva su base; solo se calculan precios si es sin IVA."""
    result = _escenarios({**_EXPEDIENTE, "importe_tipo": importe_tipo})
    assert result is not None
    assert result.tender_amount_base == base
    assert bool(result.scenarios) == (base == "sin_iva")


def test_price_scenarios_missing_tender_returns_none() -> None:
    assert _escenarios(None) is None


# ── Por competencia ─────────────────────────────────────────────────────────


def _fila(baja: float, ofertas: int, **campos: Any) -> dict[str, Any]:
    return {
        "organo_contratacion": "Otro órgano",
        "cpv": "48000000",
        "importe_licitacion": 100_000.0,
        "importe_adjudicado": 100_000.0 * (1 - baja),
        "n_ofertas_recibidas": ofertas,
        **campos,
    }


#: 200 contratos: la mitad con una oferta, el 30 % con 2-4 y el 20 % con 5 o más. Los del
#: CPV del expediente solo llegan a 30 en la banda 2-4. Y 50 negociados sin baja.
_HISTORICO = [
    *[_fila(0.02, 1)] * 100,
    *[_fila(0.10, 3)] * 20,
    *[_fila(0.20, 3, cpv="72000000")] * 40,
    *[_fila(0.30, 8)] * 35,
    *[_fila(0.50, 8, cpv="72000000")] * 5,
    *[_fila(0.0, 1, procedimiento="3")] * 50,
]


def _con_historico(esperadas: int | None = None, **campos: Any) -> PriceScenariosResult:
    repo = Mock()
    repo.get_target.return_value = {**_EXPEDIENTE, **campos}
    repo.get_lote_target.return_value = {**_EXPEDIENTE, "lote_id": 7, **campos}
    repo.load_history.return_value = _HISTORICO
    lote_id = 7 if "lote_numero" in campos else None
    resultado = get_price_scenarios(
        "TARGET", lote_id=lote_id, expected_competition=esperadas, repository=repo
    )
    assert resultado is not None
    return resultado


def test_cada_banda_trae_su_baja_su_muestra_y_sus_precios() -> None:
    una, pocas, muchas = _con_historico().por_competencia

    assert [
        e.distribution and (e.distribution.n, e.distribution.p50_discount)
        for e in (una, pocas, muchas)
    ] == [(100, 0.02), (40, 0.2), (40, 0.3)]
    # Con 30 del mismo CPV basta; con 5, la banda entera.
    assert pocas.cohort == ["cpv4", "competencia"]
    assert muchas.cohort == ["global", "competencia"]
    assert [s.price_eur for s in pocas.scenarios] == [80_000.0] * 3


@pytest.mark.parametrize("esperadas", [1, 3, 9])
def test_con_competencia_esperada_los_tres_precios_son_los_de_su_banda(esperadas: int) -> None:
    resultado = _con_historico(esperadas)
    de_la_banda = resultado.por_competencia[{1: 0, 3: 1, 9: 2}[esperadas]]

    assert resultado.distribution == de_la_banda.distribution
    assert resultado.scenarios == de_la_banda.scenarios
    assert resultado.cohort == de_la_banda.cohort


def _probabilidades(resultado: PriceScenariosResult) -> list[float]:
    assert resultado.probabilidad_competencia is not None
    return [b.probabilidad for b in resultado.probabilidad_competencia.bandas]


def test_la_probabilidad_parte_del_universo_y_se_corrige_con_el_segmento() -> None:
    sin_segmento = _con_historico(cpv="09000000")
    assert _probabilidades(sin_segmento) == [0.5, 0.3, 0.2]

    del_cpv = _con_historico()
    assert sum(_probabilidades(del_cpv)) == pytest.approx(1, abs=0.002)
    # Ninguno de los 45 del CPV tuvo una sola oferta, pero con 45 no se afirma un 0 %:
    # 0,5 x 20/65 por el CPV-4 y otra vez 20/65 por el CPV completo.
    assert _probabilidades(del_cpv)[0] == pytest.approx(0.5 * (20 / 65) ** 2, abs=0.001)
    probabilidad = del_cpv.probabilidad_competencia
    assert probabilidad is not None
    assert (probabilidad.n_universo, probabilidad.n_cpv4, probabilidad.n_organo) == (200, 45, 0)


@pytest.mark.parametrize(
    ("campos", "motivo"),
    [
        ({"adjudicado": True}, "adjudicado"),
        ({"procedimiento": "3"}, "negociado"),
        ({"n_lotes": 2}, "lotes"),
        ({"lote_numero": "1", "n_lotes": 2}, "lotes"),
    ],
)
def test_sin_calibracion_comprobada_no_hay_probabilidad_y_se_dice(campos, motivo) -> None:
    resultado = _con_historico(**campos)
    assert resultado.probabilidad_competencia is None
    assert motivo in (resultado.sin_probabilidad or "")
    assert resultado.por_competencia


def test_el_unico_lote_de_un_expediente_tiene_su_misma_probabilidad() -> None:
    del_lote = _con_historico(lote_numero="1", n_lotes=1, cpv_lote="72000000")
    assert _probabilidades(del_lote) == _probabilidades(_con_historico(n_lotes=1))


def test_sin_competencia_esperada_se_dice_que_la_base_es_otra() -> None:
    assert "no de las bandas" in _con_historico().methodology
    assert "no de las bandas" not in _con_historico(3).methodology


def test_un_negociado_solo_se_compara_con_negociados() -> None:
    resultado = _con_historico(procedimiento="3")
    assert resultado.distribution is not None
    assert (resultado.distribution.n, resultado.distribution.p50_discount) == (50, 0.0)
    assert [e.distribution is None for e in resultado.por_competencia] == [False, True, True]


@pytest.mark.parametrize("esperadas", [None, 3])
def test_los_contratos_que_se_cuentan_se_pueden_abrir(esperadas: int | None) -> None:
    """Son los de la cohorte que dio la horquilla, los últimos primero, y nunca él mismo."""
    repo = Mock()
    repo.get_target.return_value = _EXPEDIENTE
    repo.load_history.return_value = [
        _fila(0.2, 3, cpv="72000000", licitacion_id=lic, fecha_adjudicacion=f"2026-{mes:02}-01")
        for mes, lic in enumerate(["TARGET", *(f"H-{i:02}" for i in range(11))], start=1)
    ] * 3
    repo.nombres.side_effect = lambda ids: {i: (f"Contrato {i}", "Otro órgano") for i in ids}

    resultado = get_price_scenarios("TARGET", expected_competition=esperadas, repository=repo)

    assert resultado is not None and resultado.distribution is not None
    assert resultado.distribution.n == 33
    assert len(resultado.comparables) == 20
    primero = resultado.comparables[0]
    assert (primero.licitacion_id, primero.titulo) == ("H-10", "Contrato H-10")
    assert (primero.discount, primero.fecha_adjudicacion) == (0.2, "2026-12-01")
    assert "TARGET" not in {c.licitacion_id for c in resultado.comparables}


def test_sin_base_sin_iva_no_hay_precios_pero_si_probabilidad() -> None:
    resultado = _con_historico(importe_tipo="con_iva")
    assert not resultado.scenarios and not resultado.por_competencia
    assert resultado.probabilidad_competencia is not None
