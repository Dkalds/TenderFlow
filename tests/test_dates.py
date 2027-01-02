"""Tests para shared.dates."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from datetime import UTC, date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest

from shared.dates import (
    a_fecha,
    es_fecha_plausible,
    fecha_de_plazo,
    hace_meses,
    hora_local_de_plazo,
    hoy_peninsular,
    instante_de_plazo,
    instante_utc,
    plazo_presentacion,
    to_iso_date,
    to_iso_datetime,
)


def test_el_plazo_vence_al_instante_solo_si_la_hora_es_fiable():
    ahora = datetime(2026, 7, 14, 22, 15, tzinfo=UTC)
    hoy = date(2026, 7, 15)
    plazo = plazo_presentacion("2026-07-14T22:15:00Z", hoy=hoy, ahora=ahora)
    assert (plazo.fecha, plazo.hora, plazo.vencido) == (hoy, "00:15", True)
    assert not plazo_presentacion("2026-07-15T00:16:00+02:00", hoy=hoy, ahora=ahora).vencido
    for valor in ("2026-07-15", "2026-07-15T00:00:00", "2026-07-15Tno-hora"):
        sin_hora = plazo_presentacion(valor, hoy=hoy, ahora=ahora)
        assert (sin_hora.fecha, sin_hora.hora, sin_hora.vencido) == (hoy, None, False)
    assert plazo_presentacion("2026-07-14", hoy=hoy, ahora=ahora).vencido


def test_el_dia_del_plazo_es_el_peninsular_aunque_en_utc_fuera_el_anterior():
    assert fecha_de_plazo("2026-07-14T22:15:00Z") == date(2026, 7, 15)


@pytest.mark.parametrize(
    ("meses", "ahora", "esperado"),
    [
        # Dos años exactos, no 720 días.
        (24, datetime(2026, 8, 12, 10, 30, tzinfo=UTC), datetime(2024, 8, 12, 10, 30, tzinfo=UTC)),
        # El último día de febrero, no un 31 inexistente.
        (1, datetime(2026, 3, 31, tzinfo=UTC), datetime(2026, 2, 28, tzinfo=UTC)),
        (1, datetime(2026, 5, 31, tzinfo=UTC), datetime(2026, 4, 30, tzinfo=UTC)),
    ],
)
def test_hace_meses_cuenta_meses_de_calendario(meses, ahora, esperado):
    assert hace_meses(meses, ahora=ahora) == esperado


def test_hace_meses_sin_argumento_lee_el_reloj():
    antes = datetime.now(UTC)
    assert antes <= hace_meses(0) <= datetime.now(UTC)


@pytest.mark.parametrize(
    ("guardado", "dia", "vencido"),
    [
        ("9999-12-31T23:30:00+00:00", date(9999, 12, 31), False),
        ("9999-12-31T23:30:00-02:00", date(9999, 12, 31), False),
        ("0001-01-01T00:30:00+02:00", date(1, 1, 1), True),
    ],
)
@pytest.mark.parametrize("como", [str, datetime.fromisoformat], ids=["texto", "datetime"])
def test_una_hora_que_se_sale_del_calendario_deja_solo_el_dia(como, guardado, dia, vencido):
    """Al pasarla a la hora peninsular o a UTC caería antes del año 1 o después del 9999."""
    valor = como(guardado)
    assert plazo_presentacion(valor, hoy=date(2026, 7, 15)) == (dia, None, vencido)
    assert fecha_de_plazo(valor) == dia
    assert instante_de_plazo(valor) is None
    assert hora_local_de_plazo(valor) is None


@pytest.mark.parametrize(
    ("fecha", "hora", "esperado"),
    [
        # CODICE publica la hora sin offset: es la peninsular, UTC+2 en verano y +1 en invierno.
        ("2026-07-15", "23:59:00", "2026-07-15T21:59:00+00:00"),
        ("2026-01-15", "23:59:00", "2026-01-15T22:59:00+00:00"),
        ("2026-07-15", "23:59:00+02:00", "2026-07-15T21:59:00+00:00"),
        ("2026-07-15", "23:59:00Z", "2026-07-15T23:59:00+00:00"),
        ("15/07/2026", "23:59:00", "2026-07-15T21:59:00+00:00"),
        ("2026-06-31", "23:59:00", None),
        ("31/06/2026", None, None),
        ("2026-07-15", None, "2026-07-15"),
        ("2026-07-15", "no-es-una-hora", "2026-07-15"),
        (None, "23:59:00", None),
        ("", "23:59:00", None),
        # En UTC se saldría del calendario: se guarda solo el día publicado.
        ("9999-12-31", "23:30:00-02:00", "9999-12-31"),
        ("0001-01-01", "00:30:00+02:00", "0001-01-01"),
    ],
)
def test_to_iso_datetime(fecha, hora, esperado):
    assert to_iso_datetime(fecha, hora) == esperado


@pytest.mark.parametrize(
    ("guardado", "hora"),
    [
        ("2026-07-15T12:00:00+00:00", "14:00"),
        ("2026-01-15T12:00:00+00:00", "13:00"),
        ("2026-07-15T21:59:00Z", "23:59"),
        # Sin hora publicada no hay medianoche que enseñar.
        ("2026-07-15", None),
        (None, None),
        ("", None),
        ("garbage con más de diez letras", None),
        (42, None),
        # Son las 00:30 del día siguiente en Madrid, y el resto del producto lee la
        # fecha de los diez primeros caracteres: hora y día no irían juntos.
        ("2026-07-15T22:30:00+00:00", None),
    ],
)
def test_hora_local_de_plazo(guardado, hora):
    """La vuelta de ``to_iso_datetime``: quien lee el plazo quiere la hora que publicó el órgano."""
    assert hora_local_de_plazo(guardado) == hora


@pytest.mark.parametrize(
    ("ahora", "hoy"),
    [
        (datetime(2026, 10, 14, 22, 30, tzinfo=UTC), date(2026, 10, 15)),
        (datetime(2026, 1, 14, 22, 30, tzinfo=UTC), date(2026, 1, 14)),
        (datetime(2026, 1, 14, 23, 30, tzinfo=UTC), date(2026, 1, 15)),
    ],
)
def test_hoy_es_el_dia_peninsular_y_no_el_utc(ahora, hoy):
    """En días UTC, entre las dos medianoches el plazo de hoy salía como «1 d»."""
    assert hoy_peninsular(ahora) == hoy


def test_hoy_sin_argumento_lee_el_reloj():
    antes = datetime.now(ZoneInfo("Europe/Madrid")).date()
    hoy = hoy_peninsular()
    assert antes <= hoy <= datetime.now(ZoneInfo("Europe/Madrid")).date()


def test_to_iso_date_de_un_instante_es_su_dia():
    assert to_iso_date("2026-03-05T10:00:00+01:00") == "2026-03-05"


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        (datetime(2026, 3, 5, 23, 0), date(2026, 3, 5)),
        (date(2026, 3, 5), date(2026, 3, 5)),
        ("2026-03-05T10:00:00", date(2026, 3, 5)),
        ("2026-08-20", date(2026, 8, 20)),
        ("2026-08-20T14:00:00+00:00", date(2026, 8, 20)),
        ("2026-08-20 14:00:00.123+00", date(2026, 8, 20)),
        (" 05/03/2026 ", date(2026, 3, 5)),
        ("2026-02-30", None),
        ("basura", None),
        ("", None),
        (None, None),
        (42, None),
    ],
)
def test_a_fecha_entiende_lo_que_traen_las_filas_y_no_inventa(valor, esperado):
    assert a_fecha(valor) == esperado


def test_es_plausible_un_anio_sin_mes_ni_dia():
    assert es_fecha_plausible("2026") is True


@pytest.mark.parametrize("entrada", ["mcp_server.servidor", "scheduler.worker"])
def test_el_mcp_y_el_worker_arrancan_sin_pandas(entrada: str):
    """Son 40 MB por proceso, y el MCP corre en una instancia de 512. En un
    proceso aparte: el de pytest ya tiene pandas cargado."""
    proc = subprocess.run(
        [sys.executable, "-c", f"import sys, {entrada}; print('pandas' in sys.modules)"],
        cwd=Path(__file__).resolve().parent.parent,
        env={**os.environ, "ENV": "dev", "DATABASE_URL": ""},
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=120,
    )
    assert proc.returncode == 0, proc.stderr[-4000:]
    assert proc.stdout.splitlines()[-1] == "False"


@pytest.fixture
def servidor_en_nueva_york():
    if not hasattr(time, "tzset"):
        pytest.skip("time.tzset no existe en Windows")
    with pytest.MonkeyPatch.context() as mp:
        mp.setenv("TZ", "America/New_York")
        time.tzset()
        yield
    time.tzset()


def test_sin_offset_es_utc_y_no_la_hora_del_servidor(servidor_en_nueva_york):
    assert hora_local_de_plazo("2026-07-15T21:59:00") == "23:59"
    assert instante_utc("2026-07-15T21:59:00") == datetime(2026, 7, 15, 21, 59, tzinfo=UTC)
    # 21:30 UTC son las 23:30 en Madrid; leída en Nueva York serían ya el día 16.
    assert hoy_peninsular(datetime(2026, 7, 15, 21, 30)) == date(2026, 7, 15)
