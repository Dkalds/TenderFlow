"""``FeedbackRepository.filas_revision_ti`` contra el schema real (Postgres).

Fija lo que un doble no puede: que el ``DISTINCT ON`` se queda con la revisión
más reciente de cada expediente y que el JOIN con ``licitaciones`` trae las
columnas que necesita ``services.ml.golden_ti``.
"""

from __future__ import annotations

from db.repositories.feedback import FUENTE_REVISION_TI, FeedbackRepository


def test_filas_revision_ti_devuelve_la_mas_reciente_por_expediente(db) -> None:
    with db.connect() as c:
        for id_externo in ("EXP-1", "EXP-2"):
            c.execute(
                "INSERT INTO licitaciones (id_externo, titulo, descripcion, fuente, "
                "fecha_publicacion, cpv, fecha_extraccion) VALUES (%s, %s, "
                "'Implantación de ERP', 'placsp', '2026-09-01', '72000000', CURRENT_TIMESTAMP)",
                (id_externo, f"Contrato {id_externo}"),
            )
        for expediente, relevante, tecnologia, source, dia in (
            ("EXP-1", 0, None, FUENTE_REVISION_TI, 1),
            ("EXP-1", 1, "ERP", FUENTE_REVISION_TI, 20),
            # La más reciente, pero `human`: se filtra por `source`, no por fecha.
            ("EXP-1", 1, "SAP", "human", 25),
            ("EXP-2", 0, None, FUENTE_REVISION_TI, 2),
        ):
            c.execute(
                "INSERT INTO ml_feedback (expediente, relevante, tecnologia, source, created_at) "
                "VALUES (%s, %s, %s, %s, %s)",
                (expediente, relevante, tecnologia, source, f"2026-09-{dia:02d}T10:00:00+00:00"),
            )

    filas = sorted(FeedbackRepository().filas_revision_ti(), key=lambda f: f["expediente"])

    assert [(f["expediente"], f["relevante"]) for f in filas] == [("EXP-1", 1), ("EXP-2", 0)]
    esperado = {
        "tecnologia": "ERP",
        "created_at": "2026-09-20T10:00:00+00:00",
        "fuente": "placsp",
        "fecha_publicacion": "2026-09-01",
        "titulo": "Contrato EXP-1",
        "descripcion": "Implantación de ERP",
        "cpv": "72000000",
    }
    assert {campo: filas[0][campo] for campo in esperado} == esperado
