"""Los cambios que se encienden y apagan solos, contra Postgres."""

from __future__ import annotations

import json
from collections.abc import Iterator
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from types import ModuleType
from unittest.mock import patch

import pytest

from db import cambios_solos as sql
from db.database import connect
from db.feature_flags import list_flags, set_flag
from scheduler.jobs import cambios_solos
from scheduler.jobs.cambios_solos import CAMBIOS, EVENTO_FECHAS, EVENTO_NUCLEO, decidir
from scheduler.jobs.follows_paridad import TIPO_EVENTO as EVENTO_FOLLOWS

_HOY = date(2026, 12, 30)


def _serie(*valores: float) -> list[tuple[date, float]]:
    """Una medición por día, la más nueva primero."""
    return [(_HOY - timedelta(days=i), v) for i, v in enumerate(valores)]


# ── La regla ─────────────────────────────────────────────────────────────────


def test_catorce_dias_a_cero_encienden_y_trece_no() -> None:
    assert decidir(_serie(*[0.0] * 14), _HOY) is True
    assert decidir(_serie(*[0.0] * 13), _HOY) is None


def test_una_diferencia_apaga_y_vuelve_a_contar_desde_ella() -> None:
    assert decidir(_serie(1.0, *[0.0] * 20), _HOY) is False
    assert decidir(_serie(*[0.0] * 13, 1.0, *[0.0] * 14), _HOY) is None


def test_un_dia_sin_medir_no_rompe_la_racha_y_dos_si() -> None:
    con_hueco = [(d, v) for d, v in _serie(*[0.0] * 15) if d != _HOY - timedelta(days=4)]
    assert decidir(con_hueco, _HOY) is True
    con_dos = [
        (d, v)
        for d, v in _serie(*[0.0] * 17)
        if d not in {_HOY - timedelta(days=4), _HOY - timedelta(days=5)}
    ]
    assert decidir(con_dos, _HOY) is None


def test_sin_medicion_reciente_no_se_decide_nada() -> None:
    vieja = [(d - timedelta(days=5), v) for d, v in _serie(*[0.0] * 14)]
    assert decidir(vieja, _HOY) is None
    assert decidir([], _HOY) is None


# ── Contra la base ───────────────────────────────────────────────────────────


@pytest.fixture()
def _base(tmp_db: tuple[ModuleType, Path]) -> Iterator[None]:
    with patch("scheduler.jobs.cambios_solos.notify") as aviso:
        aviso.return_value = None
        # La de `follows` la deja otro paso; las otras dos las mide `run()`.
        _dias(EVENTO_FOLLOWS, 0.0)
        yield


def _dias(evento: str, *valores: float) -> None:
    """Mediciones de los últimos días; la primera es la de ayer."""
    ahora = datetime.now(UTC)
    with connect() as c:
        for i, valor in enumerate(valores, start=1):
            c.execute(
                "INSERT INTO ops_events (ts, event_type, value) VALUES (%s, %s, %s)",
                ((ahora - timedelta(days=i)).isoformat(), evento, valor),
            )


def _encendida(flag: str) -> bool:
    return any(f["name"] == flag and f["enabled"] for f in list_flags())


def _licitacion(id_externo: str) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fecha_extraccion, fecha_extraccion_ts, "
            " fecha_publicacion, fecha_publicacion_ts) "
            "VALUES (%s, 'Prueba', '2026-09-01T00:00:00+00:00', '2026-09-01T00:00:00+00:00', "
            " '2026-09-01', '2026-09-01T00:00:00+00:00')",
            (id_externo,),
        )


@pytest.mark.usefixtures("_base")
def test_las_tres_lecturas_se_encienden_con_su_racha() -> None:
    _licitacion("L-1")
    _dias(EVENTO_FOLLOWS, *[0.0] * 14)
    _dias(EVENTO_FECHAS, *[0.0] * 13)
    _dias(EVENTO_NUCLEO, *[0.0] * 12)
    cambios_solos.run()  # deja hoy la de fechas y la del núcleo
    assert _encendida("follows_lectura")
    assert _encendida("fechas_ts_lectura")
    assert not _encendida("nucleo_tipado_lectura")


@pytest.mark.usefixtures("_base")
def test_un_dato_que_deja_de_coincidir_apaga_su_lectura_y_avisa() -> None:
    _licitacion("L-1")
    _dias(EVENTO_NUCLEO, *[0.0] * 14)
    cambios_solos.run()
    assert _encendida("nucleo_tipado_lectura")

    with connect() as c:
        c.execute("UPDATE licitaciones SET fecha_publicacion = '2026-10-05'")
    cambios_solos.run()

    assert not _encendida("nucleo_tipado_lectura")
    aviso = cambios_solos.notify.call_args  # type: ignore[attr-defined]  # es el mock de _base
    assert "nucleo_tipado_lectura" in aviso.args[2]


@pytest.mark.usefixtures("_base")
def test_lo_que_puso_una_persona_no_se_toca() -> None:
    _licitacion("L-1")
    _dias(EVENTO_NUCLEO, *[0.0] * 14)
    cambios_solos.run()
    set_flag("nucleo_tipado_lectura", enabled=False)  # alguien la apaga
    cambios_solos.run()
    assert not _encendida("nucleo_tipado_lectura")

    set_flag("follows_lectura")  # alguien la enciende antes de tiempo
    _dias(EVENTO_FOLLOWS, 3.0)
    cambios_solos.run()
    assert _encendida("follows_lectura")


@pytest.mark.usefixtures("_base")
@pytest.mark.parametrize("reparto", [0, 20])  # al 0 % es apagarla a propósito
def test_un_reparto_parcial_es_de_una_persona(reparto: int) -> None:
    set_flag("follows_lectura", rollout_pct=reparto)
    _dias(EVENTO_FOLLOWS, *[0.0] * 14)
    cambios_solos.run()
    (fila,) = [f for f in list_flags() if f["name"] == "follows_lectura"]
    assert fila["rollout_pct"] == reparto


@pytest.mark.schema_propio  # borra un índice
@pytest.mark.usefixtures("_base")
def test_sin_su_indice_la_lectura_espera() -> None:
    _licitacion("L-1")
    _dias(EVENTO_FECHAS, *[0.0] * 14)
    with connect() as c:
        c.execute("DROP INDEX idx_lic_fecha_extraccion_ts")
    cambios_solos.run()
    assert not _encendida("fechas_ts_lectura")


@pytest.mark.usefixtures("_base")
def test_los_indices_que_se_exigen_existen_en_el_esquema() -> None:
    for cambio in CAMBIOS:
        assert sql.indices_sin_servir(cambio.indices) == []


@pytest.mark.usefixtures("_base")
def test_una_medicion_que_falla_no_cuenta_como_cero_y_no_frena_a_las_demas() -> None:
    _licitacion("L-1")
    _dias(EVENTO_FECHAS, *[0.0] * 13)
    _dias(EVENTO_NUCLEO, *[0.0] * 14)
    with (
        patch("db.fechas_ts.verificar_lote", side_effect=OSError("sin base")),
        pytest.raises(RuntimeError, match=EVENTO_FECHAS),
    ):
        cambios_solos.run()
    assert len(sql.serie_diaria(EVENTO_FECHAS)) == 13
    assert not _encendida("fechas_ts_lectura")
    assert _encendida("nucleo_tipado_lectura")


@pytest.mark.usefixtures("_base")
@pytest.mark.parametrize("dias", [None, 3])
def test_una_medicion_que_deja_de_llegar_se_ve(dias: int | None) -> None:
    """Sin número nuevo la lectura se quedaría encendida a ciegas."""
    with connect() as c:
        c.execute("DELETE FROM ops_events WHERE event_type = %s", (EVENTO_FOLLOWS,))
        if dias is not None:
            c.execute(
                "INSERT INTO ops_events (ts, event_type, value) VALUES (%s, %s, 0)",
                ((datetime.now(UTC) - timedelta(days=dias)).isoformat(), EVENTO_FOLLOWS),
            )
    with pytest.raises(RuntimeError, match=EVENTO_FOLLOWS):
        cambios_solos.run()


# ── La búsqueda por significado ──────────────────────────────────────────────


def _medida(ruta: Path, *, texto: tuple[float, float], significado: tuple[float, float]) -> str:
    ruta.write_text(
        json.dumps(
            {
                "texto": {"mrr": texto[0], "recall": texto[1]},
                "significado": {"mrr": significado[0], "recall": significado[1]},
            }
        ),
        encoding="utf-8",
    )
    return str(ruta)


@pytest.mark.usefixtures("_base")
def test_el_significado_se_apaga_si_empeora_la_lista_y_vuelve_cuando_deja(tmp_path: Path) -> None:
    set_flag("busqueda_semantica", user_emails="a@b.es", description="la de siempre")
    peor = _medida(tmp_path / "peor.json", texto=(0.9, 0.9), significado=(0.95, 0.8))
    igual = _medida(tmp_path / "igual.json", texto=(0.9, 0.9), significado=(0.9, 0.9))

    cambios_solos.main(["--semantica", igual])
    assert _encendida("busqueda_semantica")
    cambios_solos.main(["--semantica", peor])
    assert not _encendida("busqueda_semantica")
    cambios_solos.main(["--semantica", igual])

    (fila,) = [f for f in list_flags() if f["name"] == "busqueda_semantica"]
    assert fila["enabled"]
    assert (fila["user_emails"], fila["description"]) == ("a@b.es", "la de siempre")


@pytest.mark.usefixtures("_base")
def test_si_una_persona_apago_el_significado_sigue_apagado(tmp_path: Path) -> None:
    set_flag("busqueda_semantica", enabled=False)
    mejor = _medida(tmp_path / "m.json", texto=(0.5, 0.5), significado=(0.9, 0.9))
    cambios_solos.main(["--semantica", mejor])
    assert not _encendida("busqueda_semantica")


@pytest.mark.usefixtures("_base")
def test_el_informe_mensual_dice_quien_lleva_cada_una() -> None:
    from scheduler.jobs.informe_mensual import _cambios_solos

    _dias(EVENTO_FOLLOWS, *[0.0] * 14)
    cambios_solos.run()
    (medida,) = _cambios_solos()
    assert medida.valor == 1
    assert "follows_lectura: encendida (14 días seguidos sin diferencias" in medida.nota
    assert "nucleo_tipado_lectura: apagada (sin cambios del proceso)" in medida.nota

    set_flag("follows_lectura", enabled=False)
    (medida,) = _cambios_solos()
    assert "follows_lectura: apagada (la lleva una persona)" in medida.nota


@pytest.mark.usefixtures("_base")
def test_el_cambio_queda_en_la_auditoria() -> None:
    _dias(EVENTO_FOLLOWS, *[0.0] * 14)
    cambios_solos.run()
    with connect() as c:
        filas = c.execute(
            "SELECT detail FROM audit_log WHERE action = 'feature_flag.set'"
        ).fetchall()
    assert any("follows_lectura" in str(f[0]) for f in filas)
