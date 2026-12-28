"""Núcleo tipado (T2, ``v133``/``v134``): traducción, escritura dual y lectura dual, sin BD.

Lo que necesita Postgres está en ``tests/test_nucleo_tipado_pg.py``.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import asdict
from datetime import UTC, datetime, timedelta, timezone
from decimal import Decimal
from importlib import import_module
from typing import Any

import psycopg
import pytest

import scripts.backfill_nucleo_tipado as script
from config import settings
from db import sql_fragments as sf
from db import upsert
from db.nucleo_tipado import (
    _RE_FECHA_HORA,
    _RE_OFFSET,
    _RE_SOLO_FECHA,
    COLUMNAS_SOMBRA,
    Lote,
    a_duracion_num,
    a_importe_num,
    a_timestamptz,
    sombras_disponibles,
    valores_sombra,
)

FECHAS_ISO = {
    "2026-09-18": datetime(2026, 9, 18, tzinfo=UTC),
    "2026-09-18T09:30:00+00:00": datetime(2026, 9, 18, 9, 30, tzinfo=UTC),
    "2026-09-18T09:30:00Z": datetime(2026, 9, 18, 9, 30, tzinfo=UTC),
    "2026-09-18 09:30": datetime(2026, 9, 18, 9, 30, tzinfo=UTC),
    "2026-09-18T09:30:00.123456": datetime(2026, 9, 18, 9, 30, 0, 123456, tzinfo=UTC),
    "2026-09-18T23:59:00+02:00": datetime(2026, 9, 18, 23, 59, tzinfo=timezone(timedelta(hours=2))),
    "2026-09-18T23:59:00+0200": datetime(2026, 9, 18, 21, 59, tzinfo=UTC),
    "2026-09-18T23:59:00-03": datetime(2026, 9, 19, 2, 59, tzinfo=UTC),
    # Cambia de mes al leerla en UTC: es lo que se cuenta como ``periodo_distinto``.
    "2026-02-01T00:30:00+02:00": datetime(2026, 1, 31, 22, 30, tzinfo=UTC),
}
NO_SON_FECHA = [
    "",
    "18/09/2026",
    "2026-02-30",
    "2026-13-01",
    "0000-01-01",
    "2026-09-18T24:00:00",
    "2026-09-18T09:30:00+99:00",
    "2026-09-18 extra",
]


@pytest.mark.parametrize(("texto", "esperado"), FECHAS_ISO.items())
def test_a_timestamptz_traduce_los_formatos_iso(texto: str, esperado: datetime) -> None:
    assert a_timestamptz(texto) == esperado


# Dígitos de ancho completo: `\d` los casaría, `[0-9]` no.
_ANIO_ANCHO = "".join(chr(0xFF10 + d) for d in (2, 0, 2, 6))


@pytest.mark.parametrize("texto", [None, *NO_SON_FECHA, f"{_ANIO_ANCHO}-09-18"])
def test_a_timestamptz_devuelve_none_para_lo_que_no_es_fecha(texto: str | None) -> None:
    assert a_timestamptz(texto) is None


def test_las_expresiones_regulares_son_las_de_la_funcion_sql() -> None:
    fn = import_module("db.alembic.versions.v133_nucleo_tipado_sombra")._FN_ISO_A_TIMESTAMPTZ
    for patron in (_RE_SOLO_FECHA.pattern, _RE_FECHA_HORA.pattern, _RE_OFFSET.pattern):
        assert f"'{patron}'" in fn, patron


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        (12_345_678.91, "12345678.91"),  # float4 lo redondea, la sombra no
        (0.125, "0.13"),  # empate: se aleja de cero, como `numeric`
        (-0.125, "-0.13"),
        (0.1 + 0.2, "0.30"),
        (500000.0, "500000.00"),
        (999_999_999_999.99, "999999999999.99"),
    ],
)
def test_importe_num_redondea_a_centimo(valor: float, esperado: str) -> None:
    assert a_importe_num(valor) == Decimal(esperado)


@pytest.mark.parametrize(
    "valor", [None, float("nan"), float("inf"), -float("inf"), 1e12, -1e12, 999_999_999_999.996]
)
def test_importe_num_sin_sombra_para_lo_que_no_cabe(valor: float | None) -> None:
    """Fuera de ``numeric(14,2)`` la sombra queda a NULL en vez de abortar el lote."""
    assert a_importe_num(valor) is None


def test_duracion_num_no_redondea_a_centimos() -> None:
    assert a_duracion_num(2.5) == Decimal("2.5")
    assert a_duracion_num(1 / 3) == Decimal("0.333333333333333")
    assert a_duracion_num(None) is None
    assert a_duracion_num(float("nan")) is None


def test_valores_sombra_sigue_el_orden_de_columnas_sombra() -> None:
    data = {
        "fecha_publicacion": "2026-09-01",
        "fecha_limite": "2026-09-30T12:00:00+00:00",
        "importe": 1000.5,
        "duracion_valor": 12.0,
    }
    assert list(zip((s for s, _ in COLUMNAS_SOMBRA), valores_sombra(data), strict=True)) == [
        ("fecha_publicacion_ts", datetime(2026, 9, 1, tzinfo=UTC)),
        ("fecha_limite_ts", datetime(2026, 9, 30, 12, tzinfo=UTC)),
        ("importe_num", Decimal("1000.50")),
        ("duracion_valor_num", Decimal("12.0")),
    ]


# ── Escritura dual en db/upsert.py ────────────────────────────────────────


def test_sin_sombras_el_upsert_es_el_de_siempre() -> None:
    esperado = (
        f"INSERT INTO licitaciones ({upsert._LIC_COLS}) "  # noqa: S608 -- constantes del módulo
        f"VALUES ({upsert._LIC_PLACEHOLDERS}) "
        f"ON CONFLICT(id_externo) DO UPDATE SET {upsert._LIC_UPDATES}"
    )
    assert upsert._sql_upsert_licitaciones(con_sombras=False) == esperado
    assert "_ts" not in upsert._LIC_UPDATES
    assert "_num" not in upsert._LIC_UPDATES


def test_con_sombras_el_upsert_escribe_las_cuatro() -> None:
    sql = upsert._sql_upsert_licitaciones(con_sombras=True)
    columnas = sql.split("(", 1)[1].split(")", 1)[0].split(", ")
    assert columnas == [*upsert._LIC_KEYS, *(s for s, _ in COLUMNAS_SOMBRA)]
    assert sql.count("%s") == len(columnas)


def test_cada_sombra_sigue_la_regla_de_update_de_su_columna_vieja() -> None:
    """``fecha_limite`` se conserva si la reingesta no la trae, y su sombra con ella.

    Sin ``COALESCE``: si la reingesta trae un texto no ISO, la vieja se actualiza
    y la sombra tiene que pasar a NULL, no quedarse con la fecha anterior.
    """
    asignaciones = dict(a.split("=", 1) for a in upsert._LIC_SOMBRA_UPDATES.split(", "))
    assert asignaciones == {
        "fecha_publicacion_ts": "excluded.fecha_publicacion_ts",
        "fecha_limite_ts": (
            "CASE WHEN excluded.fecha_limite IS NULL THEN licitaciones.fecha_limite_ts "
            "ELSE excluded.fecha_limite_ts END"
        ),
        "importe_num": "excluded.importe_num",
        "duracion_valor_num": "excluded.duracion_valor_num",
    }


def test_fila_licitacion_solo_anade_sombras_si_existen() -> None:
    data = asdict(upsert.Licitacion(id_externo="X", titulo="t", importe=12_345_678.91))
    sin = [data[k] for k in upsert._LIC_KEYS]
    assert upsert._fila_licitacion(data, con_sombras=False) == sin
    assert upsert._fila_licitacion(data, con_sombras=True) == [*sin, *valores_sombra(data)]


class _ConexionCatalogo:
    """Responde al conteo de columnas del catálogo."""

    def __init__(self, n: int) -> None:
        self.n = n

    def execute(self, _sql: str, _params: Any = None) -> _ConexionCatalogo:
        return self

    def fetchone(self) -> tuple[int]:
        return (self.n,)


@pytest.mark.parametrize(("columnas", "disponibles"), [(4, True), (3, False), (0, False)])
def test_sombras_disponibles_exige_las_cuatro_columnas(columnas: int, disponibles: bool) -> None:
    assert sombras_disponibles(_ConexionCatalogo(columnas)) is disponibles


def test_cada_chunk_pregunta_al_catalogo() -> None:
    """Sin caché: aplicar o revertir ``v133`` surte efecto sin reiniciar nada."""
    conexion = _ConexionCatalogo(4)
    assert upsert._con_sombras(conexion) is True
    conexion.n = 0
    assert upsert._con_sombras(conexion) is False


# ── Lectura dual en db/sql_fragments.py ───────────────────────────────────


@pytest.fixture()
def lectura(monkeypatch: pytest.MonkeyPatch) -> Callable[[bool], None]:
    return lambda valor: monkeypatch.setattr(settings, "NUCLEO_TIPADO_LECTURA", valor)


def test_el_flag_nace_apagado() -> None:
    assert type(settings).model_fields["NUCLEO_TIPADO_LECTURA"].default is False


@pytest.mark.parametrize(
    ("vieja", "sombra"),
    [
        ("fecha_publicacion", "fecha_publicacion_ts"),
        ("fecha_limite", "fecha_limite_ts"),
        ("importe", "importe_num"),
        ("duracion_valor", "duracion_valor_num"),
    ],
)
def test_columna_nucleo_sigue_el_flag(lectura: Any, vieja: str, sombra: str) -> None:
    lectura(False)
    assert sf.columna_nucleo_sql(vieja) == f"l.{vieja}"
    lectura(True)
    assert sf.columna_nucleo_sql(vieja) == f"l.{sombra}"
    # El argumento explícito manda sobre el setting.
    assert sf.columna_nucleo_sql(vieja, tipada=False) == f"l.{vieja}"


def test_la_guarda_de_fecha_y_el_importe_siguen_el_flag(lectura: Any) -> None:
    lectura(False)
    assert sf.fecha_valida_sql("fecha_publicacion") == sf.iso_guard("l.fecha_publicacion")
    assert sf.fecha_valida_sql("fecha_limite", "x") == sf.iso_guard("x.fecha_limite")
    assert sf.importe_sql() == "l.importe"

    lectura(True)
    assert sf.fecha_valida_sql("fecha_limite") == (
        "(l.fecha_limite_ts >= TIMESTAMPTZ '1900-01-01 00:00:00+00' "
        "AND l.fecha_limite_ts < TIMESTAMPTZ '3000-01-01 00:00:00+00')"
    )
    # Con cast: el importe nunca llega a Python como ``Decimal``.
    assert sf.importe_sql() == "CAST(l.importe_num AS double precision)"
    with pytest.raises(ValueError):
        sf.fecha_valida_sql("importe")


def test_la_clave_canonica_es_identica_durante_la_lectura_dual(lectura: Any) -> None:
    """La clave está indexada (``v92``), materializada (``v101``/``v102``) y decide
    el sitemap: encender el flag no puede cambiar ni un byte de sus fragmentos."""

    def fragmentos() -> list[Any]:
        return [
            sf.clave_canonica_sql("l"),
            sf.clave_canonica_agrupable_sql("l"),
            sf.orden_canonico_sql("l"),
            sf.organo_normalizado_sql("l"),
            sf.cpv4_sql("l"),
            sf.titulo_normalizado_sql("l"),
            sf.periodo_publicacion_sql("l"),
            sf.fila_canonica_sql(filtro_gemelo="TRUE"),
        ]

    lectura(False)
    antes = fragmentos()
    lectura(True)
    assert fragmentos() == antes
    assert "_ts" not in str(antes)
    assert "importe_num" not in str(antes)


# ── Script de backfill ────────────────────────────────────────────────────


class _LotesFalsos:
    """Sustituto de ``rellenar_lote``/``verificar_lote`` que sirve lotes fijos."""

    def __init__(self, *lotes: Lote) -> None:
        self.pendientes = list(lotes)
        self.llamadas: list[str] = []

    def __call__(self, desde: str, _tamano: int) -> Lote:
        self.llamadas.append(desde)
        return self.pendientes.pop(0) if self.pendientes else Lote(None, 0, 0, {})


def test_backfill_avanza_por_cursor_hasta_el_final(monkeypatch: pytest.MonkeyPatch) -> None:
    paso = _LotesFalsos(Lote("a", 2, 1, {}), Lote("c", 2, 0, {}))
    monkeypatch.setattr(script, "rellenar_lote", paso)
    assert script.main(["--pausa", "0"]) == 0
    assert paso.llamadas == ["", "a", "c"]


@pytest.mark.parametrize(
    ("divergentes", "hallazgo", "salida"),
    [(3, {"importe_num": 3}, 1), (0, {"fecha_limite_no_iso": 5}, 0)],
)
def test_backfill_verificar_falla_solo_si_hay_divergencias_y_no_escribe(
    monkeypatch: pytest.MonkeyPatch, divergentes: int, hallazgo: dict[str, int], salida: int
) -> None:
    detalle = dict.fromkeys(script.DETALLE_VERIFICACION, 0) | hallazgo
    monkeypatch.setattr(script, "verificar_lote", _LotesFalsos(Lote("z", 10, divergentes, detalle)))
    monkeypatch.setattr(script, "rellenar_lote", lambda *_: pytest.fail("no debe escribir"))
    assert script.main(["--verificar", "--pausa", "0"]) == salida


def test_backfill_reintenta_los_locks_y_aborta_con_cursor(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    def bloqueado(_desde: str, _tamano: int) -> Lote:
        raise psycopg.errors.LockNotAvailable("lock timeout")

    monkeypatch.setattr(script, "rellenar_lote", bloqueado)
    monkeypatch.setattr(script.time, "sleep", lambda _s: None)
    assert script.main(["--desde", "k", "--pausa", "0"]) == 2
    assert "--desde 'k'" in capsys.readouterr().out
