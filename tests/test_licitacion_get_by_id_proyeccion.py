"""`get_by_id` nombra sus columnas y no se deja fuera nada que lean sus consumidores.

La herramienta MCP `ficha_licitacion` tiene su propia lista cerrada, por `get_anuncio`.
"""

from __future__ import annotations

from api.routes.licitaciones.modelos import LicitacionDetail
from db.repositories.licitaciones import _COLS_ANUNCIO, _COLS_DETALLE, LicitacionRepository
from services.rag.context import _PRIMARY_DOC_FIELDS
from tests.escenarios import sembrar_licitacion

#: Lo que leen de `get_by_id` el dossier, el detalle de tecnologías, pursuits y
#: el simulador, aparte de la ficha y el RAG.
# fmt: off
_OTROS_CONSUMIDORES = {
    "importe", "importe_base_sin_iva", "titulo", "organo_contratacion", "id_externo",
    "estado", "fecha_limite", "cpv", "tecnologia", "peso_precio_pct",
}
# fmt: on


def _columnas(db) -> set[str]:
    with db.connect() as c:
        filas = c.execute(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_schema = current_schema() AND table_name = 'licitaciones'"
        ).fetchall()
    return {str(f[0]) for f in filas}


def test_la_proyeccion_cubre_las_columnas_de_la_ficha_y_del_resto(db) -> None:
    columnas = _columnas(db)
    pedidas = (
        (set(LicitacionDetail.model_fields) & columnas)
        | set(_PRIMARY_DOC_FIELDS)
        | {"descripcion"}
        | _OTROS_CONSUMIDORES
    )

    assert pedidas <= set(_COLS_DETALLE) <= columnas


#: Trazas del pipeline: no salen por la ficha del MCP.
# fmt: off
_DEL_PIPELINE = {
    "raw_keywords", "filter_version", "classifier_model_version", "inclusion_reason",
    "analysis_universe", "ml_proba", "search_vector",
}
# fmt: on


def test_la_ficha_y_el_anuncio_traen_su_lista_cerrada(db) -> None:
    sembrar_licitacion("PROY-1", "Proyección", peso_precio_pct=60, ml_proba=0.9)
    repo = LicitacionRepository()

    ficha = repo.get_by_id("PROY-1")
    anuncio = repo.get_anuncio("PROY-1")

    assert ficha is not None and anuncio is not None
    assert list(ficha) == list(_COLS_DETALLE)
    assert ficha["peso_precio_pct"] == 60
    assert "ml_proba" not in ficha
    assert list(anuncio) == list(_COLS_ANUNCIO)
    assert set(_COLS_ANUNCIO) <= _columnas(db) - _DEL_PIPELINE
    assert repo.get_anuncio("NO-EXISTE") is None
