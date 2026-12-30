"""La población del clasificador contra Postgres: qué filas entran al dataset, qué
scores heredados se borran y qué cuenta la medición."""

from __future__ import annotations

from typing import Any

import pytest

from db.repositories.feedback import FUENTE_LEGADO, FUENTE_REVISION_TI
from db.repositories.licitaciones import LicitacionRepository
from db.repositories.ml_dataset import (
    distribucion_ml_proba,
    filas_entrenamiento_sap,
    filas_entrenamiento_tecnologia,
    filas_pendientes_ml_proba,
    guardar_ml_proba,
    limpiar_ml_proba_fuera_de_poblacion,
)
from db.repositories.tecnologia_pliego import (
    ES_TI_SENTINEL,
    TechSignal,
    TecnologiaPliegoRepository,
)
from tests.ml_comun import sembrar_licitacion


@pytest.fixture
def sembrar(db):
    """Inserta una licitación con su universo y, si los trae, tecnología y score."""

    def _sembrar(id_externo: str, universo: str | None = "pscp_observed", **campos: Any) -> None:
        with db.connect() as c:
            sembrar_licitacion(c, id_externo, analysis_universe=universo, **campos)

    return _sembrar


@pytest.fixture
def feedback(db):
    def _feedback(
        expediente: str,
        source: str,
        tecnologia: str | None = None,
        secundarias: str | None = None,
        created_at: str = "2026-09-01T10:00:00+00:00",
    ) -> None:
        with db.connect() as c:
            c.execute(
                "INSERT INTO ml_feedback "
                "(expediente, relevante, tecnologia, tecnologias_secundarias, source, created_at) "
                "VALUES (%s, 1, %s, %s, %s, %s)",
                (expediente, tecnologia, secundarias, source, created_at),
            )

    return _feedback


def _ids(filas: list[dict[str, Any]]) -> set[str]:
    return {str(f["id_externo"]) for f in filas}


def test_el_dataset_excluye_pscp_e_incluye_las_fuentes_filtradas(sembrar) -> None:
    sembrar("PLACSP-1", "technology_observed")
    sembrar("SEED-1", None)  # negativos de seed_negatives
    sembrar("GAL-1", "galicia_rss_recent_technology_observed")
    # Ni con `tecnologia`: si entrara por ella, la fuente decidiría la clase.
    sembrar("PSCP-1", tecnologia="SAP")

    assert _ids(filas_entrenamiento_sap()) == {"PLACSP-1", "SEED-1", "GAL-1"}
    assert _ids(filas_entrenamiento_tecnologia()) == {"PLACSP-1", "SEED-1", "GAL-1"}


def test_una_fila_humana_solo_mete_la_licitacion_si_se_pronuncia(sembrar, feedback) -> None:
    """Mismo criterio que ``etiqueta_humana``: ``revision_ti`` se pronuncia siempre
    (sin tecnología, «ninguna familia»); una ``human`` heredada, solo si nombra
    alguna. Lo admitido es justo lo que el lector etiqueta: si no, la fila de fuera
    de la población caería a la etiqueta de keywords."""
    for expediente in ("LEGADO-SIN-TEC", "LEGADO-CON-TEC", "LEGADO-SECUNDARIA", "REVISION-SIN-TEC"):
        sembrar(expediente)
    sembrar("SIN-ETIQUETA", tecnologia="SAP")
    feedback("LEGADO-SIN-TEC", FUENTE_LEGADO)
    feedback("LEGADO-CON-TEC", FUENTE_LEGADO, "ORACLE")
    feedback("LEGADO-SECUNDARIA", FUENTE_LEGADO, secundarias='["SAP"]')
    feedback("REVISION-SIN-TEC", FUENTE_REVISION_TI)

    # El multi-tecnología las necesita; el binario se queda con su población.
    assert _ids(filas_entrenamiento_tecnologia()) == {
        "LEGADO-CON-TEC",
        "LEGADO-SECUNDARIA",
        "REVISION-SIN-TEC",
    }
    assert _ids(filas_entrenamiento_sap()) == set()
    etiquetas = LicitacionRepository().etiquetas_tecnologia_no_circulares()
    assert {
        expediente: valores["tecnologia_humana"]
        for expediente, valores in etiquetas.items()
        if valores.get("tecnologia_humana") is not None
    } == {"LEGADO-CON-TEC": "ORACLE", "LEGADO-SECUNDARIA": "SAP", "REVISION-SIN-TEC": ""}


def test_manda_la_fila_humana_mas_reciente(sembrar, feedback) -> None:
    """Si la última no se pronuncia, una anterior que sí lo hacía no cuenta."""
    sembrar("PSCP-CORREGIDA")
    feedback("PSCP-CORREGIDA", FUENTE_LEGADO, "SAP", created_at="2026-05-01T10:00:00+00:00")
    feedback("PSCP-CORREGIDA", FUENTE_LEGADO, created_at="2026-06-01T10:00:00+00:00")

    assert _ids(filas_entrenamiento_tecnologia()) == set()


_SAP = {"SAP": TechSignal(score=0.9, evidence=[])}
#: El marcador de nivel 1 tal como lo escribe ``scheduler/jobs/llm_tech_labeling.py``.
_ES_TI = {
    ES_TI_SENTINEL: TechSignal(
        score=0.0, evidence=[{"es_ti": True, "confianza": 0.9, "otros_fabricantes": []}]
    )
}


@pytest.mark.parametrize(
    ("senales", "entra"),
    [
        # «Sin tecnología» y el marcador solo son respuestas: «ninguna familia».
        pytest.param([("llm_metadata", {}, False)], True, id="sin_tecnologia"),
        pytest.param([("llm_metadata", _ES_TI, False)], True, id="solo_marcador"),
        pytest.param([("llm_metadata", {}, True)], False, id="sin_evidencia"),
        # Un «es TI» cuyas citas no se sostuvieron: el lector descarta el grupo entero.
        pytest.param([("llm_metadata", _ES_TI, True)], False, id="marcador_sin_evidencia"),
        # El grupo es (licitación, method): no tapa lo que dijo la ficha del pliego.
        pytest.param(
            [("llm_metadata", _ES_TI, True), ("llm", _SAP, False)], True, id="otro_method_responde"
        ),
    ],
)
def test_el_llm_solo_mete_la_fila_si_se_pronuncia(sembrar, senales, entra) -> None:
    """Sin evidencia, la fila de fuera de la población entraría sin etiqueta y
    entrenaría como negativo de todas las familias."""
    sembrar("PSCP-1")
    for method, scores, sin_evidencia in senales:
        TecnologiaPliegoRepository().upsert_signals(
            "PSCP-1",
            method=method,
            signal_version="v3",
            scores=scores,
            sin_evidencia=sin_evidencia,
        )

    assert _ids(filas_entrenamiento_tecnologia()) == ({"PSCP-1"} if entra else set())


def test_el_scoring_puntua_su_poblacion_y_solo_lo_pendiente_salvo_force(sembrar) -> None:
    sembrar("CON-SCORE", "technology_observed", ml_proba=0.9)
    sembrar("SIN-SCORE", "technology_observed")
    sembrar("PSCP-1")

    assert _ids(filas_pendientes_ml_proba()) == {"SIN-SCORE"}
    assert _ids(filas_pendientes_ml_proba(force=True)) == {"CON-SCORE", "SIN-SCORE"}


def test_guardar_ml_proba_persiste_el_score(sembrar) -> None:
    sembrar("PLACSP-1", "technology_observed")
    assert distribucion_ml_proba(0.1)["pct_puntuadas_por_encima"] is None

    assert guardar_ml_proba([(0.42, "PLACSP-1")]) == 1
    medicion = distribucion_ml_proba(0.1)
    assert medicion["puntuadas"] == 1
    assert medicion["por_encima"] == 1


def test_limpia_los_scores_heredados_de_fuera_de_la_poblacion(sembrar) -> None:
    sembrar("PSCP-1", ml_proba=0.95)
    sembrar("PSCP-2", ml_proba=0.91)
    sembrar("PLACSP-1", "technology_observed", ml_proba=0.80)

    # Acotado por pasada: es un UPDATE sobre la tabla en la que escribe el scraper.
    assert limpiar_ml_proba_fuera_de_poblacion(limite=1) == 1
    assert limpiar_ml_proba_fuera_de_poblacion() == 1
    assert limpiar_ml_proba_fuera_de_poblacion() == 0

    medicion = distribucion_ml_proba(0.7)
    assert medicion["fuera_poblacion"]["puntuadas"] == 0
    assert medicion["dentro_poblacion"]["puntuadas"] == 1


def test_la_medicion_separa_al_modelo_de_la_superficie(sembrar) -> None:
    """``pct_puntuadas`` describe al clasificador; ``pct_corpus``, la superficie."""
    sembrar("PLACSP-1", "technology_observed", ml_proba=0.95)
    sembrar("PLACSP-2", "technology_observed", ml_proba=0.10)
    for i in range(8):
        sembrar(f"PSCP-{i}")

    medicion = distribucion_ml_proba(0.7)
    assert medicion["total_corpus"] == 10
    assert medicion["puntuadas"] == 2
    assert medicion["por_encima"] == 1
    assert medicion["pct_puntuadas_por_encima"] == 50.0
    assert medicion["pct_corpus_por_encima"] == 10.0
