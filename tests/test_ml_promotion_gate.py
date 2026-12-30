"""Gate de promoción de los clasificadores y evaluación sobre el golden set.

La decisión la toma el golden set humano, que es fijo: dos modelos medidos cada
uno sobre su propio test split no se comparan entre sí. Y exige aportar algo sobre
el filtro de keywords, que es de donde salen las etiquetas de entrenamiento.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from db.model_registry import get_active, list_versions, register_version
from services.ml.model_artifacts import ModelArtifactMismatch
from services.ml.promotion import (
    MIN_RECALL_NO_KEYWORD,
    _golden_del_activo,
    _motivos_regresion,
    evaluar_gate,
    promote_if_better,
)
from services.ml_eval import (
    MIN_HOLDOUT_EXAMPLES,
    SPLIT_HOLDOUT,
    SPLIT_TUNE,
    GoldenEvalResult,
    GoldenExample,
    asignar_splits,
    evaluate_probas,
    filtrar_split,
    metricas_operativas,
)

_METRICAS_OK: dict[str, object] = {
    "f1": 0.90,
    "pr_auc": 0.92,
    "brier": 0.08,
    "n_test": 400,
    "n_positive_test": 120,
    "metrics_reliable": True,
    "split_strategy": "temporal",
}


def _golden(recall_no_kw: float, n: int = MIN_HOLDOUT_EXAMPLES) -> GoldenEvalResult:
    """``n`` ejemplos sin keyword, mitad positivos, con el recall incremental pedido."""
    positivos = n // 2
    aciertos = round(recall_no_kw * positivos)
    return evaluate_probas(
        [1] * positivos + [0] * positivos,
        [0.9] * aciertos + [0.1] * (n - aciertos),
        keyword_match=[False] * n,
        threshold=0.5,
    )


def test_un_modelo_bueno_pasa_con_el_minimo_de_holdout() -> None:
    golden = _golden(0.60)
    assert golden.n == MIN_HOLDOUT_EXAMPLES
    assert evaluar_gate(_METRICAS_OK, metricas_activas=None, golden=golden) == []


@pytest.mark.parametrize(
    ("cambios", "motivo"),
    [
        # Un modelo que solo replica el regex: servir el regex es más barato.
        pytest.param({"golden": _golden(0.0)}, "recall_no_keyword", id="no_aporta"),
        pytest.param(
            {"golden": _golden(MIN_RECALL_NO_KEYWORD / 2)}, "recall_no_keyword", id="aporta_poco"
        ),
        # Un f1 a cuatro decimales sobre 8 filas de test no es una medición.
        pytest.param(
            {"metricas": {**_METRICAS_OK, "metrics_reliable": False, "n_test": 8}},
            "metricas_no_fiables",
            id="metricas_no_fiables",
        ),
        pytest.param({"golden": None}, "sin_golden_set", id="sin_golden"),
        pytest.param(
            {
                "golden": evaluate_probas(
                    [1, 0], [0.9, 0.1], keyword_match=[True, True], threshold=0.5
                )
            },
            "zona_de_desacuerdo",
            id="golden_sin_desacuerdo",
        ),
        pytest.param(
            {"golden": _golden(0.30), "golden_activo": _golden(0.70)}, "cae", id="cae_vs_activo"
        ),
        # Con 40 ejemplos un acierto de más mueve el recall varios puntos.
        pytest.param(
            {"golden": _golden(0.60, n=40)}, "golden_holdout_insuficiente.*40", id="holdout_corto"
        ),
        pytest.param(
            {"activo_no_evaluable": "el artefacto no se pudo resolver"},
            "^activo_no_evaluable",
            id="activo_no_evaluable",
        ),
        pytest.param(
            {
                "metricas": {**_METRICAS_OK, "f1": 0.70},
                "metricas_activas": {"f1": 0.90, "pr_auc": 0.92, "brier": 0.08},
            },
            "^f1",
            id="regresion_en_test",
        ),
    ],
)
def test_el_gate_bloquea(cambios: dict[str, Any], motivo: str) -> None:
    args = {
        "metricas": _METRICAS_OK,
        "metricas_activas": None,
        "golden": _golden(0.60),
        **cambios,
    }
    motivos = evaluar_gate(args.pop("metricas"), **args)
    assert any(re.search(motivo, m) for m in motivos), motivos


def test_motivos_regresion_trata_brier_cero_como_cero() -> None:
    """``brier=0.0`` es calibración perfecta y no debe caer al default ``1.0``."""
    previas = {"f1": 0.85, "pr_auc": 0.90, "brier": 0.10}
    assert _motivos_regresion({**previas, "brier": 0.0}, previas) == []
    assert any("brier 1.0000" in m for m in _motivos_regresion({**previas, "brier": None}, previas))


# Mitades del golden set


def _splits(n: int) -> dict[str, str | None]:
    ejemplos = [
        GoldenExample(id=f"ej-{i}", titulo=f"t{i}", descripcion="", label=i % 2) for i in range(n)
    ]
    return {e.id: e.split for e in asignar_splits(ejemplos)}


def test_tune_y_holdout_reparten_todo_por_mitades() -> None:
    splits = list(_splits(1000).values())
    n_tune = splits.count(SPLIT_TUNE)
    assert n_tune + splits.count(SPLIT_HOLDOUT) == 1000
    assert 400 <= n_tune <= 600


def test_ampliar_el_golden_no_reasigna_los_existentes() -> None:
    """Si no, cada ampliación invalidaría la comparación con las métricas anteriores."""
    assert _splits(100).items() <= _splits(300).items()


def test_el_split_explicito_del_jsonl_se_respeta() -> None:
    ejemplos = asignar_splits(
        [
            GoldenExample(id="a", titulo="t", descripcion="", label=1, split=SPLIT_TUNE),
            GoldenExample(id="b", titulo="t", descripcion="", label=0, split=SPLIT_HOLDOUT),
        ]
    )
    assert [e.id for e in filtrar_split(ejemplos, SPLIT_TUNE)] == ["a"]
    assert [e.id for e in filtrar_split(ejemplos, SPLIT_HOLDOUT)] == ["b"]


# Métricas operativas


def test_precision_at_k_mira_la_cabeza_de_la_cola() -> None:
    proba = [0.9 - i * 0.01 for i in range(20)]
    out = metricas_operativas([1] * 5 + [0] * 15, proba, ks=(5, 10))
    assert out["precision_at_5"] == 1.0
    assert out["precision_at_10"] == 0.5


def test_recall_a_precision_fija() -> None:
    proba = [0.9, 0.8, 0.7, 0.2, 0.1, 0.05]
    out = metricas_operativas([1, 1, 1, 0, 0, 0], proba, precisiones_objetivo=(0.9,))
    assert out["recall_at_precision_90"] == 1.0


def test_el_coste_esperado_usa_la_asimetria_configurada() -> None:
    """Con FN mucho más caro que FP, el umbral de coste mínimo baja."""
    y, proba = [1, 1, 0, 0], [0.6, 0.4, 0.35, 0.1]
    caro_fn = metricas_operativas(y, proba, cost_fp=1.0, cost_fn=10.0)
    caro_fp = metricas_operativas(y, proba, cost_fp=10.0, cost_fn=1.0)
    assert caro_fn["coste_esperado_min_threshold"] <= caro_fp["coste_esperado_min_threshold"]


def test_metricas_operativas_de_un_conjunto_vacio() -> None:
    assert metricas_operativas([], []) == {}


# promote_if_better: publica y registra, nunca activa. El workflow sube el artefacto
# DESPUÉS del paso que entrena; lo activa `ml_predicciones.activar_predictivo` tras
# cotejar la Release. Por eso el registro lleva el nombre que viaja a la Release.

_CONTENIDO = b"artefacto-entrenado"
_SHA = hashlib.sha256(_CONTENIDO).hexdigest()


class _ClfFalso:
    """Mínimo que `promote_if_better` le pide a un clasificador: `save`."""

    def save(self, path: str | Path) -> Path:
        destino = Path(path)
        destino.parent.mkdir(parents=True, exist_ok=True)
        destino.write_bytes(_CONTENIDO)
        return destino


def _promote(tmp_path: Path):
    return promote_if_better(
        _ClfFalso(),
        _METRICAS_OK,
        models_dir=tmp_path / "versiones",
        publicar_como=tmp_path / "publicado" / "sap_classifier.pkl",
    )


_ACTIVA = {
    "id": 7,
    "name": "sap_classifier",
    "version": 1,
    "path": "/runner/efimero/sap_classifier-aaaaaaaaaaaa.pkl",
    "sha256": "a" * 64,
    "metrics": {},
}


def _promocionar(
    tmp_path: Path,
    *,
    motivos: list[str] | None = None,
    activa: dict[str, Any] | None = None,
    siguiente: int = 1,
    registrada: int | None = None,
    golden_activo: tuple[Any, str | None] = (None, None),
) -> SimpleNamespace:
    """Corre `promote_if_better` con el registro mockeado.

    ``motivos`` sustituye al veredicto del gate; sin él corre el de verdad, con un
    golden bueno. ``registrada`` es la versión que asigna el INSERT, si no es la
    ``siguiente`` que se consultó antes.
    """
    gate = {"wraps": evaluar_gate} if motivos is None else {"return_value": motivos}
    with (
        patch("db.model_registry.get_active", return_value=activa),
        patch("db.model_registry.next_version", return_value=siguiente),
        patch(
            "db.model_registry.register_version", return_value=registrada or siguiente
        ) as register,
        patch("services.ml.promotion.evaluar_gate", **gate),
        patch("services.ml.promotion.evaluar_en_golden", return_value=_golden(0.60)),
        patch("services.ml.promotion._golden_del_activo", return_value=golden_activo) as medir,
    ):
        resultado = _promote(tmp_path)
    return SimpleNamespace(
        resultado=resultado,
        registrado=register.call_args.kwargs,
        publicado=tmp_path / "publicado" / f"sap_classifier-{_SHA[:12]}.pkl",
        medir_activo=medir,
    )


def test_el_candidato_que_pasa_se_publica_y_registra_sin_activar(tmp_path) -> None:
    """El de nombre fijo es lo que se sirve sin versión activa: no se toca."""
    fijo = tmp_path / "publicado" / "sap_classifier.pkl"
    fijo.parent.mkdir(parents=True)
    fijo.write_bytes(b"modelo-de-mayo")

    corrida = _promocionar(tmp_path, motivos=[])

    assert corrida.publicado.read_bytes() == _CONTENIDO
    assert corrida.publicado.with_suffix(".sha256").read_text(encoding="utf-8").strip() == _SHA
    assert corrida.registrado["path"] == str(corrida.publicado)
    assert corrida.registrado["sha256"] == _SHA
    assert corrida.registrado["activate"] is False
    assert corrida.resultado.pendiente_de_activar is True
    assert corrida.resultado.artefacto == str(corrida.publicado)
    volcado = corrida.resultado.as_dict()
    assert volcado["artefacto"] == str(corrida.publicado)
    assert volcado["pendiente_de_activar"] is True
    assert "activada" not in volcado

    assert fijo.read_bytes() == b"modelo-de-mayo"
    assert not fijo.with_suffix(".sha256").exists()


def test_un_rechazo_no_publica_y_registra_el_versionado(tmp_path) -> None:
    corrida = _promocionar(tmp_path, motivos=["recall_no_keyword"])

    assert not corrida.publicado.exists()
    assert corrida.registrado["path"].endswith("sap_classifier_v1.pkl")
    assert corrida.registrado["activate"] is False
    assert corrida.resultado.pendiente_de_activar is False
    assert not {"pendiente_de_activar", "artefacto"} & set(corrida.resultado.as_dict())


# Tras un rollback la activa queda por detrás del máximo: `activa + 1` ya existiría.
@pytest.mark.parametrize(
    "activa", [None, _ACTIVA], ids=["ninguna_activa", "activa_no_es_la_ultima"]
)
def test_el_versionado_lleva_la_version_siguiente_al_maximo_registrado(tmp_path, activa) -> None:
    corrida = _promocionar(tmp_path, motivos=["recall_no_keyword"], activa=activa, siguiente=3)

    assert [p.name for p in (tmp_path / "versiones").iterdir()] == ["sap_classifier_v3.pkl"]
    assert corrida.registrado["path"].endswith("sap_classifier_v3.pkl")
    assert corrida.resultado.version == 3


def test_el_resultado_lleva_la_version_que_asigno_el_registro(tmp_path) -> None:
    """Si otro proceso registra entre la consulta y el INSERT, manda el INSERT."""
    assert _promocionar(tmp_path, motivos=[], siguiente=2, registrada=3).resultado.version == 3


def test_con_una_version_inactiva_registrada_el_candidato_es_la_v2(tmp_db, tmp_path) -> None:
    """Contra el registro de verdad: fichero, resultado y fila tienen que decir 2."""
    register_version(name="sap_classifier", path="data/models/sap_classifier_v1.pkl", sha256="a")
    with (
        patch("services.ml.promotion.evaluar_gate", return_value=[]),
        patch("services.ml.promotion.evaluar_en_golden", return_value=None),
    ):
        resultado = _promote(tmp_path)

    assert resultado.version == 2
    assert [p.name for p in (tmp_path / "versiones").iterdir()] == ["sap_classifier_v2.pkl"]
    assert get_active("sap_classifier") is None
    v2 = next(f for f in list_versions("sap_classifier") if int(f["version"]) == 2)
    assert not v2["is_active"]


# Comparar contra el activo de verdad: su `path` es el del runner que lo entrenó, así
# que el artefacto se resuelve por el registro; si no se puede medir, se rechaza.

_RESOLVER = "services.ml.model_artifacts.resolve_active_artifact"


def test_el_artefacto_activo_se_resuelve_por_el_registro_y_no_por_su_path() -> None:
    golden = _golden(0.70)
    with (
        patch(_RESOLVER, return_value="data/models/activo.pkl") as resolver,
        patch("services.ml.sap_classifier.SAPClassifier.load", return_value=MagicMock()) as cargar,
        patch("services.ml.promotion.evaluar_en_golden", return_value=golden),
    ):
        assert _golden_del_activo("sap_classifier") == (golden, None)

    resolver.assert_called_once_with("sap_classifier")
    cargar.assert_called_once_with("data/models/activo.pkl")


@pytest.mark.parametrize(
    ("resolucion", "motivo"),
    [
        ({"return_value": None}, ""),
        ({"side_effect": ModelArtifactMismatch("sha256")}, "ModelArtifactMismatch"),
    ],
    ids=["irresoluble", "sha256_no_cuadra"],
)
def test_un_activo_que_no_se_puede_medir_se_declara(resolucion, motivo) -> None:
    with patch(_RESOLVER, **resolucion):
        medido, declarado = _golden_del_activo("sap_classifier")
    assert medido is None
    assert declarado is not None
    assert motivo in declarado


def test_con_activa_no_evaluable_el_candidato_no_pasa_aunque_su_golden_sea_bueno(tmp_path) -> None:
    corrida = _promocionar(
        tmp_path, activa=_ACTIVA, siguiente=2, golden_activo=(None, "no se pudo resolver")
    )
    assert corrida.resultado.pendiente_de_activar is False
    assert any(m.startswith("activo_no_evaluable") for m in corrida.resultado.motivos_rechazo)
    assert not (tmp_path / "publicado").exists()


def test_sin_version_activa_no_se_intenta_resolver_ningun_activo(tmp_path) -> None:
    corrida = _promocionar(tmp_path)
    corrida.medir_activo.assert_not_called()
    assert corrida.resultado.pendiente_de_activar is True
