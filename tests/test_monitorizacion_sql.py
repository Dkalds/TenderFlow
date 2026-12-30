"""SQL de los monitores del scheduler contra Postgres (``db/monitorizacion.py``).

Las reglas (umbrales, KS) tienen sus tests con las lecturas parcheadas; estos
fijan que cada lectura filtra lo que su docstring dice.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from db import monitorizacion
from db.repositories.feedback import FUENTE_REVISION_TI, FeedbackRepository


def _dia(delta_dias: int) -> str:
    return (datetime.now(UTC) + timedelta(days=delta_dias)).strftime("%Y-%m-%d %H:%M:%S")


def _licitacion(
    db,
    id_externo: str,
    hace_dias: int,
    importe: float | None = 1.0,
    *,
    organo: str = "Ayto",
    ml_proba: float | None = None,
) -> None:
    with db.connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, descripcion, organo_contratacion, "
            "importe, fecha_publicacion, ml_proba, fecha_extraccion) "
            "VALUES (%s, 'titulo', 'desc', %s, %s, %s, %s, %s)",
            (id_externo, organo, importe, _dia(-hace_dias), ml_proba, _dia(0)),
        )


def test_importes_del_organo_filtra_organo_ventana_y_nulos(db):
    _licitacion(db, "A", 10, 100.0)
    _licitacion(db, "B", 10, None)
    _licitacion(db, "C", 500, 300.0)
    _licitacion(db, "D", 10, 400.0, organo="Otro")

    assert monitorizacion.importes_del_organo("Ayto", 12) == [100.0]


def test_publicadas_y_licitaciones_ultimas_24h_cuentan_solo_lo_reciente(db):
    _licitacion(db, "HOY", 0)
    _licitacion(db, "SEMANA", 7)
    _licitacion(db, "VIEJA", 60)

    assert monitorizacion.publicadas_en_los_ultimos_dias(30) == 2
    assert monitorizacion.publicadas_en_los_ultimos_dias(1) == 1
    assert [f["id_externo"] for f in monitorizacion.licitaciones_ultimas_24h()] == ["HOY"]


def test_adjudicaciones_ultimas_24h_trae_el_importe_de_la_licitacion(db):
    _licitacion(db, "L1", 20, 1000.0)
    _licitacion(db, "L2", 20, 0.0)
    with db.connect() as c:
        for lic, fecha in (("L1", _dia(0)[:10]), ("L1", _dia(-30)[:10]), ("L2", _dia(0)[:10])):
            c.execute(
                "INSERT INTO adjudicaciones (licitacion_id, nombre, importe_adjudicado, "
                "fecha_adjudicacion, fecha_extraccion) VALUES (%s, 'Empresa', 500.0, %s, %s)",
                (lic, fecha, _dia(0)),
            )

    filas = monitorizacion.adjudicaciones_ultimas_24h()

    assert [(f["licitacion_id"], f["importe_licitacion"]) for f in filas] == [("L1", 1000.0)]


def test_ml_proba_por_ventana_separa_las_dos_ventanas(db):
    _licitacion(db, "R", 3, ml_proba=0.9)
    _licitacion(db, "P", 20, ml_proba=0.2)
    _licitacion(db, "SIN", 3)
    _licitacion(db, "FUERA", 60, ml_proba=0.5)

    assert monitorizacion.ml_proba_por_ventana(_dia(-14), _dia(-28)) == ([0.9], [0.2])


def test_revision_ti_desde_trae_la_ultima_revision_por_expediente(db):
    _licitacion(db, "E1", 5, 10.0)
    ultima = _dia(-1)
    with db.connect() as c:
        for relevante, fuente, creado in (
            # Dos del mismo instante: cuenta la última insertada.
            (1, FUENTE_REVISION_TI, ultima),
            (0, FUENTE_REVISION_TI, ultima),
            (1, FUENTE_REVISION_TI, _dia(-3)),
            (1, "llm_batch", _dia(0)),
        ):
            c.execute(
                "INSERT INTO ml_feedback (expediente, relevante, nota, source, created_at) "
                "VALUES ('E1', %s, '', %s, %s)",
                (relevante, fuente, creado),
            )

    filas = FeedbackRepository().revision_ti_desde(_dia(-7))

    assert [(f[0], f[1], f[5]) for f in filas] == [("E1", 0, 10.0)]
