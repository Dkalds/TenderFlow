"""Un aviso cuya causa persiste sale una vez al día, no en cada pasada.

La primera vez que algo se rompe, sale; mientras siga igual, un recordatorio al día; si
cambia lo que el aviso dice, o se arregla y vuelve a romperse, sale al momento.

Sin BD: ``db.job_locks`` se sustituye por una tabla en memoria con su misma semántica de
ventana (un lock vivo rechaza al siguiente).
"""

from __future__ import annotations

from collections.abc import Iterable
from unittest.mock import MagicMock, patch

import pytest

from config import settings
from db import job_locks
from scheduler.healthcheck import _incorporar_frescura_fuentes, main
from scheduler.pipeline_cierre import _run_post_ingestion_steps
from scheduler.pipeline_runs import CANONICAL_STEPS


class _TablaDeLocks:
    """``db.job_locks`` en memoria. No caduca nada: un test dura menos que el TTL."""

    def __init__(self) -> None:
        self.vivos: dict[str, tuple[str, int]] = {}

    def acquire(self, name: str, ttl_seconds: int = 600, holder: str = "") -> bool:
        if name in self.vivos:
            return False
        self.vivos[name] = (holder, ttl_seconds)
        return True

    def release(self, name: str, holder: str = "") -> bool:
        return self.release_many([name], holder=holder) == 1

    def release_many(self, names: Iterable[str], holder: str = "") -> int:
        propios = [n for n in names if n in self.vivos and self.vivos[n][0] == holder]
        for name in propios:
            del self.vivos[name]
        return len(propios)


@pytest.fixture()
def locks(monkeypatch: pytest.MonkeyPatch) -> _TablaDeLocks:
    tabla = _TablaDeLocks()
    for nombre in ("acquire", "release", "release_many"):
        monkeypatch.setattr(job_locks, nombre, getattr(tabla, nombre))
    return tabla


@pytest.fixture()
def smtp(monkeypatch: pytest.MonkeyPatch, locks: _TablaDeLocks) -> MagicMock:
    monkeypatch.setattr(settings, "ALERT_MIN_LEVEL", "warn")
    envio = MagicMock(return_value=True)
    monkeypatch.setattr("observability.alerts._send_smtp", envio)
    return envio


def _asuntos(smtp: MagicMock) -> list[str]:
    """Los de los correos que habrían llegado, en orden."""
    return [llamada.args[1] for llamada in smtp.call_args_list]


def _pasada(*pasos_rotos: str) -> dict[str, str]:
    """Un cierre de pasada en línea con los pasos de pega; algunos, rotos."""
    objetivos = {
        f"_run_{paso}": MagicMock(side_effect=RuntimeError("roto") if paso in pasos_rotos else None)
        for paso in CANONICAL_STEPS
    }
    with patch.multiple("scheduler.pipeline_pasos_impl", **objetivos):
        return _run_post_ingestion_steps()


_ML = "[pipeline] paso ml_scoring falló"


@pytest.mark.parametrize(
    ("pasadas", "asuntos"),
    [
        pytest.param([["ml_scoring"]] * 6, [_ML], id="sigue-roto"),
        pytest.param(
            [["ml_scoring"], ["ml_scoring", "kpi_precompute"]],
            [_ML, "[pipeline] paso kpi_precompute falló"],
            id="se-rompe-otro",
        ),
        pytest.param([["ml_scoring"], [], ["ml_scoring"]], [_ML, _ML], id="se-recupera-y-recae"),
    ],
)
def test_un_paso_roto_avisa_al_romperse_y_no_en_cada_pasada(
    smtp: MagicMock, pasadas: list[list[str]], asuntos: list[str]
) -> None:
    for rotos in pasadas:
        _pasada(*rotos)

    assert _asuntos(smtp) == asuntos


def test_la_ventana_del_aviso_de_un_paso_deja_pasar_el_recordatorio_diario(
    smtp: MagicMock, locks: _TablaDeLocks
) -> None:
    """Menos de 24 h: con 24 justas, la pasada del día siguiente llega minutos antes de que
    caduque la ventana y el recordatorio se va a la de cuatro horas después."""
    _pasada("ml_scoring")

    (_, ttl) = locks.vivos["alert:pipeline_step:ml_scoring"]
    assert 20 * 3600 < ttl < 24 * 3600


def test_cerrar_las_ventanas_de_los_pasos_recuperados_cuesta_un_solo_viaje(
    smtp: MagicMock, locks: _TablaDeLocks
) -> None:
    """Los runners están en EE. UU. y la BD en la UE: cada viaje son ~100 ms."""
    with patch.object(job_locks, "release_many", wraps=locks.release_many) as soltar:
        _pasada()

    soltar.assert_called_once()
    assert len(soltar.call_args.args[0]) == len(CANONICAL_STEPS)


def test_que_falle_el_cierre_de_ventanas_no_tumba_la_pasada(smtp: MagicMock) -> None:
    with patch.object(job_locks, "release_many", side_effect=RuntimeError("db caída")):
        resultados = _pasada()

    assert set(resultados.values()) == {"ok"}


def _healthcheck(
    estado: str, *, warnings: Iterable[str] = (), errors: Iterable[str] = (), **info: str
) -> int:
    informe = {
        "status": estado,
        "warnings": list(warnings),
        "errors": list(errors),
        "info": info,
        "checks": [],
    }
    with (
        patch("sys.argv", ["healthcheck", "--alert"]),
        patch("scheduler.healthcheck.run_check", return_value=informe),
        patch("scheduler.healthcheck.configure_logging"),
        patch("scheduler.healthcheck.guardar"),
        patch("scheduler.healthcheck.enviar_latido"),
    ):
        return main(informe=lambda _r: None)


_DE_SIEMPRE = [
    "dlq_above_threshold:53",
    "empresa_resolution_below_threshold:30.14%",
    "canonicas_sin_registro_de_refresco",
]
_CON_OTRAS_CIFRAS = [
    "canonicas_sin_registro_de_refresco",
    "empresa_resolution_below_threshold:31.02%",
    "dlq_above_threshold:57",
]


@pytest.mark.parametrize(
    ("informes", "correos"),
    [
        pytest.param([_DE_SIEMPRE] * 10, 1, id="no-cambia"),
        pytest.param([_DE_SIEMPRE, _CON_OTRAS_CIFRAS], 1, id="solo-cambia-la-cifra"),
        pytest.param([_DE_SIEMPRE, [*_DE_SIEMPRE, "canonicas_stale:12.5h"]], 2, id="aviso-nuevo"),
        # Ese sufijo es un nombre, no una cifra: forma parte del aviso.
        pytest.param([["fuente_atrasada:ted"], ["fuente_atrasada:pscp"]], 2, id="otra-fuente"),
    ],
)
def test_un_degradado_solo_vuelve_a_avisar_si_cambia_lo_que_dice(
    smtp: MagicMock, informes: list[list[str]], correos: int
) -> None:
    for warnings in informes:
        _healthcheck("degraded", warnings=warnings)

    assert _asuntos(smtp) == ["Healthcheck Outvey"] * correos


def test_un_estado_critico_no_se_calla_nunca(smtp: MagicMock) -> None:
    codigos = [_healthcheck("critical", errors=["last_run_failed:r-1"]) for _ in range(3)]

    assert len(_asuntos(smtp)) == 3
    assert codigos == [2, 2, 2]


def test_el_critico_nombra_la_causa_y_lleva_la_accion_al_cuerpo_y_a_la_anotacion_del_run(
    smtp: MagicMock, capsys: pytest.CaptureFixture[str]
) -> None:
    """Con el mismo asunto que el degradado de cada día, el crítico no se lee."""
    codigo = _healthcheck(
        "critical",
        warnings=["dlq_above_threshold:59"],
        errors=["schema_behind"],
        schema_accion="Lanzá migrate.yml con mode=apply.",
    )

    assert codigo == 2
    assert _asuntos(smtp) == ["Crítico: migración pendiente, lanzá migrate.yml"]
    assert smtp.call_args.args[2] == "Estado: critical\n\nLanzá migrate.yml con mode=apply."
    assert (
        "::error title=Crítico%3A migración pendiente%2C lanzá migrate.yml::"
        "Lanzá migrate.yml con mode=apply." in capsys.readouterr().err
    )


def test_el_asunto_del_critico_lista_cada_causa_una_vez(smtp: MagicMock) -> None:
    _healthcheck("critical", errors=["last_run_failed:r-1", "last_run_failed:r-2", "otra_causa"])

    assert _asuntos(smtp) == ["Crítico: la última ingesta falló; otra_causa"]


@pytest.mark.parametrize(
    ("pasadas", "asuntos"),
    [
        pytest.param([["pscp"]] * 6, ["Ingesta: 1 fuente(s) sin datos frescos"], id="las-mismas"),
        pytest.param(
            [["pscp"], ["pscp", "ted"]],
            [f"Ingesta: {n} fuente(s) sin datos frescos" for n in (1, 2)],
            id="se-suma-otra",
        ),
    ],
)
def test_las_fuentes_atrasadas_avisan_una_vez_mientras_sean_las_mismas(
    smtp: MagicMock, pasadas: list[list[str]], asuntos: list[str]
) -> None:
    for atrasadas in pasadas:
        frescura = {"atrasadas": atrasadas, "sin_registro": [], "apagadas": []}
        with patch("scheduler.healthcheck.comprobar_frescura_fuentes", return_value=frescura):
            _incorporar_frescura_fuentes([], [], {})

    assert _asuntos(smtp) == asuntos
