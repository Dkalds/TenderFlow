"""``db/repositories/medicion_etiquetas.py``: lo que mide el script de etiquetas."""

from __future__ import annotations

from tests.escenarios import sembrar_licitacion


def test_solo_las_etiquetadas_y_sin_duplicados_confirmados(tmp_db):
    """Sin puntuaciones ni pliego llegan listas vacías, no ``NULL``."""
    from db.repositories.medicion_etiquetas import filas_etiquetas_tecnologia

    db_mod, _ = tmp_db
    sembrar_licitacion("CON", "Soporte SAP", tecnologia="SAP")
    sembrar_licitacion("SIN", "Limpieza de oficinas")
    sembrar_licitacion("DUP", "Soporte SAP (copia)", tecnologia="SAP")
    with db_mod.connect() as c:
        c.execute(
            "INSERT INTO licitaciones_duplicados (licitacion_id, canonical_id, confianza, "
            "status, detectado_en) VALUES ('DUP', 'CON', 1.0, 'confirmed', %s)",
            ("2026-11-04T00:00:00+00:00",),
        )

    filas = filas_etiquetas_tecnologia()

    assert [f["id_externo"] for f in filas] == ["CON"]
    assert filas[0]["tecnologia"] == "SAP"
    assert filas[0]["ml_scores"] == []
    assert filas[0]["pliego"] == []
