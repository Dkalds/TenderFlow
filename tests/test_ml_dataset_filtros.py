"""Qué filas deja fuera el SQL de los datasets de baja (``MlDatasetRepository``)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from db.repositories import ml_dataset
from db.repositories.ml_dataset import MlDatasetRepository
from db.sql_fragments import fecha_referencia_abierta_sql
from tests.ml_comun import sembrar_adjudicacion, sembrar_licitacion

_MINIMA = ml_dataset._FECHA_ADJ_MINIMA


def _capturar(leer: Callable[[MlDatasetRepository], Any]) -> tuple[str, list[Any]]:
    """SQL y parámetros que ``leer`` manda a la conexión de lectura."""
    conexion = MagicMock()
    conexion.execute.return_value = MagicMock(description=[], fetchall=list)
    contexto = MagicMock()
    contexto.__enter__.return_value = conexion
    with (
        patch.object(ml_dataset, "connect_read", return_value=contexto),
        patch.object(ml_dataset, "rows_to_dicts", return_value=[]),
    ):
        leer(MlDatasetRepository())
    sql, params = conexion.execute.call_args.args
    assert str(sql).count("%s") == len(params)
    return str(sql), list(params)


# Adjudicaciones con fecha imposible: el ``1899-12-30`` es el cero de la epoch de
# Excel, o sea una celda vacía, y ganaba el LEAST que calcula ``fecha_anchor``.


def test_el_corte_es_el_umbral_de_plausibilidad_de_shared_dates():
    from shared.dates import ANIO_MINIMO_PLAUSIBLE

    assert f"{ANIO_MINIMO_PLAUSIBLE:04d}-01-01" == _MINIMA


@pytest.mark.parametrize(
    ("hasta", "esperados"),
    [(None, [_MINIMA, _MINIMA]), ("2026-01-01", [_MINIMA, "2026-01-01"] * 2)],
)
@pytest.mark.parametrize("builder", [ml_dataset._sql_agregado, ml_dataset._sql_por_lote])
def test_la_plausibilidad_va_en_las_dos_subconsultas_y_antes_del_corte(builder, hasta, esperados):
    sql, params = builder(hasta)
    assert params == esperados
    assert sql.count("fecha_adjudicacion >= %s") == 2
    assert sql.count("%s") == len(params)
    if hasta:
        assert sql.index("a.fecha_adjudicacion >= %s") < sql.index("a.fecha_adjudicacion <= %s")


def test_pares_baja_agregada_pasa_el_corte_a_la_query():
    _, params = _capturar(lambda repo: repo.pares_baja_agregada("2026-06-30"))
    assert _MINIMA in params
    # Una por subconsulta: sin el corte, el entrenamiento vería el futuro.
    assert params.count("2026-06-30") == 2


def test_la_epoch_de_excel_no_ancla_ninguna_fila(db):
    with db.connect() as c:
        for lic_id, fecha in (
            ("OK1", "2025-09-01"),
            ("EXCEL1", "1899-12-30"),
            ("ANIO-CORTO", "0019-12-10"),
        ):
            sembrar_licitacion(c, lic_id, fuente="pscp")
            sembrar_adjudicacion(c, lic_id, 80_000, fecha=fecha)

    repo = MlDatasetRepository()
    assert [f["id_externo"] for f in repo.pares_baja_agregada()] == ["OK1"]
    assert [f["id_externo"] for f in repo.pares_baja_por_lote()] == ["OK1"]
    assert [f["licitacion_id"] for f in repo.adjudicaciones_por_empresa()] == ["OK1"]


def test_un_precio_unitario_no_es_una_baja(db):
    """Adjudicar 45 € «por hora» sobre 100.000 € no es bajar un 99,9 %."""
    with db.connect() as c:
        for lic_id, adjudicado in (("TOTAL", 6_000), ("TARIFA", 45)):  # 94 %: rara, pero cabe
            sembrar_licitacion(c, lic_id)
            sembrar_adjudicacion(c, lic_id, adjudicado)

    repo = MlDatasetRepository()
    assert [f["id_externo"] for f in repo.pares_baja_agregada()] == ["TOTAL"]
    assert [f["id_externo"] for f in repo.pares_baja_por_lote()] == ["TOTAL"]


def test_ted_sale_del_target_de_baja_pero_no_del_hhi(db):
    """TED no publica presupuesto base: su baja sale inflada o 0 por construcción."""
    with db.connect() as c:
        for lic_id, fuente in (("PLACSP1", "placsp"), ("ted:1", "ted")):
            sembrar_licitacion(c, lic_id, fuente=fuente)
            sembrar_adjudicacion(c, lic_id, 100_000)

    repo = MlDatasetRepository()
    assert [f["id_externo"] for f in repo.pares_baja_agregada()] == ["PLACSP1"]
    assert [f["id_externo"] for f in repo.pares_baja_por_lote()] == ["PLACSP1"]
    assert {f["licitacion_id"] for f in repo.adjudicaciones_por_empresa()} == {"PLACSP1", "ted:1"}


# Abiertas: sin adjudicación y sin estado terminal no significa abierta. El corte
# conserva las que no tienen ninguna de las dos fechas.

_REFERENCIA = fecha_referencia_abierta_sql("l")
_FILTRO = f"({_REFERENCIA} IS NULL OR {_REFERENCIA} >= %s)"


@pytest.mark.parametrize("metodo", ["licitaciones_abiertas", "licitaciones_abiertas_por_lote"])
def test_solo_con_desde_quedan_fuera_las_abiertas_muertas(metodo):
    def pedir(**kwargs):
        return _capturar(
            lambda repo: getattr(repo, metodo)(estados_cerrados=("ADJ", "RES"), limit=10, **kwargs)
        )

    sql, params = pedir()
    assert _REFERENCIA not in sql
    assert params == ["ADJ", "RES", 10]

    sql, params = pedir(desde="2025-09-29")
    assert params == ["ADJ", "RES", "2025-09-29", 10]
    # Antes del LIMIT: por lote, el de la CTE cuenta expedientes ya filtrados.
    assert sql.index(_FILTRO) < sql.index("LIMIT %s")


@pytest.mark.parametrize("por_lote", [False, True])
def test_features_abiertas_pide_solo_las_vivas(monkeypatch, por_lote):
    import services.ml.features as features_mod

    repo = MagicMock()
    for metodo in (
        "pares_baja_agregada",
        "pares_baja_por_lote",
        "adjudicaciones_por_empresa",
        "licitaciones_abiertas",
        "licitaciones_abiertas_por_lote",
    ):
        getattr(repo, metodo).return_value = []
    monkeypatch.setattr(features_mod, "MlDatasetRepository", lambda: repo)

    abiertas = features_mod.features_licitaciones_abiertas(ahora="2026-09-24", por_lote=por_lote)

    assert abiertas == []
    pedidas = repo.licitaciones_abiertas_por_lote if por_lote else repo.licitaciones_abiertas
    pedidas.assert_called_once()
    assert pedidas.call_args.kwargs["desde"] == features_mod.corte_abiertas_vivas("2026-09-24")
