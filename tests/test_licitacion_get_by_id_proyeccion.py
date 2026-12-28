"""`get_by_id` nombra sus columnas y no se deja fuera nada que lean sus consumidores.

La fila entera solo la quiere la herramienta MCP `ficha_licitacion`, por
`get_fila_completa`.
"""

from __future__ import annotations

from api.routes.licitaciones.modelos import LicitacionDetail
from db.repositories.licitaciones import _COLS_DETALLE, LicitacionRepository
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


def test_la_ficha_trae_su_proyeccion_y_la_fila_completa_todas_las_columnas(db) -> None:
    sembrar_licitacion("PROY-1", "Proyección", peso_precio_pct=60, ml_proba=0.9)
    repo = LicitacionRepository()

    ficha = repo.get_by_id("PROY-1")
    completa = repo.get_fila_completa("PROY-1")

    assert ficha is not None and completa is not None
    assert list(ficha) == list(_COLS_DETALLE)
    assert ficha["peso_precio_pct"] == 60
    assert "ml_proba" not in ficha
    assert set(completa) == _columnas(db)
    assert repo.get_fila_completa("NO-EXISTE") is None
