"""Tests unitarios (sin BD) de services/tech_signal.py.

``merge_doc_signals`` toca BD solo a través de ``TecnologiaPliegoRepository``, que aquí
se dobla entero. Las pruebas contra un repo real viven en ``tests/test_tech_signal_db.py``.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from config.keywords import patron_de_keywords
from db.repositories.tecnologia_pliego import MergeOutcome, TechSignal
from services.tech_signal import (
    _build_merge_result,
    _peso_en_el_resumen,
    merge_doc_signals,
    score_documents,
)

_DICCIONARIO_MINIMO = {"SAP": ["sap", "hana"], "ORACLE": ["oracle"]}
_CLOUD = {"CLOUD_INFRA": ["copia de seguridad", "copias de seguridad", "kubernetes"]}
_ADMIN = {
    "ADMIN_ELECTRONICA": [
        "firma electrónica",
        "factura electrónica",
        "administración electrónica",
        "gestor de expedientes",
    ]
}


def _puntuar(
    *paginas: tuple[str, str | None], diccionario: dict[str, list[str]] = _DICCIONARIO_MINIMO
) -> dict[str, TechSignal]:
    """Puntúa páginas ``(tipo, texto)`` contra un diccionario fijo, no el vigente."""
    patrones = {tec: patron_de_keywords(kws) for tec, kws in diccionario.items()}
    with (
        patch("services.tech_signal._tech_patterns", return_value=patrones),
        patch("services.tech_signal._tech_keywords", return_value=diccionario),
    ):
        return score_documents([{"tipo": tipo, "texto": texto} for tipo, texto in paginas])


class TestScoreDocuments:
    @pytest.mark.parametrize(
        ("paginas", "scores"),
        [
            pytest.param([], {}, id="sin-paginas"),
            pytest.param([("technical", None)], {}, id="pagina-sin-texto"),
            pytest.param(
                [("technical", "Migración a SAP S/4HANA. SAP HANA como base de datos.")],
                {"SAP": 0.5},
                id="pocas-menciones-en-el-tecnico",
            ),
            pytest.param(
                [("technical", "Implantación de SAP HANA y consultoría Oracle Oracle.")],
                {"SAP": 0.3333, "ORACLE": 0.3333},
                id="a-un-fabricante-le-basta-un-termino-firme",
            ),
            pytest.param(
                [("technical", "El personal debe desaparecer del listado.")],
                {},
                id="sap-dentro-de-desaparecer",
            ),
            # Dos términos: cada uno aporta como mucho 3 y la saturación está en 6.
            pytest.param([("technical", "sap hana " * 50)], {"SAP": 1.0}, id="satura-en-uno"),
            pytest.param([("technical", "hana " * 100)], {"SAP": 0.5}, id="repetir-no-satura"),
            # El legal repite plantilla: sin el técnico no hay etiqueta.
            pytest.param([("legal", "Oracle " * 40)], {}, id="solo-legal-no-etiqueta"),
            # 1 (técnico) + 1,5 (legal) = 2,5 menciones ponderadas.
            pytest.param(
                [("technical", "Base de datos Oracle."), ("legal", "Oracle " * 5)],
                {"ORACLE": round(2.5 / 6, 4)},
                id="el-legal-suma-al-tecnico",
            ),
            pytest.param(
                [("technical", "Base de datos Oracle."), ("inesperado", "Oracle " * 5)],
                {"ORACLE": round(2.5 / 6, 4)},
                id="tipo-desconocido-pesa-como-legal",
            ),
            pytest.param([("inesperado", "HANA " * 6)], {}, id="solo-tipo-desconocido"),
            # `sap` está en KEYWORDS_AMBIGUAS y en un pliego no hay CPV que la corrobore.
            pytest.param([("technical", "SAP " * 10)], {}, id="solo-ambiguas"),
        ],
    )
    def test_puntuacion(
        self, paginas: list[tuple[str, str | None]], scores: dict[str, float]
    ) -> None:
        assert {tec: s.score for tec, s in _puntuar(*paginas).items()} == scores

    @pytest.mark.parametrize(
        ("diccionario", "texto", "etiqueta"),
        [
            (_CLOUD, "Copias de seguridad. Copia de seguridad. " * 3, False),
            (_CLOUD, "Copias de seguridad y clúster Kubernetes. " * 2, True),
            # Las ambiguas las dice cualquier pliego: no cuentan como término distinto.
            (
                _ADMIN,
                "Firma electrónica, factura electrónica y administración electrónica. " * 3,
                False,
            ),
            (_ADMIN, "Administración electrónica y gestor de expedientes. " * 2, True),
        ],
        ids=["una-idea", "dos-ideas", "dos-ambiguas-y-una-firme", "dos-firmes"],
    )
    def test_una_categoria_necesita_dos_terminos_firmes(
        self, diccionario: dict[str, list[str]], texto: str, etiqueta: bool
    ) -> None:
        assert bool(_puntuar(("technical", texto), diccionario=diccionario)) is etiqueta

    def test_matched_terms_are_lowercased_deduped_and_sorted(self) -> None:
        result = _puntuar(("technical", "SAP SAP Sap HANA hana"))
        assert result["SAP"].matched_terms == ["hana", "sap"]


class TestBuildMergeResult:
    @pytest.mark.parametrize(
        ("predichas", "filas", "pliego", "resumen", "adoptadas"),
        [
            pytest.param(
                set(), {}, {"META4": 0.8}, ("META4", "META4", 0.8), [], id="solo-en-el-pliego"
            ),
            pytest.param(
                {"SAP"},
                {"SAP": (0.9, 0.5)},
                {"META4": 0.8},
                ("SAP,META4", "SAP", 0.9),
                [],
                id="nunca-borra-lo-predicho",
            ),
            pytest.param(
                {"SAP"},
                {"SAP": (0.6, 0.5)},
                {"META4": 0.9},
                ("META4,SAP", "META4", 0.9),
                [],
                id="ordena-por-score",
            ),
            # Una fila que nunca cruzó su umbral no puede salir como principal.
            pytest.param(
                set(),
                {"SAP": (0.45, 0.5)},
                {"DOCKER": 0.25},
                ("DOCKER", "DOCKER", 0.25),
                [],
                id="lo-no-predicho-no-se-promociona",
            ),
            pytest.param(set(), {}, {}, (None, None, None), [], id="sin-senal"),
            # El CSV puede nombrar una tecnología sin fila de score: se adopta a 0.0, o el
            # trigger de v136 la borraría del resumen.
            pytest.param(
                {"SAP"},
                {},
                {"META4": 0.8},
                ("META4,SAP", "META4", 0.8),
                [("SAP", 0.0)],
                id="huerfana",
            ),
            pytest.param(
                {"SAP"}, {}, {}, ("SAP", "SAP", 0.0), [("SAP", 0.0)], id="huerfana-sin-nada-mejor"
            ),
            pytest.param(
                {"SAP"},
                {"SAP": (0.3, 0.5)},
                {},
                ("SAP", "SAP", 0.3),
                [("SAP", 0.3)],
                id="predicha-bajo-su-umbral",
            ),
        ],
    )
    def test_resumen_y_adopcion(
        self,
        predichas: set[str],
        filas: dict[str, tuple[float, float]],
        pliego: dict[str, float],
        resumen: tuple[str | None, str | None, float | None],
        adoptadas: list[tuple[str, float]],
    ) -> None:
        state = {
            "predicted": predichas,
            "scores": {t: score for t, (score, _) in filas.items()},
            "thresholds": {t: umbral for t, (_, umbral) in filas.items()},
        }

        r = _build_merge_result(state, pliego, threshold_aplicado=0.2)

        assert (r["ml_tecnologias"], r["ml_tech_principal"], r["ml_proba_max"]) == resumen
        assert r["pliego_scores"] == list(pliego.items())
        assert r["adopted_scores"] == adoptadas

    def test_effective_score_is_the_max_and_without_thresholds_nothing_is_adopted(self) -> None:
        """Adoptar sin haber leído los umbrales reescribiría el umbral ML propio."""
        state = {"predicted": {"SAP", "GIS"}, "scores": {"SAP": 0.9, "GIS": 0.7}}
        result = _build_merge_result(state, {"SAP": 0.4}, threshold_aplicado=0.5)
        assert result["pliego_scores"] == [("SAP", 0.9)]
        assert result["adopted_scores"] == []


def _signal_row(**overrides: object) -> dict[str, object]:
    return {
        "licitacion_id": "L1",
        "tecnologia": "META4",
        "method": "keywords",
        "score": 0.8,
        "matched_terms": '["meta4", "recursos humanos"]',
        "evidence_json": None,
        "signal_version": "keywords-abc123",
        "merged_at": None,
        **overrides,
    }


@pytest.mark.parametrize("minimo", [0.5, 0.6])
def test_el_peso_de_una_senal_cambia_el_orden_y_no_la_saca(minimo: float) -> None:
    def _peso(**fila: object) -> float:
        return _peso_en_el_resumen(_signal_row(**fila), minimo)  # type: ignore[arg-type]  # fila de mentira

    palabras = [
        _peso(score=minimo, matched_terms='["a"]'),
        _peso(score=1.0, matched_terms='["a"]'),
        _peso(score=1.0, matched_terms=json.dumps([str(i) for i in range(40)])),
    ]
    ficha = [_peso(method="llm", score=minimo), _peso(method="llm", score=1.0)]

    assert minimo < palabras[0] < palabras[1] < palabras[2] < ficha[0] < ficha[1] <= minimo + 0.2
    assert _peso(method="llm_metadata", score=0.85) == 0.85


class TestMergeDocSignals:
    """Lectura de señales, dedupe de eventos por ``merged_at`` y fail-open."""

    @pytest.fixture
    def repo(self) -> Iterator[MagicMock]:
        """``merge_many_with_lock`` aplica el ``compute`` a un estado vacío."""
        repo = MagicMock()

        def _merge_many(ids: list[str], compute: Callable[..., Any]) -> MergeOutcome:
            estado = {"predicted": set(), "scores": {}}
            return MergeOutcome(results={i: compute(i, estado) for i in ids}, errors={})

        repo.merge_many_with_lock.side_effect = _merge_many
        with patch("services.tech_signal.TecnologiaPliegoRepository", return_value=repo):
            yield repo

    @pytest.fixture
    def append_event(self) -> Iterator[MagicMock]:
        with patch("services.tech_signal.append_event") as append_event:
            yield append_event

    def test_emits_one_event_per_first_time_detection(self, repo, append_event):
        repo.list_signals_for_merge.return_value = [_signal_row()]

        assert merge_doc_signals(licitacion_ids=["L1"]) == {
            "licitaciones_merged": 1,
            "events_emitted": 1,
            "errors": 0,
            "licitaciones_candidatas": 1,
            "licitaciones_reparadas": 0,
        }
        append_event.assert_called_once()
        assert append_event.call_args.args[0] == "licitacion.tecnologia_pliego"
        assert append_event.call_args.args[3]["evidencia"] == ["meta4", "recursos humanos"]
        repo.stamp_merged.assert_called_once()
        assert repo.stamp_merged.call_args.args[0] == [("L1", "META4", "keywords")]

    def test_already_merged_row_does_not_re_emit_event_but_still_merges(self, repo, append_event):
        repo.list_signals_for_merge.return_value = [_signal_row(merged_at="2026-08-01")]

        result = merge_doc_signals(licitacion_ids=["L1"])

        append_event.assert_not_called()
        repo.stamp_merged.assert_not_called()
        assert result["events_emitted"] == 0
        assert result["licitaciones_merged"] == 1
        assert result["licitaciones_reparadas"] == 1

    def test_two_methods_tied_score_both_get_their_own_event(self, repo, append_event):
        repo.list_signals_for_merge.return_value = [
            _signal_row(),
            _signal_row(method="llm", evidence_json="[]"),
        ]

        assert merge_doc_signals(licitacion_ids=["L1"])["events_emitted"] == 2
        assert {c.args[3]["method"] for c in append_event.call_args_list} == {"keywords", "llm"}

    def test_a_broken_licitacion_does_not_abort_the_batch(self, repo, append_event):
        repo.list_signals_for_merge.return_value = [
            _signal_row(licitacion_id="L-BAD"),
            _signal_row(licitacion_id="L-OK"),
        ]
        fusionada = _build_merge_result({"predicted": set(), "scores": {}}, {"META4": 0.8}, 0.5)
        repo.merge_many_with_lock.side_effect = None
        repo.merge_many_with_lock.return_value = MergeOutcome(
            results={"L-OK": fusionada}, errors={"L-BAD": "RuntimeError: boom"}
        )

        result = merge_doc_signals()

        assert result["errors"] == 1
        assert result["licitaciones_merged"] == 1

    def test_the_whole_batch_goes_in_a_single_repository_call(self, repo, append_event):
        ids = [f"L{i}" for i in range(5)]
        repo.list_signals_for_merge.return_value = [_signal_row(licitacion_id=i) for i in ids]

        assert merge_doc_signals()["licitaciones_merged"] == 5
        repo.merge_many_with_lock.assert_called_once()
        assert repo.merge_many_with_lock.call_args.args[0] == ids
        repo.stamp_merged.assert_called_once()
        assert len(repo.stamp_merged.call_args.args[0]) == 5

    def test_append_event_failure_does_not_abort_the_rest_of_the_batch(self, repo, append_event):
        """La que no pudo emitir queda sin estampar y se reintenta en la siguiente corrida."""
        repo.list_signals_for_merge.return_value = [
            _signal_row(licitacion_id="L-BAD"),
            _signal_row(licitacion_id="L-OK"),
        ]
        append_event.side_effect = [RuntimeError("boom"), None]

        result = merge_doc_signals()

        assert result["licitaciones_merged"] == 2
        assert result["errors"] == 0
        assert result["events_emitted"] == 1
        assert repo.stamp_merged.call_args.args[0] == [("L-OK", "META4", "keywords")]

    def test_no_signals_is_a_cheap_noop(self, repo):
        repo.list_signals_for_merge.return_value = []

        assert merge_doc_signals() == {
            "licitaciones_merged": 0,
            "events_emitted": 0,
            "errors": 0,
            "licitaciones_candidatas": 0,
            "licitaciones_reparadas": 0,
        }
        repo.merge_many_with_lock.assert_not_called()
        repo.stamp_merged.assert_not_called()
