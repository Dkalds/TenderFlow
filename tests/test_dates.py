"""Tests para shared.dates."""

from __future__ import annotations

import warnings
from datetime import UTC, date, datetime

import pandas as pd
import pytest


def test_month_start_handles_aware_datetimes_without_warning():
    from shared.dates import month_start

    series = pd.Series(pd.to_datetime(["2026-01-15T10:00:00+00:00"], utc=True))
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        result = month_start(series)

    assert result.iloc[0] == pd.Timestamp("2026-01-01")
    assert not any("timezone" in str(w.message).lower() for w in caught)


def test_month_start_naive_datetimes():
    from shared.dates import month_start

    series = pd.Series(pd.to_datetime(["2026-08-25"]))
    result = month_start(series)
    assert result.iloc[0] == pd.Timestamp("2026-08-01")


# ─── to_iso_datetime (fecha_limite: EndDate + EndTime de CODICE) ────────────


class TestToIsoDatetime:
    def test_assumes_europe_madrid_in_summer_cest(self):
        """CODICE publica la hora sin offset — en verano España está en CEST
        (UTC+2), así que 23:59 local es 21:59 UTC, no 23:59 UTC."""
        from shared.dates import to_iso_datetime

        assert to_iso_datetime("2026-07-15", "23:59:00") == "2026-07-15T21:59:00+00:00"

    def test_assumes_europe_madrid_in_winter_cet(self):
        """En invierno España está en CET (UTC+1): mismo caso, offset distinto
        — si el código usara un offset fijo en vez de zoneinfo, este test
        fallaría en una de las dos estaciones."""
        from shared.dates import to_iso_datetime

        assert to_iso_datetime("2026-01-15", "23:59:00") == "2026-01-15T22:59:00+00:00"

    def test_respects_explicit_offset_in_time(self):
        from shared.dates import to_iso_datetime

        assert to_iso_datetime("2026-07-15", "23:59:00+02:00") == "2026-07-15T21:59:00+00:00"

    def test_respects_z_suffix_in_time(self):
        from shared.dates import to_iso_datetime

        assert to_iso_datetime("2026-07-15", "23:59:00Z") == "2026-07-15T23:59:00+00:00"

    def test_returns_date_only_when_time_missing(self):
        from shared.dates import to_iso_datetime

        assert to_iso_datetime("2026-07-15", None) == "2026-07-15"
        assert to_iso_datetime("2026-07-15") == "2026-07-15"

    def test_returns_none_when_date_missing(self):
        from shared.dates import to_iso_datetime

        assert to_iso_datetime(None, "23:59:00") is None
        assert to_iso_datetime("", "23:59:00") is None

    def test_falls_back_to_date_when_time_unparseable(self):
        from shared.dates import to_iso_datetime

        assert to_iso_datetime("2026-07-15", "no-es-una-hora") == "2026-07-15"

    def test_dmy_date_is_normalized_before_combining(self):
        """to_iso_datetime reutiliza to_iso_date: una fecha DD/MM/YYYY se
        normaliza a ISO antes de combinarse con la hora."""
        from shared.dates import to_iso_datetime

        assert to_iso_datetime("15/07/2026", "23:59:00") == "2026-07-15T21:59:00+00:00"


class TestHoraLocalDePlazo:
    """La vuelta de ``to_iso_datetime``: de la hora guardada en UTC a la peninsular.

    El plazo se guarda en UTC para que los recordatorios no lleguen tarde, pero
    quien lo lee quiere la hora que publicó el órgano: las 14:00 de un pliego
    de julio están en la base como las 12:00.
    """

    def test_verano_suma_dos_horas(self):
        from shared.dates import hora_local_de_plazo

        assert hora_local_de_plazo("2026-07-15T12:00:00+00:00") == "14:00"

    def test_invierno_suma_una(self):
        from shared.dates import hora_local_de_plazo

        assert hora_local_de_plazo("2026-01-15T12:00:00+00:00") == "13:00"

    def test_es_la_inversa_de_to_iso_datetime(self):
        from shared.dates import hora_local_de_plazo, to_iso_datetime

        assert hora_local_de_plazo(to_iso_datetime("2026-07-15", "23:59:00")) == "23:59"

    def test_una_fecha_sin_hora_no_inventa_ninguna(self):
        """Sin hora publicada no hay medianoche que enseñar."""
        from shared.dates import hora_local_de_plazo

        assert hora_local_de_plazo("2026-07-15") is None

    def test_lo_que_no_se_entiende_no_tiene_hora(self):
        from shared.dates import hora_local_de_plazo

        assert hora_local_de_plazo(None) is None
        assert hora_local_de_plazo("") is None
        assert hora_local_de_plazo("garbage con más de diez letras") is None
        assert hora_local_de_plazo(42) is None

    def test_si_la_hora_local_cae_en_otro_dia_se_calla(self):
        """El resto del producto lee la fecha de los diez primeros caracteres.

        Las 22:30 UTC de un día de verano son las 00:30 del siguiente en la
        península: enseñar «00:30» junto a la fecha del texto (el día anterior)
        sería dar una hora y un día que no van juntos. Sin hora es menos dato,
        pero no es un dato falso.
        """
        from shared.dates import hora_local_de_plazo

        assert hora_local_de_plazo("2026-07-15T22:30:00+00:00") is None


# ─── hoy_peninsular (el «hoy» con el que se cuentan los días de un plazo) ───


class TestHoyPeninsular:
    """Un plazo se cuenta en días peninsulares, no en días UTC.

    La agenda restaba la fecha del plazo de ``datetime.now(UTC).date()``: entre
    la medianoche de la península y la de UTC —dos horas en verano, una en
    invierno— el plazo de hoy salía como «1 d».
    """

    def test_pasada_la_medianoche_peninsular_ya_es_el_dia_siguiente(self):
        from datetime import UTC, date, datetime

        from shared.dates import hoy_peninsular

        # Las 22:30 UTC del 14 de octubre son las 00:30 del 15 en Madrid.
        assert hoy_peninsular(datetime(2026, 10, 14, 22, 30, tzinfo=UTC)) == date(2026, 10, 15)

    def test_en_invierno_el_desfase_es_de_una_hora(self):
        from datetime import UTC, date, datetime

        from shared.dates import hoy_peninsular

        assert hoy_peninsular(datetime(2026, 1, 14, 22, 30, tzinfo=UTC)) == date(2026, 1, 14)
        assert hoy_peninsular(datetime(2026, 1, 14, 23, 30, tzinfo=UTC)) == date(2026, 1, 15)

    def test_sin_argumento_lee_el_reloj(self):
        from datetime import datetime
        from zoneinfo import ZoneInfo

        from shared.dates import hoy_peninsular

        antes = datetime.now(ZoneInfo("Europe/Madrid")).date()
        hoy = hoy_peninsular()
        despues = datetime.now(ZoneInfo("Europe/Madrid")).date()
        assert antes <= hoy <= despues


def test_to_iso_date_de_un_instante_es_su_dia():
    from shared.dates import to_iso_date

    assert to_iso_date("2026-03-05T10:00:00+01:00") == "2026-03-05"


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        (datetime(2026, 3, 5, 23, 0), date(2026, 3, 5)),
        (date(2026, 3, 5), date(2026, 3, 5)),
        ("2026-03-05T10:00:00", date(2026, 3, 5)),
        (" 05/03/2026 ", date(2026, 3, 5)),
        ("2026-02-30", None),
        ("basura", None),
        ("", None),
        (None, None),
    ],
)
def test_a_fecha_entiende_lo_que_traen_las_filas_y_no_inventa(valor, esperado):
    from shared.dates import a_fecha

    assert a_fecha(valor) == esperado


def test_una_hora_con_z_es_utc():
    from shared.dates import hora_local_de_plazo

    assert hora_local_de_plazo("2026-07-15T21:59:00Z") == "23:59"


def test_es_plausible_un_anio_sin_mes_ni_dia():
    from shared.dates import es_fecha_plausible

    assert es_fecha_plausible("2026") is True


def test_month_start_admite_fuentes_con_offsets_distintos():
    """Una fila con ``Z`` y otra con ``+01:00`` en la misma columna."""
    from shared.dates import month_start

    meses = month_start(pd.Series(["2026-03-10T10:00:00Z", "2026-03-10T10:00:00+01:00"]))

    assert list(meses) == [pd.Timestamp("2026-03-01")] * 2


@pytest.mark.parametrize("entrada", ["mcp_server.servidor", "scheduler.worker"])
def test_el_mcp_y_el_worker_arrancan_sin_pandas(entrada: str):
    """Son 40 MB por proceso, y el MCP corre en una instancia de 512. En un
    proceso aparte: el de pytest ya tiene pandas cargado."""
    import os
    import subprocess
    import sys
    from pathlib import Path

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
    """Hora local de la máquina fuera de UTC: lo que no trae offset tiene que
    seguir leyéndose como UTC y no como la hora del servidor."""
    import os
    import time

    if not hasattr(time, "tzset"):
        pytest.skip("time.tzset no existe en Windows")
    anterior = os.environ.get("TZ")
    os.environ["TZ"] = "America/New_York"
    time.tzset()
    yield
    if anterior is None:
        del os.environ["TZ"]
    else:
        os.environ["TZ"] = anterior
    time.tzset()


def test_sin_offset_es_utc_y_no_la_hora_del_servidor(servidor_en_nueva_york):
    from shared.dates import hora_local_de_plazo, hoy_peninsular, instante_utc

    assert hora_local_de_plazo("2026-07-15T21:59:00") == "23:59"
    assert instante_utc("2026-07-15T21:59:00") == datetime(2026, 7, 15, 21, 59, tzinfo=UTC)
    # 21:30 UTC son las 23:30 en Madrid; leída en Nueva York serían ya el día 16.
    assert hoy_peninsular(datetime(2026, 7, 15, 21, 30)) == date(2026, 7, 15)
