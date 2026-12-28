"""Etiquetas de tecnología independientes del regex de keywords.

Sin ``LicitacionRepository.etiquetas_tecnologia_no_circulares`` el clasificador
entrena contra ``licitaciones.tecnologia``, que escriben los conectores con el
regex. Va contra Postgres porque su query falló durante meses por una columna
inexistente y ``train_from_db`` lo degradaba a un warning.
"""

from __future__ import annotations

from typing import Any

import pytest

from db.repositories.feedback import FUENTE_REVISION_TI
from db.repositories.licitaciones import LicitacionRepository
from db.repositories.tecnologia_pliego import (
    ES_TI_SENTINEL,
    NO_ES_TI_SENTINEL,
    NO_SIGNAL_SENTINEL,
    SIN_EVIDENCIA_SENTINEL,
    TechSignal,
    TecnologiaPliegoRepository,
)

_MARCADOR = TechSignal(score=0.0)


def _insert_licitacion(db: Any, id_externo: str) -> None:
    with db.connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, descripcion, fuente, "
            "fecha_publicacion, fecha_extraccion) VALUES (%s, 'Contrato', "
            "'Mantenimiento del ERP', 'placsp', '2026-06-01', CURRENT_TIMESTAMP)",
            (id_externo,),
        )


def _insert_feedback(
    db: Any, expediente: str, source: str, relevante: int, tecnologia: str | None
) -> None:
    with db.connect() as c:
        c.execute(
            "INSERT INTO ml_feedback (expediente, relevante, tecnologia, source, created_at) "
            "VALUES (%s, %s, %s, %s, CURRENT_TIMESTAMP)",
            (expediente, relevante, tecnologia, source),
        )


def _etiqueta_llm(expediente: str) -> str | None:
    """El CSV del LLM, ordenado; ``None`` si la licitación no se pronuncia."""
    fuentes = LicitacionRepository().etiquetas_tecnologia_no_circulares().get(expediente)
    return fuentes and ",".join(sorted(fuentes["tecnologia_llm"].split(",")))


@pytest.mark.parametrize(
    ("senales", "esperada"),
    [
        ([("llm_metadata", {"SAP": TechSignal(score=0.91)}, False)], "SAP:0.9100"),
        # La fuente circular: si contara, el gate no serviría de nada.
        ([("keywords", {"SAP": TechSignal(score=0.9)}, False)], None),
        # Afirmó una tecnología sin sostenerla con una cita: no es «ninguna»; como
        # ``""`` entrenaría un negativo falso.
        ([("llm_metadata", {}, True)], None),
        (
            [("llm_metadata", {}, True), ("llm", {"SAP": TechSignal(score=0.8)}, False)],
            "SAP:0.8000",
        ),
        # Contestar si es TI es pronunciarse, pero no nombra una tecnología.
        ([("llm_metadata", {NO_ES_TI_SENTINEL: _MARCADOR}, False)], ""),
        (
            [("llm_metadata", {"SAP": TechSignal(score=0.9), ES_TI_SENTINEL: _MARCADOR}, False)],
            "SAP:0.9000",
        ),
        ([("llm_metadata", {ES_TI_SENTINEL: _MARCADOR}, True)], None),
    ],
    ids=[
        "llm",
        "keywords",
        "sin-evidencia",
        "sin-evidencia-y-otro-carril",
        "solo-marcador",
        "familia-y-marcador",
        "marcador-sin-evidencia",
    ],
)
def test_etiqueta_segun_las_senales_escritas(db, senales, esperada) -> None:
    _insert_licitacion(db, "EXP")
    for method, scores, sin_evidencia in senales:
        TecnologiaPliegoRepository().upsert_signals(
            "EXP",
            method=method,
            signal_version="v1",
            scores=scores,
            sin_evidencia=sin_evidencia,
        )

    assert _etiqueta_llm("EXP") == esperada


_META_VIEJA = ("llm_metadata", "llm-meta-v1/m", "2026-09-01T10:00:00+00:00")
_META_NUEVA = ("llm_metadata", "llm-meta-v2/m", "2026-09-20T10:00:00+00:00")
_FICHA = ("llm", "ficha-v3", "2026-08-01T10:00:00+00:00")


@pytest.mark.parametrize(
    ("filas", "esperada"),
    [
        ([("SAP", _META_VIEJA), ("ORACLE", _META_NUEVA)], "ORACLE:0.9000"),
        # Fichas de pliego y metadatos son carriles distintos: uno no retira al otro.
        ([("ORACLE", _FICHA), ("SAP", _META_NUEVA)], "ORACLE:0.9000,SAP:0.9000"),
        # El «ninguna» del prompt nuevo es la respuesta vigente.
        ([("SAP", _META_VIEJA), (NO_SIGNAL_SENTINEL, _META_NUEVA)], ""),
        # La versión vigente manda aunque no se pronuncie.
        ([("SAP", _META_VIEJA), (SIN_EVIDENCIA_SENTINEL, _META_NUEVA)], None),
    ],
    ids=["la-mas-reciente", "por-method", "ninguna", "sin-evidencia"],
)
def test_solo_cuenta_la_version_vigente_del_llm(db, filas, esperada) -> None:
    """Filas crudas: ``upsert_signals`` nunca deja convivir dos versiones, pero un
    backfill a mano o un escritor nuevo sí, y la lectura no puede mezclarlas."""
    _insert_licitacion(db, "EXP")
    with db.connect() as c:
        for tecnologia, (method, version, computed_at) in filas:
            c.execute(
                "INSERT INTO licitacion_tecnologia_pliego "
                "(licitacion_id, tecnologia, method, score, signal_version, computed_at) "
                "VALUES ('EXP', %s, %s, 0.9, %s, %s)",
                (tecnologia, method, version, computed_at),
            )

    assert _etiqueta_llm("EXP") == esperada


def test_el_feedback_humano_solo_se_pronuncia_si_dice_algo_de_familias(db) -> None:
    """``revision_ti`` sin tecnología es un negativo verdadero (cadena vacía); una fila
    ``human`` heredada sin ella no se pronuncia, valga lo que valga ``relevante``."""
    for expediente, source, relevante, tecnologia in (
        ("REVISADA", FUENTE_REVISION_TI, 1, None),
        ("REVISADA-ERP", FUENTE_REVISION_TI, 1, "ERP"),
        ("HEREDADA-0", "human", 0, None),
        ("HEREDADA-1", "human", 1, None),
    ):
        _insert_licitacion(db, expediente)
        _insert_feedback(db, expediente, source, relevante, tecnologia)

    externas = LicitacionRepository().etiquetas_tecnologia_no_circulares()

    assert {e: f["tecnologia_humana"] for e, f in externas.items()} == {
        "REVISADA": "",
        "REVISADA-ERP": "ERP",
    }


def test_las_dos_fuentes_conviven_en_la_misma_licitacion(db) -> None:
    _insert_licitacion(db, "EXP")
    _insert_feedback(db, "EXP", "human", 1, "ORACLE")
    TecnologiaPliegoRepository().upsert_signals(
        "EXP", method="llm", signal_version="v1", scores={"SAP": TechSignal(score=0.8)}
    )

    fuentes = LicitacionRepository().etiquetas_tecnologia_no_circulares()["EXP"]

    assert fuentes["tecnologia_humana"] == "ORACLE"
    assert fuentes["tecnologia_llm"].startswith("SAP:")
