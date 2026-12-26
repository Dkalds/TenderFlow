"""Escrituras de los sembradores (``db/semillas.py``) contra Postgres."""

from __future__ import annotations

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
from scripts.backfill_universo_negativos import main as backfill_universo_negativos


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


def test_insertar_negativos_no_duplica_y_guarda_la_fecha_de_la_fuente(tmp_db) -> None:
    filas = [_negativo("NEG-1"), _negativo("NEG-2")]

    assert insertar_negativos(filas) == (2, 0)
    assert insertar_negativos(filas) == (0, 2)

    with connect() as c:
        fila = c.execute(
            "SELECT fecha_actualizacion_fuente, url, organo_ref_fuente, tecnologia, "
            "raw_keywords, fecha_extraccion IS NOT NULL "
            "FROM licitaciones WHERE id_externo = 'NEG-1'"
        ).fetchone()
    assert fila[0] == "2026-10-02T09:00:00+02:00"
    assert fila[1] == "https://contrataciondelestado.es/x"
    assert fila[2] == "L01280796"
    assert fila[3] is None
    assert fila[4] is None
    assert fila[5] is True


def test_insertar_negativos_escribe_las_sombras_como_el_upsert(tmp_db) -> None:
    # Sin ellas el healthcheck avisa (`licitaciones_sin_sombra_fecha`): el
    # 2026-11-22 entraron así 701 negativos del entrenamiento SAP.
    insertar_negativos([_negativo("NEG-1")])

    with connect() as c:
        fila = c.execute(
            "SELECT fecha_extraccion = primera_extraccion, "
            "fecha_extraccion_ts = fecha_extraccion::timestamptz, "
            "fecha_extraccion LIKE '____-__-__T%', "
            "fecha_actualizacion_fuente_ts, fecha_publicacion_ts IS NOT NULL, importe_num "
            "FROM licitaciones WHERE id_externo = 'NEG-1'"
        ).fetchone()
    assert fila[:3] == (True, True, True)
    assert fila[3].isoformat() == "2026-10-02T07:00:00+00:00"
    assert fila[4] is True
    assert fila[5] == 12000.0


def test_insertar_negativos_sin_filas_no_abre_conexion(tmp_db) -> None:
    assert insertar_negativos([]) == (0, 0)


def _en_el_radar() -> set[str]:
    sql = f"SELECT l.id_externo FROM licitaciones l WHERE {TECHNOLOGY_OBSERVED_SQL}"  # noqa: S608 — constante del módulo
    with connect() as c:
        return {str(f[0]) for f in c.execute(sql).fetchall()}


def _con_prediccion() -> set[str]:
    with connect() as c:
        return {
            str(f[0]) for f in c.execute("SELECT licitacion_id FROM predicciones_baja").fetchall()
        }


def test_un_negativo_entrena_el_clasificador_pero_no_cuenta_como_tecnologia(tmp_db) -> None:
    # Sin universo propio, `COALESCE(NULL → technology_observed)` lo contaba como
    # licitación del radar: 1.211 de las 4.347 que puntuó baja el 2026-12-26.
    insertar_negativos([_negativo("NEG-1")])

    assert _en_el_radar() == set()
    assert [f["id_externo"] for f in filas_entrenamiento_sap()] == ["NEG-1"]


def test_la_ingesta_reclama_un_expediente_sembrado(tmp_db) -> None:
    insertar_negativos([_negativo("NEG-1")])

    upsert_licitaciones(
        [
            Licitacion(
                id_externo="NEG-1",
                titulo="Mantenimiento SAP",
                estado="PUB",
                analysis_universe="technology_observed",
            )
        ]
    )

    assert _en_el_radar() == {"NEG-1"}


def test_el_backfill_declara_los_negativos_ya_sembrados_y_nada_mas(tmp_db) -> None:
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
    assert _con_prediccion() == {"LEG-1"}
    assert declarar_universo_negativos(escribir=True) == (0, 0)


def test_predicciones_demo_se_actualizan_y_el_reset_las_borra(tmp_db) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fuente, fecha_extraccion) "
            "VALUES ('SEED-1', 'Demo', 'seed', '2026-01-01')"
        )
    upsert_predicciones_demo([("SEED-1", 0.1, 0.2, 0.3, 0, "2026-01-01T00:00:00Z")])
    upsert_predicciones_demo([("SEED-1", 0.2, 0.3, 0.4, 0, "2026-01-02T00:00:00Z")])

    with connect() as c:
        filas = c.execute(
            "SELECT p50 FROM predicciones_baja WHERE licitacion_id = 'SEED-1'"
        ).fetchall()
    assert [round(float(f[0]), 2) for f in filas] == [0.3]

    borrar_semilla_dev()

    with connect() as c:
        quedan = c.execute(
            "SELECT (SELECT COUNT(*) FROM predicciones_baja), "
            "(SELECT COUNT(*) FROM licitaciones WHERE fuente = 'seed')"
        ).fetchone()
    assert tuple(quedan) == (0, 0)
