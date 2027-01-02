"""``services/tareas_automaticas.py``: la lista contra los YAML, el estado y el lanzamiento.

GitHub se sustituye en las funciones de ``shared.github_actions`` que importa el
servicio; cada una tiene los suyos en ``test_github_actions_dispatch.py``.
"""

from __future__ import annotations

import re
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock

import pytest

from scheduler.rescate_turnos import TURNOS
from services import tareas_automaticas as tareas
from shared.github_actions import CredencialDeActions
from tests.workflows_comun import todos

_AHORA = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
_SHA = "a1b2c3d" + "0" * 33
_POR_WORKFLOW = {t.workflow: t for t in tareas.TAREAS}
_LANZABLES = [t for t in tareas.TAREAS if t.lanzable]


# --- La lista contra .github/workflows/ -------------------------------------

_HORAS = {"cada día": 24, "cada semana": 168, "cada mes": 744}


def _cada(cron: str) -> tuple[str, float]:
    """``(en claro, horas)`` de un cron de los que usa el repo."""
    minuto, hora, dia, _mes, dia_semana = cron.split()
    if minuto.startswith("*/"):
        return f"cada {minuto[2:]} minutos", int(minuto[2:]) / 60
    if hora == "*":
        return "cada hora", 1
    if hora.startswith("*/"):
        return f"cada {hora[2:]} horas", int(hora[2:])
    texto = "cada mes" if dia != "*" else "cada semana" if dia_semana != "*" else "cada día"
    return texto, _HORAS[texto]


def _programados() -> dict[str, list[str]]:
    return {
        nombre: [entrada["cron"] for entrada in doc[True]["schedule"]]
        for nombre, doc in todos().items()
        if isinstance(doc[True], dict) and "schedule" in doc[True]
    }


def test_estan_todos_los_workflows_programados_y_ninguno_mas() -> None:
    nombres = [t.workflow for t in tareas.TAREAS]
    assert sorted(nombres) == sorted(_programados())


def test_la_frecuencia_en_claro_es_la_del_cron_y_el_umbral_la_supera() -> None:
    for workflow, crones in _programados().items():
        # Con varios cron manda el más frecuente: `secretos.yml` rota aparte los lunes.
        cada, horas = min((_cada(cron) for cron in crones), key=lambda par: par[1])
        tarea = _POR_WORKFLOW[workflow]
        assert (workflow, tarea.cada) == (workflow, cada)
        assert tarea.umbral_horas > horas, workflow


def test_los_que_rescata_el_vigia_llevan_su_mismo_umbral() -> None:
    for turno in TURNOS:
        assert _POR_WORKFLOW[turno.workflow].umbral_horas == turno.umbral_horas, turno.clave


def _grupos(nodo: Any) -> list[str]:
    """Los ``concurrency`` de un workflow, el suyo y los de sus jobs."""
    if not isinstance(nodo, dict):
        return []
    propio = nodo.get("concurrency")
    grupo = propio.get("group", "") if isinstance(propio, dict) else propio or ""
    return [str(grupo), *(g for v in nodo.values() for g in _grupos(v))]


@pytest.mark.parametrize("tarea", _LANZABLES, ids=lambda t: t.workflow)
def test_lo_lanzable_corre_sin_entradas_y_declara_con_quien_comparte_cola(
    tarea: tareas.Tarea,
) -> None:
    workflows = todos()
    disparadores = workflows[tarea.workflow][True]
    assert "workflow_dispatch" in disparadores
    entradas = (disparadores["workflow_dispatch"] or {}).get("inputs") or {}
    for nombre, entrada in entradas.items():
        assert "default" in entrada or not entrada.get("required"), nombre

    propios = {g for g in _grupos(workflows[tarea.workflow]) if g}
    misma_cola = {
        nombre
        for nombre, doc in workflows.items()
        for grupo in propios
        # `operaciones-datos.yml` elige el grupo con una expresión que lo nombra.
        if any(re.search(rf"(?<![\w-]){re.escape(grupo)}(?![\w-])", g) for g in _grupos(doc))
    }
    assert set(tarea.comparte_cola_con) == misma_cola - {tarea.workflow}


def test_no_se_lanza_nada_que_entregue_migre_o_toque_datos_a_mano() -> None:
    """Una lista cerrada: añadir uno aquí es una decisión, no un descuido."""
    assert {t.workflow for t in _LANZABLES} == {
        "scrape-daily.yml",
        "pliegos.yml",
        "ml-scoring.yml",
        "healthcheck.yml",
        "domain-truth.yml",
        "reprocesos.yml",
        "smoke.yml",
        "recuperacion-contrasena.yml",
        "mantenimiento-mensual.yml",
    }


# --- El estado de cada una --------------------------------------------------


def _run(
    hace_h: float, conclusion: str | None = "success", *, status: str = "completed", **extra: Any
) -> Any:
    cuando = (_AHORA - timedelta(hours=hace_h)).isoformat()
    return {
        "id": 1,
        "status": status,
        "conclusion": conclusion,
        "created_at": cuando,
        "run_started_at": cuando,
        "updated_at": cuando,
        "head_sha": _SHA,
        "html_url": f"https://github.com/o/r/actions/runs/{hace_h}",
        **extra,
    }


def _estado(runs: list[Any] | None, *, activa: bool | None = True) -> tareas.EstadoTarea:
    # `scrape-daily.yml`: cada 4 h, atrasada a partir de 6.
    return tareas.estado_de(tareas.TAREAS[0], runs, activa=activa, ahora=_AHORA)


def test_una_en_marcha_ensena_su_hora_y_el_resultado_de_la_anterior() -> None:
    estado = _estado([_run(0.5, None, status="in_progress"), _run(4, "failure")])

    assert estado.en_curso_desde == _AHORA - timedelta(hours=0.5)
    assert (estado.ultima_at, estado.resultado) == (_AHORA - timedelta(hours=4), "fallo")
    assert estado.url == "https://github.com/o/r/actions/runs/0.5"
    assert not estado.atrasada


@pytest.mark.parametrize(
    ("conclusion", "esperado"),
    [
        ("success", "bien"),
        ("failure", "fallo"),
        ("timed_out", "fallo"),
        ("startup_failure", "fallo"),
        ("cancelled", "cancelada"),
        ("skipped", "omitida"),
    ],
)
def test_el_resultado_en_claro(conclusion: str, esperado: str) -> None:
    assert _estado([_run(1, conclusion)]).resultado == esperado


@pytest.mark.parametrize(
    ("runs", "activa", "atrasada"),
    [
        ([_run(5)], True, False),
        ([_run(7)], True, True),
        # Lleva siete horas en marcha: tampoco ha terminado a su hora.
        ([_run(7, None, status="in_progress")], True, True),
        # La apagó alguien: no se espera que corra.
        ([_run(700)], False, False),
        # Recién creada: aún no ha corrido.
        ([], True, False),
    ],
)
def test_cuando_esta_atrasada(runs: list[Any], activa: bool, atrasada: bool) -> None:
    estado = _estado(runs, activa=activa)
    assert (estado.leida, estado.atrasada, estado.deshabilitada) == (True, atrasada, not activa)


@pytest.mark.parametrize(
    ("runs", "resultado", "atrasada"),
    [
        # `ml-scoring.yml` se salta cuando la ingesta falla: el fallo de antes sigue ahí.
        ([_run(1, "skipped"), _run(7, "failure")], "fallo", True),
        ([_run(1, "skipped"), _run(5)], "bien", False),
        # Sin ninguna de verdad, no corre al menos desde la más vieja que se leyó.
        ([_run(1, "skipped"), _run(7, "skipped")], "omitida", True),
        ([_run(1, "skipped")], "omitida", False),
    ],
)
def test_una_omitida_no_cuenta_como_ultima_ejecucion(
    runs: list[Any], resultado: str, atrasada: bool
) -> None:
    estado = _estado(runs)
    assert (estado.resultado, estado.atrasada) == (resultado, atrasada)


@pytest.mark.parametrize(
    ("runs", "resultado", "hace_h"),
    [
        ([_run(1), _run(9, "failure"), _run(750)], "fallo", 9),
        ([_run(1), _run(9, "cancelled")], "cancelada", 9),
        ([_run(1), _run(9)], "bien", 1),
        # La del mes pasado ya no dice nada de esta.
        ([_run(1), _run(9), _run(750, "failure")], "bien", 1),
    ],
)
def test_con_dos_entrenamientos_el_mismo_dia_ensena_el_que_no_fue_bien(
    runs: list[Any], resultado: str, hace_h: float
) -> None:
    estado = tareas.estado_de(_POR_WORKFLOW["ml-entrenar.yml"], runs, activa=True, ahora=_AHORA)

    assert (estado.resultado, estado.ultima_at) == (resultado, _AHORA - timedelta(hours=hace_h))
    assert estado.url == f"https://github.com/o/r/actions/runs/{hace_h}"


def test_en_las_demas_una_pasada_buena_borra_el_fallo_de_antes() -> None:
    assert _estado([_run(1), _run(5, "failure")]).resultado == "bien"


@pytest.mark.parametrize(("runs", "activa"), [(None, True), ([_run(1)], None)])
def test_lo_que_github_no_contesto_no_es_ni_bien_ni_nunca(
    runs: list[Any] | None, activa: bool | None
) -> None:
    assert _estado(runs, activa=activa) == tareas.EstadoTarea(tareas.TAREAS[0], leida=False)


# --- Leer de GitHub ---------------------------------------------------------


class _GitHub:
    """Lo que contesta GitHub, por función."""

    def __init__(self, monkeypatch: pytest.MonkeyPatch) -> None:
        self.runs: dict[str, list[Any] | None] = {}
        self.listar = MagicMock(side_effect=self._listar)
        self.activos = MagicMock(return_value=dict.fromkeys(_POR_WORKFLOW, True))
        self.activo = MagicMock(return_value=True)
        self.sin_terminar = MagicMock(return_value=0)
        self.dispatch = MagicMock(return_value=True)
        self.pedir_token = MagicMock(return_value="t0k3n")
        self.limite = MagicMock()
        self.limite.check.return_value = True
        for nombre, doble in {
            "listar_runs": self.listar,
            "workflows_activos": self.activos,
            "workflow_activo": self.activo,
            "runs_sin_terminar": self.sin_terminar,
            "dispatch_workflow": self.dispatch,
            "credencial_de_actions": lambda: CredencialDeActions("o/r", "app", self.pedir_token),
            "get_rate_limiter": lambda: self.limite,
            "mcp_public_url": lambda: "",
        }.items():
            monkeypatch.setattr(tareas, nombre, doble)

    def _listar(
        self, _repo: str, workflow: str, *, cuantos: int, **_kwargs: Any
    ) -> tuple[int, list[Any]] | None:
        runs = self.runs.get(workflow, [])
        return None if runs is None else (len(runs), runs[:cuantos])


@pytest.fixture
def github(monkeypatch: pytest.MonkeyPatch) -> Iterator[_GitHub]:
    # Los runs llevan la hora de `_AHORA`: con el reloj real, a los días salen atrasados.
    class Reloj(datetime):
        @classmethod
        def now(cls, tz: Any = None) -> datetime:
            return _AHORA.astimezone(tz)

    monkeypatch.setattr(tareas, "datetime", Reloj)
    tareas.olvidar_lectura()
    yield _GitHub(monkeypatch)
    tareas.olvidar_lectura()


def test_el_tablero_junta_tareas_y_versiones(
    github: _GitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RENDER_GIT_COMMIT", _SHA)
    github.runs = {
        "scrape-daily.yml": [_run(1)],
        "pliegos.yml": None,
        # Un día entero de ingestas fallidas no tapa cómo fue la última de verdad.
        "ml-scoring.yml": [*(_run(h, "skipped") for h in range(7)), _run(30, "failure")],
        "ci.yml": [_run(0, None, status="in_progress", head_sha="f" * 40)],
        "entrega.yml": [_run(1, "skipped"), _run(2, "failure")],
    }

    tablero = tareas.tablero()

    por_workflow = {t.tarea.workflow: t for t in tablero.tareas}
    assert tablero.github == "ok"
    assert por_workflow["scrape-daily.yml"].resultado == "bien"
    assert not por_workflow["pliegos.yml"].leida
    assert por_workflow["ml-scoring.yml"].resultado == "fallo"
    versiones = tablero.versiones
    assert (versiones.api, versiones.mcp, versiones.integrado) == ("a1b2c3d", None, "fffffff")
    # Una entrega saltada no entregó nada: vale la anterior.
    assert versiones.entrega is not None
    assert (versiones.entrega.commit, versiones.entrega.resultado) == ("a1b2c3d", "fallo")
    (ci,) = [c for c in github.listar.call_args_list if c.args[1] == "ci.yml"]
    assert ci.kwargs["push_a"] == "master"


def test_una_ejecucion_vieja_de_otro_evento_no_pone_la_tarea_en_atraso(github: _GitHub) -> None:
    """Entre los veinte últimos del cron y una lanzada a mano hace un mes hay otras sin leer."""
    leidos = [*(_run(h / 5, "skipped") for h in range(20)), _run(720)]
    github.listar.side_effect = lambda *_a, **_k: (900, leidos)

    por_workflow = {t.tarea.workflow: t for t in tareas.tablero().tareas}

    estado = por_workflow["ml-scoring.yml"]
    assert (estado.resultado, estado.atrasada) == ("omitida", False)


def test_sin_credencial_se_dice_y_no_se_pregunta(
    github: _GitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tareas, "credencial_de_actions", lambda: None)

    tablero = tareas.tablero()

    assert tablero.github == "sin_conexion"
    assert not any(t.leida for t in tablero.tareas)
    github.listar.assert_not_called()


def test_sin_token_o_sin_lecturas_github_no_responde(github: _GitHub) -> None:
    github.pedir_token.return_value = ""
    assert tareas.tablero().github == "sin_respuesta"

    tareas.olvidar_lectura()
    github.pedir_token.return_value = "t0k3n"
    github.activos.return_value = None
    assert tareas.tablero().github == "sin_respuesta"


def test_una_peticion_colgada_no_cuelga_la_pantalla(
    github: _GitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(tareas, "PLAZO_S", 0.3)
    normal = github._listar

    def lento(repo: str, workflow: str, **kwargs: Any) -> tuple[int, list[Any]] | None:
        if workflow == "pliegos.yml":
            time.sleep(1.5)
        return normal(repo, workflow, **kwargs)

    github.listar.side_effect = lento
    inicio = time.monotonic()

    tablero = tareas.tablero()

    assert time.monotonic() - inicio < 1.2
    sin_leer = [t.tarea.workflow for t in tablero.tareas if not t.leida]
    assert sin_leer == ["pliegos.yml"]


def test_una_lectura_entera_se_recuerda_y_una_a_medias_se_repite_antes(
    github: _GitHub, monkeypatch: pytest.MonkeyPatch
) -> None:
    reloj = [1000.0]
    monkeypatch.setattr(tareas.time, "monotonic", lambda: reloj[0])
    por_lectura = len(tareas.TAREAS) + 2

    def lecturas_tras(segundos: float) -> int:
        reloj[0] += segundos
        tareas.tablero()
        return github.listar.call_count // por_lectura

    assert [lecturas_tras(0), lecturas_tras(170), lecturas_tras(20)] == [1, 1, 2]
    github.runs["pliegos.yml"] = None
    assert [lecturas_tras(190), lecturas_tras(10), lecturas_tras(15)] == [3, 3, 4]


def test_el_commit_del_mcp_sale_de_su_healthz(monkeypatch: pytest.MonkeyPatch) -> None:
    respuesta = MagicMock()
    respuesta.__enter__.return_value.iter_content.return_value = [
        f'{{"ok": true, "commit": "{_SHA}"}}'.encode()
    ]
    pedir = MagicMock(return_value=respuesta)
    monkeypatch.setattr(tareas, "pinned_https_request", pedir)
    monkeypatch.setattr(tareas, "mcp_public_url", lambda: "https://mcp.example.test")

    assert tareas._commit_del_mcp() == "a1b2c3d"
    assert pedir.call_args.args == ("GET", "https://mcp.example.test/healthz")


# --- Lanzar -----------------------------------------------------------------


def test_lanzar_encola_en_master_sin_entradas_y_olvida_lo_leido(github: _GitHub) -> None:
    tareas.tablero()
    leidas = github.listar.call_count

    assert tareas.lanzar(_POR_WORKFLOW["pliegos.yml"]) == "lanzada"

    github.dispatch.assert_called_once_with("o/r", "pliegos.yml", ref="master", token="t0k3n")
    tareas.tablero()
    assert github.listar.call_count == 2 * leidas


def test_uno_en_marcha_en_la_misma_cola_tambien_lo_impide(github: _GitHub) -> None:
    """Un tercero en el grupo ``scrape`` cancelaría al que espera."""
    github.sin_terminar.side_effect = lambda _r, wf, token: int(wf == "relectura-pscp.yml")

    assert tareas.lanzar(_POR_WORKFLOW["scrape-daily.yml"]) == "en_curso"
    assert tareas.lanzar(_POR_WORKFLOW["pliegos.yml"]) == "lanzada"
    github.dispatch.assert_called_once()


@pytest.mark.parametrize(
    ("cambios", "esperado"),
    [
        ({"activo": False}, "deshabilitada"),
        ({"activo": None}, "sin_respuesta"),
        ({"sin_terminar": None}, "sin_respuesta"),
        ({"sin_terminar": 1}, "en_curso"),
        ({"pedir_token": ""}, "sin_respuesta"),
    ],
)
def test_lo_que_impide_lanzar(github: _GitHub, cambios: dict[str, Any], esperado: str) -> None:
    for nombre, valor in cambios.items():
        getattr(github, nombre).return_value = valor

    assert tareas.lanzar(_POR_WORKFLOW["smoke.yml"]) == esperado
    github.dispatch.assert_not_called()


def test_dos_lanzamientos_seguidos_de_la_misma_cola_comparten_limite(github: _GitHub) -> None:
    """GitHub tarda en listar el primero: sin límite el segundo no lo vería."""
    vistos: set[str] = set()

    def check(clave: str, **_kwargs: Any) -> bool:
        nuevo = clave not in vistos
        vistos.add(clave)
        return nuevo

    github.limite.check.side_effect = check

    resultados = [
        tareas.lanzar(_POR_WORKFLOW[w])
        for w in ("scrape-daily.yml", "reprocesos.yml", "healthcheck.yml")
    ]
    assert resultados == ["lanzada", "hace_un_momento", "lanzada"]


def test_si_github_no_lo_acepta_se_sabe(github: _GitHub) -> None:
    github.dispatch.return_value = False
    assert tareas.lanzar(_POR_WORKFLOW["smoke.yml"]) == "rechazada"


def test_sin_credencial_no_se_lanza(github: _GitHub, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tareas, "credencial_de_actions", lambda: None)
    assert tareas.lanzar(_POR_WORKFLOW["smoke.yml"]) == "sin_conexion"
