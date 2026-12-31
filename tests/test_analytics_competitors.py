"""services/analytics/competitors.get_competitors sobre filas sintéticas.

La carga va parcheada, pero la agrupación la calcula Postgres
(``resolve_identity_for_rows``). Los filtros son SQL y viven en
``tests/test_analytics_competitors_sql_filters.py``.
"""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest

from services.analytics.competitors import CompetitorFilters, CompetitorResult, get_competitors

pytestmark = pytest.mark.usefixtures("tmp_db")


def _competidores(filas: list[dict[str, Any]]) -> CompetitorResult:
    with patch("services.analytics.competitors.load_for_competitors", return_value=filas):
        return get_competitors(CompetitorFilters())


def _fila(
    lic: str, nombre: str, importe: float, maestro: tuple[int, str, str] | None = None, **resto: Any
) -> dict[str, Any]:
    """Una adjudicación; ``maestro`` es (id, nombre, NIF) de la empresa canónica."""
    fila = {"licitacion_id": lic, "nombre": nombre, "importe_adjudicado": importe, **resto}
    if maestro:
        claves = ("empresa_id", "empresa_nombre_master", "empresa_nif_master")
        fila |= zip(claves, maestro, strict=True)
    return fila


def _rows() -> list[dict[str, Any]]:
    """3 empresas canónicas: Accenture con dos nombres crudos, Oracle sin nº de ofertas."""
    accenture = (10, "Accenture", "A12345674")
    return [
        _fila(
            "L1",
            "ACCENTURE S.L.",
            80000.0,
            accenture,
            nif="A1",
            ccaa="Madrid",
            n_ofertas_recibidas=1,
            fecha_adjudicacion="2025-06-01",
            organo_contratacion="Min X",
            es_pyme=0,
        ),
        _fila(
            "L2",
            "Accenture SLU",
            90000.0,
            accenture,
            nif="A1",
            ccaa="Madrid",
            n_ofertas_recibidas=3,
            fecha_adjudicacion="2025-07-01",
            organo_contratacion="Min Y",
            es_pyme=0,
        ),
        _fila(
            "L3",
            "Salesforce Iberia",
            50000.0,
            (20, "Salesforce", "B-CANON"),
            nif="B1",
            ccaa="Cataluña",
            n_ofertas_recibidas=1,
            fecha_adjudicacion="2025-05-01",
            organo_contratacion="Gen Cat",
            es_pyme=1,
        ),
        _fila(
            "L4",
            "Oracle Ibérica",
            40000.0,
            (30, "Oracle", "C-CANON"),
            nif="C1",
            ccaa="Madrid",
            n_ofertas_recibidas=None,
            fecha_adjudicacion="2025-04-01",
            organo_contratacion="Min Z",
            es_pyme=0,
        ),
    ]


def test_agrupa_por_empresa_canonica_y_totaliza():
    res = _competidores(_rows())
    por_nombre = {c.nombre: c for c in res.competitors}
    assert len(res.competitors) == res.total_empresas == 3
    assert set(por_nombre) == {"Accenture", "Oracle", "Salesforce"}
    acc = por_nombre["Accenture"]
    assert (acc.count, acc.empresa_id) == (2, 10)
    assert acc.nif == "A12345674"  # NIF canónico del maestro, no "A1"
    assert res.importe_total == pytest.approx(260000.0)
    assert res.total_adjudicaciones == 4
    assert {h.empresa for h in res.heatmap_ccaa}
    assert {s.nombre for s in res.scatter_data}
    assert {e.mes for e in res.estacionalidad} == {4, 5, 6, 7}


def test_oferta_unica_y_su_cobertura_salen_del_numero_de_ofertas():
    res = _competidores(_rows())
    # L1, L2 y L3 reportan ofertas (3 de 4) y L1 y L3 son oferta única (2 de 3).
    assert res.pct_oferta_unica == pytest.approx(2 / 3 * 100)
    assert res.cobertura_ofertas_pct == 75.0
    por_nombre = {c.nombre: c for c in res.competitors}
    assert por_nombre["Accenture"].pct_monopolio == 50.0
    # Sin cobertura de ofertas es desconocido, no 0.
    assert por_nombre["Oracle"].pct_monopolio is None


def test_cobertura_ofertas_cuenta_licitaciones_no_filas():
    """Un expediente con dos adjudicatarios son dos filas y una sola licitación."""
    otra = _fila("L1", "Indra Sistemas", 80000.0, (40, "Indra", "D-CANON"), n_ofertas_recibidas=1)
    res = _competidores([*_rows(), otra])
    assert res.total_adjudicaciones == 5
    assert res.cobertura_ofertas_pct == 75.0  # 3 de 4 licitaciones, no 4 de 5 filas


def test_cobertura_ofertas_a_cero_es_un_dato_medido():
    """``None`` queda para cuando no hay nada que medir."""
    res = _competidores([{**row, "n_ofertas_recibidas": None} for row in _rows()])
    assert res.cobertura_ofertas_pct == 0.0
    assert res.pct_oferta_unica == 0.0


@pytest.mark.parametrize(
    ("declarado", "pct", "cobertura"),
    [
        pytest.param([0, 0, 1, 0], 25.0, 100.0, id="todas"),
        # Una pyme de dos que lo declaran: el dato ausente no es «no es pyme».
        pytest.param([None, 0, 1, None], 50.0, 50.0, id="la-mitad"),
        pytest.param([None] * 4, None, 0.0, id="ninguna"),
    ],
)
def test_pct_pyme_se_mide_sobre_lo_que_declara_la_fuente(
    declarado: list[int | None], pct: float | None, cobertura: float
):
    filas = [{**fila, "es_pyme": v} for fila, v in zip(_rows(), declarado, strict=True)]
    res = _competidores(filas)
    assert (res.pct_pyme_declaradas, res.cobertura_pyme_pct) == (pct, cobertura)
    # La cifra de siempre no cambia de significado: divide entre todas.
    assert res.pct_pyme == 25.0 * sum(v or 0 for v in declarado)


def test_empty_rows():
    res = _competidores([])
    assert (res.pct_pyme_declaradas, res.cobertura_pyme_pct) == (None, None)
    assert res.competitors == []
    assert res.total_empresas == 0
    assert res.total_adjudicaciones == 0
    assert res.cobertura_ofertas_pct is None


@pytest.mark.parametrize(
    ("filas", "esperado"),
    [
        pytest.param(
            [_fila("L1", "Indra Sistemas", 30000.0)],
            {"nombre": "Indra Sistemas", "empresa_id": None},
            id="sin-maestro-cae-al-nombre-crudo",
        ),
        pytest.param(
            [
                _fila("L1", "INDRA SISTEMAS, S.A.", 30000.0, nif="A-28599033"),
                _fila("L2", "MINSAIT BUSINESS CONSULTING, S.L.", 50000.0, nif="A28599033"),
            ],
            {
                "count": 2,
                "importe": 80000.0,
                "nif": "A28599033",
                "nifs": ["A28599033"],
                "empresa_ids": [],
                "nombres_variantes": ["INDRA SISTEMAS, S.A.", "MINSAIT BUSINESS CONSULTING, S.L."],
                "es_agrupacion": True,
            },
            id="mismo-nif-con-nombres-distintos",
        ),
        pytest.param(
            [
                _fila("L1", "ACME, S.L.", 20000.0, (40, "Acme, S.L.", "B11111111")),
                _fila("L2", "ACME SA", 30000.0, (41, "ACME SA", "A22222222")),
            ],
            {
                "count": 2,
                "empresa_id": None,
                "empresa_ids": [40, 41],
                "nif": None,
                "nifs": ["A22222222", "B11111111"],
                "es_agrupacion": True,
            },
            id="mismo-nombre-normalizado-con-nif-distintos",
        ),
        pytest.param(
            [
                _fila(
                    "L1",
                    "North Consulting, S.L.",
                    20000.0,
                    (50, "North Consulting, S.L.", "B11111111"),
                    empresa_grupo_id=7,
                    empresa_grupo_master="North Group",
                ),
                _fila(
                    "L2",
                    "North Advisory, S.A.",
                    30000.0,
                    (51, "North Advisory, S.A.", "A22222222"),
                    empresa_grupo_id=7,
                    empresa_grupo_master="North Group",
                ),
            ],
            {
                "nombre": "North Group",
                "count": 2,
                "empresa_id": None,
                "empresa_ids": [50, 51],
                "nifs": ["A22222222", "B11111111"],
            },
            id="mismo-grupo-del-maestro",
        ),
        pytest.param(
            [
                _fila("L1", nombre, importe, (empresa_id, nombre, nif))
                for nombre, importe, empresa_id, nif in (
                    ("DELOITTE CONSULTING, S.L.U.", 20000.0, 66, "B81690471"),
                    ("Deloitte Technology & Transformation S-L.U.", 30000.0, 551, "B16436099"),
                    ("Deloitte Advisory, S.L.", 40000.0, 116, "B86466448"),
                )
            ],
            {
                "nombre": "Deloitte",
                "count": 3,
                "importe": 90000.0,
                "empresa_id": None,
                "empresa_ids": [66, 116, 551],
                "nifs": ["B16436099", "B81690471", "B86466448"],
                "es_agrupacion": True,
            },
            id="grupo-curado-por-nif",
        ),
    ],
)
def test_lo_que_se_agrupa_en_un_solo_competidor(filas, esperado):
    res = _competidores(filas)
    assert res.total_empresas == len(res.competitors) == 1
    assert res.competitors[0].model_dump(include=set(esperado)) == esperado


@pytest.mark.parametrize("nif", ["N/A", "0", "999999999", "*****0413**"])
def test_un_nif_de_relleno_no_junta_empresas_distintas(nif: str):
    """Relleno y enmascarado, los medidos el 2026-12-01 en adjudicaciones."""
    nombres = {"Empresa Norte, S.L.", "Empresa Sur, S.L."}
    res = _competidores([_fila(f"L-{n}", n, 10000.0, nif=nif) for n in sorted(nombres)])

    assert res.total_empresas == 2
    assert {c.nombre for c in res.competitors} == nombres
    assert all(c.nifs == [] for c in res.competitors)


def test_contratos_por_anio_usa_los_anios_activos_de_cada_empresa():
    rows = _rows()
    rows[-1]["fecha_adjudicacion"] = "2024-04-01"

    accenture = next(c for c in _competidores(rows).competitors if c.nombre == "Accenture")
    assert accenture.count == 2
    assert accenture.contratos_por_anio == 2


def test_baja_media_descarta_los_pares_imposibles():
    """Un 20 % y un 10 % de baja; el error de la fuente (87.095 € sobre un lote de
    100 €) y el adjudicado a cero no son bajas que medir."""
    pares = [(80000.0, 100000.0), (90000.0, 100000.0), (87095.0, 100.0), (0.0, 100000.0)]
    filas = [
        _fila(f"L{i}", "Accenture", adjudicado, presupuesto_efectivo=presupuesto)
        for i, (adjudicado, presupuesto) in enumerate(pares)
    ]
    assert _competidores(filas).competitors[0].baja_media == pytest.approx(15.0)
