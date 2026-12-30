"""Escrituras de los sembradores (``db/semillas.py``) contra Postgres."""

from __future__ import annotations

import pytest

from db.database import connect
from db.repositories.ml_dataset import filas_entrenamiento_sap
from db.semillas import (
    borrar_semilla_dev,
    declarar_universo_negativos,
    insertar_negativos,
    upsert_predicciones_demo,
)
from db.sql_fragments import TECHNOLOGY_OBSERVED_SQL
from db.upsert import Licitacion, upsert_licitaciones
from db.users import create_user
from scripts.backfill_universo_negativos import main as backfill_universo_negativos
from scripts.seed_dev import step_comparables, step_licitaciones

pytestmark = pytest.mark.usefixtures("tmp_db")


def _negativo(id_externo: str) -> tuple[object, ...]:
    # Orden de `scraper.seed_negatives._collect_negatives_from_month`.
    return (
        id_externo,
        "Suministro de mobiliario",
        "Sillas y mesas",
        "Ayuntamiento de Prueba",
        12000.0,
        "EUR",
        "39100000",
        "Suministros",
        "PUB",
        "2026-10-01",
        "2026-10-02T09:00:00+02:00",
        "https://contrataciondelestado.es/x",
        "Madrid",
        "ES300",
        "Comunidad de Madrid",
        12,
        "MON",
        None,
        None,
        None,
        "L01280796",
    )


def _ids(sql: str) -> set[str]:
    with connect() as c:
        return {str(f[0]) for f in c.execute(sql).fetchall()}


def _en_el_radar() -> set[str]:
    return _ids(f"SELECT l.id_externo FROM licitaciones l WHERE {TECHNOLOGY_OBSERVED_SQL}")  # noqa: S608 — constante del módulo


def test_insertar_negativos_no_duplica_y_escribe_las_sombras_como_el_upsert() -> None:
    """Sin las sombras de fecha e importe salta el healthcheck."""
    filas = [_negativo("NEG-1"), _negativo("NEG-2")]

    assert insertar_negativos([]) == (0, 0)
    assert insertar_negativos(filas) == (2, 0)
    assert insertar_negativos(filas) == (0, 2)

    with connect() as c:
        fila = c.execute(
            "SELECT fecha_actualizacion_fuente, url, organo_ref_fuente, tecnologia, raw_keywords, "
            "fecha_extraccion = primera_extraccion, "
            "fecha_extraccion_ts = fecha_extraccion::timestamptz, "
            "fecha_extraccion LIKE '____-__-__T%', "
            "fecha_publicacion_ts IS NOT NULL, importe_num, fecha_actualizacion_fuente_ts "
            "FROM licitaciones WHERE id_externo = 'NEG-1'"
        ).fetchone()
    assert tuple(fila[:3]) == (
        "2026-10-02T09:00:00+02:00",
        "https://contrataciondelestado.es/x",
        "L01280796",
    )
    assert tuple(fila[3:10]) == (None, None, True, True, True, True, 12000.0)
    assert fila[10].isoformat() == "2026-10-02T07:00:00+00:00"


def test_un_negativo_entrena_el_clasificador_y_solo_entra_al_radar_si_la_ingesta_lo_reclama() -> (
    None
):
    insertar_negativos([_negativo("NEG-1")])

    assert _en_el_radar() == set()
    assert [f["id_externo"] for f in filas_entrenamiento_sap()] == ["NEG-1"]

    reclamado = Licitacion(
        id_externo="NEG-1",
        titulo="Mantenimiento SAP",
        estado="PUB",
        analysis_universe="technology_observed",
    )
    upsert_licitaciones([reclamado])

    assert _en_el_radar() == {"NEG-1"}


def test_el_backfill_declara_los_negativos_ya_sembrados_y_nada_mas() -> None:
    insertar_negativos([_negativo("NEG-1"), _negativo("NEG-2")])
    upsert_licitaciones(
        [
            # Legado real del radar: sin universo, pero con su keyword.
            Licitacion(id_externo="LEG-1", titulo="Licencias SAP", raw_keywords="sap"),
            # Legado de otra fuente sin etiqueta: no lo sembró nadie.
            Licitacion(id_externo="pscp:1", titulo="Programari", fuente="pscp"),
            # Admitida por CPV, sin keyword: la distingue su motivo de inclusión.
            Licitacion(id_externo="CPV-1", titulo="Nóminas", inclusion_reason="cpv_ti_universe"),
        ]
    )
    with connect() as c:
        c.execute("UPDATE licitaciones SET analysis_universe = NULL")
    upsert_predicciones_demo(
        [(i, 0.1, 0.2, 0.3, 8, "2026-12-26T00:00:00Z") for i in ("NEG-1", "LEG-1")]
    )

    assert backfill_universo_negativos([]) == 0
    assert _en_el_radar() == {"NEG-1", "NEG-2", "LEG-1", "pscp:1", "CPV-1"}

    assert backfill_universo_negativos(["--aplicar"]) == 0
    assert _en_el_radar() == {"LEG-1", "pscp:1", "CPV-1"}
    # Fuera de la población nadie refrescaría esa predicción.
    assert _ids("SELECT licitacion_id FROM predicciones_baja") == {"LEG-1"}
    assert declarar_universo_negativos(escribir=True) == (0, 0)


def test_predicciones_demo_se_actualizan_y_el_reset_las_borra() -> None:
    upsert_licitaciones([Licitacion(id_externo="SEED-1", titulo="Demo", fuente="seed")])
    upsert_predicciones_demo([("SEED-1", 0.1, 0.2, 0.3, 0, "2026-01-01T00:00:00Z")])
    upsert_predicciones_demo([("SEED-1", 0.2, 0.3, 0.4, 0, "2026-01-02T00:00:00Z")])

    assert _ids("SELECT round(p50::numeric, 2) FROM predicciones_baja") == {"0.30"}

    # Con historial, como cualquier fila que cambió entre dos siembras: su FK no va en cascada.
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones_history "
            "(id_externo, captured_at, snapshot_json, changed_fields) "
            "VALUES ('SEED-1', '2026-01-02', '{}', 'estado')"
        )

    borrar_semilla_dev()

    assert _ids("SELECT licitacion_id FROM predicciones_baja") == set()
    assert _ids("SELECT id_externo FROM licitaciones WHERE fuente = 'seed'") == set()


def test_los_comparables_dan_historico_y_se_borran_con_la_semilla() -> None:
    """Lo que enseñan las capturas de la portada, y que el reset lo recoge entero."""
    usuario = create_user(email="demo@example.test", password_hash="x")  # pragma: allowlist secret
    step_licitaciones()
    step_comparables(usuario)

    adjudicados = _ids("SELECT licitacion_id FROM adjudicaciones")
    assert {i.rsplit("-", 1)[0] for i in adjudicados} == {"SEED-COMP"}
    assert _ids("SELECT licitacion_id FROM tender_fact_sheets") == {"SEED-2026-008"}

    borrar_semilla_dev()

    for tabla in ("adjudicaciones", "tender_fact_sheets"):
        assert _ids(f"SELECT licitacion_id FROM {tabla}") == set()  # noqa: S608 — literales de arriba
    assert _ids("SELECT id_externo FROM licitaciones") == set()
