"""La señal de tecnología por pliego contra Postgres: repositorio, fase del job y endpoint.

La aritmética del merge vive en ``tests/test_tech_signal.py``. ``_filas_a_escribir`` y
``_respuesta_desde_filas_vigentes`` son puras, pero se prueban aquí, junto al repositorio
que las usa.
"""

from __future__ import annotations

import threading
from contextvars import copy_context
from typing import Any
from unittest.mock import MagicMock

import pytest

from config import settings
from db.database import DocumentoReferencia, connect
from db.repositories.aggregates import AggregateRepository
from db.repositories.documentos import DocumentosRepository
from db.repositories.ml_dataset import guardar_scores_tecnologia
from db.repositories.tecnologia_pliego import (
    ES_TI_SENTINEL,
    NO_ES_TI_SENTINEL,
    NO_SIGNAL_SENTINEL,
    SIN_EVIDENCIA_SENTINEL,
    TechSignal,
    TecnologiaPliegoRepository,
    _filas_a_escribir,
    _respuesta_desde_filas_vigentes,
    bloquear_licitaciones,
    guardar_scores,
)
from scheduler.jobs.documentos_embeddings import _run_tech_signal_phase
from services.ml.classifier_training import precompute_ml_tecnologias
from services.tech_signal import (
    _build_merge_result,
    deshacer_etiquetas_vetadas,
    merge_doc_signals,
)
from tests.escenarios import sembrar_licitacion

_ANTES = "2026-08-01T00:00:00+00:00"


@pytest.mark.parametrize(
    ("scores", "sin_evidencia", "escritas"),
    [
        ({"SAP": 0.9}, False, {"SAP": 0.9}),
        ({}, False, {NO_SIGNAL_SENTINEL: 0.0}),
        # El marcador de nivel 1 y «sin evidencia» son respuestas independientes.
        ({ES_TI_SENTINEL: 0.0}, True, {ES_TI_SENTINEL: 0.0, SIN_EVIDENCIA_SENTINEL: 0.0}),
        ({NO_ES_TI_SENTINEL: 0.0}, False, {NO_ES_TI_SENTINEL: 0.0}),
    ],
)
def test_filas_a_escribir(
    scores: dict[str, float], sin_evidencia: bool, escritas: dict[str, float]
) -> None:
    senales = {t: TechSignal(score=s, evidence=[{"es_ti": True}]) for t, s in scores.items()}

    filas = _filas_a_escribir(senales, sin_evidencia=sin_evidencia)

    assert {t: s.score for t, s in filas.items()} == escritas
    assert {t: filas[t] for t in senales} == senales


@pytest.mark.parametrize(
    ("filas", "es_ti", "familias", "nombradas"),
    [
        ({ES_TI_SENTINEL: 0.0, "DESARROLLO": 0.9}, True, ["DESARROLLO"], ["DESARROLLO"]),
        ({NO_ES_TI_SENTINEL: 0.0}, False, [], []),
        # Sin evidencia el LLM no se pronunció en ningún nivel: tapa lo demás.
        ({ES_TI_SENTINEL: 0.0, SIN_EVIDENCIA_SENTINEL: 0.0}, None, [], []),
        ({ES_TI_SENTINEL: 0.0, "DESARROLLO": 0.9, SIN_EVIDENCIA_SENTINEL: 0.0}, None, [], []),
        (
            {ES_TI_SENTINEL: 0.0, "DESARROLLO": 0.9, "ORACLE": 0.3},
            True,
            ["DESARROLLO"],
            ["DESARROLLO", "ORACLE"],
        ),
        ({"DESARROLLO": 0.9}, None, ["DESARROLLO"], ["DESARROLLO"]),
    ],
)
def test_respuesta_desde_filas_vigentes(
    filas: dict[str, float], es_ti: bool | None, familias: list[str], nombradas: list[str]
) -> None:
    assert _respuesta_desde_filas_vigentes(list(filas.items()), min_score=0.5) == {
        "es_ti": es_ti,
        "familias": familias,
        "nombradas": nombradas,
    }


def _licitacion(licitacion_id: str = "L1", **campos: Any) -> None:
    sembrar_licitacion(licitacion_id, f"Contrato {licitacion_id}", **campos)


def _con_documento(texto: str, *, licitacion_id: str = "L1", tipo: str = "technical") -> None:
    """Licitación con un documento ``extracted`` de una página."""
    _licitacion(licitacion_id)
    _extraer(licitacion_id, tipo, texto)


def _extraer(licitacion_id: str, tipo: str, texto: str) -> None:
    docs = DocumentosRepository()
    uri = f"https://x/{licitacion_id}-{tipo}.pdf"
    docs.upsert_meta(licitacion_id, [DocumentoReferencia(tipo=tipo, uri=uri)])
    doc = docs.list_pendientes()[0]
    docs.mark_extracted(doc["id"], texto=texto, sha256=f"h-{tipo}", pages=[texto])


def _senales(
    scores: dict[str, float],
    *,
    licitacion_id: str = "L1",
    method: str = "keywords",
    version: str = "v1",
    sin_evidencia: bool = False,
) -> int:
    return TecnologiaPliegoRepository().upsert_signals(
        licitacion_id,
        method=method,
        signal_version=version,
        scores={t: TechSignal(score=s, matched_terms=[t.lower()]) for t, s in scores.items()},
        sin_evidencia=sin_evidencia,
    )


def _responde_llm(*marcadores: str, **familias: float) -> None:
    _senales({**dict.fromkeys(marcadores, 0.0), **familias}, method="llm_metadata")


def _filas_ml(*filas: tuple[str, str, float, float]) -> None:
    """Filas ``(licitación, tecnología, probabilidad, umbral)`` del clasificador."""
    with connect() as c:
        c.executemany(
            "INSERT INTO licitacion_tecnologia_score "
            "(licitacion_id, tecnologia, probabilidad, threshold_aplicado, computed_at) "
            "VALUES (%s, %s, %s, %s, %s)",
            [(*fila, _ANTES) for fila in filas],
        )


def _fila_senal(tecnologia: str, version: str, dia: int, score: float = 0.0) -> None:
    """Fila directa del LLM: ``upsert_signals`` no deja convivir dos versiones, y las
    lecturas tienen que ignorar una vieja que aún no se limpió."""
    with connect() as c:
        c.execute(
            "INSERT INTO licitacion_tecnologia_pliego "
            "(licitacion_id, tecnologia, method, score, signal_version, computed_at) "
            "VALUES ('L1', %s, 'llm_metadata', %s, %s, %s)",
            (tecnologia, score, version, f"2026-09-{dia:02d}T00:00:00+00:00"),
        )


def _consulta(sql: str) -> list[tuple[Any, ...]]:
    with connect() as c:
        return [tuple(f) for f in c.execute(sql).fetchall()]


def _resumen(licitacion_id: str = "L1") -> tuple[Any, ...]:
    """``(ml_tecnologias, ml_tech_principal, ml_proba_max)``."""
    with connect() as c:
        return tuple(
            c.execute(
                "SELECT ml_tecnologias, ml_tech_principal, ml_proba_max "
                "FROM licitaciones WHERE id_externo = %s",
                (licitacion_id,),
            ).fetchone()
        )


@pytest.fixture
def repo(tmp_db) -> TecnologiaPliegoRepository:
    return TecnologiaPliegoRepository()


class TestUpsertSignals:
    def test_repuntuar_conserva_merged_at_y_borra_lo_que_ya_no_detecta(self, repo):
        """Un DELETE+INSERT ciego reemitía el evento de auditoría en cada bump de versión."""
        _licitacion()
        _senales({"SAP": 0.9, "ORACLE": 0.6})
        merge_doc_signals(licitacion_ids=["L1"])
        antes = repo.list_signals_for_merge(min_score=0.6, licitacion_ids=["L1"])
        fusionada = next(r["merged_at"] for r in antes if r["tecnologia"] == "SAP")
        assert fusionada is not None

        _senales({"SAP": 0.92}, version="v2")

        assert [r["tecnologia"] for r in repo.list_for_licitacion("L1")] == ["SAP"]
        (despues,) = repo.list_signals_for_merge(min_score=0.0, licitacion_ids=["L1"])
        assert despues["merged_at"] == fusionada
        assert (despues["score"], despues["signal_version"]) == (0.92, "v2")

    def test_los_sentinels_no_se_leen_y_uno_reemplaza_al_otro(self, repo):
        _licitacion()

        assert _senales({}, method="llm_metadata", sin_evidencia=True) == 0

        assert repo.list_for_licitacion("L1") == []
        assert repo.list_metadata_pending_llm_signal(prefijo_version="v1") == []
        sql = "SELECT tecnologia, score, signal_version FROM licitacion_tecnologia_pliego"
        assert _consulta(sql) == [(SIN_EVIDENCIA_SENTINEL, 0.0, "v1")]

        _senales({}, method="llm_metadata", version="v2")

        assert _consulta(sql) == [(NO_SIGNAL_SENTINEL, 0.0, "v2")]

    def test_keywords_and_llm_coexist_for_the_same_licitacion(self, repo):
        _licitacion()
        _senales({"SAP": 0.6})
        _senales({"SAP": 0.95}, method="llm")
        assert {r["method"] for r in repo.list_for_licitacion("L1")} == {"keywords", "llm"}

    def test_stamp_merged_only_updates_rows_that_were_still_null(self, repo):
        _licitacion()
        _senales({"SAP": 0.9})
        for cuando in (_ANTES, "2026-08-02T00:00:00+00:00"):
            repo.stamp_merged([("L1", "SAP", "keywords")], merged_at=cuando)

        (fila,) = repo.list_signals_for_merge(min_score=0.0, licitacion_ids=["L1"])
        assert fila["merged_at"] == _ANTES


class TestMergePorLotes:
    def test_each_licitacion_gets_its_own_signal_not_its_neighbours(self, repo):
        """Cruzar el estado de una licitación con el de otra solo se ve contra BD real."""
        ids = ["GANA-ML", "NUEVA", "GANA-PLIEGO", "BAJO-UMBRAL"]
        for licitacion_id in ids:
            _licitacion(licitacion_id)
        _filas_ml(
            ("GANA-ML", "SAP", 0.95, 0.5),
            ("GANA-PLIEGO", "ORACLE", 0.60, 0.5),
            # Nunca cruzó su umbral: no puede salir como principal ni en el CSV.
            ("BAJO-UMBRAL", "SAP", 0.45, 0.5),
        )
        _senales({"META4": 0.8}, licitacion_id="GANA-ML")
        _senales({"DOCKER": 0.7}, licitacion_id="NUEVA")
        _senales({"META4": 0.9}, method="llm_metadata", licitacion_id="GANA-PLIEGO")
        _senales({"DOCKER": 0.6}, licitacion_id="BAJO-UMBRAL")

        result = merge_doc_signals()

        assert (result["licitaciones_merged"], result["errors"]) == (4, 0)
        assert {i: _resumen(i)[:2] for i in ids} == {
            "GANA-ML": ("SAP,META4", "SAP"),
            "NUEVA": ("DOCKER", "DOCKER"),
            "GANA-PLIEGO": ("META4,ORACLE", "META4"),
            "BAJO-UMBRAL": ("DOCKER", "DOCKER"),
        }
        # Lo que el pliego no toca conserva su umbral ML y su fecha de cálculo.
        assert _consulta(
            "SELECT probabilidad, threshold_aplicado, computed_at FROM licitacion_tecnologia_score "
            "WHERE licitacion_id = 'GANA-ML' AND tecnologia = 'SAP'"
        ) == [(0.95, 0.5, _ANTES)]

    @pytest.mark.parametrize("chunk_size", [2, 100])
    def test_una_licitacion_mala_no_se_lleva_su_chunk(self, repo, chunk_size):
        """Ni la que revienta en ``compute`` ni la que no existe, cuya clave foránea
        tumbaría la transacción de sus vecinas."""
        ids = [f"L{i}" for i in range(5)]
        for licitacion_id in [*ids, "L0-ROTA"]:
            _licitacion(licitacion_id)

        def _compute(licitacion_id: str, state: dict[str, Any]) -> dict[str, Any]:
            if licitacion_id == "L0-ROTA":
                raise KeyError("SAP")
            return _build_merge_result(state, {"META4": 0.8}, threshold_aplicado=0.5)

        outcome = repo.merge_many_with_lock(
            [*ids, "L0-ROTA", "L1-NO-EXISTE"], _compute, chunk_size=chunk_size
        )

        assert set(outcome.results) == set(ids)
        assert set(outcome.errors) == {"L0-ROTA", "L1-NO-EXISTE"}
        assert outcome.errors["L0-ROTA"] == "KeyError: 'SAP'"
        assert {_resumen(i)[0] for i in ids} == {"META4"}

    def test_una_etiqueta_del_csv_sin_fila_de_score_se_adopta(self, repo):
        """La ingesta escribe el CSV sin filas de score: el trigger la conserva porque el
        merge la adopta, y el resumen es el que calcula ``_build_merge_result``."""
        _licitacion(ml_tecnologias="SAP")
        _senales({"META4": 0.8})

        assert merge_doc_signals(licitacion_ids=["L1"]) == {
            "licitaciones_merged": 1,
            "events_emitted": 1,
            "errors": 0,
            "licitaciones_candidatas": 1,
            "licitaciones_reparadas": 0,
        }
        assert _resumen() == ("META4,SAP", "META4", pytest.approx(0.54))

    def test_guardar_scores_salta_la_licitacion_que_ya_no_existe(self, repo):
        """La ingesta puede borrarla entre la lectura del lote y la escritura."""
        _licitacion()
        guardar_scores_tecnologia(
            scores=[("L1", "SAP", 0.9, 0.5), ("BORRADA", "SAP", 0.9, 0.5)],
            sin_score=[],
            reemplazar=["L1", "BORRADA"],
        )

        assert _consulta("SELECT licitacion_id, tecnologia FROM licitacion_tecnologia_score") == [
            ("L1", "SAP")
        ]


@pytest.mark.schema_propio  # cambia la función por otra que cuenta
def test_un_lote_de_scores_deriva_el_resumen_una_sola_vez(repo: Any) -> None:
    """Fila a fila, cada tecnología recalculaba el resumen de su licitación entera."""
    for licitacion_id in ("L1", "L2", "VACIADA"):
        _licitacion(licitacion_id)
    _filas_ml(("L1", "GIS", 0.9, 0.5), ("VACIADA", "GIS", 0.8, 0.5))
    with connect() as c:
        # Cada derivación deja una fila: se cuentan las llamadas reales.
        c.execute("CREATE TABLE derivaciones (ids text[])")
        c.execute("ALTER FUNCTION lts_derivar_ml(text[]) RENAME TO lts_derivar_ml_real")
        c.execute(
            "CREATE FUNCTION lts_derivar_ml(p_ids text[]) RETURNS integer LANGUAGE sql AS "
            "$$ INSERT INTO derivaciones VALUES (p_ids); SELECT lts_derivar_ml_real(p_ids) $$"
        )

    guardar_scores_tecnologia(
        scores=[
            ("L1", "SAP", 0.6, 0.5),
            ("L1", "ORACLE", 0.7, 0.5),
            ("L1", "SAP", 0.9, 0.5),  # repetida: gana la última
            ("L2", "META4", 0.8, 0.5),
        ],
        sin_score=[],
        reemplazar=["L1", "VACIADA"],
    )

    assert _consulta("SELECT count(*) FROM derivaciones") == [(1,)]
    assert _consulta("SELECT id_externo, ml_tecnologias FROM licitaciones ORDER BY id_externo") == [
        ("L1", "SAP,ORACLE"),
        ("L2", "META4"),
        ("VACIADA", None),
    ]


def test_dos_escritores_a_la_vez_no_se_pisan_el_resumen(repo: Any) -> None:
    """El segundo espera al primero: sin ver su SAP, dejaba el resumen solo con GIS."""
    _licitacion()
    segundo = threading.Thread(
        target=copy_context().run,
        args=(guardar_scores_tecnologia,),
        kwargs={"scores": [("L1", "GIS", 0.8, 0.5)], "sin_score": []},
    )
    with connect() as c:
        bloquear_licitaciones(c, ["L1"])
        guardar_scores(c, [("L1", "SAP", 0.9, 0.5)])
        segundo.start()
        segundo.join(0.5)
        assert segundo.is_alive()
    segundo.join(10)

    assert _resumen()[0] == "SAP,GIS"


@pytest.mark.parametrize(
    ("filas", "csv", "principal", "proba_max"),
    [
        ([("SAP", 0.9, 0.5), ("ORACLE", 0.7, 0.6), ("META4", 0.4, 0.5)], "SAP,ORACLE", "SAP", 0.9),
        ([("SAP", 0.3, 0.5), ("ORACLE", 0.2, 0.5)], None, None, 0.3),
    ],
    ids=["solo-las-que-cruzan-su-umbral", "sin-predichas-el-maximo-de-todas"],
)
def test_el_trigger_deriva_el_resumen(repo, filas, csv, principal, proba_max):
    """``trg_lts_derivar_ml`` (v136). Al borrar las filas conserva ``ml_proba_max``: es la
    marca de «ya puntuada» que evita reseleccionarla."""
    _licitacion()
    _filas_ml(*(("L1", *fila) for fila in filas))
    assert _resumen() == (csv, principal, pytest.approx(proba_max))

    with connect() as c:
        c.execute("DELETE FROM licitacion_tecnologia_score")
    assert _resumen() == (None, None, pytest.approx(proba_max))


_PLIEGO = {"ADMIN_ELECTRONICA": 6, "CIBERSEGURIDAD": 9, "CLOUD_INFRA": 7}


@pytest.mark.parametrize(
    ("clasificador", "anuncio", "ficha", "principal"),
    [
        ({}, {}, {}, "CIBERSEGURIDAD"),
        ({}, {}, {"ORACLE": 0.9}, "ORACLE"),
        ({"CLOUD_INFRA": 0.8}, {}, {"ORACLE": 0.9}, "CLOUD_INFRA"),
        ({"ADMIN_ELECTRONICA": 0.72}, {"GIS": 0.85}, {"ORACLE": 0.9}, "GIS"),
    ],
    ids=["mas-terminos", "ficha", "titulo", "anuncio"],
)
def test_la_principal_es_lo_que_se_compra_no_lo_que_mas_sale_en_el_pliego(
    repo, clasificador, anuncio, ficha, principal
):
    """Un pliego largo nombra varias a score 1,0 y ganaba la primera del abecedario."""
    _licitacion()
    _filas_ml(*(("L1", t, p, 0.6) for t, p in clasificador.items()))
    _senales(anuncio, method="llm_metadata")
    _senales(ficha, method="llm")
    repo.upsert_signals(
        "L1",
        method="keywords",
        signal_version="v1",
        scores={
            t: TechSignal(score=1.0, matched_terms=[f"termino {i}" for i in range(n)])
            for t, n in _PLIEGO.items()
        },
    )

    merge_doc_signals(licitacion_ids=["L1"])

    etiquetas, elegida, _ = _resumen()
    assert elegida == principal
    # Solo cambia el orden: no entra ni sale ninguna, y otra pasada deja lo mismo.
    assert set(etiquetas.split(",")) == {*clasificador, *anuncio, *ficha, *_PLIEGO}
    merge_doc_signals(licitacion_ids=["L1"])
    assert _resumen()[:2] == (etiquetas, elegida)
    assert merge_doc_signals()["licitaciones_candidatas"] == 0
    # La fuerza en el Radar sale del score de la señal, que no se toca.
    assert AggregateRepository().tech_signal_by_ids(["L1"]) == {"L1": 1.0}


class TestSeleccionParaPuntuar:
    def test_pendiente_es_tener_documentos_y_no_senal_de_la_version_vigente(self, repo):
        _con_documento("contenido sin tecnología detectable")
        _licitacion("SIN-DOCUMENTOS")
        assert repo.list_licitaciones_pending_signal(signal_version="v1") == ["L1"]

        assert _senales({}) == 0

        assert repo.list_for_licitacion("L1") == []
        assert repo.list_licitaciones_pending_signal(signal_version="v1") == []
        assert repo.list_licitaciones_pending_signal(signal_version="v2") == ["L1"]

    def test_un_documento_extraido_despues_de_la_senal_la_reabre(self, repo):
        """La cola baja el PCAP antes que los anexos, a veces en otra noche."""
        _con_documento("algo", tipo="legal")
        _senales({})
        with connect() as c:
            c.execute("UPDATE licitacion_tecnologia_pliego SET computed_at = %s", (_ANTES,))
        _extraer("L1", "additional", "anexo")

        assert repo.list_licitaciones_pending_signal(signal_version="v1") == ["L1"]
        _senales({})
        assert repo.list_licitaciones_pending_signal(signal_version="v1") == []

    def test_obsoleta_es_solo_lo_fundible_de_otra_version(self, repo):
        for licitacion_id, scores, version in (
            ("OBSOLETA", {"SAP": 0.8}, "v1"),
            ("BAJO-CORTE", {"SAP": 0.2}, "v1"),
            ("VIGENTE", {"SAP": 0.8}, "v2"),
            ("SIN-SENAL", {}, "v1"),
        ):
            _licitacion(licitacion_id)
            _senales(scores, licitacion_id=licitacion_id, version=version)

        obsoletas = repo.licitaciones_con_senal_obsoleta(signal_version="v2", min_score=0.5)
        assert obsoletas == ["OBSOLETA"]

    def test_los_shards_se_reparten_sin_solaparse(self, repo):
        ids = [f"SHD-{i}" for i in range(12)]
        for licitacion_id in ids:
            _licitacion(licitacion_id)
            _senales({"SAP": 0.8}, licitacion_id=licitacion_id)

        repartidas = [
            licitacion_id
            for shard in range(3)
            for licitacion_id in repo.licitaciones_con_senal_obsoleta(
                signal_version="v2", min_score=0.5, shard=shard, shards=3
            )
        ]

        assert sorted(repartidas) == sorted(ids)


class TestListSignalsForMerge:
    def test_filters_by_min_score_and_licitacion_ids(self, repo):
        for licitacion_id in ("L1", "L2"):
            _licitacion(licitacion_id)
            _senales({"SAP": 0.9, "ORACLE": 0.2}, licitacion_id=licitacion_id)

        todas = repo.list_signals_for_merge(min_score=0.5)
        una = repo.list_signals_for_merge(min_score=0.5, licitacion_ids=["L1"])

        assert [(r["licitacion_id"], r["tecnologia"]) for r in todas] == [
            ("L1", "SAP"),
            ("L2", "SAP"),
        ]
        assert [(r["licitacion_id"], r["tecnologia"]) for r in una] == [("L1", "SAP")]

    def test_without_ids_returns_all_rows_of_a_candidate_licitacion(self, repo):
        """Con la ya fusionada de menos, el merge recalcularía otro CSV."""
        _licitacion()
        _senales({"META4": 0.8})
        merge_doc_signals(licitacion_ids=["L1"])
        _senales({"SAP": 0.9}, method="llm")

        rows = repo.list_signals_for_merge(min_score=0.5)

        assert {(r["tecnologia"], r["method"]) for r in rows} == {
            ("META4", "keywords"),
            ("SAP", "llm"),
        }

    @pytest.mark.parametrize("licitacion_ids", [["L1"], None])
    def test_los_sentinels_no_entran_al_merge_aunque_pasen_el_umbral(self, repo, licitacion_ids):
        """Con ``PLIEGO_TECH_MIN_SCORE=0`` habrían acabado en ``ml_tecnologias``."""
        _licitacion()
        _responde_llm(ES_TI_SENTINEL, SAP=0.9)
        _senales({})

        rows = repo.list_signals_for_merge(min_score=0.0, licitacion_ids=licitacion_ids)

        assert {r["tecnologia"] for r in rows} == {"SAP"}


class TestPasadaSinIds:
    @pytest.mark.parametrize(
        ("pisado", "reparado"),
        [((None, None, None), "META4"), (("SAP", 0.7, "SAP"), "META4,SAP")],
        ids=["resumen-a-null", "resumen-sin-la-tecnologia"],
    )
    def test_repara_el_resumen_perdido_sin_reemitir_el_evento(self, repo, pisado, reparado):
        _licitacion()
        _senales({"META4": 0.8})
        assert merge_doc_signals(licitacion_ids=["L1"])["events_emitted"] == 1
        assert _resumen()[0] == "META4"
        with connect() as c:
            # Lo que haría un ``precompute_ml_tecnologias(force=True)``.
            c.execute(
                "UPDATE licitaciones SET ml_tecnologias = %s, ml_proba_max = %s, "
                "ml_tech_principal = %s",
                pisado,
            )

        segunda = merge_doc_signals()

        assert segunda["events_emitted"] == 0
        assert segunda["licitaciones_candidatas"] == 1
        assert segunda["licitaciones_reparadas"] == 1
        assert _resumen()[0] == reparado

    def test_repone_lo_que_se_leyo_en_el_anuncio_aunque_no_falte_la_etiqueta(self, repo):
        """Tras un ``precompute(force=True)`` el clasificador ya ponía las dos etiquetas: el
        resumen no perdía ninguna y la principal se quedaba con su orden, no con lo leído."""
        _licitacion()
        _responde_llm(RRHH_NOMINA=0.95, CLOUD_INFRA=0.7)
        merge_doc_signals(licitacion_ids=["L1"])
        guardar_scores_tecnologia(
            scores=[("L1", "RRHH_NOMINA", 0.4, 0.3), ("L1", "CLOUD_INFRA", 0.8, 0.35)],
            sin_score=[],
            reemplazar=["L1"],
        )
        assert _resumen()[:2] == ("CLOUD_INFRA,RRHH_NOMINA", "CLOUD_INFRA")

        assert merge_doc_signals()["licitaciones_reparadas"] == 1

        assert _resumen()[:2] == ("RRHH_NOMINA,CLOUD_INFRA", "RRHH_NOMINA")
        assert merge_doc_signals()["licitaciones_candidatas"] == 0

    def test_only_touches_licitaciones_that_need_it(self, repo):
        for licitacion_id in ("FUSIONADA", "PENDIENTE"):
            _licitacion(licitacion_id)
            _senales({"META4": 0.8}, licitacion_id=licitacion_id)
        merge_doc_signals(licitacion_ids=["FUSIONADA"])
        with connect() as c:
            c.execute("UPDATE licitacion_tecnologia_score SET computed_at = %s", (_ANTES,))

        assert merge_doc_signals() == {
            "licitaciones_merged": 1,
            "events_emitted": 1,
            "errors": 0,
            "licitaciones_candidatas": 1,
            "licitaciones_reparadas": 0,
        }
        calculado = dict(
            _consulta("SELECT licitacion_id, computed_at FROM licitacion_tecnologia_score")
        )
        assert calculado["FUSIONADA"] == _ANTES
        assert calculado["PENDIENTE"] != _ANTES
        assert _resumen("PENDIENTE")[0] == "META4"


class TestTechSignalJobPhase:
    def test_scores_pending_merges_the_batch_and_is_idempotent(self, repo):
        _con_documento("Implantación y mantenimiento de SAP S/4HANA. Migración a SAP HANA.")

        primera = _run_tech_signal_phase()
        segunda = _run_tech_signal_phase()

        assert (primera["scored"], primera["error"], primera["merged"]) == (1, 0, 1)
        assert "SAP" in _resumen()[0]
        assert (segunda["scored"], segunda["no_signal"]) == (0, 0)

    def test_documents_without_tech_mentions_do_not_block_the_batch(self, repo):
        _con_documento("El plazo de ejecución será de doce meses naturales.", tipo="legal")

        counts = _run_tech_signal_phase()

        assert (counts["scored"], counts["no_signal"]) == (0, 1)


class TestTecnologiasEndpoint:
    URL = "/api/v1/licitaciones/L1/tecnologias"

    def test_consolida_solo_lo_que_cada_fuente_predice(self, client, auth):
        _licitacion(tecnologia="SAP")
        _filas_ml(("L1", "SAP", 0.92, 0.5), ("L1", "ORACLE", 0.12, 0.5))
        _senales({"META4": 0.75, "CLOUD_INFRA": 0.34})
        _responde_llm(GIS=0.9)

        r = client.get(self.URL, headers=auth)

        assert r.status_code == 200
        por_tec = {item["tecnologia"]: item for item in r.json()["items"]}
        assert set(por_tec) == {"SAP", "META4"}
        assert por_tec["SAP"]["en_titulo"] is True
        assert por_tec["SAP"]["ml_probabilidad"] == 0.92
        assert por_tec["META4"]["en_titulo"] is False
        assert por_tec["META4"]["pliego_keywords_score"] == 0.75
        assert por_tec["META4"]["pliego_keywords_terms"] == ["meta4"]

    def test_unknown_licitacion_and_missing_auth(self, client, auth):
        assert client.get(self.URL, headers=auth).status_code == 404
        _licitacion()
        assert client.get(self.URL).status_code in (401, 403)

    @pytest.mark.parametrize("con_sentinels", [False, True])
    def test_sin_senal_no_hay_tecnologias(self, client, auth, con_sentinels):
        _licitacion()
        if con_sentinels:
            _senales({})
            _senales({}, method="llm_metadata", sin_evidencia=True)

        r = client.get(self.URL, headers=auth)

        assert r.status_code == 200
        assert r.json()["items"] == []


def test_los_sentinels_no_cuentan_para_la_fuerza_que_usa_el_radar(repo):
    _licitacion("L1")
    _licitacion("L2")
    _senales({})
    _senales({}, method="llm_metadata", sin_evidencia=True)
    _senales({"SAP": 0.8}, method="llm_metadata", licitacion_id="L2")

    assert AggregateRepository().tech_signal_by_ids(["L1", "L2"]) == {"L2": 0.8}


class TestRespuestasLlmVigentes:
    def test_toma_la_version_vigente_e_ignora_la_version_vieja(self, repo):
        _licitacion()
        _fila_senal("ORACLE", "v2", dia=1, score=0.9)
        _fila_senal("DESARROLLO", "v3", dia=15, score=0.9)
        _fila_senal(ES_TI_SENTINEL, "v3", dia=15)

        assert repo.respuestas_llm_vigentes(["L1"]) == {
            "L1": {"es_ti": True, "familias": ["DESARROLLO"], "nombradas": ["DESARROLLO"]}
        }

    def test_sin_evidencia_tapa_el_marcador_y_la_familia_de_su_misma_version(self, repo):
        _licitacion()
        _senales(
            {"DESARROLLO": 0.9, ES_TI_SENTINEL: 0.0}, method="llm_metadata", sin_evidencia=True
        )

        assert repo.respuestas_llm_vigentes(["L1"]) == {
            "L1": {"es_ti": None, "familias": [], "nombradas": []}
        }


@pytest.fixture
def clasificador(monkeypatch) -> MagicMock:
    """Doble de ``TechnologyClassifier``; ``scores`` es lo que predice, con umbral 0,5."""
    doble = MagicMock()
    doble.scores = {"SAP": 0.9, "GIS": 0.8, "ORACLE": 0.1}
    doble.load.return_value.predict_batch.side_effect = lambda items: [
        {"scores": doble.scores, "thresholds": dict.fromkeys(doble.scores, 0.5)} for _ in items
    ]
    monkeypatch.setattr("services.ml.tech_classifier.TechnologyClassifier", doble)
    return doble


class TestVetoNoEsTi:
    """El pliego administrativo de cualquier contrato nombra «firma electrónica»: si el
    LLM dijo que no es TI, esas palabras clave no le ponen tecnologías."""

    @pytest.fixture(autouse=True)
    def _palabras_clave(self, repo):
        _licitacion()
        _senales({"CIBERSEGURIDAD": 1.0})

    @pytest.mark.parametrize("licitacion_ids", [["L1"], None])
    def test_el_merge_no_recoge_las_palabras_clave_de_una_no_ti(self, repo, licitacion_ids):
        _senales({"SAP": 0.9}, method="llm")
        _responde_llm(NO_ES_TI_SENTINEL)

        rows = repo.list_signals_for_merge(min_score=0.5, licitacion_ids=licitacion_ids)

        # La ficha del pliego cita su evidencia: esa no se veta.
        assert {(r["tecnologia"], r["method"]) for r in rows} == {("SAP", "llm")}

    def test_sin_evidencia_en_la_misma_version_anula_el_veto(self, repo):
        _responde_llm(NO_ES_TI_SENTINEL, SIN_EVIDENCIA_SENTINEL)

        rows = repo.list_signals_for_merge(min_score=0.5, licitacion_ids=["L1"])

        assert {r["tecnologia"] for r in rows} == {"CIBERSEGURIDAD"}

    def test_solo_cuenta_la_version_vigente_del_llm(self, repo):
        _fila_senal(NO_ES_TI_SENTINEL, "v1", dia=1)
        _fila_senal(ES_TI_SENTINEL, "v2", dia=15)

        rows = repo.list_signals_for_merge(min_score=0.5, licitacion_ids=["L1"])

        assert {r["tecnologia"] for r in rows} == {"CIBERSEGURIDAD"}

    def test_la_pasada_sin_ids_no_repara_una_vetada_sin_fin(self, repo):
        """La palabra clave vetada nunca se estampa ni entra en el resumen."""
        _senales({"SAP": 0.9}, method="llm")
        _responde_llm(NO_ES_TI_SENTINEL)
        merge_doc_signals(licitacion_ids=["L1"])

        assert merge_doc_signals()["licitaciones_candidatas"] == 0
        assert _resumen()[0] == "SAP"

    def test_no_rehace_la_tecnologia_que_otra_senal_repone(self, repo):
        """Si la ficha del pliego también la cita, rehacerla sería un bucle."""
        _senales({"CIBERSEGURIDAD": 0.9}, method="llm")
        merge_doc_signals(licitacion_ids=["L1"])
        _responde_llm(NO_ES_TI_SENTINEL)

        assert repo.licitaciones_con_etiquetas_vetadas(min_score=0.5) == []

    def test_deshace_lo_fundido_antes_de_la_respuesta_del_llm(self, repo, clasificador):
        clasificador.scores = {"CIBERSEGURIDAD": 0.02}
        merge_doc_signals(licitacion_ids=["L1"])
        assert _resumen()[0] == "CIBERSEGURIDAD"
        _responde_llm(NO_ES_TI_SENTINEL)
        assert repo.licitaciones_con_etiquetas_vetadas(min_score=0.5) == ["L1"]

        assert deshacer_etiquetas_vetadas() == 1
        assert not _resumen()[0]
        assert deshacer_etiquetas_vetadas() == 0

    @pytest.mark.parametrize("motivo", ["sin-modelo", "apagado"])
    def test_sin_clasificador_no_toca_nada(self, repo, clasificador, monkeypatch, motivo):
        if motivo == "sin-modelo":
            clasificador.resolve_artifact.return_value = None
        else:
            monkeypatch.setattr(settings, "ML_TECH_ENABLED", False)
        merge_doc_signals(licitacion_ids=["L1"])
        _responde_llm(NO_ES_TI_SENTINEL)

        assert deshacer_etiquetas_vetadas() == 0
        assert _resumen()[0] == "CIBERSEGURIDAD"


@pytest.mark.usefixtures("clasificador")
class TestVetoDelLlmAlClasificador:
    """El clasificador aprende del LLM y lee el mismo anuncio: una etiqueta suya que el LLM
    descarta sale de ``ml_tecnologias`` y no vuelve al puntuar de nuevo."""

    @staticmethod
    def _puntuar() -> None:
        precompute_ml_tecnologias(licitacion_ids=["L1"])

    @pytest.mark.parametrize(
        ("keywords", "marcador", "familias", "queda"),
        [
            # «No TI» quita todo, también lo que veían las palabras clave.
            ("SAP", NO_ES_TI_SENTINEL, {}, None),
            # Otra familia: se va lo que solo decía el clasificador.
            (None, ES_TI_SENTINEL, {"SAP": 0.9}, "SAP"),
            # Dos fuentes contra una: la que el anuncio nombra se queda.
            ("GIS", ES_TI_SENTINEL, {"SAP": 0.9}, "SAP,GIS"),
            # Es TI sin familia: tampoco nombró ninguna de las dos.
            (None, ES_TI_SENTINEL, {}, None),
        ],
    )
    def test_quita_lo_que_el_llm_descarta(self, repo, keywords, marcador, familias, queda):
        _licitacion(tecnologia=keywords, importe=None)
        self._puntuar()
        assert _resumen()[0] == "SAP,GIS"

        _responde_llm(marcador, **familias)
        merge_doc_signals(licitacion_ids=["L1"])
        deshacer_etiquetas_vetadas()

        assert _resumen()[0] == queda
        # Ni sale otra vez en la pasada siguiente ni vuelve al repuntuarla.
        assert repo.licitaciones_con_etiquetas_vetadas(min_score=0.5) == []
        self._puntuar()
        merge_doc_signals(licitacion_ids=["L1"])
        assert _resumen()[0] == queda

    @pytest.mark.parametrize(
        "respuesta",
        [
            {},
            {SIN_EVIDENCIA_SENTINEL: 0.0, ES_TI_SENTINEL: 0.0},
            # Con poca confianza no etiqueta, pero tampoco es no nombrarla.
            {ES_TI_SENTINEL: 0.0, "SAP": 0.9, "GIS": 0.3},
        ],
        ids=["sin-respuesta", "sin-evidencia", "nombrada-con-dudas"],
    )
    def test_no_quita_lo_que_el_llm_no_descarto(self, repo, respuesta):
        _licitacion()
        if respuesta:
            _senales(respuesta, method="llm_metadata")
        self._puntuar()

        assert _resumen()[0] == "SAP,GIS"
        assert repo.licitaciones_con_etiquetas_vetadas(min_score=0.5) == []

    @pytest.mark.parametrize(
        ("tecnologia", "secundarias"), [("GIS", None), ("ORACLE", '["GIS", "BI"]')]
    )
    def test_lo_que_confirmo_una_persona_se_queda(self, repo, tecnologia, secundarias):
        _licitacion()
        self._puntuar()
        with connect() as c:
            c.execute(
                "INSERT INTO ml_feedback (expediente, relevante, tecnologia, "
                "tecnologias_secundarias, source, created_at) "
                "VALUES ('L1', 1, %s, %s, 'revision_ti', '2026-12-01T00:00:00+00:00')",
                (tecnologia, secundarias),
            )
        _responde_llm(ES_TI_SENTINEL, SAP=0.9)

        assert repo.licitaciones_con_etiquetas_vetadas(min_score=0.5) == []
        self._puntuar()
        assert _resumen()[0] == "SAP,GIS"

        # El modelo ya no ve nada: queda lo confirmado, con su probabilidad.
        guardar_scores_tecnologia(scores=[], sin_score=[(0.0, "L1")], reemplazar=["L1"])
        csv, _principal, proba_max = _resumen()
        assert "GIS" in csv.split(",")
        assert proba_max > 0

    def test_lo_que_sostiene_el_pliego_no_se_rehace(self, repo):
        """Las palabras clave del pliego ven un texto que el LLM no leyó."""
        _licitacion()
        self._puntuar()
        _senales({"GIS": 1.0})
        _responde_llm(ES_TI_SENTINEL, SAP=0.9)
        merge_doc_signals(licitacion_ids=["L1"])

        assert repo.licitaciones_con_etiquetas_vetadas(min_score=0.5) == []
        assert _resumen()[0] == "SAP,GIS"
