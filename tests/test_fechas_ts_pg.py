"""Fechas a ``timestamptz``, fase 1 (``v159``) contra Postgres.

Lo que sin motor real no prueba nada: la paridad de ``nucleo_iso_a_timestamptz`` con su
gemela de Python, que triggers y upsert mantienen la sombra, que el backfill es
idempotente y que la lectura dual ordena por instante donde el texto se equivoca.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from functools import partial
from typing import Any

import pytest

from config import settings
from db.database import connect
from db.fechas_ts import a_timestamptz, cursor_de_texto, rellenar_lote, tabla, verificar_lote
from db.repositories.licitaciones import LicitacionRepository
from db.upsert import Licitacion, upsert_licitaciones_with_history
from tests.test_unit_fechas_ts import FORMATOS_PRODUCCION
from tests.usuarios import crear_usuario_con_organizacion

pytestmark = pytest.mark.usefixtures("tmp_db")


@pytest.fixture()
def lectura(monkeypatch: pytest.MonkeyPatch) -> Callable[[bool], None]:
    return partial(monkeypatch.setattr, settings, "FECHAS_TS_LECTURA")


def _ingerir(*ids: str, **campos: Any) -> None:
    base = {
        "titulo": "Mantenimiento de la plataforma SAP del organismo",
        "organo_contratacion": "Ministerio de Hacienda",
        "fecha_publicacion": "2026-01-15",
        **campos,
    }
    upsert_licitaciones_with_history(
        [Licitacion(id_externo=i, **base) for i in ids or ("FTS-001",)], source="test"
    )


def _fila(sql: str, *params: Any) -> tuple[Any, ...]:
    with connect() as c:
        return tuple(c.execute(sql, params).fetchone())


@pytest.mark.parametrize("texto", [texto for texto, _ in FORMATOS_PRODUCCION])
def test_las_gemelas_coinciden_en_cada_formato_de_produccion(texto: str) -> None:
    assert _fila("SELECT nucleo_iso_a_timestamptz(%s)", texto) == (a_timestamptz(texto),)


def test_la_gemela_sql_no_falla_en_un_plan_paralelo() -> None:
    """Antes de Postgres 17 su bloque EXCEPTION fallaba dentro de un worker."""
    with connect() as c:
        c.execute("SET LOCAL debug_parallel_query = on")
        fila = c.execute("SELECT nucleo_iso_a_timestamptz(%s)", ["2026-02-30"]).fetchone()

    assert fila[0] is None


def test_el_upsert_escribe_las_sombras_y_la_reingesta_las_mueve() -> None:
    _ingerir(
        fecha_inicio="2026-02-01",
        fecha_fin="2026-12-31",
        fecha_actualizacion_fuente="2026-07-13T13:26:08.273Z",
    )
    texto, *sombras = _fila(
        "SELECT fecha_extraccion, fecha_extraccion_ts, fecha_inicio_ts, fecha_fin_ts, "
        "fecha_actualizacion_fuente_ts FROM licitaciones"
    )
    assert sombras == [
        datetime.fromisoformat(texto),
        datetime(2026, 2, 1, tzinfo=UTC),
        datetime(2026, 12, 31, tzinfo=UTC),
        datetime(2026, 7, 13, 13, 26, 8, 273000, tzinfo=UTC),
    ]

    # `fecha_fin` no es COALESCE en el upsert: su sombra tampoco.
    _ingerir(fecha_fin=None)
    assert _fila("SELECT fecha_fin, fecha_fin_ts FROM licitaciones") == (None, None)


def test_los_triggers_mantienen_las_sombras_con_cualquier_escritor() -> None:
    _ingerir()
    # El DEFAULT de created_at/updated_at (v151) también pasa por el trigger.
    creado, creado_ts, fetched_ts = _fila(
        "INSERT INTO documentos (licitacion_id, tipo, uri, status) "
        "VALUES ('FTS-001', 'legal', 'https://x/1', 'pending') "
        "RETURNING created_at, created_at_ts, fetched_at_ts"
    )
    assert creado_ts == datetime.fromisoformat(creado)
    assert fetched_ts is None
    assert _fila(
        "UPDATE documentos SET fetched_at = '2026-09-04 09:38:20.097671+00' RETURNING fetched_at_ts"
    ) == (datetime(2026, 9, 4, 9, 38, 20, 97671, tzinfo=UTC),)
    assert _fila(
        "INSERT INTO adjudicaciones (licitacion_id, nombre, fecha_adjudicacion, "
        "fecha_extraccion) VALUES ('FTS-001', 'Empresa', '2026-05-20', '2026-05-21') "
        "RETURNING fecha_adjudicacion_ts"
    ) == (datetime(2026, 5, 20, tzinfo=UTC),)


def test_las_notificaciones_llevan_sombra_al_crearse_y_al_leerse() -> None:
    from db.notifications import insert_user_notification, marcar_todas_alertas_leidas

    duena, org = crear_usuario_con_organizacion("fechas-ts@example.test")
    insert_user_notification(
        user_id=duena,
        type_="deadline_7",
        title="Plazo",
        body=None,
        licitacion_id=None,
        organization_id=org,
        created_at="2026-09-04 09:38:20+00",
    )
    leer = "SELECT created_at_ts, read_at, read_at_ts FROM user_notifications WHERE user_id = %s"
    assert _fila(leer, duena) == (datetime(2026, 9, 4, 9, 38, 20, tzinfo=UTC), None, None)

    marcar_todas_alertas_leidas(user_id=duena)
    _, leido, leido_ts = _fila(leer, duena)
    assert leido is not None and leido_ts == datetime.fromisoformat(leido)


def _recorrer(funcion: Any) -> tuple[int, dict[str, int]]:
    desde: Any = cursor_de_texto(tabla("licitaciones"), "")
    total, detalle = 0, {}
    while (lote := funcion("licitaciones", desde, 2)).hasta is not None:
        total += lote.afectadas
        for clave, valor in lote.detalle.items():
            detalle[clave] = detalle.get(clave, 0) + valor
        desde = lote.hasta
    return total, detalle


def test_el_backfill_rellena_es_idempotente_y_deja_la_verificacion_en_cero() -> None:
    _ingerir(*(f"FTS-{i:03d}" for i in range(5)), fecha_inicio="2026-02-01")
    with connect() as c:
        # Filas «anteriores a v159»: sombras vacías y un formato mezclado.
        c.execute(
            "UPDATE licitaciones SET fecha_extraccion_ts = NULL, fecha_inicio_ts = NULL, "
            "primera_extraccion = '2026-05-11 01:49:44'"
        )
    assert _recorrer(verificar_lote)[0] == 5

    assert _recorrer(rellenar_lote)[0] == 5
    assert _recorrer(rellenar_lote)[0] == 0  # idempotente

    divergentes, detalle = _recorrer(verificar_lote)
    assert divergentes == 0
    assert set(detalle.values()) == {0}
    with connect() as c:
        primera = c.execute("SELECT DISTINCT primera_extraccion_ts FROM licitaciones").fetchall()
    assert primera == [(datetime(2026, 5, 11, 1, 49, 44, tzinfo=UTC),)]


def test_la_verificacion_cuenta_aparte_lo_que_no_es_iso() -> None:
    # El CHECK de v59 solo exige el prefijo AAAA-MM-DD: un 30 de febrero pasa
    # y es justo la «fecha no ISO» que la sombra deja a NULL.
    _ingerir(fecha_inicio="2026-02-30")
    divergentes, detalle = _recorrer(verificar_lote)
    assert divergentes == 0
    assert detalle["fecha_inicio_no_iso"] == 1
    assert _fila("SELECT fecha_inicio_ts FROM licitaciones") == (None,)


def test_el_historial_ordena_por_instante_con_la_lectura_dual(
    lectura: Callable[[bool], None],
) -> None:
    _ingerir()
    antes, despues = "2026-09-04T09:00:00.000000+00:00", "2026-09-04 10:00:00.000000+00"
    with connect() as c:
        c.execute("DELETE FROM licitaciones_history WHERE id_externo = 'FTS-001'")
        c.executemany(
            "INSERT INTO licitaciones_history (id_externo, captured_at, source, "
            "snapshot_json, changed_fields) VALUES ('FTS-001', %s, 'test', '{}', '[]')",
            [(antes,), (despues,)],
        )

    def historial() -> list[str]:
        return [h["captured_at"] for h in LicitacionRepository().get_history("FTS-001")]

    lectura(False)
    assert historial() == [antes, despues]  # el fallo: ' ' < 'T'
    lectura(True)
    assert historial() == [despues, antes]


def test_ultima_extraccion_y_recientes_leen_por_instante(lectura: Callable[[bool], None]) -> None:
    """``fetch_recent`` compara con el parámetro casteado y ordena por instante."""
    _ingerir("FTS-A", "FTS-B")
    with connect() as c:
        c.executemany(
            "UPDATE licitaciones SET fecha_extraccion = %s, fecha_extraccion_ts = %s, "
            "fecha_actualizacion_fuente = NULL WHERE id_externo = %s",
            [
                ("2026-09-04T09:00:00+00:00", "2026-09-04T09:00:00+00:00", "FTS-A"),
                ("2026-09-04 10:00:00+00", "2026-09-04T10:00:00+00:00", "FTS-B"),
            ],
        )
    repo = LicitacionRepository()

    def recientes() -> list[str]:
        desde = "2026-09-04T08:00:00+00:00"
        filas = repo.fetch_recent(since_extraccion=desde, since_actualizacion=desde, limit=10)
        return [r["id_externo"] for r in filas]

    lectura(False)
    assert repo.get_last_extraction_date() == "2026-09-04T09:00:00+00:00"
    assert recientes() == ["FTS-A"]  # ' ' < 'T': B se cae
    lectura(True)
    assert repo.get_last_extraction_date() == "2026-09-04T10:00:00+00:00"
    assert recientes() == ["FTS-B", "FTS-A"]


@pytest.mark.parametrize("tipada", [False, True])
def test_las_lecturas_duales_corren_con_y_sin_la_sombra(
    lectura: Callable[[bool], None], tipada: bool
) -> None:
    """Cada lector que pasó a ``instante_sql`` es SQL válido en los dos modos."""
    from db.repositories.adjudicaciones import AdjudicacionRepository
    from db.repositories.cuentas import CuentasRepository
    from db.repositories.dedupe import ted_esperando_placsp
    from db.repositories.pursuits import PursuitRepository
    from db.repositories.source_health import SourceHealthRepository

    lectura(tipada)
    hoy = datetime.now(UTC).isoformat()
    assert SourceHealthRepository().latency_samples(limit=5) == []
    assert AdjudicacionRepository().load_para_retencion() == []
    assert CuentasRepository().publicaciones_nuevas(desde_iso="2026-01-01", hasta_iso=hoy) == []
    assert ted_esperando_placsp(hoy) == []
    assert PursuitRepository().cruces_con_competidor(1, ["x"], desde_iso="2026-01-01") == []
