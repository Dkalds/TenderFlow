"""``filas_etiquetadas_nivel1`` contra Postgres: qué etiqueta es la vigente y qué queda fuera."""

from __future__ import annotations

from db.repositories.feedback import FUENTE_REVISION_TI
from db.repositories.ml_dataset import filas_etiquetadas_nivel1
from db.repositories.tecnologia_pliego import (
    ES_TI_SENTINEL,
    NO_ES_TI_SENTINEL,
    SIN_EVIDENCIA_SENTINEL,
)
from tests.ml_comun import marcar_duplicado, sembrar_licitacion


def test_filas_etiquetadas_nivel1(db) -> None:
    with db.connect() as c:
        sembrar_licitacion(c, "H", fuente="pscp", tecnologia="ERP", titulo="Contrato con humano")
        for id_ in ("L", "S", "N", "D"):
            sembrar_licitacion(c, id_, fuente="pscp")
        # R y su republicación: la reserva va por título, y con ella se examina.
        for id_, titulo in (("R", "Contrato H"), ("R2", "CONTRATO  H (2026)")):
            sembrar_licitacion(c, id_, fuente="pscp", titulo=titulo)
        for expediente, relevante, source, dia in (
            # H: manda la revisión más reciente; la `human` heredada no cuenta.
            ("H", 0, FUENTE_REVISION_TI, 1),
            ("H", 1, FUENTE_REVISION_TI, 10),
            ("H", 0, "human", 20),
            ("D", 1, FUENTE_REVISION_TI, 10),
            ("R", 1, FUENTE_REVISION_TI, 10),
            ("R2", 1, FUENTE_REVISION_TI, 10),
        ):
            c.execute(
                "INSERT INTO ml_feedback (expediente, relevante, source, created_at) "
                "VALUES (%s, %s, %s, %s)",
                (expediente, relevante, source, f"2026-09-{dia:02d}T00:00:00+00:00"),
            )
        for licitacion_id, tecnologia, version, dia in (
            # L: el LLM dijo «sí» en v2 y «no» en v3, la vigente.
            ("L", ES_TI_SENTINEL, "llm-meta-v2/m", 1),
            ("L", NO_ES_TI_SENTINEL, "llm-meta-v3/m", 10),
            # S: marcador con `__sin_evidencia__` en la misma versión: no se pronunció.
            ("S", ES_TI_SENTINEL, "llm-meta-v3/m", 10),
            ("S", SIN_EVIDENCIA_SENTINEL, "llm-meta-v3/m", 10),
        ):
            c.execute(
                "INSERT INTO licitacion_tecnologia_pliego "
                "(licitacion_id, tecnologia, method, score, signal_version, computed_at) "
                "VALUES (%s, %s, 'llm_metadata', 0.0, %s, %s)",
                (licitacion_id, tecnologia, version, f"2026-09-{dia:02d}T00:00:00+00:00"),
            )
        marcar_duplicado(c, "D", "H")

    filas = {f["id_externo"]: f for f in filas_etiquetadas_nivel1()}

    assert set(filas) == {"H", "L", "S"}  # N sin etiqueta, D duplicado, R reservada
    assert filas["H"]["humano_es_ti"] == 1
    assert filas["H"]["llm_es_ti"] is None
    assert filas["H"]["tecnologia"] == "ERP"
    assert filas["L"]["humano_es_ti"] is None
    assert filas["L"]["llm_es_ti"] is False
    assert filas["S"]["llm_es_ti"] is None
