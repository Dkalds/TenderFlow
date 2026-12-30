"""Núcleo tipado (T2) contra Postgres: lo que sin motor real no prueba nada."""

from __future__ import annotations

from collections.abc import Callable, Iterator
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest

from config import settings
from db.database import connect
from db.nucleo_tipado import (
    DETALLE_VERIFICACION,
    Lote,
    a_importe_num,
    a_timestamptz,
    importe_num_sql,
    rellenar_lote,
    verificar_lote,
)
from db.sql_fragments import clave_canonica_agrupable_sql
from db.upsert import Licitacion, upsert_licitaciones, upsert_licitaciones_with_history
from tests.test_nucleo_tipado import FECHAS_ISO, NO_SON_FECHA

# `db_float4` cambia tipos y tira las vistas que los leen: schema de usar y tirar
# también con TF_TEST_SCHEMA_STRATEGY=truncate.
pytestmark = pytest.mark.schema_propio


@pytest.fixture()
def db_float4(tmp_db: Any) -> None:
    """``importe`` y ``duracion_valor`` como en producción, ``real``, y no el
    ``double precision`` que crea ``alembic upgrade head``."""
    with connect() as c:
        c.execute("DROP MATERIALIZED VIEW IF EXISTS licitaciones_canonicas")
        c.execute("DROP VIEW IF EXISTS licitaciones_unicas")
        c.execute("ALTER TABLE licitaciones ALTER COLUMN importe TYPE real")
        c.execute("ALTER TABLE licitaciones ALTER COLUMN duracion_valor TYPE real")


def _lic(**campos: Any) -> Licitacion:
    base: dict[str, Any] = {
        "id_externo": "T2-001",
        "titulo": "Mantenimiento de la plataforma SAP del organismo",
        "organo_contratacion": "Ministerio de Hacienda",
        "cpv": "72200000",
        "importe": 500_000.0,
        "fecha_publicacion": "2026-01-15",
    }
    return Licitacion(**{**base, **campos})


def _fila(consulta: str, *params: Any) -> tuple[Any, ...]:
    with connect() as c:
        return tuple(c.execute(consulta, params).fetchone())


def _lotes(paso: Callable[[str, int], Lote]) -> Iterator[Lote]:
    desde = ""
    while (lote := paso(desde, 2)).hasta is not None:
        yield lote
        desde = lote.hasta


def _rellenar_todo() -> int:
    return sum(lote.afectadas for lote in _lotes(rellenar_lote))


def _verificar_todo() -> dict[str, int]:
    lotes = list(_lotes(verificar_lote))
    suma = {
        clave: sum(lote.detalle.get(clave, 0) for lote in lotes) for clave in DETALLE_VERIFICACION
    }
    return {**suma, "divergentes": sum(lote.afectadas for lote in lotes)}


def test_importe_num_hace_round_trip_exacto_con_la_columna_vieja_en_float4(db_float4: Any) -> None:
    """Y el backfill no machaca la sombra exacta con lo que queda en el ``real``:
    la verificación los compara con tolerancia."""
    importe = 12_345_678.91
    upsert_licitaciones_with_history([_lic(importe=importe)], source="ted")

    assert _rellenar_todo() == 0
    viejo, sombra = _fila("SELECT importe, importe_num FROM licitaciones")
    assert viejo != importe  # float4
    assert sombra == Decimal("12345678.91")
    assert float(sombra) == importe
    assert _verificar_todo()["divergentes"] == 0


@pytest.mark.parametrize(
    ("reingesta", "sombra"),
    [
        pytest.param(None, datetime(2026, 2, 1, 12, tzinfo=UTC), id="sin-fecha-la-conserva"),
        # Con prefijo ISO porque el CHECK de ``v59`` rechaza lo demás.
        pytest.param("2026-02-01 (estimada)", None, id="no-iso-la-vacia"),
    ],
)
def test_la_sombra_de_fecha_limite_sigue_a_la_reingesta(
    tmp_db: Any, reingesta: str | None, sombra: datetime | None
) -> None:
    upsert_licitaciones([_lic(fecha_limite="2026-02-01T12:00:00+00:00")])
    upsert_licitaciones([_lic(fecha_limite=reingesta)])
    assert _fila("SELECT fecha_limite_ts FROM licitaciones") == (sombra,)
    assert _verificar_todo()["divergentes"] == 0


@pytest.mark.parametrize("texto", [*FECHAS_ISO, *NO_SON_FECHA])
def test_funcion_sql_y_gemela_python_dan_lo_mismo(tmp_db: Any, texto: str) -> None:
    assert _fila("SELECT nucleo_iso_a_timestamptz(%s)", texto) == (a_timestamptz(texto),)


@pytest.mark.parametrize(
    "valor", [0.125, -0.125, 12_345_678.91, 999_999_999_999.99, 999_999_999_999.996, 1e13]
)
def test_importe_sql_y_gemela_python_dan_lo_mismo(tmp_db: Any, valor: float) -> None:
    consulta = f"SELECT {importe_num_sql('v')} FROM (SELECT CAST(%s AS double precision) AS v) s"  # noqa: S608 -- fragmento constante
    assert _fila(consulta, valor) == (a_importe_num(valor),)


def test_la_clave_canonica_no_se_mueve_con_el_backfill_ni_con_el_flag(
    tmp_db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Filas con las formas de fecha que existen y las sombras vacías, como las
    anteriores a ``v133``: la clave tiene que salir igual tras rellenar y encender."""
    upsert_licitaciones(
        [
            _lic(id_externo="A", fecha_publicacion="2026-01-31"),
            _lic(id_externo="B", fecha_publicacion="2026-01-31T23:59:59+00:00"),
            _lic(id_externo="C", fecha_publicacion="2026-02-01T00:00:00Z"),
            _lic(id_externo="D", fecha_publicacion=None),
        ]
    )
    with connect() as c:
        c.execute(
            "UPDATE licitaciones SET fecha_publicacion_ts = NULL, fecha_limite_ts = NULL, "
            "importe_num = NULL, duracion_valor_num = NULL"
        )

    def claves() -> list[tuple[str, str]]:
        with connect() as c:
            filas = c.execute(
                f"SELECT l.id_externo, {clave_canonica_agrupable_sql('l')} "  # noqa: S608 -- fragmento constante
                "FROM licitaciones l ORDER BY l.id_externo"
            ).fetchall()
        return [tuple(f) for f in filas]

    monkeypatch.setattr(settings, "NUCLEO_TIPADO_LECTURA", False)
    antes = claves()
    assert _verificar_todo()["divergentes"] > 0
    assert _rellenar_todo() > 0
    monkeypatch.setattr(settings, "NUCLEO_TIPADO_LECTURA", True)
    assert claves() == antes

    verificacion = _verificar_todo()
    assert verificacion["divergentes"] == 0
    assert verificacion["periodo_distinto"] == 0
    assert verificacion["fecha_publicacion_no_iso"] == 0


def test_indices_de_v134_existen_y_son_validos(tmp_db: Any) -> None:
    with connect() as c:
        filas = c.execute(
            "SELECT c.relname, i.indisvalid FROM pg_index i "
            "JOIN pg_class c ON c.oid = i.indexrelid "
            "WHERE c.relname IN ('idx_lic_fecha_publicacion_ts', 'idx_lic_fecha_limite_ts') "
            "AND c.relnamespace = current_schema()::regnamespace"
        ).fetchall()
    assert sorted(filas) == [
        ("idx_lic_fecha_limite_ts", True),
        ("idx_lic_fecha_publicacion_ts", True),
    ]


# ── Los mismos resultados con la lectura vieja y con la nueva ─────────────


def test_encender_la_lectura_no_cambia_ningun_resultado(
    db: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """La flag se enciende sola: nadie compara antes los resultados a mano."""
    from config import settings
    from db.repositories.aggregates import AggregateRepository
    from db.repositories.licitaciones import LicitacionRepository
    from db.upsert import upsert_licitaciones
    from shared.dto import FiltrosLicitacion

    limites = ("2099-07-31", "2099-07-31T14:00:00+00:00", "2099-08-01T00:00:00+00:00", None)
    upsert_licitaciones(
        [
            _lic(
                id_externo=f"L-{i:02d}",
                organo_contratacion=f"Órgano {i}",
                estado="PUB",
                importe=[1000.0, 250_000.55, None, 1000.0, 90_000_000.0][i % 5],
                fecha_publicacion=["2026-01-15", "2026-01-31T23:59:59+00:00", "2026-02-01"][i % 3],
                fecha_limite=limites[i % 4],
            )
            for i in range(24)
        ]
    )
    repo = LicitacionRepository()
    filtros = (
        {},
        {"fecha_desde": "2026-01-31", "fecha_hasta": "2026-02-01"},
        {"fecha_hasta": "2026-01-31"},
        {"cierre_desde": "2099-07-31", "cierre_hasta": "2099-07-31"},
        {"importe_min": 1000.0, "importe_max": 250_000.55},
    )

    def todo() -> list[Any]:
        salida: list[Any] = []
        for f in filtros:
            filas, total = repo.list_paginated(FiltrosLicitacion(**f))
            # Sin orden: el listado por offset no desempata las fechas iguales.
            salida.append((f, total, sorted((x["id_externo"], x["importe"]) for x in filas)))
            for orden in (None, "importe", "-importe", "fecha_publicacion", "-fecha_publicacion"):
                filas = repo.list_cursor(FiltrosLicitacion(**f), sort=orden)
                salida.append((f, orden, [x["id_externo"] for x in filas]))
        candidatas = AggregateRepository().scoring_candidates(hoy_iso="2099-07-31T12:00:00+00:00")
        salida.append(sorted(c["id_externo"] for c in candidatas))
        return salida

    monkeypatch.setattr(settings, "NUCLEO_TIPADO_LECTURA", False)
    antes = todo()
    assert antes[-1]
    monkeypatch.setattr(settings, "NUCLEO_TIPADO_LECTURA", True)
    for viejo, nuevo in zip(antes, todo(), strict=True):
        assert nuevo == viejo
