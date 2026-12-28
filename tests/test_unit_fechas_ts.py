"""Fechas a ``timestamptz``, fase 1 (``v159``/``v160``): lo que se prueba sin base.

El parseo de los formatos reales, que migración, registro y fragmentos describan las
mismas columnas, la forma del SQL (migración, upsert, backfill y lectura dual con el
flag apagado y encendido) y el script de backfill. Lo que necesita Postgres vive en
``tests/test_fechas_ts_pg.py``.
"""

from __future__ import annotations

import importlib
import json
from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime, timedelta, timezone
from functools import partial
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

import db.repositories.adjudicaciones as adj
import db.repositories.documentos as docs
import db.repositories.licitaciones as lics
import db.repositories.novedades as nov
import db.sql_fragments as sf
import db.upsert as upsert
from config import settings
from db.fechas_ts import (
    LIC_COLUMNAS_UPSERT,
    TABLAS,
    Lote,
    a_timestamptz,
    cursor_de_texto,
    detalle_verificacion,
    sombras_presentes,
    sql_rellenar,
    sql_verificar,
    tabla,
    valores_lic,
)
from db.nucleo_tipado import COLUMNAS_SOMBRA
from scripts import backfill_fechas_ts as script

_GOLDEN = Path(__file__).parent / "fixtures" / "placsp" / "golden.jsonl"
_V159 = "v159_fechas_ts_sombra"
_V160 = "v160_fechas_ts_indices"


def _migracion(nombre: str) -> Any:
    return importlib.import_module(f"db.alembic.versions.{nombre}")


def _sql_emitido(nombre: str, funcion: str, *, dialecto: str = "postgresql") -> list[str]:
    modulo = _migracion(nombre)
    emitido: list[str] = []
    with patch.object(modulo, "op") as op_falso:
        op_falso.get_bind.return_value.dialect.name = dialecto
        op_falso.execute.side_effect = emitido.append
        getattr(modulo, funcion)()
    return emitido


# ── Parseo de formatos reales ─────────────────────────────────────────────

_MAS1 = timezone(timedelta(hours=1))
_MAS2 = timezone(timedelta(hours=2))

#: Una muestra por forma distinta en producción (2026-10-25), con su instante.
FORMATOS_PRODUCCION: list[tuple[str, datetime]] = [
    # now_utc_iso().
    ("2026-05-11T00:36:11.459410+00:00", datetime(2026, 5, 11, 0, 36, 11, 459410, tzinfo=UTC)),
    # now()::text que v151 no alcanzó: espacio, offset sin minutos y de 1 a 6 decimales.
    ("2026-09-04 09:38:20.097671+00", datetime(2026, 9, 4, 9, 38, 20, 97671, tzinfo=UTC)),
    ("2026-09-04 09:38:25.66429+00", datetime(2026, 9, 4, 9, 38, 25, 664290, tzinfo=UTC)),
    ("2026-09-04 09:38:23.5336+00", datetime(2026, 9, 4, 9, 38, 23, 533600, tzinfo=UTC)),
    ("2026-09-04 09:39:39.071+00", datetime(2026, 9, 4, 9, 39, 39, 71000, tzinfo=UTC)),
    ("2026-09-04 09:47:03.3+00", datetime(2026, 9, 4, 9, 47, 3, 300000, tzinfo=UTC)),
    # datetime('now') de SQLite, sin zona: se lee UTC (v152).
    ("2026-05-11 01:49:44", datetime(2026, 5, 11, 1, 49, 44, tzinfo=UTC)),
    # Fecha sola: fecha_inicio, fecha_fin, fecha_adjudicacion, fecha_extraccion.
    ("2025-01-01", datetime(2025, 1, 1, tzinfo=UTC)),
    ("2017-12-31", datetime(2017, 12, 31, tzinfo=UTC)),
    # fecha_actualizacion_fuente: el <updated> del feed, con milisegundos.
    ("2026-07-13T13:26:08.273Z", datetime(2026, 7, 13, 13, 26, 8, 273000, tzinfo=UTC)),
    ("2017-12-30T09:34:52.459+01:00", datetime(2017, 12, 30, 9, 34, 52, 459000, tzinfo=_MAS1)),
    ("2018-06-09T00:00:00+02:00", datetime(2018, 6, 9, tzinfo=_MAS2)),
    ("2024-03-15T00:00:00Z", datetime(2024, 3, 15, tzinfo=UTC)),
]


@pytest.mark.parametrize(
    ("texto", "instante"),
    [
        *FORMATOS_PRODUCCION,
        # Basura de origen pero fecha válida: la sombra describe el texto.
        ("0021-03-01", datetime(21, 3, 1, tzinfo=UTC)),
    ],
)
def test_cada_formato_de_produccion_se_traduce_a_su_instante(
    texto: str, instante: datetime
) -> None:
    resultado = a_timestamptz(texto)
    assert resultado == instante
    assert resultado is not None and resultado.tzinfo is not None


def test_el_espacio_y_la_t_del_mismo_dia_ordenan_como_instantes() -> None:
    """El fallo que motiva el ítem: como texto, ``' ' < 'T'`` invierte el orden."""
    antes = "2026-09-04T09:00:00.000000+00:00"
    despues = "2026-09-04 10:00:00.000000+00"
    assert despues < antes  # como texto, al revés
    ts_antes, ts_despues = a_timestamptz(antes), a_timestamptz(despues)
    assert ts_antes is not None and ts_despues is not None
    assert ts_despues > ts_antes


@pytest.mark.parametrize(
    "basura",
    [
        "",
        "no es fecha",
        "2026-02-30",
        "2026-13-01",
        "0000-01-01",
        "2026-01-01T24:00:00",
        "31/12/2026",
    ],
)
def test_lo_que_no_es_una_fecha_da_none(basura: str) -> None:
    assert a_timestamptz(basura) is None


def _fechas_del_golden() -> list[tuple[str, str]]:
    campos_lic = ("fecha_inicio", "fecha_fin", "fecha_actualizacion_fuente")
    vistas: list[tuple[str, str]] = []
    for linea in _GOLDEN.read_text(encoding="utf-8").splitlines():
        if not linea.strip() or linea.startswith("#"):
            continue
        esperado = json.loads(linea)["esperado"] or {}
        lic = esperado.get("licitacion") or {}
        vistas.extend((c, lic[c]) for c in campos_lic if lic.get(c))
        vistas.extend(
            ("fecha_adjudicacion", a["fecha_adjudicacion"])
            for a in esperado.get("adjudicaciones") or []
            if a.get("fecha_adjudicacion")
        )
    return vistas


def test_todo_lo_que_emite_el_parser_codice_tiene_sombra() -> None:
    """El corpus golden es la salida del parser sobre XML real de PLACSP: una forma nueva
    de fecha que la sombra no entendiera saldría ``NULL`` y la fase 2 la perdería."""
    vistas = _fechas_del_golden()
    assert len(vistas) >= 10, "el corpus golden dejó de traer fechas de estas columnas"
    assert [(c, v) for c, v in vistas if a_timestamptz(v) is None] == []


# ── Las tres descripciones de las columnas coinciden ──────────────────────


def test_migracion_registro_fragmentos_y_upsert_describen_las_mismas_columnas() -> None:
    v159 = _migracion(_V159)
    assert {t.nombre: t.columnas for t in TABLAS} == v159.COLUMNAS
    assert set(v159.CON_TRIGGER) == {t.nombre for t in TABLAS if t.escritura == "trigger"}
    assert {t.nombre for t in TABLAS if not t.backfill} <= set(v159.RELLENO_EN_MIGRACION)
    assert {f"{t.nombre}.{c}" for t in TABLAS for c in t.columnas} == sf.FECHAS_CON_SOMBRA
    assert set(LIC_COLUMNAS_UPSERT) <= set(upsert._LIC_KEYS)
    assert set(LIC_COLUMNAS_UPSERT) <= set(tabla("licitaciones").columnas)


# ── Migraciones ───────────────────────────────────────────────────────────


def test_v159_encadena_con_v158_y_v160_con_v159() -> None:
    v159, v160 = _migracion(_V159), _migracion(_V160)
    assert v159.down_revision == "v158_domain_events_pscp_rekey"
    assert v160.down_revision == v159.revision == _V159


@pytest.mark.parametrize("funcion", ["upgrade", "downgrade"])
@pytest.mark.parametrize("nombre", [_V159, _V160])
def test_fuera_de_postgres_no_emiten_nada(nombre: str, funcion: str) -> None:
    assert _sql_emitido(nombre, funcion, dialecto="sqlite") == []


@pytest.fixture()
def v159_sube() -> list[str]:
    return _sql_emitido(_V159, "upgrade")


def test_v159_es_aditiva_y_acota_los_locks(v159_sube: list[str]) -> None:
    assert v159_sube[0] == "SET LOCAL lock_timeout = '5s'"
    assert v159_sube[-1] == "RESET lock_timeout"
    alters = [s for s in v159_sube if s.startswith("ALTER TABLE") and "TRIGGER" not in s]
    assert alters and all("ADD COLUMN IF NOT EXISTS" in s for s in alters)
    assert all(" timestamptz" in s for s in alters)
    # Nada de reescribir la columna de texto ni de defaults.
    assert not any("DROP COLUMN" in s or "ALTER COLUMN" in s for s in v159_sube)
    assert not any("DEFAULT" in s for s in alters)


@pytest.mark.parametrize("nombre", ["pursuit_events", "user_notifications"])
def test_v159_crea_el_trigger_antes_de_rellenar(v159_sube: list[str], nombre: str) -> None:
    trigger = next(
        i
        for i, s in enumerate(v159_sube)
        if f"TRIGGER trg_fechas_ts_{nombre} " in s and s.startswith("CREATE")
    )
    relleno = next(i for i, s in enumerate(v159_sube) if s.startswith(f"UPDATE {nombre} "))
    assert trigger < relleno


def test_pursuit_events_solo_se_toca_con_su_append_only_pausado(v159_sube: list[str]) -> None:
    alter = "ALTER TABLE pursuit_events {} TRIGGER trg_pursuit_events_append_only"
    apagar = v159_sube.index(alter.format("DISABLE"))
    (entre,) = v159_sube[apagar + 1 : v159_sube.index(alter.format("ENABLE"))]
    assert entre.startswith("UPDATE pursuit_events ")
    crear = next(
        s for s in v159_sube if s.startswith("CREATE TRIGGER trg_fechas_ts_pursuit_events")
    )
    assert "BEFORE INSERT ON pursuit_events" in crear  # sin UPDATE: es un ledger


def test_los_triggers_solo_saltan_si_cambia_el_texto(v159_sube: list[str]) -> None:
    crear = next(s for s in v159_sube if s.startswith("CREATE TRIGGER trg_fechas_ts_documentos"))
    assert "BEFORE INSERT OR UPDATE OF created_at, fetched_at, updated_at ON documentos" in crear
    funcion = next(s for s in v159_sube if "FUNCTION fechas_ts_documentos()" in s and "CREATE" in s)
    assert "NEW.created_at_ts := nucleo_iso_a_timestamptz(NEW.created_at);" in funcion


def test_licitaciones_no_lleva_trigger(v159_sube: list[str]) -> None:
    """Su sombra la escribe el upsert, como las de v133."""
    assert not any("ON licitaciones " in s and "TRIGGER" in s for s in v159_sube)


def test_v159_downgrade_retira_triggers_funciones_y_columnas() -> None:
    emitido = _sql_emitido(_V159, "downgrade")
    assert "DROP TRIGGER IF EXISTS trg_fechas_ts_documentos ON documentos" in emitido
    assert "DROP FUNCTION IF EXISTS fechas_ts_documentos()" in emitido
    assert any("DROP COLUMN IF EXISTS fecha_extraccion_ts" in s for s in emitido)


def test_v160_construye_el_indice_concurrently() -> None:
    assert _sql_emitido(_V160, "upgrade") == [
        "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_lic_fecha_extraccion_ts "
        "ON licitaciones (fecha_extraccion_ts)"
    ]
    assert _sql_emitido(_V160, "downgrade") == [
        "DROP INDEX CONCURRENTLY IF EXISTS idx_lic_fecha_extraccion_ts"
    ]


# ── Escritura dual en db/upsert.py ────────────────────────────────────────


@pytest.mark.parametrize("con_sombras", [False, True])
def test_sin_sombras_de_v159_el_upsert_no_cambia(con_sombras: bool) -> None:
    sql = upsert._sql_upsert_licitaciones(con_sombras=con_sombras)
    assert sql == upsert._sql_upsert_licitaciones(con_sombras=con_sombras, con_fechas_ts=False)
    assert "fecha_extraccion_ts" not in sql


@pytest.mark.parametrize("con_sombras", [False, True])
def test_con_sombras_de_v159_el_upsert_las_escribe_al_final(con_sombras: bool) -> None:
    sql = upsert._sql_upsert_licitaciones(con_sombras=con_sombras, con_fechas_ts=True)
    columnas = sql.split("(", 1)[1].split(")", 1)[0].split(", ")
    assert columnas == [
        *upsert._LIC_KEYS,
        *([s for s, _ in COLUMNAS_SOMBRA] if con_sombras else []),
        *(f"{c}_ts" for c in LIC_COLUMNAS_UPSERT),
    ]
    assert sql.count("%s") == len(columnas)
    # primera_extraccion es solo INSERT, como su columna: el UPDATE no la nombra.
    assert {c for c in LIC_COLUMNAS_UPSERT if f"{c}_ts=excluded.{c}_ts" in sql} == {
        *LIC_COLUMNAS_UPSERT
    } - {"primera_extraccion"}
    assert "primera_extraccion_ts=" not in sql


def test_fila_licitacion_anade_las_fechas_traducidas() -> None:
    data = asdict(
        upsert.Licitacion(
            id_externo="X",
            titulo="t",
            fecha_inicio="2026-01-01",
            fecha_fin="2026-12-31",
            fecha_actualizacion_fuente="2026-07-13T13:26:08.273Z",
        )
    )
    base = [data[k] for k in upsert._LIC_KEYS]
    assert upsert._fila_licitacion(data, con_sombras=False) == base
    fila = upsert._fila_licitacion(data, con_sombras=False, con_fechas_ts=True)
    extraccion = a_timestamptz(data["fecha_extraccion"])
    assert extraccion is not None
    assert fila == [
        *base,
        extraccion,
        datetime(2026, 1, 1, tzinfo=UTC),
        datetime(2026, 12, 31, tzinfo=UTC),
        datetime(2026, 7, 13, 13, 26, 8, 273000, tzinfo=UTC),
        None,  # primera_extraccion: la rellena el upsert antes de llamar aquí
    ]
    assert fila[len(base) :] == valores_lic(data)


def test_las_sombras_solo_valen_si_estan_todas() -> None:
    """Cada chunk pregunta al catálogo: un downgrade en caliente las apaga."""
    n = len(LIC_COLUMNAS_UPSERT)
    conexion = MagicMock()
    conexion.execute.return_value.fetchone.side_effect = [(n,), (n - 1,), (n,), (0,)]

    assert sombras_presentes(conexion, "licitaciones", LIC_COLUMNAS_UPSERT)
    assert conexion.execute.call_args.args[1] == (
        "licitaciones",
        [f"{c}_ts" for c in LIC_COLUMNAS_UPSERT],
    )
    assert not sombras_presentes(conexion, "licitaciones", LIC_COLUMNAS_UPSERT)
    assert upsert._con_fechas_ts(conexion) is True
    assert upsert._con_fechas_ts(conexion) is False


# ── Backfill: forma del SQL ───────────────────────────────────────────────


def test_el_backfill_solo_asigna_sombras_y_solo_en_su_rango() -> None:
    sql = sql_rellenar(tabla("documentos"))
    asignaciones = sql.split(" SET ", 1)[1].split(" WHERE id > ", 1)[0]
    destinos = [a.split(" = ", 1)[0] for a in asignaciones.split(" END, ")]
    assert [d.strip() for d in destinos] == ["created_at_ts", "fetched_at_ts", "updated_at_ts"]
    assert "WHERE id > %s AND id <= %s AND (" in sql
    assert "IS DISTINCT FROM nucleo_iso_a_timestamptz(created_at)" in sql


def test_la_verificacion_cuenta_divergencias_y_no_iso_por_columna() -> None:
    t = tabla("licitaciones")
    sql = sql_verificar(t)
    assert [clave for clave in detalle_verificacion(t) if f" AS {clave}" not in sql] == []
    assert "WHERE id_externo > %s AND id_externo <= %s" in sql
    assert sql.lstrip().startswith("SELECT")


@pytest.mark.parametrize(
    ("nombre", "texto", "cursor"),
    [
        ("licitaciones", "", ""),
        ("licitaciones", "placsp:9", "placsp:9"),
        ("documentos", "", -(2**63)),
        ("documentos", "41234", 41234),
    ],
)
def test_el_cursor_sigue_el_tipo_de_la_clave(nombre: str, texto: str, cursor: str | int) -> None:
    assert cursor_de_texto(tabla(nombre), texto) == cursor


# ── Lectura dual en db/sql_fragments.py ───────────────────────────────────


@pytest.fixture()
def lectura(monkeypatch: pytest.MonkeyPatch) -> Callable[[bool], None]:
    return partial(monkeypatch.setattr, settings, "FECHAS_TS_LECTURA")


@pytest.fixture()
def conectar(monkeypatch: pytest.MonkeyPatch) -> Callable[..., Callable[[], list[str]]]:
    """Dobla ``connect_read`` del módulo; devuelve cómo leer el SQL que se le pidió."""

    def _conectar(modulo: ModuleType, *respuestas: Any) -> Callable[[], list[str]]:
        cursor = MagicMock()
        cursor.fetchall.return_value = []
        cursor.fetchone.side_effect = respuestas
        connect_read = MagicMock()
        execute = connect_read.return_value.__enter__.return_value.execute
        execute.return_value = cursor
        monkeypatch.setattr(modulo, "connect_read", connect_read)
        return lambda: [llamada.args[0] for llamada in execute.call_args_list]

    return _conectar


def _instante(columna: str) -> str:
    return f"COALESCE({columna}_ts, nucleo_iso_a_timestamptz({columna}))"


def test_el_flag_nace_apagado() -> None:
    assert type(settings).model_fields["FECHAS_TS_LECTURA"].default is False


def test_instante_sql_sigue_el_flag(lectura: Callable[[bool], None]) -> None:
    lectura(False)
    assert sf.instante_sql("licitaciones_history", "captured_at", "h") == "h.captured_at"
    assert sf.param_instante_sql() == "%s"
    lectura(True)
    assert sf.instante_sql("licitaciones_history", "captured_at", "h") == _instante("h.captured_at")
    assert sf.instante_sql("documentos", "created_at") == _instante("created_at")
    assert sf.param_instante_sql() == "%s::timestamptz"
    assert sf.instante_sql("documentos", "created_at", "d", tipada=False) == "d.created_at"


def test_instante_sql_rechaza_columnas_sin_sombra() -> None:
    with pytest.raises(ValueError, match="no tiene sombra"):
        sf.instante_sql("licitaciones", "fecha_publicacion", tipada=True)


@pytest.mark.parametrize(
    ("encendido", "historial", "documentos", "pursuits"),
    [
        (
            False,
            "AND h.captured_at >= %s ORDER BY h.captured_at DESC",
            ["d.created_at::timestamptz >= %s::timestamptz"],
            "AND e.created_at >= %s ORDER BY e.created_at DESC",
        ),
        (
            True,
            f"AND {_instante('h.captured_at')} >= %s::timestamptz "
            f"ORDER BY {_instante('h.captured_at')} DESC",
            [
                f"MIN({_instante('d.created_at')}) AS publicado_en",
                f"{_instante('d.created_at')} >= %s::timestamptz",
            ],
            f"AND {_instante('e.created_at')} >= %s::timestamptz "
            f"ORDER BY {_instante('e.created_at')} DESC",
        ),
    ],
    ids=["apagado", "encendido"],
)
def test_novedades_compara_instantes_solo_con_el_flag(
    lectura: Callable[[bool], None],
    conectar: Any,
    encendido: bool,
    historial: str,
    documentos: list[str],
    pursuits: str,
) -> None:
    lectura(encendido)
    emitido = conectar(nov)
    repo = nov.NovedadesRepository()
    repo.cambios_en_seguidos(user_id=1, desde_iso="2026-09-04T00:00:00+00:00")
    repo.documentos_nuevos_en_seguidos(user_id=1, desde_iso="2026-09-04T00:00:00+00:00")
    repo.pursuits_movidos(1, desde_iso="2026-09-04T00:00:00+00:00")

    sql_historial, sql_documentos, sql_pursuits = emitido()
    assert historial in sql_historial
    assert [trozo for trozo in documentos if trozo not in sql_documentos] == []
    assert pursuits in sql_pursuits
    assert ["_ts" in s for s in emitido()] == [encendido] * 3
    # Lo proyectado sigue siendo el texto: ningún DTO cambia de tipo.
    assert "SELECT h.id_externo, h.captured_at," in sql_historial
    assert "SELECT e.pursuit_id, e.event_type, e.created_at," in sql_pursuits


@pytest.mark.parametrize(
    ("encendido", "filas", "columnas", "esperado"),
    [
        (
            False,
            [("2026-09-04T09:00:00+00:00",)],
            ["fecha_extraccion"],
            "2026-09-04T09:00:00+00:00",
        ),
        (
            True,
            [(datetime(2026, 9, 4, 11, 0, tzinfo=_MAS2),)],
            ["fecha_extraccion_ts"],
            "2026-09-04T09:00:00+00:00",
        ),
        (
            True,
            [(None,), ("2026-09-03T08:00:00+00:00",)],
            ["fecha_extraccion_ts", "fecha_extraccion"],
            "2026-09-03T08:00:00+00:00",
        ),
    ],
    ids=["apagado", "encendido", "sombra-vacia-cae-al-texto"],
)
def test_ultima_extraccion_prefiere_la_sombra_y_cae_al_texto(
    lectura: Callable[[bool], None],
    conectar: Any,
    encendido: bool,
    filas: list[tuple[Any]],
    columnas: list[str],
    esperado: str,
) -> None:
    lectura(encendido)
    emitido = conectar(lics, *filas)

    assert lics.LicitacionRepository().get_last_extraction_date() == esperado
    leidas = [s.removeprefix("SELECT MAX(").removesuffix(") FROM licitaciones") for s in emitido()]
    assert leidas == columnas


@pytest.mark.parametrize("encendido", [False, True], ids=["apagado", "encendido"])
def test_documentos_de_una_licitacion_ordena_por_instante_solo_con_el_flag(
    lectura: Callable[[bool], None], conectar: Any, encendido: bool
) -> None:
    lectura(encendido)
    emitido = conectar(docs)
    docs.DocumentosRepository().list_by_licitacion("placsp:1")

    (sql,) = emitido()
    orden = _instante("d.created_at") if encendido else "d.created_at"
    assert f"END, {orden} DESC, d.id" in sql
    assert ("_ts" in sql) is encendido
    # Lo proyectado sigue siendo el texto: DocumentoMeta.created_at no cambia de tipo.
    assert "d.status, d.created_at, " in sql


@pytest.mark.parametrize("encendido", [False, True], ids=["apagado", "encendido"])
def test_lead_time_elige_el_primer_lote_por_instante_solo_con_el_flag(
    lectura: Callable[[bool], None], conectar: Any, encendido: bool
) -> None:
    lectura(encendido)
    emitido = conectar(adj)
    adj.lead_time_por_organo(["Ayto"], desde_iso="2026-01-01")

    (sql,) = emitido()
    orden = _instante("a.fecha_adjudicacion") if encendido else "a.fecha_adjudicacion"
    assert f"ORDER BY a.licitacion_id, {orden} " in sql
    # La diferencia en días sigue calculándose sobre el texto validado por iso_guard.
    assert "(a.fecha_adjudicacion::date - l.fecha_publicacion::date) AS dias" in sql


# ── Script de backfill ────────────────────────────────────────────────────

_FIN = Lote(hasta=None, filas=0, afectadas=0, detalle={})


@pytest.mark.parametrize(
    "args",
    [["--desde", "123"], ["--tabla", "pursuit_events"]],
    ids=["reanudar-exige-tabla", "pursuit-events-no-se-reescribe"],
)
def test_el_script_rechaza_los_argumentos(args: list[str]) -> None:
    with pytest.raises(SystemExit):
        script.main(args)


def test_el_script_recorre_por_lotes_e_imprime_desde_donde_reanudar(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    rellenar = MagicMock(
        side_effect=[
            Lote(hasta=10, filas=5, afectadas=3, detalle={}),
            Lote(hasta=20, filas=5, afectadas=0, detalle={}),
            _FIN,
        ]
    )
    monkeypatch.setattr(script, "rellenar_lote", rellenar)

    assert script.main(["--tabla", "documentos", "--lote", "5", "--pausa", "0"]) == 0

    assert [llamada.args for llamada in rellenar.call_args_list] == [
        ("documentos", -(2**63), 5),
        ("documentos", 10, 5),
        ("documentos", 20, 5),
    ]
    salida = capsys.readouterr().out
    assert "lote 2: hasta 20" in salida
    assert "2 lotes · 10 filas · 3 reescritas" in salida


def test_el_script_para_por_max_lotes_con_la_orden_de_reanudar(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    lote = Lote(hasta="placsp:9", filas=1, afectadas=1, detalle={})
    monkeypatch.setattr(script, "rellenar_lote", lambda *_a: lote)

    assert script.main(["--tabla", "licitaciones", "--max-lotes", "1", "--pausa", "0"]) == 0
    assert "Reanudar con: --tabla licitaciones --desde 'placsp:9'" in capsys.readouterr().out


def test_la_verificacion_sale_1_si_hay_divergencias(monkeypatch: pytest.MonkeyPatch) -> None:
    detalle = dict.fromkeys(detalle_verificacion(tabla("user_notifications")), 0)
    lote = Lote(hasta=5, filas=5, afectadas=1, detalle=detalle | {"created_at_ts": 1})
    monkeypatch.setattr(script, "verificar_lote", MagicMock(side_effect=[lote, _FIN]))

    assert script.main(["--tabla", "user_notifications", "--verificar", "--pausa", "0"]) == 1
