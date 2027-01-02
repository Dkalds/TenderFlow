"""Precio y baja **por lote**, con repositorios falsos.

Sin ``lote_id``, la respuesta es la de siempre campo a campo. Con él, el
denominador es el importe del lote, y donde no hay dato del lote no se rellena
con el del expediente (ADR-014).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException

from api.routes.predicciones import (
    PrediccionBajaResult,
    get_escenarios_precio,
    get_prediccion_baja,
)
from services.ml.baja_model import MODEL_NAME, MODEL_NAME_LOTE
from services.ml.pricing_scenarios import get_price_scenarios
from services.ml.scoring import LoteDesconocidoError, prediccion_baja

_LICITACION = "TARGET"

# Campos añadidos al DTO desde que se capturó el golden, con lo que valen sin lote.
_ADITIVOS = {
    "lote_id": None,
    "lote_numero": None,
    "base": "sin_iva",
    "tender_amount_base": "sin_iva",
    "probabilidad_competencia": None,
    "sin_probabilidad": "No hay contratos comparables suficientes.",
}

# Capturado con el módulo anterior a `lote_id`: se comparan los valores y el orden. La
# cohorte cambió el 2027-01-01: con competencia esperada manda la banda.
_GOLDEN_SIN_LOTE: dict[str, Any] = {
    "licitacion_id": "TARGET",
    "tender_amount_eur": 100000.0,
    "expected_competition": 3,
    "cohort": ["cpv4", "competencia"],
    "sample_quality": "robusta",
    "distribution": {
        "n": 40,
        "p10_discount": 0.139,
        "p25_discount": 0.1975,
        "p50_discount": 0.295,
        "p75_discount": 0.3925,
        "p90_discount": 0.451,
        "observed_interval": [0.139, 0.451],
    },
    "scenarios": [
        {
            "name": "defensivo",
            "discount": 0.1975,
            "price_eur": 80250.0,
            "basis": "percentil 25 de la baja observada",
            "margen_implicito": None,
        },
        {
            "name": "central",
            "discount": 0.295,
            "price_eur": 70500.0,
            "basis": "mediana de la baja observada",
            "margen_implicito": None,
        },
        {
            "name": "competitivo",
            "discount": 0.3925,
            "price_eur": 60750.0,
            "basis": "percentil 75 de la baja observada",
            "margen_implicito": None,
        },
    ],
    "win_probability_gate": {
        "available": False,
        "blockers": [
            "faltan ofertas perdedoras y outcomes propios vinculados al precio ofertado",
            "falta validación temporal fuera de muestra por segmento",
            "falta calibración (Brier score y curva por deciles) frente al baseline",
        ],
    },
    "methodology": "Distribución empírica de bajas en adjudicaciones comparables observadas.",
    "disclaimer": (
        "Estos escenarios NO son una P(ganar) causal ni garantizan adjudicación. "
        "Son referencias descriptivas del histórico observado; no incluyen ofertas perdedoras."
    ),
}


def _lote(**campos: Any) -> dict[str, Any]:
    """Fila tal y como la devuelve ``PricingRepository.get_lote_target``."""
    return {
        "id_externo": _LICITACION,
        "lote_id": 7,
        "lote_numero": "2",
        "lote_titulo": "Migración",
        "organo_contratacion": "Órgano A",
        "cpv_lote": "72000000",
        "cpv_expediente": "72000000",
        "importe": 40_000.0,
        "importe_tipo": "sin_iva",
        **campos,
    }


class _FakePricing:
    """Repositorio de precios en memoria, con la pertenencia del lote incluida."""

    def __init__(self, *lotes: dict[str, Any]) -> None:
        self.lotes = {(row["id_externo"], row["lote_id"]): row for row in lotes}

    def get_target(self, licitacion_id: str) -> dict[str, Any] | None:
        if licitacion_id != _LICITACION:
            return None
        return {
            "id_externo": licitacion_id,
            "titulo": "Migración ERP",
            "organo_contratacion": "Órgano A",
            "cpv": "72000000",
            "importe": 100_000.0,
            "importe_tipo": "sin_iva",
            "importe_base_sin_iva": 100_000.0,
        }

    def get_lote_target(self, licitacion_id: str, lote_id: int) -> dict[str, Any] | None:
        return self.lotes.get((licitacion_id, lote_id))

    def load_history(self, *, limit: int = 10_000) -> list[dict[str, Any]]:
        """Cuarenta adjudicaciones del mismo órgano y CPV, bajas del 10 % al 49 %."""
        return [
            {
                "licitacion_id": f"H-{index}",
                "organo_contratacion": "Órgano A",
                "cpv": "72000000",
                "importe_licitacion": 100_000.0,
                "importe_adjudicado": 100_000.0 * (1.0 - (0.10 + index * 0.01)),
                "n_ofertas_recibidas": 3,
            }
            for index in range(40)
        ][:limit]

    def nombres(self, ids: list[str]) -> dict[str, tuple[str | None, str | None]]:
        return {}


_LOTE = {"id": 7, "numero": "2", "importe": 40_000.0}


class _FakePredicciones:
    """``PrediccionesRepository`` en memoria para el camino por lote."""

    def __init__(
        self,
        *,
        lote: dict[str, Any] | None = _LOTE,
        pred_lote: dict[str, Any] | None = None,
        pred_agregada: dict[str, Any] | None = None,
        baja: dict[str, Any] | None = None,
    ) -> None:
        self.lote = lote
        self.pred_lote = pred_lote
        self.pred_agregada = pred_agregada
        self.baja = baja

    def lote_de(self, licitacion_id: str, lote_id: int) -> dict[str, Any] | None:
        return self.lote

    def prediccion_materializada(
        self, licitacion_id: str, lote_numero: str | None = None
    ) -> dict[str, Any] | None:
        # v140: la fila del lote se busca por su número, no por `lotes.id`.
        if lote_numero is not None:
            assert lote_numero == str((self.lote or {}).get("numero"))
            return self.pred_lote
        return self.pred_agregada

    def baja_real_de_lote(self, licitacion_id: str, lote_id: int) -> dict[str, Any] | None:
        return self.baja


def _prediccion(p50: float = 0.20, model_version: int | None = 3) -> dict[str, Any]:
    return {
        "p10": 0.10,
        "p50": p50,
        "p90": 0.30,
        "model_version": model_version,
        "computed_at": "2026-09-01T03:00:00+00:00",
    }


@pytest.fixture(autouse=True)
def _sin_registro_de_modelos() -> Iterator[None]:
    with patch("services.ml.scoring.merece_cifra", return_value=False):
        yield


@pytest.fixture(autouse=True)
def tarifas() -> Iterator[MagicMock]:
    with patch("services.ml.pricing_scenarios._tarifas_del_pliego", return_value=[]) as leer:
        yield leer


# ── escenarios-precio ───────────────────────────────────────────────────────


def test_sin_lote_la_respuesta_es_exactamente_la_de_antes() -> None:
    result = get_price_scenarios(_LICITACION, expected_competition=3, repository=_FakePricing())

    assert result is not None
    servido = json.loads(result.model_dump_json())
    assert [e["banda"] for e in servido.pop("por_competencia")] == ["1", "2-4", "5+"]
    assert len(servido.pop("comparables")) == 20
    previos = {clave: valor for clave, valor in servido.items() if clave not in _ADITIVOS}
    assert previos == _GOLDEN_SIN_LOTE
    assert list(previos) == list(_GOLDEN_SIN_LOTE)
    assert {clave: servido[clave] for clave in _ADITIVOS} == _ADITIVOS


def test_el_escenario_del_lote_se_calcula_sobre_el_presupuesto_del_lote(
    tarifas: MagicMock,
) -> None:
    """Mismas bajas (misma cohorte), otro denominador: el del lote."""
    result = get_price_scenarios(
        _LICITACION, lote_id=7, expected_competition=3, repository=_FakePricing(_lote())
    )

    assert result is not None
    assert result.tender_amount_eur == 40_000.0
    assert result.lote_id == 7
    assert result.lote_numero == "2"
    # Este lote publica base sin IVA.
    assert result.tender_amount_base == "sin_iva"
    assert [s.discount for s in result.scenarios] == [0.1975, 0.295, 0.3925]
    assert [s.price_eur for s in result.scenarios] == [32_100.0, 28_200.0, 24_300.0]
    assert "el denominador es el importe del lote 2" in result.methodology
    # Las tarifas del pliego son del expediente: no se sirven por lote.
    assert tarifas.call_count == 0
    assert all(s.margen_implicito is None for s in result.scenarios)


@pytest.mark.parametrize("tipo", ["con_iva", "desconocido", None])
def test_no_se_generan_precios_sin_base_acreditada_del_lote(tipo: str | None) -> None:
    repo = _FakePricing(_lote(importe_tipo=tipo))
    result = get_price_scenarios(_LICITACION, lote_id=7, repository=repo)
    assert result is not None
    assert result.tender_amount_base == (tipo or "desconocido")
    assert result.tender_amount_eur == 40_000
    assert not result.scenarios and result.distribution is None


def test_un_lote_sin_importe_no_hereda_el_del_expediente() -> None:
    result = get_price_scenarios(
        _LICITACION, lote_id=7, repository=_FakePricing(_lote(importe=None))
    )

    assert result is not None
    assert result.tender_amount_eur == 0.0
    assert result.sample_quality == "insuficiente"
    assert result.scenarios == []
    assert result.lote_id == 7


def test_un_lote_sin_cpv_propio_hereda_el_del_expediente_y_lo_declara() -> None:
    result = get_price_scenarios(
        _LICITACION,
        lote_id=7,
        expected_competition=3,
        repository=_FakePricing(_lote(cpv_lote=None)),
    )

    assert result is not None
    assert "cpv4" in result.cohort
    assert "El CPV se hereda del expediente" in result.methodology


def test_el_lote_de_otro_expediente_no_tiene_escenario() -> None:
    ajeno = _lote(lote_id=99, id_externo="OTRO-EXPEDIENTE")
    assert get_price_scenarios(_LICITACION, lote_id=99, repository=_FakePricing(ajeno)) is None


@pytest.mark.parametrize(
    ("servicio", "ruta", "peticion", "detalle"),
    [
        (
            "get_price_scenarios",
            get_escenarios_precio,
            {"lote_id": 99},
            "Lote no encontrado en esa licitación.",
        ),
        ("get_price_scenarios", get_escenarios_precio, {}, "Licitación no encontrada."),
        (
            "prediccion_baja",
            get_prediccion_baja,
            {},
            "Sin predicción ni adjudicación registrada para esa licitación.",
        ),
    ],
    ids=["escenarios-lote", "escenarios-expediente", "baja-expediente"],
)
def test_sin_datos_la_ruta_da_un_404_que_dice_que_falta(
    servicio: str, ruta: Any, peticion: dict[str, int], detalle: str
) -> None:
    with (
        patch(f"api.routes.predicciones.{servicio}", return_value=None),
        pytest.raises(HTTPException) as error,
    ):
        asyncio.run(ruta(licitacion_id=_LICITACION, _ctx={}, **peticion))

    assert error.value.status_code == 404
    assert error.value.detail == detalle


def test_la_ruta_pasa_el_lote_al_servicio() -> None:
    with patch(
        "api.routes.predicciones.get_price_scenarios",
        side_effect=lambda *args, **kwargs: get_price_scenarios(
            *args, **kwargs, repository=_FakePricing(_lote())
        ),
    ):
        servido = asyncio.run(get_escenarios_precio(licitacion_id=_LICITACION, lote_id=7, _ctx={}))

    assert servido.lote_id == 7
    assert servido.tender_amount_eur == 40_000.0


# ── prediccion-baja ─────────────────────────────────────────────────────────


def _baja(**repo: Any) -> dict[str, Any]:
    with patch(
        "services.ml.scoring.PrediccionesRepository", return_value=_FakePredicciones(**repo)
    ):
        data = prediccion_baja(_LICITACION, 7)
    assert data is not None
    return data


@pytest.mark.parametrize(
    ("pred_lote", "ambito", "p50", "serving"),
    [
        # Servir la agregada para un lote vale —la baja es un ratio— solo si se dice.
        pytest.param(None, "expediente", 0.20, "modelo", id="solo_la_agregada"),
        pytest.param(_prediccion(0.33, None), "lote", 0.33, "baseline", id="la_del_lote"),
    ],
)
def test_la_prediccion_del_lote_declara_su_ambito(
    pred_lote: dict[str, Any] | None, ambito: str, p50: float, serving: str
) -> None:
    data = _baja(pred_lote=pred_lote, pred_agregada=_prediccion())

    assert data["prediccion_ambito"] == ambito
    assert (data["lote_id"], data["lote_numero"]) == (7, "2")
    assert (data["p50"], data["serving"]) == (p50, serving)


@pytest.mark.parametrize("modelo", [MODEL_NAME, MODEL_NAME_LOTE])
def test_cada_ambito_lo_juzga_su_modelo(modelo: str) -> None:
    """La cifra única del lote la merece el modelo por lote, no el del expediente."""
    with patch("services.ml.scoring.merece_cifra", side_effect=lambda nombre, _v: nombre == modelo):
        del_lote = _baja(pred_lote=_prediccion(), pred_agregada=_prediccion())
        agregada = _baja(pred_lote=None, pred_agregada=_prediccion())

    assert del_lote.get("p50_fiable", False) is (modelo == MODEL_NAME_LOTE)
    assert agregada.get("p50_fiable", False) is (modelo == MODEL_NAME)


def test_la_baja_real_del_lote_se_divide_entre_el_importe_del_lote() -> None:
    data = _baja(
        pred_agregada=_prediccion(),
        baja={"presupuesto": 40_000.0, "total_adjudicado": 30_000.0},
    )

    # 25 % del lote. Contra el expediente (100 000 €) habría salido un 70 %.
    assert data["baja_real"] == pytest.approx(0.25)
    assert data["importe_adjudicado"] == 30_000.0


def test_un_lote_sin_importe_publicado_no_tiene_baja_real() -> None:
    data = _baja(
        lote={**_LOTE, "importe": None},
        pred_agregada=_prediccion(),
        baja={"presupuesto": None, "total_adjudicado": 30_000.0},
    )

    assert "baja_real" not in data
    assert data["p50"] == 0.20


def test_sin_prediccion_ni_adjudicacion_el_lote_da_404() -> None:
    with patch("services.ml.scoring.PrediccionesRepository", return_value=_FakePredicciones()):
        assert prediccion_baja(_LICITACION, 7) is None

        with pytest.raises(HTTPException) as error:
            asyncio.run(get_prediccion_baja(licitacion_id=_LICITACION, lote_id=7, _ctx={}))
    assert error.value.status_code == 404
    assert error.value.detail == "Sin predicción ni adjudicación registrada para ese lote."


def test_un_lote_ajeno_es_un_error_distinto_de_no_tener_datos() -> None:
    repo = _FakePredicciones(lote=None)
    with patch("services.ml.scoring.PrediccionesRepository", return_value=repo):
        with pytest.raises(LoteDesconocidoError):
            prediccion_baja(_LICITACION, 99)

        with pytest.raises(HTTPException) as error:
            asyncio.run(get_prediccion_baja(licitacion_id=_LICITACION, lote_id=99, _ctx={}))

    assert error.value.status_code == 404
    assert "no pertenece" in error.value.detail


def test_sin_lote_la_prediccion_no_emite_ninguno_de_los_campos_nuevos() -> None:
    """La ruta serializa con ``exclude_unset``: lo que no se puso, no sale."""
    datos = {
        "licitacion_id": "ABIERTA",
        "p10": 0.1,
        "p50": 0.12,
        "p90": 0.2,
        "model_version": None,
        "computed_at": "2026-01-01",
        "serving": "baseline",
    }
    assert set(PrediccionBajaResult(**datos).model_dump(exclude_unset=True)) == set(datos)
