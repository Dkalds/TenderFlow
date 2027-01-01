"""``scheduler/vigia_turnos.py``: el hilo de la API que relanza turnos.

GitHub se sustituye por respuestas fijas; el lock y la marca son los de Postgres.
"""

from __future__ import annotations

import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest
from pydantic import SecretStr

from config import settings
from db import registros_mantenimiento as registros
from db.informe_mensual import eventos_desde
from scheduler import rescate_turnos, vigia_turnos
from scheduler.rescate_turnos import umbrales_del_vigia
from scheduler.vigia_turnos import VigiaTurnos
from shared import github_actions

_AHORA = datetime(2026, 12, 6, 8, 45, tzinfo=UTC)  # el turno de las 08:23, con su gracia vencida


@pytest.fixture
def github() -> Iterator[MagicMock]:
    """Actions con todo recién corrido. ``github.ultimo[workflow]`` lo cambia."""
    actions = MagicMock()
    actions.ultimo = {}
    actions.dispatch.return_value = True
    with patch.multiple(
        rescate_turnos,
        workflow_activo=MagicMock(return_value=True),
        ultimo_run=lambda _r, wf, token, job: actions.ultimo.get(wf, _AHORA),
        listar_runs=MagicMock(return_value=None),
        dispatch_workflow=actions.dispatch,
    ):
        yield actions


def _vigia() -> VigiaTurnos:
    return VigiaTurnos(repo="Dkalds/Outvey", pedir_token=lambda: "t0k3n", minutos=12)


@pytest.mark.parametrize(
    ("workflow", "hora", "inicio"),
    [
        ("scrape-daily.yml", (6, 8, 45), (6, 8, 23)),
        # Aún en la gracia: el `schedule` puede llegar.
        ("scrape-daily.yml", (6, 8, 42), (6, 4, 23)),
        ("scrape-daily.yml", (6, 8, 43), (6, 8, 23)),
        ("scrape-daily.yml", (6, 0, 10), (5, 20, 23)),  # el turno vigente es el de ayer
        # Los diarios: uno lanzado a mano de madrugada no cubre el de las 09:37.
        ("pliegos.yml", (6, 9, 56), (5, 9, 37)),
        ("pliegos.yml", (6, 9, 57), (6, 9, 37)),
        ("modelos-ia.yml", (6, 6, 3), (6, 5, 43)),
        # El `schedule` de las 08:56 de ayer no cubre la noche de hoy.
        ("reprocesos.yml", (6, 2, 12), (6, 1, 52)),
    ],
)
def test_el_vigia_mira_el_ultimo_turno_con_la_gracia_vencida(workflow, hora, inicio) -> None:
    ahora = datetime(2026, 12, *hora, tzinfo=UTC)

    vigente = ahora - umbrales_del_vigia(ahora)[workflow]
    assert vigente == datetime(2026, 12, *inicio, tzinfo=UTC)


def test_relanza_el_turno_perdido_y_no_el_que_ya_corrio(tmp_db, github) -> None:
    """El run de las 04:25 cubrió su turno, no el de las 08:23, aunque aún no lleve 6 h."""
    github.ultimo["scrape-daily.yml"] = datetime(2026, 12, 6, 4, 25, tzinfo=UTC)
    github.ultimo["healthcheck.yml"] = datetime(2026, 12, 6, 6, 50, tzinfo=UTC)

    assert _vigia().ronda(_AHORA) is True

    assert [c.args[1] for c in github.dispatch.call_args_list] == ["scrape-daily.yml"]
    marca = registros.ultimo(registros.VIGIA)
    assert marca is not None
    assert marca.ok
    assert eventos_desde("turno_relanzado", datetime.now(UTC) - timedelta(minutes=5)) == 1


def test_un_run_en_cola_o_en_marcha_cubre_el_turno(tmp_db, github) -> None:
    """``ultimo_run`` cuenta los de cualquier estado desde que se crean."""
    github.ultimo["scrape-daily.yml"] = datetime(2026, 12, 6, 8, 44, tzinfo=UTC)

    _vigia().ronda(_AHORA)

    github.dispatch.assert_not_called()


def test_dos_procesos_a_la_vez_no_encolan_dos_veces(tmp_db, github) -> None:
    """Durante un despliegue conviven dos: el segundo encuentra el lock y no mira."""
    github.ultimo["scrape-daily.yml"] = _AHORA - timedelta(hours=9)

    assert _vigia().ronda(_AHORA) is True
    assert _vigia().ronda(_AHORA) is False

    assert github.dispatch.call_count == 1


def test_una_ronda_con_fallos_no_pone_la_marca_buena_y_deja_la_suya(tmp_db, github) -> None:
    """La buena vieja dice que dejó de funcionar; la fallida, que nunca lo hizo."""
    github.ultimo["scrape-daily.yml"] = _AHORA - timedelta(hours=9)
    github.dispatch.return_value = False

    assert _vigia().ronda(_AHORA) is False
    assert registros.ultimo(registros.VIGIA, solo_ok=True) is None
    fallida = registros.ultimo(registros.VIGIA)
    assert fallida is not None
    assert (fallida.periodo, fallida.ok) == (registros.ULTIMO_FALLO, False)


def test_el_hilo_sobrevive_a_una_ronda_que_revienta_y_se_para_al_momento() -> None:
    vigia = _vigia()
    vigia._segundos = 0.01  # type: ignore[assignment]  # doce minutos no caben en un test
    vigia.ronda = MagicMock(side_effect=RuntimeError("sin BD"))  # type: ignore[method-assign]
    vigia.arrancar()
    limite = time.monotonic() + 5
    while vigia.ronda.call_count < 3 and time.monotonic() < limite:
        time.sleep(0.01)
    assert vigia.ronda.call_count >= 3

    vigia._segundos = 3600
    inicio = time.monotonic()
    vigia.detener()

    assert not vigia._hilo.is_alive()
    assert time.monotonic() - inicio < 2


def _arrancar(
    monkeypatch,
    *,
    env: str = "prod",
    con_token: bool = True,
    app_id: str = "",
    clave: str = "",
    minutos: int = 12,
):
    monkeypatch.setattr(settings, "ENV", env)
    monkeypatch.setattr(
        settings, "VIGIA_TURNOS_GITHUB_TOKEN", SecretStr("t0k3n" if con_token else "")
    )
    monkeypatch.setattr(settings, "VIGIA_TURNOS_APP_ID", app_id)
    monkeypatch.setattr(settings, "VIGIA_TURNOS_APP_PRIVATE_KEY", SecretStr(clave))
    monkeypatch.setattr(settings, "VIGIA_TURNOS_MINUTOS", minutos)
    return vigia_turnos.arrancar_en_hilo()


def test_sin_token_no_arranca_y_lo_dice_una_vez(monkeypatch) -> None:
    with patch.object(vigia_turnos, "log") as log:
        assert _arrancar(monkeypatch, con_token=False) is None
    log.warning.assert_called_once()
    assert log.warning.call_args.args == ("vigia_turnos_sin_token",)


def test_fuera_de_produccion_no_arranca_ni_con_token(monkeypatch) -> None:
    """Un ``.env`` local con el token lanzaría workflows contra producción."""
    assert _arrancar(monkeypatch, env="dev") is None


def test_apagarlo_borra_la_marca(tmp_db, monkeypatch) -> None:
    registros.registrar(registros.VIGIA, registros.ULTIMA, ok=True)

    assert _arrancar(monkeypatch, minutos=0) is None
    assert registros.ultimo(registros.VIGIA) is None


def test_con_token_arranca_y_se_detiene(monkeypatch) -> None:
    vigia = _arrancar(monkeypatch)
    assert vigia is not None
    assert vigia._hilo.is_alive()
    vigia.detener()
    assert not vigia._hilo.is_alive()


@pytest.mark.parametrize(
    ("app", "esperado"),
    [
        # Con la App completa manda ella, aunque siga el token personal.
        ({"app_id": "123", "clave": "pem"}, "de-la-app"),
        # A medias, o sin ella, el personal.
        ({"app_id": "123"}, "t0k3n"),
        ({"clave": "pem"}, "t0k3n"),
        ({}, "t0k3n"),
    ],
)
def test_con_que_credencial_entra_en_github(tmp_db, monkeypatch, github, app, esperado) -> None:
    with patch.object(github_actions, "token_de_instalacion", return_value="de-la-app") as pedir:
        vigia = _arrancar(monkeypatch, **app)
        assert vigia is not None
        vigia.detener()
        pedir.assert_not_called()  # vale una hora: se pide en la ronda, no al arrancar
        github.ultimo["scrape-daily.yml"] = _AHORA - timedelta(hours=9)

        assert vigia.ronda(_AHORA) is True

    assert github.dispatch.call_args.kwargs["token"] == esperado


def test_si_la_app_no_da_token_la_ronda_falla_a_la_vista(tmp_db, monkeypatch) -> None:
    """Sin caer al personal: taparía una App desinstalada hasta que caducase."""
    vigia = _arrancar(monkeypatch, app_id="123", clave="no-es-un-pem")
    assert vigia is not None
    vigia.detener()

    assert vigia.ronda(_AHORA) is False

    fallida = registros.ultimo(registros.VIGIA)
    assert fallida is not None
    assert not fallida.ok
