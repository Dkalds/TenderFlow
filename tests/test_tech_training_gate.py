"""Gate de publicación del clasificador multi-tecnología (``ml-entrenar.yml``, ``tecnologias``).

Publicar un modelo entrenado sobre ``licitaciones.tecnologia`` es publicar una copia del
regex ``matches_technology()``, y ``precompute_ml_tecnologias`` pisaría con ella la señal
de pliego que funde ``tech_signal_merge``.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from scheduler.jobs import tech_training_run
from scheduler.jobs.tech_training_run import (
    MOTIVO_SIN_ETIQUETAS,
    _emitir_salida_github,
    artefactos,
    etiquetas_independientes_usadas,
    motivo_rechazo,
    pct_keywords,
    publicable,
    run,
)


def _metrics(**overrides: Any) -> dict[str, Any]:
    return {
        "labels_circulares": False,
        "n_models": 3,
        "n_samples": 5000,
        "label_column": "tecnologia_resuelta",
        "label_source_counts": {"human": 400, "llm": 300, "keywords": 300, "sin_etiqueta": 4000},
        "macro_f1_all_labels": 0.61,
        "n_etiquetas_independientes": 700,
        "umbral_etiquetas_independientes": 50,
        **overrides,
    }


def test_publica_con_etiquetas_independientes_de_sobra() -> None:
    assert publicable(_metrics()) is True
    # Sin el ``.sha256``, ``load()`` con ENV=prod rechaza el artefacto.
    pkl, checksum = artefactos(_metrics())
    assert pkl.endswith("tech_classifier.pkl")
    assert checksum.endswith("tech_classifier.sha256")


@pytest.mark.parametrize(
    ("metrics", "motivo"),
    [
        pytest.param(_metrics(labels_circulares=True), "regex", id="circulares"),
        # Solo reglas es el fallback, no un artefacto que merezca servirse.
        pytest.param(_metrics(n_models=0), "solo quedan reglas", id="sin-tier-ml"),
        # El flag ``labels_circulares`` no basta: hace falta un suelo absoluto.
        pytest.param(
            _metrics(label_source_counts={"human": 33, "llm": 0, "keywords": 1405}),
            "33 filas",
            id="pocas-independientes",
        ),
        pytest.param(
            {
                "skipped": MOTIVO_SIN_ETIQUETAS,
                "n_etiquetas_independientes": 33,
                "umbral_etiquetas_independientes": 50,
            },
            "no se entrenó",
            id="no-se-entreno",
        ),
    ],
)
def test_no_publica(metrics: dict[str, Any], motivo: str) -> None:
    assert publicable(metrics) is False
    assert motivo in motivo_rechazo(metrics)
    assert artefactos(metrics) == []


def test_conteo_por_fuente() -> None:
    """Un conflicto LLM↔keywords no es una etiqueta independiente usada."""
    metrics = {"label_source_counts": {"human": 33, "llm": 0, "keywords": 1405, "conflicto": 42}}
    assert pct_keywords(metrics) == 97.71
    assert etiquetas_independientes_usadas(metrics) == 33


def _etiquetas(n: int) -> dict[str, dict[str, str | None]]:
    """Lo que devuelve la lectura: ``n`` pronunciamientos y una fila sin ninguno."""
    return {
        "SIN-VOTO": {"tecnologia_humana": None, "tecnologia_llm": None},
        **{f"LIC-{i}": {"tecnologia_humana": "SAP", "tecnologia_llm": None} for i in range(n)},
    }


class TestRun:
    @pytest.fixture
    def entrenar(self) -> Iterator[MagicMock]:
        with (
            patch.object(tech_training_run, "umbral_etiquetas_independientes", return_value=50),
            patch("services.ml.tech_classifier.train_from_db") as entrenar,
        ):
            yield entrenar

    def test_no_entrena_por_debajo_del_suelo(self, entrenar, monkeypatch) -> None:
        monkeypatch.setattr(
            tech_training_run, "_cargar_etiquetas_independientes", lambda: _etiquetas(33)
        )

        resultado = run()

        entrenar.assert_not_called()
        assert resultado["skipped"] == MOTIVO_SIN_ETIQUETAS
        assert resultado["n_etiquetas_independientes"] == 33

    def test_entrena_y_registra_los_conflictos(self, entrenar, monkeypatch) -> None:
        externas = _etiquetas(700)
        monkeypatch.setattr(tech_training_run, "_cargar_etiquetas_independientes", lambda: externas)
        counts = {"human": 400, "llm": 300, "keywords": 300, "conflicto": 42}
        entrenar.return_value = _metrics(label_source_counts=counts, label_sources=counts)

        with patch.object(tech_training_run, "log") as mock_log:
            resultado = run()

        entrenar.assert_called_once_with(etiquetas_precargadas=externas)
        assert resultado["n_etiquetas_independientes"] == 700
        assert mock_log.info.call_args.args[0] == "tech_training_metrics"
        campos = mock_log.info.call_args.kwargs
        assert campos["label_source_counts"] == campos["label_sources"] == counts


def test_salida_github_distingue_rechazo_de_fallo(tmp_path, monkeypatch) -> None:
    """En disco los dos casos se parecen: no hay artefacto nuevo que subir."""
    destino = tmp_path / "out.txt"
    monkeypatch.setenv("GITHUB_OUTPUT", str(destino))

    _emitir_salida_github(_metrics(labels_circulares=True))
    rechazo = destino.read_text(encoding="utf-8").splitlines()
    destino.unlink()
    _emitir_salida_github(_metrics())
    exito = destino.read_text(encoding="utf-8").splitlines()

    assert {"publicable=false", "artefactos="} <= set(rechazo)
    assert any(linea.startswith("motivo=") and linea != "motivo=" for linea in rechazo)
    assert {"publicable=true", "motivo="} <= set(exito)
    # Una línea por output: un valor multilínea necesitaría heredoc.
    assert all("=" in linea for linea in exito)
