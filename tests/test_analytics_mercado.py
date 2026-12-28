"""Tests del servicio de Mercado › Tecnologías: cruces y detalle.

Agrega vía SQL (ADR-023), así que los tests siembran datos reales (``tmp_db``)
en vez de mockear loaders.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

import services.analytics.tecnologias as tec_mod


def _iso(days_ago: int) -> str:
    return (datetime.now(UTC) - timedelta(days=days_ago)).isoformat()


# ---------------------------------------------------------------------------
# tecnologias
# ---------------------------------------------------------------------------


def _tec_rows() -> list[dict]:
    rows: list[dict] = []
    base = {
        "organo_contratacion": "Ayuntamiento A",
        "ccaa": "Madrid",
        "cpv": "72000000",
        "importe": 100_000.0,
        "fecha_publicacion": _iso(30),
    }
    # 5x SAP (2 adjudicadas)
    for i in range(5):
        rows.append(
            {
                **base,
                "id_externo": f"S{i}",
                "titulo": f"SAP proyecto {i}",
                "tecnologia": "SAP",
                "estado": "ADJ" if i < 2 else "PUB",
                "organo_contratacion": "Ayuntamiento A" if i % 2 else "Diputacion B",
                "ccaa": "Madrid" if i % 2 else "Cataluña",
            }
        )
    # 3x ORACLE
    for i in range(3):
        rows.append(
            {
                **base,
                "id_externo": f"O{i}",
                "titulo": f"Oracle base {i}",
                "tecnologia": "ORACLE",
                "estado": "PUB",
            }
        )
    # 2x comma-separated (explodes to SAP + SALESFORCE)
    for i in range(2):
        rows.append(
            {
                **base,
                "id_externo": f"C{i}",
                "titulo": f"SAP y Salesforce {i}",
                "tecnologia": "SAP,SALESFORCE",
                "estado": "ADJ",
            }
        )
    # 2x unclassified
    for i in range(2):
        rows.append(
            {
                **base,
                "id_externo": f"N{i}",
                "titulo": f"Generico {i}",
                "tecnologia": "",
                "estado": "PUB",
            }
        )
    return rows


def _insert_tec_rows(db) -> None:
    """Inserta en Postgres el equivalente real de ``_tec_rows()``.

    ``tecnologias.py`` ya agrega vía SQL (``db.repositories.aggregates``), no
    hay un ``load_stats_base_df`` que mockear — se siembra el dataset real.
    Las claves de ``_tec_rows()`` coinciden con los campos de ``Licitacion``.
    """
    from db.upsert import Licitacion, upsert_licitaciones

    upsert_licitaciones([Licitacion(**row) for row in _tec_rows()])


@pytest.fixture()
def tec_db(tmp_db):
    db_mod, _ = tmp_db
    _insert_tec_rows(db_mod)
    return db_mod


def test_tecnologias_kpis_and_explode(tec_db):
    res = tec_mod.get_tecnologias(tec_mod.TecnologiasFilters())

    labels = {e.tecnologia for e in res.tecnologias}
    assert labels == {"SAP", "Oracle", "Salesforce"}
    assert res.n_tecnologias == 3
    assert res.sin_clasificar == 2
    # total = todas las licitaciones en alcance (denominador de cobertura).
    assert res.total >= res.sin_clasificar
    assert res.total - res.sin_clasificar > 0  # hay clasificadas
    # SAP = 5 direct + 2 comma rows = 7, and is the leader.
    sap = next(e for e in res.tecnologias if e.tecnologia == "SAP")
    assert sap.count == 7
    assert res.tecnologia_lider == "SAP"
    assert res.lider_count == 7
    # SAP adjudicadas: 2 (PUB/ADJ) direct + 2 comma (ADJ) = 4 of 7.
    assert round(sap.pct_adjudicado) == round(4 / 7 * 100)
    assert sap.importe_medio == sap.importe / sap.count


def test_tecnologias_cross_tabs_present(tec_db):
    res = tec_mod.get_tecnologias(tec_mod.TecnologiasFilters())
    assert res.cross_organo and all(c.count > 0 for c in res.cross_organo)
    assert res.cross_geo and all(c.count > 0 for c in res.cross_geo)
    assert res.evolucion_mensual and all(e.mes and e.tecnologia for e in res.evolucion_mensual)


def test_tecnologia_detalle_filters_by_label(tec_db):
    det = tec_mod.get_tecnologia_detalle("SAP", tec_mod.TecnologiaDetalleFilters(limit=50))
    assert det.tecnologia == "SAP"
    assert det.n == 7  # de-duplicated across the comma-separated explode
    assert len(det.items) == 7
    # estado is rendered as a human label, not the raw code.
    assert all(it.estado in {"Adjudicada", "Publicada"} for it in det.items if it.estado)


def test_tecnologias_empty(tmp_db):
    res = tec_mod.get_tecnologias(tec_mod.TecnologiasFilters())
    assert res.tecnologias == []
    assert res.n_tecnologias == 0
