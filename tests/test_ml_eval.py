"""Evaluación contra el golden set (``services/ml_eval.py``) y elección de su umbral."""

from __future__ import annotations

import random

import pytest
from sklearn.metrics import fbeta_score

from services.ml_eval import (
    SPLIT_HOLDOUT,
    SPLIT_TUNE,
    UMBRAL_CLAMP,
    UMBRAL_PASO,
    GoldenExample,
    elegir_umbral,
    evaluate_classifier,
    evaluate_probas,
    load_golden_set,
    tune_threshold_on_golden,
    umbral_bootstrap,
)


class TestLoadGoldenSet:
    def test_loads_seed_fixture(self) -> None:
        examples = load_golden_set()
        assert len(examples) >= 20
        assert all(ex.label in (0, 1) for ex in examples)
        # Casos SAP que las keywords no detectan: es donde el ML aporta.
        assert [ex for ex in examples if ex.keyword_match is False and ex.label == 1]

    def test_missing_file_returns_empty(self, tmp_path) -> None:
        assert load_golden_set(tmp_path / "no_existe.jsonl") == []

    def test_ignores_comments_and_blanks(self, tmp_path) -> None:
        f = tmp_path / "g.jsonl"
        f.write_text(
            '# comentario\n\n{"id": "a", "titulo": "SAP", "descripcion": "x", "label": 1}\n',
            encoding="utf-8",
        )
        assert [ex.id for ex in load_golden_set(f)] == ["a"]

    def test_invalid_json_raises(self, tmp_path) -> None:
        f = tmp_path / "bad.jsonl"
        f.write_text("{no es json}\n", encoding="utf-8")
        with pytest.raises(ValueError, match="línea 1"):
            load_golden_set(f)


class TestEvaluateProbas:
    def test_perfect_predictions(self) -> None:
        result = evaluate_probas([1, 1, 0, 0], [0.9, 0.8, 0.1, 0.2], threshold=0.5)
        assert (result.precision, result.recall, result.f1) == (1.0, 1.0, 1.0)
        assert (result.n_positive, result.n_negative) == (2, 2)

    def test_empty_input(self) -> None:
        result = evaluate_probas([], [], threshold=0.5)
        assert result.n == 0
        assert result.recall == 0.0

    @pytest.mark.parametrize(
        ("y_true", "y_proba", "keyword_match", "positivos", "detectados"),
        [
            ([1, 1, 0], [0.8, 0.2, 0.1], [False, False, False], 2, 1),
            ([1, 1], [0.9, 0.9], [True, False], 1, 1),
        ],
        ids=["uno_detectado_y_otro_perdido", "el_que_lleva_keyword_no_cuenta"],
    )
    def test_recall_no_keyword_isolates_disagreement_zone(
        self, y_true, y_proba, keyword_match, positivos, detectados
    ) -> None:
        result = evaluate_probas(y_true, y_proba, keyword_match=keyword_match, threshold=0.5)
        assert result.n_no_keyword_positive == positivos
        assert result.n_no_keyword_caught == detectados
        assert result.recall_no_keyword == detectados / positivos


class _StubClassifier:
    """Clasificador fake: SAP si el texto contiene 'sap' o 'abap'."""

    _threshold = 0.5

    def predict(
        self, text: str, *, cpv: str | None = None, importe: float | None = None
    ) -> tuple[bool, float]:
        proba = 0.9 if "sap" in text.lower() or "abap" in text.lower() else 0.1
        return proba >= self._threshold, proba


class TestEvaluateClassifier:
    def test_stub_against_provided_examples(self) -> None:
        examples = [
            GoldenExample("a", "Soporte SAP ECC", "", 1, keyword_match=True),
            GoldenExample("b", "Desarrollo ABAP del ERP", "", 1, keyword_match=False),
            GoldenExample("c", "Suministro de mobiliario", "", 0, keyword_match=False),
        ]
        # ``split=None`` evalúa el conjunto entero; por defecto, solo el holdout.
        result = evaluate_classifier(_StubClassifier(), examples, split=None)
        assert result.n == 3
        assert result.n_no_keyword_positive == 1
        assert result.recall_no_keyword == 1.0

    def test_uses_classifier_threshold_when_none(self) -> None:
        examples = [GoldenExample("a", "SAP", "", 1, keyword_match=True)]
        result = evaluate_classifier(_StubClassifier(), examples, threshold=None)
        assert result.threshold == 0.5


def _ejemplos(n: int, titulo: str, label: int, split: str = SPLIT_TUNE) -> list[GoldenExample]:
    """El ``split`` va explícito: sin él, el reparto por hash dejaría fuera la mitad."""
    return [GoldenExample(f"{titulo}{i}", titulo, "", label, split=split) for i in range(n)]


class TestTuneThresholdOnGolden:
    # Separables por el stub.
    _EXAMPLES = (
        _ejemplos(4, "Soporte SAP", 1)
        + _ejemplos(2, "Desarrollo ABAP", 1)
        + _ejemplos(6, "Mobiliario oficina", 0)
    )

    def test_returns_threshold_in_clamp_range(self) -> None:
        out = tune_threshold_on_golden(_StubClassifier(), self._EXAMPLES, cost_fp=1.0, cost_fn=3.0)
        assert out is not None
        assert 0.30 <= out["threshold"] <= 0.95
        assert out["recall"] == 1.0
        assert out["beta"] > 1.0  # cost_fn > cost_fp favorece recall

    @pytest.mark.parametrize("n", [1, 12], ids=["pocos_ejemplos", "una_sola_clase"])
    def test_none_when_not_tunable(self, n: int) -> None:
        examples = _ejemplos(n, "SAP", 1)
        assert tune_threshold_on_golden(_StubClassifier(), examples, min_examples=10) is None

    def test_no_usa_el_holdout_para_elegir_el_umbral(self) -> None:
        """Si influyera, la métrica que luego se reporta sobre él estaría inflada."""
        tune = _ejemplos(6, "Soporte SAP", 0) + _ejemplos(6, "Soporte SAP", 1)
        holdout = _ejemplos(40, "Mobiliario oficina", 1, SPLIT_HOLDOUT)
        solo_tune, con_holdout = (
            tune_threshold_on_golden(_StubClassifier(), ejemplos, cost_fp=1.0, cost_fn=3.0)
            for ejemplos in (tune, tune + holdout)
        )
        assert solo_tune is not None and con_holdout is not None
        assert solo_tune["threshold"] == con_holdout["threshold"]
        assert solo_tune["n_tune"] == con_holdout["n_tune"] == 12

    def test_invalid_costs_raise(self) -> None:
        with pytest.raises(ValueError):
            tune_threshold_on_golden(_StubClassifier(), self._EXAMPLES, cost_fp=0.0)


def _referencia_sklearn(y: list[int], p: list[float], beta: float) -> tuple[float, float]:
    """El barrido con un ``fbeta_score`` por punto de la rejilla."""
    lo, hi = UMBRAL_CLAMP
    rejilla = [lo + k * UMBRAL_PASO for k in range(round((hi - lo) / UMBRAL_PASO) + 1)]
    fbetas = [
        float(fbeta_score(y, [int(v >= t) for v in p], beta=beta, zero_division=0)) for t in rejilla
    ]
    mejor = max(fbetas)
    return rejilla[fbetas.index(mejor)], mejor


@pytest.mark.parametrize("semilla", [1, 2, 3, 4, 5])
@pytest.mark.parametrize("beta", [1.0, 3.0**0.5])
def test_elige_lo_mismo_que_el_barrido_de_sklearn(semilla: int, beta: float) -> None:
    rng = random.Random(semilla)
    y = [rng.randint(0, 1) for _ in range(60)]
    # Lejos de los puntos de la rejilla: que no dependa del redondeo de np.arange.
    p = [round(min(1.0, max(0.0, 0.35 * v + rng.random() * 0.65)), 3) + 0.0005 for v in y]

    assert elegir_umbral(y, p, beta=beta) == pytest.approx(_referencia_sklearn(y, p, beta))


def test_sin_aciertos_el_fbeta_es_cero() -> None:
    """``zero_division=0``: ningún positivo predicho no es un error."""
    assert elegir_umbral([1, 0], [0.0, 0.0], beta=1.0) == (UMBRAL_CLAMP[0], 0.0)


class TestUmbralBootstrap:
    def test_una_sola_clase_no_tiene_umbral(self) -> None:
        assert umbral_bootstrap([1, 1, 1], [0.2, 0.5, 0.9], beta=1.0) is None

    def test_longitudes_distintas_es_un_error(self) -> None:
        with pytest.raises(ValueError, match="no miden lo mismo"):
            umbral_bootstrap([1, 0], [0.5], beta=1.0)

    def test_es_reproducible_con_la_misma_semilla(self) -> None:
        rng = random.Random(7)
        y = [rng.randint(0, 1) for _ in range(40)]
        p = [rng.random() for _ in y]
        a = umbral_bootstrap(y, p, beta=1.5, n_bootstrap=100, semilla=11)
        assert a == umbral_bootstrap(y, p, beta=1.5, n_bootstrap=100, semilla=11)

    def test_mas_ejemplos_estrechan_el_intervalo(self) -> None:
        """Es la propiedad por la que se amplía el golden."""

        def ancho(n: int) -> float:
            rng = random.Random(3)
            y = [rng.randint(0, 1) for _ in range(n)]
            p = [min(1.0, max(0.0, rng.gauss(0.65 if v else 0.40, 0.18))) for v in y]
            resultado = umbral_bootstrap(y, p, beta=1.5, n_bootstrap=300)
            assert resultado is not None
            return resultado.ancho_p5_p95

        assert ancho(400) < ancho(27)

    def test_el_dict_lleva_el_ancho(self) -> None:
        r = umbral_bootstrap([0, 1, 0, 1], [0.1, 0.9, 0.2, 0.8], beta=1.0, n_bootstrap=50)
        assert r is not None
        d = r.as_dict()
        assert d["ancho_p5_p95"] == pytest.approx(float(d["p95"]) - float(d["p5"]), abs=1e-3)
        assert int(d["remuestreos_validos"]) <= 50
