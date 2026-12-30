"""Tests de integración (tmp_db) de la señal de tecnología por pliego:
repositorio, fase del job de scheduler y endpoint HTTP.

La aritmética pura del merge (sin BD, repo mockeado) vive en
``tests/test_tech_signal.py``. Excepción: ``TestFilasAEscribir`` y
``TestRespuestaDesdeFilasVigentes`` de aquí abajo, que prueban directamente
``_filas_a_escribir`` y ``_respuesta_desde_filas_vigentes`` -- puras, sin BD
-- porque son las piezas de ``TecnologiaPliegoRepository.upsert_signals`` y
``TecnologiaPliegoRepository.respuestas_llm_vigentes`` que este mismo fichero
ejercita end-to-end más abajo.
"""

from __future__ import annotations

import pytest

from db.database import DocumentoReferencia, connect
from db.repositories.documentos import DocumentosRepository
from db.repositories.tecnologia_pliego import (
    ES_TI_SENTINEL,
    NO_ES_TI_SENTINEL,
    NO_SIGNAL_SENTINEL,
    SIN_EVIDENCIA_SENTINEL,
    TechSignal,
    TecnologiaPliegoRepository,
    _filas_a_escribir,
    _respuesta_desde_filas_vigentes,
)
from services.tech_signal import _build_merge_result, merge_doc_signals


class TestFilasAEscribir:
    """``_filas_a_escribir`` decide qué filas persiste ``upsert_signals`` a
    partir de ``scores`` y ``sin_evidencia`` -- pura, sin BD (ver el
    docstring del módulo)."""

    def test_scores_no_vacio_se_devuelve_tal_cual(self):
        scores = {"SAP": TechSignal(score=0.9)}

        assert _filas_a_escribir(scores, sin_evidencia=False) == scores

    def test_scores_vacio_sin_sin_evidencia_anade_no_signal(self):
        filas = _filas_a_escribir({}, sin_evidencia=False)

        assert set(filas) == {NO_SIGNAL_SENTINEL}
        assert filas[NO_SIGNAL_SENTINEL].score == 0.0

    def test_sin_evidencia_anade_su_sentinel_aunque_scores_traiga_el_marcador(self):
        """El marcador de nivel 1 (``es_ti``) no tapa ``sin_evidencia``: son
        respuestas independientes -- las familias no sostuvieron su cita,
        pero el nivel 1 sí contestó -- así que las dos filas se escriben."""
        marcador = {ES_TI_SENTINEL: TechSignal(score=0.0, evidence=[{"es_ti": True}])}

        filas = _filas_a_escribir(marcador, sin_evidencia=True)

        assert set(filas) == {ES_TI_SENTINEL, SIN_EVIDENCIA_SENTINEL}
        assert filas[ES_TI_SENTINEL] == marcador[ES_TI_SENTINEL]

    def test_marcador_solo_no_dispara_no_signal(self):
        """Con el marcador ya presente, ``scores`` no está vacío: no hace
        falta (ni se añade) ``NO_SIGNAL_SENTINEL``."""
        marcador = {"__no_es_ti__": TechSignal(score=0.0)}

        filas = _filas_a_escribir(marcador, sin_evidencia=False)

        assert filas == marcador
        assert NO_SIGNAL_SENTINEL not in filas


class TestRespuestaDesdeFilasVigentes:
    """``_respuesta_desde_filas_vigentes`` post-procesa las filas de la
    versión vigente de ``llm_metadata`` de UNA licitación -- pura, sin BD
    (ver el docstring del módulo). Fix round 1: la regla de
    ``SIN_EVIDENCIA_SENTINEL`` (misma que
    ``LicitacionRepository.etiquetas_tecnologia_no_circulares``) -- si esa
    versión lo trae, el LLM no se pronunció en ningún nivel, aunque la misma
    versión también traiga el marcador o una familia con score suficiente."""

    def test_marcador_y_familia_con_score_suficiente(self):
        """(a) Caso base: marcador + familia >= min_score."""
        filas = [(ES_TI_SENTINEL, 0.0), ("DESARROLLO", 0.9)]

        assert _respuesta_desde_filas_vigentes(filas, min_score=0.5) == {
            "es_ti": True,
            "familias": ["DESARROLLO"],
            "nombradas": ["DESARROLLO"],
        }

    def test_marcador_no_es_ti_y_sin_familias(self):
        """El marcador negativo también se lee, no solo el positivo."""
        filas = [(NO_ES_TI_SENTINEL, 0.0)]

        assert _respuesta_desde_filas_vigentes(filas, min_score=0.5) == {
            "es_ti": False,
            "familias": [],
            "nombradas": [],
        }

    def test_marcador_y_sin_evidencia_es_ti_none(self):
        """(b) ``sin_evidencia`` tapa el marcador: el LLM no se pronunció."""
        filas = [(ES_TI_SENTINEL, 0.0), (SIN_EVIDENCIA_SENTINEL, 0.0)]

        assert _respuesta_desde_filas_vigentes(filas, min_score=0.5) == {
            "es_ti": None,
            "familias": [],
            "nombradas": [],
        }

    def test_marcador_familia_y_sin_evidencia_es_ti_none_y_sin_familias(self):
        """(c) ``sin_evidencia`` tapa TANTO el marcador COMO una familia con
        score suficiente en la misma versión -- el escritor documenta que
        pueden convivir (``_filas_a_escribir``), así que el lector no puede
        asumir que hoy nunca pasa."""
        filas = [(ES_TI_SENTINEL, 0.0), ("DESARROLLO", 0.9), (SIN_EVIDENCIA_SENTINEL, 0.0)]

        assert _respuesta_desde_filas_vigentes(filas, min_score=0.5) == {
            "es_ti": None,
            "familias": [],
            "nombradas": [],
        }

    def test_familia_por_debajo_del_score_minimo_se_descarta(self):
        """(d) Una familia con score < min_score no cuenta como respuesta."""
        filas = [(ES_TI_SENTINEL, 0.0), ("DESARROLLO", 0.9), ("ORACLE", 0.3)]

        assert _respuesta_desde_filas_vigentes(filas, min_score=0.5) == {
            "es_ti": True,
            "familias": ["DESARROLLO"],
            "nombradas": ["DESARROLLO", "ORACLE"],
        }

    def test_sin_marcador_es_ti_es_none(self):
        """(e) Sin fila de marcador, ``es_ti`` es ``None`` aunque haya
        familias -- el LLM no se pronunció sobre el nivel 1."""
        filas = [("DESARROLLO", 0.9)]

        assert _respuesta_desde_filas_vigentes(filas, min_score=0.5) == {
            "es_ti": None,
            "familias": ["DESARROLLO"],
            "nombradas": ["DESARROLLO"],
        }


def _insert_licitacion(
    id_externo: str, *, tecnologia: str | None = None, ml_tecnologias: str | None = None
) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones "
            "(id_externo, titulo, fuente, fecha_extraccion, tecnologia, ml_tecnologias) "
            "VALUES (%s, %s, 'placsp', CURRENT_TIMESTAMP, %s, %s)",
            (id_externo, f"Contrato {id_externo}", tecnologia, ml_tecnologias),
        )


def _seed_pages(licitacion_id: str, texto: str, *, tipo: str = "technical") -> int:
    """Licitación + documento ``extracted`` con una página de texto. Devuelve
    el documento_id."""
    _insert_licitacion(licitacion_id)
    repo = DocumentosRepository()
    repo.upsert_meta(
        licitacion_id, [DocumentoReferencia(tipo=tipo, uri=f"https://x/{licitacion_id}.pdf")]
    )
    doc = repo.list_pendientes()[0]
    repo.mark_extracted(doc["id"], texto=texto, sha256="h", pages=[texto])
    return int(doc["id"])


@pytest.fixture()
def repo(tmp_db):
    _db_mod, _ = tmp_db
    return TecnologiaPliegoRepository()


class TestUpsertSignals:
    def test_replaces_previous_signals_for_the_same_method(self, repo):
        _insert_licitacion("SIG-1")
        repo.upsert_signals(
            "SIG-1",
            method="keywords",
            signal_version="v1",
            scores={"SAP": TechSignal(score=0.9, matched_terms=["sap"])},
        )
        repo.upsert_signals(
            "SIG-1",
            method="keywords",
            signal_version="v2",
            scores={"ORACLE": TechSignal(score=0.7, matched_terms=["oracle"])},
        )
        rows = repo.list_for_licitacion("SIG-1")
        assert [r["tecnologia"] for r in rows] == ["ORACLE"]

    def test_empty_scores_persists_sentinel_invisible_to_reads(self, repo):
        # _seed_pages (no _insert_licitacion a secas): sin un documento
        # 'extracted', list_licitaciones_pending_signal excluiría SIG-2 por
        # esa razón sola y la aserción de abajo pasaría aunque el sentinel
        # no se persistiera -- necesitamos que SIG-2 sea elegible de verdad.
        _seed_pages("SIG-2", "contenido sin tecnología detectable")
        n = repo.upsert_signals("SIG-2", method="keywords", signal_version="v1", scores={})
        assert n == 0
        assert repo.list_for_licitacion("SIG-2") == []
        # pero SÍ cuenta como "ya puntuada" para list_licitaciones_pending_signal
        assert repo.list_licitaciones_pending_signal(signal_version="v1") == []

    def test_sin_evidencia_persists_its_own_sentinel_invisible_to_reads(self, repo):
        """Etiquetas del LLM descartadas por no tener cita: procesada para esta
        versión, pero con un sentinel distinto del «sin tecnología»."""
        from db.repositories.tecnologia_pliego import SIN_EVIDENCIA_SENTINEL

        _insert_licitacion("SIG-SE")
        n = repo.upsert_signals(
            "SIG-SE", method="llm_metadata", signal_version="v1", scores={}, sin_evidencia=True
        )

        assert n == 0
        assert repo.list_for_licitacion("SIG-SE") == []
        assert repo.list_metadata_pending_llm_signal(prefijo_version="v1") == []
        with connect() as c:
            filas = c.execute(
                "SELECT tecnologia, score FROM licitacion_tecnologia_pliego "
                "WHERE licitacion_id = %s",
                ("SIG-SE",),
            ).fetchall()
        assert [(f[0], float(f[1])) for f in filas] == [(SIN_EVIDENCIA_SENTINEL, 0.0)]

    def test_a_later_run_replaces_one_sentinel_with_the_other(self, repo):
        """Como cualquier otra señal del method: la corrida nueva borra lo que
        ya no detecta, sentinels incluidos."""
        from db.repositories.tecnologia_pliego import NO_SIGNAL_SENTINEL

        _insert_licitacion("SIG-SE2")
        repo.upsert_signals(
            "SIG-SE2", method="llm_metadata", signal_version="v1", scores={}, sin_evidencia=True
        )
        repo.upsert_signals("SIG-SE2", method="llm_metadata", signal_version="v2", scores={})

        with connect() as c:
            filas = c.execute(
                "SELECT tecnologia, signal_version FROM licitacion_tecnologia_pliego "
                "WHERE licitacion_id = %s",
                ("SIG-SE2",),
            ).fetchall()
        assert [tuple(f) for f in filas] == [(NO_SIGNAL_SENTINEL, "v2")]

    def test_keywords_and_llm_coexist_for_the_same_licitacion(self, repo):
        _insert_licitacion("SIG-3")
        repo.upsert_signals(
            "SIG-3",
            method="keywords",
            signal_version="v1",
            scores={"SAP": TechSignal(score=0.6, matched_terms=["sap"])},
        )
        repo.upsert_signals(
            "SIG-3",
            method="llm",
            signal_version="tender-facts-v2",
            scores={
                "SAP": TechSignal(
                    score=0.95,
                    evidence=[{"documento_id": 1, "page_number": 1, "quote": "SAP"}],
                )
            },
        )
        rows = repo.list_for_licitacion("SIG-3")
        assert {r["method"] for r in rows} == {"keywords", "llm"}


class TestUpsertSignalsPreservesMergedAt:
    """Regresión: un DELETE+INSERT ciego reseteaba ``merged_at`` a NULL en
    cada re-puntuación, así que ``merge_doc_signals`` reemitía un evento de
    auditoría duplicado para una detección ya fusionada. Esto no es un edge
    case: un bump de ``signal_version`` (cambio en las keywords, o un
    extractor LLM nuevo) reprocesa TODO el universo por diseño."""

    def test_rescoring_an_already_merged_technology_preserves_merged_at(self, repo):
        _insert_licitacion("PRESERVE-1")
        repo.upsert_signals(
            "PRESERVE-1",
            method="keywords",
            signal_version="v1",
            scores={"SAP": TechSignal(score=0.9, matched_terms=["sap"])},
        )
        merge_doc_signals(licitacion_ids=["PRESERVE-1"])  # marca merged_at

        before = repo.list_signals_for_merge(min_score=0.0, licitacion_ids=["PRESERVE-1"])
        assert before[0]["merged_at"] is not None

        # Re-puntuación (ej. bump de signal_version) que redetecta SAP a otro score.
        repo.upsert_signals(
            "PRESERVE-1",
            method="keywords",
            signal_version="v2",
            scores={"SAP": TechSignal(score=0.92, matched_terms=["sap"])},
        )

        after = repo.list_signals_for_merge(min_score=0.0, licitacion_ids=["PRESERVE-1"])
        assert after[0]["merged_at"] == before[0]["merged_at"]  # sobrevive intacto
        assert after[0]["score"] == 0.92  # pero el score sí se actualiza
        assert after[0]["signal_version"] == "v2"

    def test_a_technology_no_longer_detected_is_removed(self, repo):
        """Una tecnología que la re-puntuación ya no detecta se borra, aunque
        las que sí siguen detectadas conserven su merged_at."""
        _insert_licitacion("PRESERVE-2")
        repo.upsert_signals(
            "PRESERVE-2",
            method="keywords",
            signal_version="v1",
            scores={
                "SAP": TechSignal(score=0.9, matched_terms=["sap"]),
                "ORACLE": TechSignal(score=0.6, matched_terms=["oracle"]),
            },
        )
        repo.upsert_signals(
            "PRESERVE-2",
            method="keywords",
            signal_version="v2",
            scores={"SAP": TechSignal(score=0.9, matched_terms=["sap"])},
        )
        rows = repo.list_for_licitacion("PRESERVE-2")
        assert [r["tecnologia"] for r in rows] == ["SAP"]


class TestMergeManyWithLockBatch:
    """El merge por lotes resuelve N licitaciones en una transacción por chunk.
    El modo de fallo propio de ese rediseño —cruzar el estado de una licitación
    con el de otra al agrupar las lecturas— solo se ve contra BD real."""

    def test_each_licitacion_gets_its_own_signal_not_its_neighbours(self, repo):
        _insert_licitacion("BATCH-1", ml_tecnologias="SAP")
        _insert_licitacion("BATCH-2")
        _insert_licitacion("BATCH-3", ml_tecnologias="ORACLE")
        with connect() as c:
            c.executemany(
                "INSERT INTO licitacion_tecnologia_score "
                "(licitacion_id, tecnologia, probabilidad, threshold_aplicado, computed_at) "
                "VALUES (%s, %s, %s, %s, %s)",
                [
                    ("BATCH-1", "SAP", 0.95, 0.5, "2026-08-01T00:00:00+00:00"),
                    ("BATCH-3", "ORACLE", 0.60, 0.5, "2026-08-01T00:00:00+00:00"),
                ],
            )
        for licitacion_id, tech, score in (
            ("BATCH-1", "META4", 0.8),
            ("BATCH-2", "DOCKER", 0.7),
            ("BATCH-3", "META4", 0.9),
        ):
            repo.upsert_signals(
                licitacion_id,
                method="keywords",
                signal_version="v1",
                scores={tech: TechSignal(score=score, matched_terms=[tech.lower()])},
            )

        result = merge_doc_signals()

        assert result["licitaciones_merged"] == 3
        assert result["errors"] == 0
        with connect() as c:
            rows = c.execute(
                "SELECT id_externo, ml_tecnologias, ml_tech_principal, ml_proba_max "
                "FROM licitaciones WHERE id_externo LIKE 'BATCH-%' ORDER BY id_externo"
            ).fetchall()
        por_id = {str(r[0]): r for r in rows}
        assert set(str(por_id["BATCH-1"][1]).split(",")) == {"SAP", "META4"}
        assert por_id["BATCH-1"][2] == "SAP"  # 0.95 del score previo gana al 0.8
        assert str(por_id["BATCH-2"][1]) == "DOCKER"
        assert por_id["BATCH-2"][2] == "DOCKER"
        assert set(str(por_id["BATCH-3"][1]).split(",")) == {"ORACLE", "META4"}
        assert por_id["BATCH-3"][2] == "META4"  # 0.9 del pliego gana al 0.60

    def test_chunking_does_not_change_the_result(self, repo):
        """Con ``chunk_size`` menor que el lote se abren varias transacciones;
        el resultado tiene que ser idéntico al de una sola."""
        ids = [f"CHUNK-{i}" for i in range(5)]
        for licitacion_id in ids:
            _insert_licitacion(licitacion_id)
            repo.upsert_signals(
                licitacion_id,
                method="keywords",
                signal_version="v1",
                scores={"META4": TechSignal(score=0.8, matched_terms=["meta4"])},
            )

        outcome = repo.merge_many_with_lock(
            ids,
            lambda _lic, state: _build_merge_result(
                state, pliego_scores={"META4": 0.8}, threshold_aplicado=0.5
            ),
            chunk_size=2,
        )

        assert set(outcome.results) == set(ids)
        assert outcome.errors == {}
        with connect() as c:
            rows = c.execute(
                "SELECT ml_tecnologias FROM licitaciones WHERE id_externo LIKE 'CHUNK-%'"
            ).fetchall()
        assert [str(r[0]) for r in rows] == ["META4"] * 5

    def test_an_unknown_licitacion_id_does_not_poison_its_chunk(self, repo):
        """``licitacion_tecnologia_score`` tiene FK contra ``licitaciones``: un
        id inexistente reventaría el INSERT y, al ir todo el chunk en una sola
        transacción, se llevaría por delante a los vecinos. Se descarta antes
        de tocar la BD."""
        _insert_licitacion("FK-OK")

        outcome = repo.merge_many_with_lock(
            ["FK-OK", "FK-NO-EXISTE"],
            lambda _lic, state: _build_merge_result(
                state, pliego_scores={"META4": 0.8}, threshold_aplicado=0.5
            ),
        )

        assert set(outcome.results) == {"FK-OK"}
        assert "FK-NO-EXISTE" in outcome.errors
        with connect() as c:
            row = c.execute(
                "SELECT ml_tecnologias FROM licitaciones WHERE id_externo = 'FK-OK'"
            ).fetchone()
        assert str(row[0]) == "META4"

    def test_a_licitacion_whose_compute_raises_does_not_lose_the_chunk(self, repo):
        """Fail-open por licitación dentro de la MISMA transacción: la que
        revienta se descarta y las demás del chunk se escriben igual."""
        for licitacion_id in ("FAILOPEN-1", "FAILOPEN-2"):
            _insert_licitacion(licitacion_id)

        def _compute(licitacion_id, state):
            if licitacion_id == "FAILOPEN-1":
                raise KeyError("SAP")
            return _build_merge_result(state, pliego_scores={"META4": 0.8}, threshold_aplicado=0.5)

        outcome = repo.merge_many_with_lock(["FAILOPEN-1", "FAILOPEN-2"], _compute)

        assert set(outcome.results) == {"FAILOPEN-2"}
        assert outcome.errors == {"FAILOPEN-1": "KeyError: 'SAP'"}
        with connect() as c:
            row = c.execute(
                "SELECT ml_tecnologias FROM licitaciones WHERE id_externo = 'FAILOPEN-2'"
            ).fetchone()
        assert str(row[0]) == "META4"

    def test_predicted_technology_without_score_row_still_merges(self, repo):
        """Regresión (2026-09-02): ``ml_tecnologias`` nombraba una tecnología
        sin fila en ``licitacion_tecnologia_score``; el KeyError dejaba a esas
        33 licitaciones de producción sin fusionar en cada pasada."""
        _insert_licitacion("ORPHAN-1", ml_tecnologias="SAP")  # sin fila de score
        repo.upsert_signals(
            "ORPHAN-1",
            method="keywords",
            signal_version="v1",
            scores={"META4": TechSignal(score=0.8, matched_terms=["meta4"])},
        )

        result = merge_doc_signals(licitacion_ids=["ORPHAN-1"])

        assert result == {
            "licitaciones_merged": 1,
            "events_emitted": 1,
            "errors": 0,
            "licitaciones_candidatas": 1,
            "licitaciones_reparadas": 0,
        }
        with connect() as c:
            row = c.execute(
                "SELECT ml_tecnologias, ml_tech_principal "
                "FROM licitaciones WHERE id_externo = 'ORPHAN-1'"
            ).fetchone()
        assert set(str(row[0]).split(",")) == {"SAP", "META4"}
        assert row[1] == "META4"


class TestMergeManyWithLockScope:
    def test_untouched_technology_score_row_is_not_clobbered(self, repo):
        """El upsert de licitacion_tecnologia_score solo debe tocar las
        tecnologías que la señal de pliego aportó -- una que el pliego no
        toca conserva intacto su threshold_aplicado/computed_at de
        precompute_ml_tecnologias, no el umbral del merge."""
        _insert_licitacion("SCOPE-1", ml_tecnologias="SAP")
        with connect() as c:
            c.execute(
                "INSERT INTO licitacion_tecnologia_score "
                "(licitacion_id, tecnologia, probabilidad, threshold_aplicado, computed_at) "
                "VALUES (%s, %s, %s, %s, %s)",
                ("SCOPE-1", "SAP", 0.95, 0.5, "2026-08-01T00:00:00+00:00"),
            )
        repo.upsert_signals(
            "SCOPE-1",
            method="keywords",
            signal_version="v1",
            scores={"META4": TechSignal(score=0.8, matched_terms=["meta4"])},
        )

        merge_doc_signals(licitacion_ids=["SCOPE-1"])

        with connect() as c:
            row = c.execute(
                "SELECT probabilidad, threshold_aplicado, computed_at "
                "FROM licitacion_tecnologia_score WHERE licitacion_id = %s AND tecnologia = %s",
                ("SCOPE-1", "SAP"),
            ).fetchone()
        assert row[0] == 0.95
        assert row[1] == 0.5  # threshold ML propio, no PLIEGO_TECH_MIN_SCORE
        assert row[2] == "2026-08-01T00:00:00+00:00"

    def test_ml_tech_principal_is_never_absent_from_ml_tecnologias(self, repo):
        """Regresión: ml_tech_principal/ml_proba_max se calculaban sobre
        TODAS las tecnologías con score>0 en licitacion_tecnologia_score,
        incluidas las que nunca cruzaron su propio threshold ML -- podían
        nombrar una tecnología ausente de ml_tecnologias."""
        _insert_licitacion("SCOPE-2")  # ml_tecnologias vacío: SAP nunca fue "predicha"
        with connect() as c:
            c.execute(
                "INSERT INTO licitacion_tecnologia_score "
                "(licitacion_id, tecnologia, probabilidad, threshold_aplicado, computed_at) "
                "VALUES (%s, %s, %s, %s, %s)",
                ("SCOPE-2", "SAP", 0.45, 0.5, "2026-08-01T00:00:00+00:00"),
            )
        repo.upsert_signals(
            "SCOPE-2",
            method="keywords",
            signal_version="v1",
            scores={"DOCKER": TechSignal(score=0.6, matched_terms=["docker"])},
        )

        merge_doc_signals(licitacion_ids=["SCOPE-2"])

        with connect() as c:
            row = c.execute(
                "SELECT ml_tecnologias, ml_tech_principal FROM licitaciones WHERE id_externo = %s",
                ("SCOPE-2",),
            ).fetchone()
        assert row[0] == "DOCKER"
        assert row[1] == "DOCKER"  # nunca "SAP" -- ausente de ml_tecnologias


class TestResumenDerivadoPorElTrigger:
    """T3 (``v136``): ``licitacion_tecnologia_score`` es la única verdad del
    resumen; ``trg_lts_derivar_ml`` recalcula ``ml_tecnologias``,
    ``ml_tech_principal`` y ``ml_proba_max`` al cerrar la transacción."""

    @staticmethod
    def _resumen(licitacion_id: str):
        with connect() as c:
            return c.execute(
                "SELECT ml_tecnologias, ml_tech_principal, ml_proba_max "
                "FROM licitaciones WHERE id_externo = %s",
                (licitacion_id,),
            ).fetchone()

    @staticmethod
    def _scores(filas):
        with connect() as c:
            c.executemany(
                "INSERT INTO licitacion_tecnologia_score "
                "(licitacion_id, tecnologia, probabilidad, threshold_aplicado, computed_at) "
                "VALUES (%s, %s, %s, %s, '2026-09-18T00:00:00+00:00')",
                filas,
            )

    def test_only_rows_over_their_own_threshold_enter_the_summary(self, repo):
        _insert_licitacion("TRG-1")
        self._scores(
            [
                ("TRG-1", "SAP", 0.9, 0.5),
                ("TRG-1", "ORACLE", 0.7, 0.6),
                ("TRG-1", "META4", 0.4, 0.5),
            ]
        )

        csv, principal, proba_max = self._resumen("TRG-1")
        assert csv == "SAP,ORACLE"
        assert principal == "SAP"
        assert proba_max == pytest.approx(0.9)

    def test_without_predicted_rows_proba_max_is_the_overall_max(self, repo):
        _insert_licitacion("TRG-2")
        self._scores([("TRG-2", "SAP", 0.3, 0.5), ("TRG-2", "ORACLE", 0.2, 0.5)])

        assert self._resumen("TRG-2") == (None, None, pytest.approx(0.3))

    def test_deleting_every_row_clears_labels_and_keeps_the_scored_mark(self, repo):
        """Sin filas no hay de dónde derivar ``ml_proba_max``: se conserva,
        porque es la marca de «ya puntuada» que evita reseleccionarla."""
        _insert_licitacion("TRG-3")
        self._scores([("TRG-3", "SAP", 0.9, 0.5)])
        with connect() as c:
            c.execute("DELETE FROM licitacion_tecnologia_score WHERE licitacion_id = 'TRG-3'")

        assert self._resumen("TRG-3") == (None, None, pytest.approx(0.9))

    def test_merge_result_matches_what_the_trigger_derives(self, repo):
        """Paridad: el resumen que calcula ``_build_merge_result`` es el que
        el trigger acaba escribiendo, incluida la adopción de una etiqueta del
        CSV sin fila de score (el camino de ingesta)."""
        _insert_licitacion("TRG-4", ml_tecnologias="SAP")
        outcome = repo.merge_many_with_lock(
            ["TRG-4"],
            lambda _lic, state: _build_merge_result(
                state, pliego_scores={"META4": 0.8}, threshold_aplicado=0.5
            ),
        )

        esperado = outcome.results["TRG-4"]
        csv, principal, proba_max = self._resumen("TRG-4")
        assert csv == esperado["ml_tecnologias"] == "META4,SAP"
        assert principal == esperado["ml_tech_principal"] == "META4"
        assert proba_max == pytest.approx(esperado["ml_proba_max"])


class TestListLicitacionesPendingSignal:
    def test_only_selects_licitaciones_with_extracted_documents(self, repo):
        _seed_pages("PEND-1", "algo")
        _insert_licitacion("PEND-2")  # sin documentos
        assert repo.list_licitaciones_pending_signal(signal_version="v1") == ["PEND-1"]

    def test_excludes_licitaciones_with_current_signal_version(self, repo):
        _seed_pages("PEND-3", "algo")
        repo.upsert_signals("PEND-3", method="keywords", signal_version="v1", scores={})
        assert repo.list_licitaciones_pending_signal(signal_version="v1") == []

    def test_stale_signal_version_is_reselected(self, repo):
        _seed_pages("PEND-4", "algo")
        repo.upsert_signals("PEND-4", method="keywords", signal_version="v1", scores={})
        assert repo.list_licitaciones_pending_signal(signal_version="v2") == ["PEND-4"]

    def test_un_documento_extraido_despues_de_la_senal_la_reabre(self, repo):
        """La cola de descarga baja el PCAP antes que los anexos: el anexo que
        llega otra noche tiene que volver a puntuar la licitación."""
        _seed_pages("PEND-5", "algo", tipo="legal")
        repo.upsert_signals("PEND-5", method="keywords", signal_version="v1", scores={})
        with connect() as c:
            c.execute(
                "UPDATE licitacion_tecnologia_pliego SET computed_at = %s WHERE licitacion_id = %s",
                ("2026-01-01T00:00:00+00:00", "PEND-5"),
            )
        docs = DocumentosRepository()
        docs.upsert_meta(
            "PEND-5", [DocumentoReferencia(tipo="additional", uri="https://x/PEND-5-anexo.pdf")]
        )
        anexo = docs.list_pendientes()[0]
        docs.mark_extracted(anexo["id"], texto="anexo", sha256="h2", pages=["anexo"])

        assert repo.list_licitaciones_pending_signal(signal_version="v1") == ["PEND-5"]

        repo.upsert_signals("PEND-5", method="keywords", signal_version="v1", scores={})

        assert repo.list_licitaciones_pending_signal(signal_version="v1") == []


class TestLicitacionesConSenalObsoleta:
    def test_solo_lo_fundible_de_otra_version(self, repo):
        """Las únicas señales viejas que pueden haber dejado etiquetas en
        `licitacion_tecnologia_score`: de otra versión y sobre el corte."""
        for lic in ("OBS-1", "OBS-2", "OBS-3", "OBS-4"):
            _insert_licitacion(lic)
        repo.upsert_signals(
            "OBS-1", method="keywords", signal_version="v1", scores={"SAP": TechSignal(score=0.8)}
        )
        repo.upsert_signals(
            "OBS-2", method="keywords", signal_version="v1", scores={"SAP": TechSignal(score=0.2)}
        )
        repo.upsert_signals(
            "OBS-3", method="keywords", signal_version="v2", scores={"SAP": TechSignal(score=0.8)}
        )
        repo.upsert_signals("OBS-4", method="keywords", signal_version="v1", scores={})

        assert repo.licitaciones_con_senal_obsoleta(signal_version="v2", min_score=0.5) == ["OBS-1"]

    def test_los_shards_se_reparten_sin_solaparse(self, repo):
        ids = [f"SHD-{i}" for i in range(12)]
        for lic in ids:
            _insert_licitacion(lic)
            repo.upsert_signals(
                lic, method="keywords", signal_version="v1", scores={"SAP": TechSignal(score=0.8)}
            )

        repartidas = [
            repo.licitaciones_con_senal_obsoleta(
                signal_version="v2", min_score=0.5, shard=s, shards=3
            )
            for s in range(3)
        ]

        assert sorted(lic for shard in repartidas for lic in shard) == sorted(ids)


class TestListSignalsForMerge:
    def test_filters_by_min_score(self, repo):
        _insert_licitacion("MRG-1")
        repo.upsert_signals(
            "MRG-1",
            method="keywords",
            signal_version="v1",
            scores={"SAP": TechSignal(score=0.9), "ORACLE": TechSignal(score=0.2)},
        )
        rows = repo.list_signals_for_merge(min_score=0.5)
        assert [r["tecnologia"] for r in rows] == ["SAP"]

    def test_filters_by_licitacion_ids(self, repo):
        _insert_licitacion("MRG-2")
        _insert_licitacion("MRG-3")
        repo.upsert_signals(
            "MRG-2", method="keywords", signal_version="v1", scores={"SAP": TechSignal(score=0.9)}
        )
        repo.upsert_signals(
            "MRG-3", method="keywords", signal_version="v1", scores={"SAP": TechSignal(score=0.9)}
        )
        rows = repo.list_signals_for_merge(min_score=0.5, licitacion_ids=["MRG-2"])
        assert {r["licitacion_id"] for r in rows} == {"MRG-2"}

    def test_without_ids_only_returns_licitaciones_that_need_the_merge(self, repo):
        """La pasada sin ids (``tech_signal_merge`` cada 4 h) ya no barre toda
        la tabla: una licitación cuya señal ya está fusionada y cuyo resumen
        ML la refleja no vuelve a salir."""
        _insert_licitacion("INC-MERGED")
        _insert_licitacion("INC-PENDING")
        for licitacion_id in ("INC-MERGED", "INC-PENDING"):
            repo.upsert_signals(
                licitacion_id,
                method="keywords",
                signal_version="v1",
                scores={"META4": TechSignal(score=0.8, matched_terms=["meta4"])},
            )
        merge_doc_signals(licitacion_ids=["INC-MERGED"])  # fusiona y estampa merged_at

        rows = repo.list_signals_for_merge(min_score=0.5)

        assert {r["licitacion_id"] for r in rows} == {"INC-PENDING"}

    def test_without_ids_returns_all_rows_of_a_candidate_licitacion(self, repo):
        """Una licitación con una tecnología ya fusionada y otra pendiente
        entra con TODAS sus filas: el merge recalcula el resumen entero y con
        una fila de menos daría un CSV distinto al del barrido completo."""
        _insert_licitacion("INC-MIXED")
        repo.upsert_signals(
            "INC-MIXED",
            method="keywords",
            signal_version="v1",
            scores={"META4": TechSignal(score=0.8, matched_terms=["meta4"])},
        )
        merge_doc_signals(licitacion_ids=["INC-MIXED"])
        repo.upsert_signals(
            "INC-MIXED",
            method="llm",
            signal_version="tender-facts-v2",
            scores={"SAP": TechSignal(score=0.9, evidence=[])},
        )

        rows = repo.list_signals_for_merge(min_score=0.5)

        assert {(r["tecnologia"], r["method"]) for r in rows} == {
            ("META4", "keywords"),
            ("SAP", "llm"),
        }

    def test_los_sentinels_no_entran_al_merge_aunque_pasen_el_umbral(self, repo):
        """Hasta ahora solo el umbral los dejaba fuera (score 0): con
        ``PLIEGO_TECH_MIN_SCORE=0`` el marcador de nivel 1 o ``__no_signal__``
        habrían acabado en ``ml_tecnologias``. Por los dos caminos."""
        _insert_licitacion("MRG-SENT")
        repo.upsert_signals(
            "MRG-SENT",
            method="llm_metadata",
            signal_version="llm-meta-v3/m",
            scores={
                "SAP": TechSignal(score=0.9),
                ES_TI_SENTINEL: TechSignal(score=0.0, evidence=[{"es_ti": True}]),
            },
        )
        repo.upsert_signals("MRG-SENT", method="keywords", signal_version="v1", scores={})

        con_ids = repo.list_signals_for_merge(min_score=0.0, licitacion_ids=["MRG-SENT"])
        sin_ids = repo.list_signals_for_merge(min_score=0.0)

        assert {r["tecnologia"] for r in con_ids} == {"SAP"}
        assert {r["tecnologia"] for r in sin_ids} == {"SAP"}

    def test_without_ids_reselects_a_merged_signal_missing_from_the_summary(self, repo):
        """Un ``precompute_ml_tecnologias(force=True)`` reescribe el CSV sin la
        señal del pliego aunque ``merged_at`` esté puesto: la candidata se
        detecta porque el resumen no contiene la tecnología, no solo porque
        esté a NULL."""
        _insert_licitacion("INC-FORCED")
        repo.upsert_signals(
            "INC-FORCED",
            method="keywords",
            signal_version="v1",
            scores={"META4": TechSignal(score=0.8, matched_terms=["meta4"])},
        )
        merge_doc_signals(licitacion_ids=["INC-FORCED"])
        with connect() as c:
            c.execute(
                "UPDATE licitaciones SET ml_tecnologias = 'SAP', ml_proba_max = 0.7, "
                "ml_tech_principal = 'SAP' WHERE id_externo = %s",
                ("INC-FORCED",),
            )

        rows = repo.list_signals_for_merge(min_score=0.5)

        assert {r["licitacion_id"] for r in rows} == {"INC-FORCED"}


class TestGuardarScoresTecnologia:
    def test_salta_la_licitacion_que_ya_no_existe(self, repo):
        """El precompute lee el lote y escribe minutos después; si la ingesta
        borra o re-keya una licitación entre medias, esa se salta en vez de
        tumbar el resto con la clave foránea (2026-10-31)."""
        from db.repositories.ml_dataset import guardar_scores_tecnologia

        _insert_licitacion("GST-1")
        guardar_scores_tecnologia(
            scores=[("GST-1", "SAP", 0.9, 0.5), ("GST-BORRADA", "SAP", 0.9, 0.5)],
            sin_score=[],
            reemplazar=["GST-1", "GST-BORRADA"],
        )

        with connect() as c:
            filas = c.execute(
                "SELECT licitacion_id, tecnologia FROM licitacion_tecnologia_score "
                "WHERE licitacion_id = ANY(%s)",
                (["GST-1", "GST-BORRADA"],),
            ).fetchall()
        assert [tuple(f) for f in filas] == [("GST-1", "SAP")]


class TestStampMerged:
    def test_only_updates_rows_that_were_still_null(self, repo):
        _insert_licitacion("STAMP-1")
        repo.upsert_signals(
            "STAMP-1", method="keywords", signal_version="v1", scores={"SAP": TechSignal(score=0.9)}
        )
        repo.stamp_merged([("STAMP-1", "SAP", "keywords")], merged_at="2026-08-01T00:00:00+00:00")
        repo.stamp_merged([("STAMP-1", "SAP", "keywords")], merged_at="2026-08-02T00:00:00+00:00")

        rows = repo.list_signals_for_merge(min_score=0.0, licitacion_ids=["STAMP-1"])
        assert rows[0]["merged_at"] == "2026-08-01T00:00:00+00:00"


class TestMergeReapplicableAfterClobber:
    def test_merge_survives_upsert_clobber_without_reemitting_event(self, repo):
        """precompute_ml_tecnologias / db/upsert.py resetean ml_tecnologias en
        cada re-scrape (ver plan): el merge nightly debe curarlo sin duplicar
        el evento de auditoría."""
        _insert_licitacion("HEAL-1")
        repo.upsert_signals(
            "HEAL-1",
            method="keywords",
            signal_version="v1",
            scores={"META4": TechSignal(score=0.8, matched_terms=["meta4"])},
        )

        first = merge_doc_signals(licitacion_ids=["HEAL-1"])
        assert first["events_emitted"] == 1

        with connect() as c:
            row = c.execute(
                "SELECT ml_tecnologias FROM licitaciones WHERE id_externo = %s", ("HEAL-1",)
            ).fetchone()
        assert row[0] == "META4"

        # Simula el clobber de un precompute_ml_tecnologias(force=True) o de una
        # limpieza manual -- db/upsert.py ya no lo hace (COALESCE, 2026-09-14).
        with connect() as c:
            c.execute(
                "UPDATE licitaciones SET ml_tecnologias = NULL, ml_proba_max = NULL, "
                "ml_tech_principal = NULL WHERE id_externo = %s",
                ("HEAL-1",),
            )

        second = merge_doc_signals()  # pasada sin ids: selecciona lo perdido
        assert second["events_emitted"] == 0  # ya se emitió antes -- no duplica
        assert second["licitaciones_candidatas"] == 1
        assert second["licitaciones_reparadas"] == 1  # señal ya estampada, resumen perdido

        with connect() as c:
            row = c.execute(
                "SELECT ml_tecnologias FROM licitaciones WHERE id_externo = %s", ("HEAL-1",)
            ).fetchone()
        assert row[0] == "META4"  # curado

    def test_pass_without_ids_only_touches_licitaciones_that_need_it(self, repo):
        """Acceptance del ítem cerrado el 2026-09-14: con una fusionada y otra
        pendiente, la pasada sin ids fusiona solo la pendiente y reporta cero
        reparaciones -- el contador con el que se mide «cero reparaciones en
        siete días»."""
        _insert_licitacion("NIGHT-MERGED")
        _insert_licitacion("NIGHT-PENDING")
        for licitacion_id in ("NIGHT-MERGED", "NIGHT-PENDING"):
            repo.upsert_signals(
                licitacion_id,
                method="keywords",
                signal_version="v1",
                scores={"META4": TechSignal(score=0.8, matched_terms=["meta4"])},
            )
        merge_doc_signals(licitacion_ids=["NIGHT-MERGED"])
        centinela = "2026-01-01T00:00:00+00:00"
        with connect() as c:
            c.execute(
                "UPDATE licitacion_tecnologia_score SET computed_at = %s WHERE licitacion_id = %s",
                (centinela, "NIGHT-MERGED"),
            )

        result = merge_doc_signals()

        assert result["licitaciones_candidatas"] == 1
        assert result["licitaciones_merged"] == 1
        assert result["events_emitted"] == 1
        assert result["licitaciones_reparadas"] == 0
        with connect() as c:
            rows = c.execute(
                "SELECT licitacion_id, computed_at FROM licitacion_tecnologia_score "
                "WHERE licitacion_id LIKE 'NIGHT-%' ORDER BY licitacion_id"
            ).fetchall()
        por_id = {str(r[0]): str(r[1]) for r in rows}
        assert por_id["NIGHT-MERGED"] == centinela  # no se tocó
        assert por_id["NIGHT-PENDING"] != centinela
        with connect() as c:
            row = c.execute(
                "SELECT ml_tecnologias FROM licitaciones WHERE id_externo = %s",
                ("NIGHT-PENDING",),
            ).fetchone()
        assert row[0] == "META4"


class TestTechSignalJobPhase:
    def test_scores_pending_and_merges_the_batch(self, repo):
        from scheduler.jobs.documentos_embeddings import _run_tech_signal_phase

        _seed_pages(
            "PHASE-1",
            "Implantación y mantenimiento de SAP S/4HANA. Migración a SAP HANA.",
        )

        counts = _run_tech_signal_phase()

        assert counts["scored"] == 1
        assert counts["error"] == 0
        assert counts.get("merged") == 1
        with connect() as c:
            row = c.execute(
                "SELECT ml_tecnologias FROM licitaciones WHERE id_externo = %s", ("PHASE-1",)
            ).fetchone()
        assert row[0] is not None and "SAP" in row[0]

    def test_documents_without_tech_mentions_do_not_block_the_batch(self, repo):
        from scheduler.jobs.documentos_embeddings import _run_tech_signal_phase

        _seed_pages(
            "PHASE-2",
            "El plazo de ejecución será de doce meses naturales desde la firma.",
            tipo="legal",
        )

        counts = _run_tech_signal_phase()

        assert counts["no_signal"] == 1
        assert counts["scored"] == 0

    def test_is_idempotent_across_runs(self, repo):
        """Una licitación ya puntuada a la signal_version vigente no se
        vuelve a seleccionar en la siguiente corrida."""
        from scheduler.jobs.documentos_embeddings import _run_tech_signal_phase

        _seed_pages("PHASE-3", "Consultoría e implantación de SAP S/4HANA y SAP HANA.")

        first = _run_tech_signal_phase()
        second = _run_tech_signal_phase()

        assert first["scored"] == 1
        assert second["scored"] == 0
        assert second["no_signal"] == 0


class TestTecnologiasEndpoint:
    def test_consolidates_titulo_ml_and_pliego_signals(self, client, auth):
        _insert_licitacion("EP-1", tecnologia="SAP", ml_tecnologias="SAP")
        with connect() as c:
            c.execute(
                "INSERT INTO licitacion_tecnologia_score "
                "(licitacion_id, tecnologia, probabilidad, threshold_aplicado, computed_at) "
                "VALUES (%s, %s, %s, %s, %s)",
                ("EP-1", "SAP", 0.92, 0.5, "2026-08-01T00:00:00+00:00"),
            )
        TecnologiaPliegoRepository().upsert_signals(
            "EP-1",
            method="keywords",
            signal_version="v1",
            scores={"META4": TechSignal(score=0.75, matched_terms=["meta4", "recursos humanos"])},
        )

        r = client.get("/api/v1/licitaciones/EP-1/tecnologias", headers=auth)

        assert r.status_code == 200
        data = r.json()
        by_tech = {item["tecnologia"]: item for item in data["items"]}
        assert by_tech["SAP"]["en_titulo"] is True
        assert by_tech["SAP"]["ml_probabilidad"] == 0.92
        assert by_tech["META4"]["en_titulo"] is False
        assert by_tech["META4"]["pliego_keywords_score"] == 0.75
        assert by_tech["META4"]["pliego_keywords_terms"] == ["meta4", "recursos humanos"]

    def test_returns_404_for_unknown_licitacion(self, client, auth):
        r = client.get("/api/v1/licitaciones/NOPE-TECH/tecnologias", headers=auth)
        assert r.status_code == 404

    def test_only_lists_what_each_source_predicts(self, client, auth):
        """El clasificador guarda una fila por etiqueta con probabilidad > 0 y
        la tabla de pliegos guarda señales bajo el corte de fusión: listarlas
        todas llenaba el detalle de etiquetas que nadie había predicho."""
        _insert_licitacion("EP-5", tecnologia="SAP")
        with connect() as c:
            c.executemany(
                "INSERT INTO licitacion_tecnologia_score "
                "(licitacion_id, tecnologia, probabilidad, threshold_aplicado, computed_at) "
                "VALUES (%s, %s, %s, %s, %s)",
                [
                    ("EP-5", "SAP", 0.92, 0.5, "2026-08-01T00:00:00+00:00"),
                    ("EP-5", "ORACLE", 0.12, 0.5, "2026-08-01T00:00:00+00:00"),
                ],
            )
        repo = TecnologiaPliegoRepository()
        repo.upsert_signals(
            "EP-5",
            method="keywords",
            signal_version="v1",
            scores={"CLOUD_INFRA": TechSignal(score=0.34, matched_terms=["backup", "cpd"])},
        )
        repo.upsert_signals(
            "EP-5",
            method="llm_metadata",
            signal_version="v1",
            scores={"GIS": TechSignal(score=0.9, evidence=[])},
        )

        r = client.get("/api/v1/licitaciones/EP-5/tecnologias", headers=auth)

        assert r.status_code == 200
        assert [item["tecnologia"] for item in r.json()["items"]] == ["SAP"]

    def test_requires_auth(self, client):
        _insert_licitacion("EP-2")
        r = client.get("/api/v1/licitaciones/EP-2/tecnologias")
        assert r.status_code in (401, 403)

    def test_empty_items_when_no_signal_at_all(self, client, auth):
        _insert_licitacion("EP-3")
        r = client.get("/api/v1/licitaciones/EP-3/tecnologias", headers=auth)
        assert r.status_code == 200
        assert r.json()["items"] == []

    def test_sentinels_never_show_up_as_technologies(self, client, auth):
        """Ni el «sin tecnología» ni el «sin evidencia» son una tecnología: la
        ruta crea una entrada por cada fila que le llega."""
        _insert_licitacion("EP-4")
        repo = TecnologiaPliegoRepository()
        repo.upsert_signals("EP-4", method="keywords", signal_version="v1", scores={})
        repo.upsert_signals(
            "EP-4", method="llm_metadata", signal_version="v2", scores={}, sin_evidencia=True
        )

        r = client.get("/api/v1/licitaciones/EP-4/tecnologias", headers=auth)

        assert r.status_code == 200
        assert r.json()["items"] == []


class TestFuerzaDeLaSenalTecnica:
    """``AggregateRepository.tech_signal_by_ids``: la fuerza que usa el Radar."""

    def test_sentinels_do_not_count_as_signal(self, repo):
        from db.repositories.aggregates import AggregateRepository

        _insert_licitacion("FZ-1")
        _insert_licitacion("FZ-2")
        repo.upsert_signals("FZ-1", method="keywords", signal_version="v1", scores={})
        repo.upsert_signals(
            "FZ-1", method="llm_metadata", signal_version="v2", scores={}, sin_evidencia=True
        )
        repo.upsert_signals(
            "FZ-2",
            method="llm_metadata",
            signal_version="v2",
            scores={"SAP": TechSignal(score=0.8)},
        )

        fuerza = AggregateRepository().tech_signal_by_ids(["FZ-1", "FZ-2"])

        assert fuerza == {"FZ-2": 0.8}


def _insert_tech_row(
    licitacion_id: str,
    tecnologia: str,
    *,
    signal_version: str,
    computed_at: str,
    score: float = 0.9,
    method: str = "llm_metadata",
) -> None:
    """Fila directa de ``licitacion_tecnologia_pliego``, sin pasar por
    ``upsert_signals`` -- su DELETE reemplaza TODAS las tecnologías vigentes
    de un ``(licitacion_id, method)`` en cada llamada (ver su docstring), así
    que no puede dejar coexistir dos ``signal_version`` distintas del mismo
    method a propósito. Aquí sí hace falta: ``respuestas_llm_vigentes`` tiene
    que ignorar una versión vieja que aún no se limpió (backfill, escritor
    nuevo -- ver ``LicitacionRepository.etiquetas_tecnologia_no_circulares``)."""
    with connect() as c:
        c.execute(
            "INSERT INTO licitacion_tecnologia_pliego "
            "(licitacion_id, tecnologia, method, score, matched_terms, "
            "evidence_json, signal_version, computed_at) "
            "VALUES (%s, %s, %s, %s, NULL, NULL, %s, %s)",
            (licitacion_id, tecnologia, method, score, signal_version, computed_at),
        )


class TestRespuestasLlmVigentes:
    """``respuestas_llm_vigentes``: la respuesta vigente del LLM (nivel 1 +
    familias) por licitación, para el informe de acuerdo LLM↔humanos (Tarea 6,
    spec §3.5, ``services.ml.acuerdo_llm.medir_acuerdo``)."""

    def test_toma_la_version_vigente_e_ignora_la_version_vieja(self, repo):
        _insert_licitacion("RLV-1")
        # v2 (más antigua): ORACLE -- no debe aparecer en el resultado.
        _insert_tech_row(
            "RLV-1", "ORACLE", signal_version="v2", computed_at="2026-09-01T00:00:00+00:00"
        )
        # v3 (vigente): DESARROLLO + el marcador de nivel 1, misma versión.
        _insert_tech_row(
            "RLV-1",
            "DESARROLLO",
            signal_version="v3",
            computed_at="2026-09-15T00:00:00+00:00",
        )
        _insert_tech_row(
            "RLV-1",
            ES_TI_SENTINEL,
            signal_version="v3",
            computed_at="2026-09-15T00:00:00+00:00",
            score=0.0,
        )

        assert repo.respuestas_llm_vigentes(["RLV-1"]) == {
            "RLV-1": {"es_ti": True, "familias": ["DESARROLLO"], "nombradas": ["DESARROLLO"]}
        }

    def test_sin_evidencia_tapa_el_marcador_y_la_familia_de_su_misma_version(self, repo):
        """Fix round 1: si la versión vigente trae ``SIN_EVIDENCIA_SENTINEL``,
        el LLM no se pronunció en ningún nivel para esta licitación -- ni
        siquiera con el marcador y una familia de score suficiente en esa
        misma versión (misma regla que
        ``LicitacionRepository.etiquetas_tecnologia_no_circulares``)."""
        _insert_licitacion("RLV-2")
        _insert_tech_row(
            "RLV-2", "DESARROLLO", signal_version="v1", computed_at="2026-09-15T00:00:00+00:00"
        )
        _insert_tech_row(
            "RLV-2",
            ES_TI_SENTINEL,
            signal_version="v1",
            computed_at="2026-09-15T00:00:00+00:00",
            score=0.0,
        )
        _insert_tech_row(
            "RLV-2",
            SIN_EVIDENCIA_SENTINEL,
            signal_version="v1",
            computed_at="2026-09-15T00:00:00+00:00",
            score=0.0,
        )

        assert repo.respuestas_llm_vigentes(["RLV-2"]) == {
            "RLV-2": {"es_ti": None, "familias": [], "nombradas": []}
        }


def _keywords(licitacion_id: str, tecnologia: str = "CIBERSEGURIDAD") -> None:
    TecnologiaPliegoRepository().upsert_signals(
        licitacion_id,
        method="keywords",
        signal_version="v1",
        scores={tecnologia: TechSignal(score=1.0, matched_terms=["firma electrónica"])},
    )


def _respuesta_llm(licitacion_id: str, *marcadores: str) -> None:
    TecnologiaPliegoRepository().upsert_signals(
        licitacion_id,
        method="llm_metadata",
        signal_version="llm-meta-v4/m",
        scores={m: TechSignal(score=0.0, evidence=[{"es_ti": False}]) for m in marcadores},
    )


def _ml_tecnologias(licitacion_id: str) -> str | None:
    with connect() as c:
        row = c.execute(
            "SELECT ml_tecnologias FROM licitaciones WHERE id_externo = %s", (licitacion_id,)
        ).fetchone()
    return None if row is None else row[0]


class TestVetoNoEsTi:
    """El pliego administrativo de cualquier contrato nombra «licitación
    electrónica» o «firma electrónica»: si el LLM dijo que la licitación no es
    TI, esas palabras clave no le ponen tecnologías (2026-11-09, un suministro
    de placas solares salía con cuatro)."""

    def test_el_merge_no_recoge_las_palabras_clave_de_una_no_ti(self, repo):
        _insert_licitacion("VETO-1")
        _keywords("VETO-1")
        repo.upsert_signals(
            "VETO-1",
            method="llm",
            signal_version="tender-facts-v9",
            scores={"SAP": TechSignal(score=0.9, evidence=[])},
        )
        _respuesta_llm("VETO-1", NO_ES_TI_SENTINEL)

        con_ids = repo.list_signals_for_merge(min_score=0.5, licitacion_ids=["VETO-1"])
        sin_ids = repo.list_signals_for_merge(min_score=0.5)

        # La ficha del pliego cita su evidencia: esa no se veta.
        assert {(r["tecnologia"], r["method"]) for r in con_ids} == {("SAP", "llm")}
        assert {(r["tecnologia"], r["method"]) for r in sin_ids} == {("SAP", "llm")}

    def test_sin_evidencia_en_la_misma_version_anula_el_veto(self, repo):
        _insert_licitacion("VETO-SE")
        _keywords("VETO-SE")
        _respuesta_llm("VETO-SE", NO_ES_TI_SENTINEL, SIN_EVIDENCIA_SENTINEL)

        rows = repo.list_signals_for_merge(min_score=0.5, licitacion_ids=["VETO-SE"])

        assert {r["tecnologia"] for r in rows} == {"CIBERSEGURIDAD"}

    def test_solo_cuenta_la_version_vigente_del_llm(self, repo):
        _insert_licitacion("VETO-VER")
        _keywords("VETO-VER")
        _insert_tech_row(
            "VETO-VER",
            NO_ES_TI_SENTINEL,
            signal_version="v1",
            computed_at="2026-09-01T00:00:00+00:00",
            score=0.0,
        )
        _insert_tech_row(
            "VETO-VER",
            ES_TI_SENTINEL,
            signal_version="v2",
            computed_at="2026-09-15T00:00:00+00:00",
            score=0.0,
        )

        rows = repo.list_signals_for_merge(min_score=0.5, licitacion_ids=["VETO-VER"])

        assert {r["tecnologia"] for r in rows} == {"CIBERSEGURIDAD"}

    def test_la_pasada_sin_ids_no_repara_una_vetada_sin_fin(self, repo):
        """La palabra clave vetada nunca se estampa ni entra en el resumen; si
        la pasada de cada 4 h la viera, elegiría la licitación en cada corrida
        y la contaría como reparada por su otra señal, ya fundida."""
        _insert_licitacion("VETO-LOOP")
        repo.upsert_signals(
            "VETO-LOOP",
            method="llm",
            signal_version="tender-facts-v9",
            scores={"SAP": TechSignal(score=0.9, evidence=[])},
        )
        merge_doc_signals(licitacion_ids=["VETO-LOOP"])
        _respuesta_llm("VETO-LOOP", NO_ES_TI_SENTINEL)
        _keywords("VETO-LOOP")

        resultado = merge_doc_signals()

        assert resultado["licitaciones_candidatas"] == 0
        assert _ml_tecnologias("VETO-LOOP") == "SAP"

    def test_no_rehace_la_tecnologia_que_otra_senal_repone(self, repo):
        """Si la ficha del pliego también cita la tecnología, el merge la
        vuelve a poner: rehacerla sería un bucle en cada pasada."""
        _insert_licitacion("VETO-DOBLE")
        _keywords("VETO-DOBLE")
        repo.upsert_signals(
            "VETO-DOBLE",
            method="llm",
            signal_version="tender-facts-v9",
            scores={"CIBERSEGURIDAD": TechSignal(score=0.9, evidence=[])},
        )
        merge_doc_signals(licitacion_ids=["VETO-DOBLE"])
        _respuesta_llm("VETO-DOBLE", NO_ES_TI_SENTINEL)

        assert repo.licitaciones_con_etiquetas_vetadas(min_score=0.5) == []

    def test_deshace_lo_fundido_antes_de_la_respuesta_del_llm(self, repo, monkeypatch):
        from unittest.mock import MagicMock

        from services import tech_signal

        _insert_licitacion("VETO-UNDO")
        _keywords("VETO-UNDO")
        merge_doc_signals(licitacion_ids=["VETO-UNDO"])
        assert _ml_tecnologias("VETO-UNDO") == "CIBERSEGURIDAD"
        _respuesta_llm("VETO-UNDO", NO_ES_TI_SENTINEL)
        assert repo.licitaciones_con_etiquetas_vetadas(min_score=0.5) == ["VETO-UNDO"]

        clf = MagicMock()
        clf.predict_batch.side_effect = lambda items: [
            {
                "predicted": [],
                "max_proba": 0.02,
                "principal": None,
                "scores": {"CIBERSEGURIDAD": 0.02},
                "thresholds": {"CIBERSEGURIDAD": 0.5},
            }
            for _ in items
        ]
        clasificador = MagicMock()
        clasificador.load.return_value = clf
        monkeypatch.setattr("services.ml.tech_classifier.TechnologyClassifier", clasificador)

        assert tech_signal.deshacer_etiquetas_vetadas() == 1
        assert not _ml_tecnologias("VETO-UNDO")
        # Idempotente: rehecha, ya no vuelve a salir.
        assert tech_signal.deshacer_etiquetas_vetadas() == 0

    def test_sin_modelo_no_toca_nada(self, repo, monkeypatch):
        from unittest.mock import MagicMock

        from services import tech_signal

        _insert_licitacion("VETO-NOMOD")
        _keywords("VETO-NOMOD")
        merge_doc_signals(licitacion_ids=["VETO-NOMOD"])
        _respuesta_llm("VETO-NOMOD", NO_ES_TI_SENTINEL)
        clasificador = MagicMock()
        clasificador.resolve_artifact.return_value = None
        monkeypatch.setattr("services.ml.tech_classifier.TechnologyClassifier", clasificador)

        assert tech_signal.deshacer_etiquetas_vetadas() == 0
        assert _ml_tecnologias("VETO-NOMOD") == "CIBERSEGURIDAD"

    def test_con_el_clasificador_apagado_no_toca_nada(self, repo, monkeypatch):
        from config import settings
        from services import tech_signal

        _insert_licitacion("VETO-OFF")
        _keywords("VETO-OFF")
        merge_doc_signals(licitacion_ids=["VETO-OFF"])
        _respuesta_llm("VETO-OFF", NO_ES_TI_SENTINEL)
        monkeypatch.setattr(settings, "ML_TECH_ENABLED", False)

        assert tech_signal.deshacer_etiquetas_vetadas() == 0
        assert _ml_tecnologias("VETO-OFF") == "CIBERSEGURIDAD"


class TestVetoDelLlmAlClasificador:
    """El clasificador lee el mismo anuncio que el LLM y aprende de él: una
    etiqueta suya que el LLM descarta sale de ``ml_tecnologias`` y no vuelve al
    puntuar de nuevo. El 2026-12-25 seguían vigentes 462."""

    @pytest.fixture(autouse=True)
    def _clasificador(self, monkeypatch):
        """Predice siempre SAP y GIS, y deja ORACLE por debajo de su umbral."""
        from unittest.mock import MagicMock

        clf = MagicMock()
        clf.predict_batch.side_effect = lambda items: [
            {
                "scores": {"SAP": 0.9, "GIS": 0.8, "ORACLE": 0.1},
                "thresholds": dict.fromkeys(("SAP", "GIS", "ORACLE"), 0.5),
            }
            for _ in items
        ]
        clasificador = MagicMock()
        clasificador.load.return_value = clf
        monkeypatch.setattr("services.ml.tech_classifier.TechnologyClassifier", clasificador)

    @staticmethod
    def _puntuar(licitacion_id: str) -> None:
        from services.ml.classifier_training import precompute_ml_tecnologias

        precompute_ml_tecnologias(licitacion_ids=[licitacion_id])

    @staticmethod
    def _responde(licitacion_id: str, marcador: str, *familias: str) -> None:
        senal = TechSignal(score=0.9, evidence=[])
        TecnologiaPliegoRepository().upsert_signals(
            licitacion_id,
            method="llm_metadata",
            signal_version="llm-meta-v4/m",
            scores={marcador: TechSignal(score=0.0, evidence=[]), **dict.fromkeys(familias, senal)},
        )

    @pytest.mark.parametrize(
        ("keywords", "marcador", "familias", "queda"),
        [
            # «No TI» quita todo, también lo que veían las palabras clave.
            ("SAP", NO_ES_TI_SENTINEL, (), None),
            # Otra familia: se va lo que solo decía el clasificador.
            (None, ES_TI_SENTINEL, ("SAP",), "SAP"),
            # Dos fuentes contra una: la que el anuncio nombra se queda.
            ("GIS", ES_TI_SENTINEL, ("SAP",), "SAP,GIS"),
            # Es TI sin familia: tampoco nombró ninguna de las dos.
            (None, ES_TI_SENTINEL, (), None),
        ],
    )
    def test_quita_lo_que_el_llm_descarta(self, repo, keywords, marcador, familias, queda):
        from services import tech_signal

        _insert_licitacion("VETO-CLF", tecnologia=keywords)
        self._puntuar("VETO-CLF")
        assert _ml_tecnologias("VETO-CLF") == "SAP,GIS"

        self._responde("VETO-CLF", marcador, *familias)
        merge_doc_signals(licitacion_ids=["VETO-CLF"])
        tech_signal.deshacer_etiquetas_vetadas()

        assert _ml_tecnologias("VETO-CLF") == queda
        # Ni sale otra vez en la pasada siguiente ni vuelve al repuntuarla.
        assert repo.licitaciones_con_etiquetas_vetadas(min_score=0.5) == []
        self._puntuar("VETO-CLF")
        merge_doc_signals(licitacion_ids=["VETO-CLF"])
        assert _ml_tecnologias("VETO-CLF") == queda

    @pytest.mark.parametrize("marcadores", [(), (SIN_EVIDENCIA_SENTINEL, ES_TI_SENTINEL)])
    def test_sin_respuesta_no_quita_nada(self, repo, marcadores):
        _insert_licitacion("VETO-CLF0")
        if marcadores:
            _respuesta_llm("VETO-CLF0", *marcadores)
        self._puntuar("VETO-CLF0")

        assert _ml_tecnologias("VETO-CLF0") == "SAP,GIS"
        assert repo.licitaciones_con_etiquetas_vetadas(min_score=0.5) == []

    def test_lo_que_el_llm_nombro_con_dudas_se_queda(self, repo):
        """Con poca confianza no etiqueta, pero tampoco es no nombrarla."""
        _insert_licitacion("VETO-CLF2")
        repo.upsert_signals(
            "VETO-CLF2",
            method="llm_metadata",
            signal_version="llm-meta-v4/m",
            scores={
                ES_TI_SENTINEL: TechSignal(score=0.0, evidence=[]),
                "SAP": TechSignal(score=0.9, evidence=[]),
                "GIS": TechSignal(score=0.3, evidence=[]),
            },
        )
        self._puntuar("VETO-CLF2")

        assert _ml_tecnologias("VETO-CLF2") == "SAP,GIS"
        assert repo.licitaciones_con_etiquetas_vetadas(min_score=0.5) == []

    @pytest.mark.parametrize(
        ("tecnologia", "secundarias"), [("GIS", None), ("ORACLE", '["GIS", "BI"]')]
    )
    def test_lo_que_confirmo_una_persona_se_queda(self, repo, tecnologia, secundarias):
        from db.database import connect

        _insert_licitacion("VETO-CLF3")
        self._puntuar("VETO-CLF3")
        with connect() as c:
            c.execute(
                "INSERT INTO ml_feedback (expediente, relevante, tecnologia, "
                "tecnologias_secundarias, source, created_at) "
                "VALUES ('VETO-CLF3', 1, %s, %s, 'revision_ti', '2026-12-01T00:00:00+00:00')",
                (tecnologia, secundarias),
            )
        self._responde("VETO-CLF3", ES_TI_SENTINEL, "SAP")

        assert repo.licitaciones_con_etiquetas_vetadas(min_score=0.5) == []
        self._puntuar("VETO-CLF3")
        assert _ml_tecnologias("VETO-CLF3") == "SAP,GIS"

    def test_lo_que_sostiene_el_pliego_no_se_rehace(self, repo):
        """Las palabras clave del pliego ven un texto que el LLM no leyó: solo
        las anula un «no TI»."""
        _insert_licitacion("VETO-CLF1")
        self._puntuar("VETO-CLF1")
        _keywords("VETO-CLF1", "GIS")
        self._responde("VETO-CLF1", ES_TI_SENTINEL, "SAP")
        merge_doc_signals(licitacion_ids=["VETO-CLF1"])

        assert repo.licitaciones_con_etiquetas_vetadas(min_score=0.5) == []
        assert _ml_tecnologias("VETO-CLF1") == "GIS,SAP"
