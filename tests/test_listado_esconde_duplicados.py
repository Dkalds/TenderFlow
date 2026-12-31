"""El listado esconde las republicaciones igual que el Radar (ADR-026 D23).

La regla de punta a punta sobre Postgres: las superficies que comparten el
universo del listado esconden ``pending`` y ``confirmed`` y dejan ver
``rejected``; los KPIs que abren el listado cuentan lo mismo que la lista enseña;
las agregaciones de Mercado siguen contando («métrica cuenta»); y la ficha del
duplicado sigue respondiendo, porque un enlace guardado no puede romperse por
una marca del job nocturno.
"""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta

import pytest

from db.database import connect
from db.kpi_precompute import compute_all_kpis
from db.repositories.aggregates import AggregateRepository, LicitacionesFilters
from db.repositories.licitaciones import LicitacionRepository
from shared.dto import FiltrosLicitacion
from tests.escenarios import sembrar_licitacion

CANONICA = "PLACSP-1/2026"
PENDING = "ted:111-2026"
CONFIRMED = "ted:222-2026"
REJECTED = "pscp:333"
OTRA = "PLACSP-2/2026"

#: Lo que el listado tiene que enseñar: la canónica, la otra y la rechazada.
VISIBLES = {CANONICA, OTRA, REJECTED}

_TODO = LicitacionesFilters()


def _hoy() -> datetime:
    return datetime.now(UTC).replace(microsecond=0)


@pytest.fixture(autouse=True)
def corpus(tmp_db: object) -> None:
    """Cinco expedientes clasificados y abiertos; tres marcados contra la canónica."""
    hoy = _hoy()
    for id_externo in (CANONICA, PENDING, CONFIRMED, REJECTED, OTRA):
        sembrar_licitacion(
            id_externo,
            "Licencias SAP de otro órgano" if id_externo == OTRA else "Mantenimiento SAP",
            estado="PUB",
            fecha_publicacion=hoy.isoformat(),
            fecha_limite=(hoy + timedelta(days=20)).isoformat(),
            fecha_extraccion=hoy.date().isoformat(),
            tecnologia="SAP",
            ccaa="Madrid",
        )
    marcas = {"pending": (PENDING, 0.8), "confirmed": (CONFIRMED, 1.0), "rejected": (REJECTED, 0.8)}
    with connect() as c:
        for status, (licitacion_id, confianza) in marcas.items():
            c.execute(
                "INSERT INTO licitaciones_duplicados "
                "(licitacion_id, canonical_id, clave_match, confianza, status) "
                "VALUES (%s, %s, 'republicacion', %s, %s)",
                (licitacion_id, CANONICA, confianza, status),
            )


@pytest.mark.parametrize(
    "filas",
    [
        lambda r: r.list_paginated(limit=50)[0],
        lambda r: r.list_cursor(limit=50),
        # La rama FTS construye su propio WHERE: tiene que aplicar la misma regla.
        lambda r: r.list_paginated(FiltrosLicitacion(q="SAP"), limit=50)[0],
        lambda r: r.fetch_for_pdf(limit=50),
        # El SSE del dashboard es otra cara del listado.
        lambda r: r.fetch_recent(
            since_extraccion="2000-01-01", since_actualizacion="2000-01-01", limit=50
        ),
        lambda _: AggregateRepository().scoring_candidates(hoy_iso=_hoy().isoformat()),
        lambda r: r.list_en_plazo(_hoy().date()),
    ],
    ids=["paginado", "cursor", "texto", "export", "feed en vivo", "radar", "en plazo"],
)
def test_las_listas_esconden_pending_y_confirmed_y_dejan_ver_rejected(filas) -> None:
    assert {f["id_externo"] for f in filas(LicitacionRepository())} == VISIBLES


def _kpis_del_snapshot_global() -> int:
    """El camino precalculado del overview."""
    with connect() as c:
        filas = compute_all_kpis(c)
    [kpis] = [f for f in filas if f["metrica"] == "ov_kpis" and f["dimension"] == "global"]
    return int(json.loads(str(kpis["valor_text"]))["total"])


def _cierres_del_calendario() -> int:
    """Cada día del calendario enlaza al listado filtrado por cierre."""
    dias = AggregateRepository().vencimientos_diarios(
        _TODO,
        desde_iso=_hoy().date().isoformat(),
        hasta_exclusivo_iso=(_hoy() + timedelta(days=30)).date().isoformat(),
    )
    return sum(int(d["count"]) for d in dias)


@pytest.mark.parametrize(
    "total",
    [
        lambda: LicitacionRepository().list_paginated(limit=50)[1],
        lambda: LicitacionRepository().list_paginated(FiltrosLicitacion(q="SAP"), limit=50)[1],
        lambda: LicitacionRepository().list_paginated(FiltrosLicitacion(ccaa="Madrid"))[1],
        lambda: LicitacionRepository().count_cursor(),
        lambda: AggregateRepository().overview_kpis(LicitacionesFilters(ccaa="Madrid"))["total"],
        _kpis_del_snapshot_global,
        lambda: AggregateRepository().count_total_activas(),
        _cierres_del_calendario,
    ],
    ids=["paginado", "texto", "ambito", "cursor", "kpis", "snapshot", "activas", "calendario"],
)
def test_las_cifras_de_encima_cuentan_lo_que_la_lista_ensena(total) -> None:
    assert total() == len(VISIBLES)


def test_las_agregaciones_de_mercado_no_esconden() -> None:
    """Mercado no es una lista: agrega sobre el ámbito entero."""
    repo = AggregateRepository()
    assert repo.tecnologias_total_y_sin_clasificar(_TODO)[0] == 5
    assert sum(int(f["count"]) for f in repo.geography_by_ccaa(_TODO)) == 5


@pytest.mark.parametrize("id_externo", [PENDING, CONFIRMED])
def test_la_ficha_de_un_duplicado_sigue_respondiendo(id_externo) -> None:
    """Esconder es cosa del listado; un enlace guardado no puede romperse."""
    repo = LicitacionRepository()
    assert repo.get_by_id(id_externo) is not None
    assert repo.exists(id_externo)
