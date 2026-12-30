"""Evaluación del modelo de nivel 1, «¿es TI?»: PR-AUC, bandas y gate, sin BD ni modelos."""

from __future__ import annotations

import random

import pytest
from sklearn.metrics import average_precision_score

from services.ml.nivel1_eval import (
    BASELINE_CPV,
    BASELINE_KEYWORDS,
    MIN_HOLDOUT,
    Bandas,
    CasoEval,
    InformeNivel1,
    ap_con_intervalo,
    average_precision,
    diferencia_pareada,
    elegir_bandas,
    evaluar_nivel1,
    metricas_bandas,
    scores_baseline,
)

N_BOOT = 200


@pytest.mark.parametrize("semilla", [0, 1, 2, 3])
def test_el_ap_coincide_con_sklearn_tambien_con_empates(semilla: int) -> None:
    rng = random.Random(semilla)
    y = [True] + [rng.random() < 0.3 for _ in range(119)]
    # Redondeo a una cifra: con muchos empates suelen divergir dos implementaciones.
    scores = [round(rng.random(), 1) for _ in range(120)]
    esperado = average_precision_score([int(v) for v in y], scores)
    assert average_precision(y, scores) == pytest.approx(esperado)


def test_bordes_del_ap() -> None:
    # Un puntuador constante da la prevalencia: hace comparables los baselines 0/1.
    assert average_precision([True, False, False, True, False], [1.0] * 5) == pytest.approx(0.4)
    assert average_precision([False, False], [0.1, 0.9]) is None
    with pytest.raises(ValueError):
        average_precision([True], [0.1, 0.2])


def test_un_peso_entero_es_repetir_el_ejemplo() -> None:
    """La muestra reforzada, ponderada, da lo mismo que la población entera."""
    rng = random.Random(3)
    y = [rng.random() < 0.4 for _ in range(60)]
    scores = [round(0.5 * v + 0.6 * rng.random(), 1) for v in y]
    pesos = [rng.randint(1, 5) for _ in y]
    y_todos = [v for v, w in zip(y, pesos, strict=True) for _ in range(w)]
    scores_todos = [s for s, w in zip(scores, pesos, strict=True) for _ in range(w)]
    ponderado = average_precision(y, scores, pesos)
    assert ponderado == pytest.approx(average_precision(y_todos, scores_todos))
    assert ponderado != pytest.approx(average_precision(y, scores))

    bandas = elegir_bandas(y, scores, pesos=pesos)
    assert bandas == elegir_bandas(y_todos, scores_todos)
    ponderadas = metricas_bandas(y, scores, bandas, pesos=pesos)
    repetidas = metricas_bandas(y_todos, scores_todos, bandas)
    assert ponderadas.precision_ti == pytest.approx(repetidas.precision_ti)
    assert ponderadas.recall_perdido_no_ti == pytest.approx(repetidas.recall_perdido_no_ti)


def test_el_intervalo_contiene_el_valor_y_es_reproducible() -> None:
    rng = random.Random(7)
    y = [True] + [rng.random() < 0.4 for _ in range(79)]
    scores = [0.7 * v + 0.3 * rng.random() for v in y]
    a = ap_con_intervalo(y, scores, n_bootstrap=N_BOOT, semilla=1)
    assert a is not None
    assert a == ap_con_intervalo(y, scores, n_bootstrap=N_BOOT, semilla=1)
    assert a.bajo <= a.valor <= a.alto


def test_la_diferencia_de_un_puntuador_consigo_mismo_es_cero() -> None:
    y = [True, False, True, False, False, True]
    s = [0.9, 0.2, 0.6, 0.4, 0.1, 0.8]
    dif = diferencia_pareada(y, s, s, n_bootstrap=N_BOOT)
    assert dif is not None
    assert (dif.valor, dif.bajo, dif.alto) == (0.0, 0.0, 0.0)


# ── Bandas ───────────────────────────────────────────────────────────────────


def test_las_bandas_cumplen_precision_y_recall() -> None:
    y = [True] * 20 + [False] * 20 + [True, False] * 5
    scores = [0.9] * 20 + [0.1] * 20 + [0.5] * 10
    bandas = elegir_bandas(y, scores)
    # Con 0,5 la precisión cae a 25/30: la banda TI empieza en 0,9.
    assert bandas.umbral_ti == 0.9
    # Por debajo de 0,5 quedaría fuera el 20 % de los positivos (5/25).
    assert bandas.umbral_no_ti == 0.5
    assert [bandas.banda(p) for p in (0.95, 0.5, 0.1)] == ["ti", "dudoso", "no_ti"]


def test_si_los_umbrales_se_cruzan_no_hay_banda_dudosa() -> None:
    scores = [0.8] * 30 + [0.2] * 30
    bandas = elegir_bandas([True] * 30 + [False] * 30, scores)
    assert bandas.umbral_no_ti <= bandas.umbral_ti  # type: ignore[operator]  # no es None aquí
    assert {bandas.banda(p) for p in scores} == {"ti", "no_ti"}


def test_sin_precision_suficiente_no_hay_banda_ti() -> None:
    bandas = elegir_bandas([True, False] * 20, [0.5] * 40)
    assert bandas.umbral_ti is None
    assert bandas.banda(0.99) == "dudoso"


def test_sin_positivos_no_hay_bandas_que_elegir() -> None:
    with pytest.raises(ValueError, match="sin positivos"):
        elegir_bandas([False, False], [0.1, 0.2])


def test_metricas_de_las_bandas() -> None:
    m = metricas_bandas(
        [True, True, False, True, False],
        [0.9, 0.85, 0.82, 0.1, 0.5],
        Bandas(umbral_no_ti=0.3, umbral_ti=0.8),
    )
    assert m.frac_ti == pytest.approx(3 / 5)
    assert m.precision_ti == pytest.approx(2 / 3)
    assert m.recall_perdido_no_ti == pytest.approx(1 / 3)
    assert m.frac_dudoso == pytest.approx(1 / 5)


# ── Gate ─────────────────────────────────────────────────────────────────────

_BANDAS = Bandas(umbral_no_ti=0.5, umbral_ti=0.9)


def _holdout(n_por_tipo: int = 15) -> list[CasoEval]:
    return (
        [CasoEval(True, True, True)] * n_por_tipo
        # TI sin keyword: lo que las reglas no ven.
        + [CasoEval(True, False, True)] * n_por_tipo
        # Falso positivo de las reglas («SAP» de atención primaria).
        + [CasoEval(False, True, False)] * n_por_tipo
        # No TI con CPV 72 (revistas, actos).
        + [CasoEval(False, False, True)] * n_por_tipo
    )


def _perfecto(casos: list[CasoEval]) -> list[float]:
    return [0.97 if c.es_ti else 0.03 for c in casos]


def _imita_keywords(casos: list[CasoEval]) -> list[float]:
    return [0.9 if c.tiene_keyword else 0.1 for c in casos]


def _evaluar(
    casos: list[CasoEval], bandas: Bandas = _BANDAS, **scores: list[float]
) -> InformeNivel1:
    """El informe de los candidatos de ``scores``; sin ninguno, ``A`` separa del todo."""
    scores = scores or {"A": _perfecto(casos)}
    return evaluar_nivel1(casos, scores, dict.fromkeys(scores, bandas), n_bootstrap=N_BOOT)


def test_los_baselines_valen_lo_que_dicen() -> None:
    casos = _holdout()
    assert scores_baseline(casos, BASELINE_KEYWORDS)[:2] == [1.0, 1.0]
    assert scores_baseline(casos, BASELINE_CPV)[-1] == 1.0
    with pytest.raises(ValueError):
        scores_baseline(casos, "otro")


def test_un_candidato_que_separa_es_apto() -> None:
    informe = _evaluar(_holdout())
    assert informe.apto, informe.motivos
    assert informe.ganador == "A"
    assert informe.ap["A"].valor == pytest.approx(1.0)
    assert informe.sobre_baselines["A"][BASELINE_KEYWORDS].bajo > 0
    sub = informe.subpoblacion["A"]
    assert (sub.n, sub.positivos) == (30, 15)
    assert informe.bandas_holdout["A"].precision_ti == pytest.approx(1.0)
    assert informe.as_dict()["ganador"] == "A"


def test_imitar_a_las_keywords_no_basta() -> None:
    casos = _holdout()
    informe = _evaluar(casos, A=_imita_keywords(casos))
    assert not informe.apto
    assert any("no bate a solo_keywords" in m for m in informe.motivos)


def test_un_holdout_pequeno_no_decide() -> None:
    casos = _holdout(n_por_tipo=5)
    assert len(casos) < MIN_HOLDOUT
    informe = _evaluar(casos)
    assert not informe.apto
    assert any("holdout de 20" in m for m in informe.motivos)


def test_sin_soporte_en_la_subpoblacion_no_se_promociona() -> None:
    # Sin «TI sin keyword»: justo donde el modelo tendría que aportar.
    informe = _evaluar(
        [CasoEval(True, True, True)] * 40
        + [CasoEval(False, True, False)] * 20
        + [CasoEval(False, False, False)] * 20
    )
    assert any("cpv_48_72_sin_keyword sin soporte" in m for m in informe.motivos)


def test_sin_banda_ti_no_se_promociona() -> None:
    informe = _evaluar(_holdout(), Bandas(umbral_no_ti=0.2, umbral_ti=None))
    assert any("ningún umbral llega a precisión" in m for m in informe.motivos)


def test_en_un_empate_gana_el_mas_simple() -> None:
    casos = _holdout()
    informe = _evaluar(casos, **{"A": _perfecto(casos), "A+B": _perfecto(casos)})
    assert informe.ganador == "A"


def test_si_el_complejo_gana_de_verdad_gana_el_complejo() -> None:
    casos = _holdout()
    informe = _evaluar(casos, **{"A": _imita_keywords(casos), "A+B": _perfecto(casos)})
    assert informe.ganador == "A+B"
    assert informe.apto, informe.motivos


def test_los_no_entrenados_viajan_al_informe() -> None:
    casos = _holdout()
    sin_evaluar = {"B": "sentence-transformers no está instalado"}
    informe = evaluar_nivel1(
        casos,
        {"A": _perfecto(casos)},
        {"A": _BANDAS},
        sin_evaluar=sin_evaluar,
        n_bootstrap=N_BOOT,
    )
    assert informe.as_dict()["sin_evaluar"] == sin_evaluar


def test_scores_que_no_casan_con_el_holdout_son_un_error() -> None:
    with pytest.raises(ValueError):
        _evaluar(_holdout(), A=[0.5])
