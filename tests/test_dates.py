"""Tests para shared.dates."""

from __future__ import annotations

from datetime import UTC, date, datetime

import pytest


def test_el_plazo_vence_al_instante_solo_si_la_hora_es_fiable():
    from shared.dates import plazo_presentacion

    ahora = datetime(2026, 7, 14, 22, 15, tzinfo=UTC)
    hoy = date(2026, 7, 15)
    plazo = plazo_presentacion("2026-07-14T22:15:00Z", hoy=hoy, ahora=ahora)
    assert (plazo.fecha, plazo.hora, plazo.vencido) == (hoy, "00:15", True)
    assert not plazo_presentacion("2026-07-15T00:16:00+02:00", hoy=hoy, ahora=ahora).vencido
    for valor in ("2026-07-15", "2026-07-15T00:00:00", "2026-07-15Tno-hora"):
        sin_hora = plazo_presentacion(valor, hoy=hoy, ahora=ahora)
        assert (sin_hora.fecha, sin_hora.hora, sin_hora.vencido) == (hoy, None, False)
    assert plazo_presentacion("2026-07-14", hoy=hoy, ahora=ahora).vencido


# ─── to_iso_datetime (fecha_limite: EndDate + EndTime de CODICE) ────────────


@pytest.mark.parametrize(
    ("args", "esperado"),
    [
        # CODICE publica la hora sin offset y es la peninsular: UTC+2 en verano y
        # UTC+1 en invierno. Un offset fijo falla en una de las dos estaciones.
        pytest.param(("2026-07-15", "23:59:00"), "2026-07-15T21:59:00+00:00", id="verano"),
        pytest.param(("2026-01-15", "23:59:00"), "2026-01-15T22:59:00+00:00", id="invierno"),
        pytest.param(("2026-07-15", "23:59:00+02:00"), "2026-07-15T21:59:00+00:00", id="offset"),
        pytest.param(("2026-07-15", "23:59:00Z"), "2026-07-15T23:59:00+00:00", id="z"),
        pytest.param(("2026-07-15", None), "2026-07-15", id="hora_nula"),
        pytest.param(("2026-07-15",), "2026-07-15", id="sin_hora"),
        pytest.param((None, "23:59:00"), None, id="fecha_nula"),
        pytest.param(("", "23:59:00"), None, id="fecha_vacia"),
        pytest.param(("2026-07-15", "no-es-una-hora"), "2026-07-15", id="hora_ilegible"),
        # La fecha se normaliza a ISO antes de combinarse con la hora.
        pytest.param(("15/07/2026", "23:59:00"), "2026-07-15T21:59:00+00:00", id="dmy"),
    ],
)
def test_to_iso_datetime(args, esperado):
    from shared.dates import to_iso_datetime

    assert to_iso_datetime(*args) == esperado


@pytest.mark.parametrize(
    ("valor", "esperado"),
    [
        pytest.param("2026-07-15T12:00:00+00:00", "14:00", id="verano"),
        pytest.param("2026-01-15T12:00:00+00:00", "13:00", id="invierno"),
        # Sin hora publicada no hay medianoche que enseñar.
        pytest.param("2026-07-15", None, id="sin_hora"),
        pytest.param(None, None, id="nulo"),
        pytest.param("", None, id="vacio"),
        pytest.param("garbage con más de diez letras", None, id="ilegible"),
        pytest.param(42, None, id="numero"),
        # El resto del producto lee la fecha de los diez primeros caracteres. Las
        # 22:30 UTC de verano son las 00:30 del día siguiente en la península:
        # enseñar «00:30» junto a la fecha del texto sería dar una hora y un día
        # que no van juntos. Sin hora es menos dato, pero no es un dato falso.
        pytest.param("2026-07-15T22:30:00+00:00", None, id="cae_en_otro_dia"),
    ],
)
def test_hora_local_de_plazo(valor, esperado):
    """La vuelta de ``to_iso_datetime``: de la hora guardada en UTC a la peninsular.

    El plazo se guarda en UTC para que los recordatorios no lleguen tarde, pero
    quien lo lee quiere la hora que publicó el órgano: las 14:00 de un pliego
    de julio están en la base como las 12:00.
    """
    from shared.dates import hora_local_de_plazo

    assert hora_local_de_plazo(valor) == esperado


def test_hora_local_de_plazo_es_la_inversa_de_to_iso_datetime():
    from shared.dates import hora_local_de_plazo, to_iso_datetime

    assert hora_local_de_plazo(to_iso_datetime("2026-07-15", "23:59:00")) == "23:59"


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
    from shared.dates import a_fecha

    assert a_fecha(valor) == esperado


def test_una_hora_con_z_es_utc():
    from shared.dates import hora_local_de_plazo

    assert hora_local_de_plazo("2026-07-15T21:59:00Z") == "23:59"


def test_es_plausible_un_anio_sin_mes_ni_dia():
    from shared.dates import es_fecha_plausible

    assert es_fecha_plausible("2026") is True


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
