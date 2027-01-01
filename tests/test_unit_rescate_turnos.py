"""Tests de ``scheduler/rescate_turnos.py``: relanzar lo que GitHub no programó.

GitHub descarta ``schedule`` con carga; el rescate lee el último run de cada
workflow y lo encola por ``workflow_dispatch`` si supera su umbral. Lo que se
fija: cuándo relanza y cuándo no, y que el código de salida marca en rojo un
run que no pudo comprobar o relanzar algo.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from scheduler import rescate_turnos
from scheduler.reprocesos import WORKFLOWS_DE_INGESTA
from shared import github_actions
from tests.workflows_comun import leer, runs_de_github

_RAIZ = Path(__file__).resolve().parents[1]
_AHORA = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)
_REPO = {"repo": "Dkalds/Outvey", "ref": "master", "token": "t0k3n"}
_SIN_COMPROBAR = "::error title=Turno sin comprobar::"


def _paso() -> dict[str, Any]:
    """El paso de ``rescate-turnos.yml`` que lanza el módulo, con el ``env`` que hereda."""
    rescate = leer("rescate-turnos.yml")
    (job,) = rescate["jobs"].values()
    paso: dict[str, Any] = next(
        s for s in job["steps"] if "scheduler.rescate_turnos" in str(s.get("run", ""))
    )
    paso["env"] = rescate.get("env", {}) | job.get("env", {}) | paso.get("env", {})
    return paso


def _crones(workflow: str) -> list[str]:
    return [entrada["cron"] for entrada in leer(workflow)[True].get("schedule", [])]


def _hace(horas: float) -> datetime:
    return _AHORA - timedelta(hours=horas)


def _rescatar(
    ultimos: dict[str, datetime | None],
    *,
    umbrales: dict[str, timedelta] | None = None,
    despacha: bool = True,
    activo: bool | None = True,
    listado: tuple[int, list[dict[str, Any]]] | None = None,
    creado: datetime | None = None,
) -> tuple[bool, list[Any]]:
    """``(ok, llamadas a dispatch_workflow)``, con 5 h de umbral por workflow.

    ``ultimos`` va por el nombre del job cuando el turno es de un modelo.
    """
    with (
        patch.object(rescate_turnos, "workflow_activo", return_value=activo),
        patch.object(
            rescate_turnos, "ultimo_run", side_effect=lambda _r, wf, token, job: ultimos[job or wf]
        ),
        patch.object(rescate_turnos, "listar_runs", return_value=listado),
        patch.object(rescate_turnos, "workflow_creado", return_value=creado),
        patch.object(rescate_turnos, "record_event"),
        patch.object(rescate_turnos, "dispatch_workflow", return_value=despacha) as dispatch,
    ):
        ok = rescate_turnos.rescatar(
            umbrales or dict.fromkeys(ultimos, timedelta(hours=5)), **_REPO, ahora=lambda: _AHORA
        )
    return ok, dispatch.call_args_list


@pytest.mark.parametrize(
    ("ultimo", "estado", "ok", "relanza", "aviso"),
    [
        pytest.param(
            _hace(27.5),
            {},
            True,
            True,
            "::warning title=Turno perdido relanzado::scrape-daily.yml",
            id="mas_del_umbral",
        ),
        pytest.param(_hace(5), {}, True, True, "", id="umbral_justo"),
        pytest.param(_hace(4.99), {}, True, False, "", id="dentro_del_umbral"),
        # Relanzar a ciegas cada hora encolaría pasadas de más; mejor en rojo.
        pytest.param(None, {}, False, False, _SIN_COMPROBAR, id="sin_leer_el_ultimo_run"),
        # Recién añadido, el mensual espera hasta 33 días su primer cron. GitHub
        # también descarta ese primer turno: el plazo cuenta desde su alta.
        pytest.param(
            None,
            {"listado": (0, []), "creado": _hace(4)},
            True,
            False,
            "",
            id="sin_estrenar_en_plazo",
        ),
        pytest.param(
            None,
            {"listado": (0, []), "creado": _hace(6)},
            True,
            True,
            "",
            id="sin_estrenar_vencido",
        ),
        pytest.param(
            None, {"listado": (0, [])}, False, False, _SIN_COMPROBAR, id="sin_estrenar_y_sin_alta"
        ),
        # El cutover al worker apaga ``scrape-daily.yml`` así: relanzarlo pondría
        # dos planos a escribir.
        pytest.param(_hace(30), {"activo": False}, True, False, "", id="deshabilitado"),
        pytest.param(
            _hace(30), {"activo": None}, False, False, _SIN_COMPROBAR, id="sin_saber_si_activo"
        ),
        pytest.param(_hace(8), {"despacha": False}, False, True, "", id="dispatch_rechazado"),
    ],
)
def test_cuando_relanza_y_cuando_deja_el_run_en_rojo(
    capsys, ultimo: datetime | None, estado: dict[str, Any], ok: bool, relanza: bool, aviso: str
) -> None:
    resultado, llamadas = _rescatar({"scrape-daily.yml": ultimo}, **estado)

    assert resultado is ok
    assert [c.args[1] for c in llamadas] == ["scrape-daily.yml"] * relanza
    assert aviso in capsys.readouterr().err


@pytest.mark.parametrize(("alta_hace", "relanza"), [(4, False), (6, True)])
def test_un_run_de_un_pr_no_estrena_el_workflow(alta_hace: int, relanza: bool) -> None:
    """Sin ninguno propio, el plazo cuenta desde el alta, haya corrido un PR o no."""
    ajeno = {"id": 1, "event": "pull_request", "created_at": _hace(1).isoformat()}

    def leer_de_github(ruta: str, _token: str) -> bytes:
        if "/runs?" in ruta:
            return json.dumps(runs_de_github(ruta, [ajeno])).encode()
        ficha = {"state": "active", "created_at": _hace(alta_hace).isoformat()}
        return json.dumps(ficha).encode()

    with (
        patch.object(github_actions, "_leer", leer_de_github),
        patch.object(rescate_turnos, "record_event"),
        patch.object(rescate_turnos, "dispatch_workflow", return_value=True) as dispatch,
    ):
        assert rescate_turnos.rescatar(
            {"scrape-daily.yml": timedelta(hours=5)}, **_REPO, ahora=lambda: _AHORA
        )
    assert dispatch.called is relanza


def test_cada_workflow_se_decide_por_separado() -> None:
    ok, llamadas = _rescatar({"scrape-daily.yml": _hace(1), "healthcheck.yml": _hace(9)})

    assert (ok, [c.args[1] for c in llamadas]) == (True, ["healthcheck.yml"])


@pytest.mark.parametrize(
    ("modelos_hace", "en_marcha", "relanzados"),
    [
        # Faltan los dos: los pliegos quedan para la ronda siguiente.
        (30, 0, ["modelos-ia.yml"]),
        (1, 1, []),
        (1, 0, ["pliegos.yml"]),
        # Sin poder saberlo, mejor los pliegos del día que esperar.
        (1, None, ["pliegos.yml"]),
    ],
)
def test_los_pliegos_esperan_al_examen_de_modelos(
    modelos_hace: float, en_marcha: int | None, relanzados: list[str]
) -> None:
    orden = [t.workflow for t in rescate_turnos.TURNOS]
    assert orden.index("modelos-ia.yml") < orden.index("pliegos.yml")
    with patch.object(rescate_turnos, "runs_sin_terminar", return_value=en_marcha):
        ok, llamadas = _rescatar({"modelos-ia.yml": _hace(modelos_hace), "pliegos.yml": _hace(30)})
    assert (ok, [c.args[1] for c in llamadas]) == (True, relanzados)


# El turno de `reprocesos.yml`, que cede a la ingesta.

_REPROCESOS = next(t for t in rescate_turnos.TURNOS if t.workflow == "reprocesos.yml")
_CEDIDO = {"puerta": "success", "reprocesos": "skipped"}
_HECHO = {"puerta": "success", "reprocesos": "success"}
_ROTO = {"puerta": "success", "reprocesos": "failure"}
_APAGADO = {"puerta": "skipped", "reprocesos": "skipped"}


def _noche(
    hora: str,
    runs: list[tuple[str, str | None, dict[str, str]]],
    *,
    en_marcha: tuple[str, ...] = (),
) -> list[str]:
    """Lo que encola una ronda del vigía el 2026-12-06 a las ``hora``, solo con este turno.

    Cada run es ``(hora de creación, conclusión, conclusión de cada job)``.
    """
    ahora = datetime.fromisoformat(f"2026-12-06T{hora}:00+00:00")
    listado = [
        {"id": i, "created_at": f"2026-12-06T{creado}:00+00:00", "conclusion": conclusion}
        for i, (creado, conclusion, _) in enumerate(runs)
    ]
    with (
        patch.object(rescate_turnos, "workflow_activo", return_value=True),
        patch.object(
            rescate_turnos,
            "ultimo_run",
            side_effect=lambda _r, _wf, token, job: max(
                (
                    datetime.fromisoformat(str(r["created_at"]))
                    for r, (_, _, jobs) in zip(listado, runs, strict=True)
                    if not job or jobs.get(job) != "skipped"
                ),
                default=ahora - timedelta(hours=20),
            ),
        ),
        patch.object(rescate_turnos, "listar_runs", return_value=(len(listado), listado)),
        patch.object(
            rescate_turnos,
            "job_acabo_bien",
            side_effect=lambda _r, i, job, token: runs[i][2].get(job) == "success",
        ),
        patch.object(
            rescate_turnos,
            "runs_sin_terminar",
            side_effect=lambda _r, wf, token: int(wf in en_marcha),
        ),
        patch.object(rescate_turnos, "record_event"),
        patch.object(rescate_turnos, "dispatch_workflow", return_value=True) as dispatch,
    ):
        umbral = rescate_turnos.umbrales_del_vigia(ahora)["reprocesos.yml"]
        assert rescate_turnos.rescatar({"reprocesos.yml": umbral}, **_REPO, ahora=lambda: ahora)
    return [c.args[1] for c in dispatch.call_args_list]


@pytest.mark.parametrize(
    ("hora", "runs", "en_marcha", "relanza"),
    [
        pytest.param("02:11", [], (), False, id="aun_en_la_gracia"),
        pytest.param("02:12", [], (), True, id="a_su_hora"),
        # Una ronda cada 12 min y algo: la primera tras la gracia cae hasta aquí.
        pytest.param("02:26", [], (), True, id="a_su_hora_en_la_ronda_mas_tardia"),
        pytest.param("02:24", [("02:13", None, {})], (), False, id="en_marcha"),
        pytest.param("05:10", [("02:13", "success", _HECHO)], (), False, id="hecho"),
        # Un fallo no se relanza: repetirlo cada ronda solo multiplicaría los avisos.
        pytest.param("05:10", [("02:13", "failure", _ROTO)], (), False, id="fallido"),
        pytest.param("02:25", [("02:13", "success", _CEDIDO)], (), True, id="cedido"),
        pytest.param(
            "05:10",
            [("04:55", "success", _CEDIDO), ("02:13", "success", _HECHO)],
            (),
            False,
            id="hecho_aunque_otro_cediera",
        ),
        # Con REPROCESOS_ENABLED=false la puerta ni corre: no es una cesión.
        pytest.param("05:10", [("02:13", "skipped", _APAGADO)], (), False, id="apagado"),
        # En bucle no: mientras dure aquello a lo que cedió, espera.
        *(
            pytest.param(
                "02:25", [("02:13", "success", _CEDIDO)], (wf,), False, id=f"espera_a_{wf}"
            )
            for wf in _REPROCESOS.despues_de
        ),
        # Lo que empezara aquí pillaría en medio a la pasada de las 04:23.
        pytest.param("02:40", [], (), False, id="no_cabe_antes_de_la_ingesta"),
        # Su hora pasó, pero el vigía aún no la ha encolado: cedería nada más empezar.
        pytest.param("04:30", [], (), False, id="la_ingesta_esta_al_caer"),
        pytest.param("04:45", [], ("scrape-daily.yml",), False, id="la_ingesta_corre"),
        pytest.param("05:10", [], (), True, id="tras_la_ingesta"),
    ],
)
def test_los_reprocesos_corren_una_vez_y_donde_no_estorban_a_la_ingesta(
    hora: str,
    runs: list[tuple[str, str | None, dict[str, str]]],
    en_marcha: tuple[str, ...],
    relanza: bool,
) -> None:
    assert _noche(hora, runs, en_marcha=en_marcha) == ["reprocesos.yml"] * relanza


@pytest.mark.parametrize(
    ("reprocesos", "fallan", "relanza"),
    [
        ("skipped", set(), True),
        ("success", {1}, False),
        # Cedió, pero sin poder confirmarlo queda para la ronda siguiente.
        ("skipped", {3}, False),
    ],
)
def test_una_lectura_fallida_no_relanza_un_turno_hecho(
    reprocesos: str, fallan: set[int], relanza: bool
) -> None:
    """``fallan``: qué lecturas de los jobs del run de las 02:13 no contesta GitHub."""
    ahora = datetime(2026, 12, 6, 5, 10, tzinfo=UTC)
    hecho = {
        "id": 1,
        "event": "workflow_dispatch",
        "status": "completed",
        "conclusion": "success",
        "created_at": "2026-12-06T02:13:00Z",
    }
    de_ayer = hecho | {"id": 2, "created_at": "2026-12-05T02:13:00Z"}
    lecturas = 0

    def leer_de_github(ruta: str, _token: str) -> bytes:
        nonlocal lecturas
        if ruta.endswith("/jobs"):
            jobs = {"puerta": "success", "reprocesos": "success"}
            if "/runs/1/" in ruta:
                lecturas += 1
                if lecturas in fallan:
                    raise TimeoutError
                jobs["reprocesos"] = reprocesos
            return json.dumps(
                {"jobs": [{"name": n, "conclusion": c} for n, c in jobs.items()]}
            ).encode()
        if "/runs?" in ruta:
            propios = [hecho, de_ayer] if "/reprocesos.yml/" in ruta else []
            return json.dumps(runs_de_github(ruta, propios)).encode()
        return json.dumps({"state": "active"}).encode()

    with (
        patch.object(github_actions, "_leer", leer_de_github),
        patch.object(rescate_turnos, "record_event"),
        patch.object(rescate_turnos, "dispatch_workflow", return_value=True) as dispatch,
    ):
        umbral = rescate_turnos.umbrales_del_vigia(ahora)["reprocesos.yml"]
        rescate_turnos.rescatar({"reprocesos.yml": umbral}, **_REPO, ahora=lambda: ahora)
    assert dispatch.called is relanza


@pytest.mark.parametrize("workflow", ["reprocesos.yml", "relectura-pscp.yml"])
def test_el_turno_que_cede_espera_a_todo_lo_que_le_haria_ceder(workflow: str) -> None:
    """Uno que falte sería un relanzamiento por ronda mientras durase."""
    (turno,) = (t for t in rescate_turnos.TURNOS if t.workflow == workflow)
    assert set(turno.despues_de) == {*WORKFLOWS_DE_INGESTA, "reprocesos.yml"} - {workflow}
    jobs = leer(workflow)["jobs"]
    # La API los llama por su `name:` o, sin él, por su clave.
    for clave in (turno.puerta, turno.job):
        assert "name" not in jobs[clave]


@pytest.mark.parametrize(
    ("hora", "en_marcha", "relanzados"),
    [
        # Sábado 5: aún es el turno de la semana pasada, que sí corrió.
        ("05T22:11", (), []),
        ("05T22:12", (), ["relectura-pscp.yml"]),
        ("05T22:25", ("scrape-daily.yml",), []),
        # La pasada de las 00:23 está al caer o aún no se ha encolado.
        ("06T00:10", (), []),
        ("06T00:40", (), []),
        # Los reprocesos de las 01:52 esperan a que acabe, y a la pasada que la esperaba.
        ("06T02:12", ("relectura-pscp.yml",), []),
        ("06T02:30", ("scrape-daily.yml",), []),
        # Si faltan los dos, primero el semanal.
        ("06T05:10", (), ["relectura-pscp.yml"]),
        # El turno dura la semana entera: el lunes, si no corrió, sigue pendiente.
        ("07T05:10", (), ["relectura-pscp.yml"]),
    ],
)
def test_la_relectura_de_pscp_corre_el_sabado_a_su_hora(
    hora: str, en_marcha: tuple[str, ...], relanzados: list[str]
) -> None:
    """Sin ningún run desde las 21:00 del sábado, ni suyo ni de los reprocesos."""
    ahora = datetime.fromisoformat(f"2026-12-{hora}:00+00:00")
    umbrales = rescate_turnos.umbrales_del_vigia(ahora)
    with (
        patch.object(rescate_turnos, "workflow_activo", return_value=True),
        patch.object(
            rescate_turnos, "ultimo_run", return_value=datetime(2026, 12, 5, 21, 0, tzinfo=UTC)
        ),
        patch.object(rescate_turnos, "listar_runs", return_value=(0, [])),
        patch.object(
            rescate_turnos,
            "runs_sin_terminar",
            side_effect=lambda _r, wf, token: int(wf in en_marcha),
        ),
        patch.object(rescate_turnos, "record_event"),
        patch.object(rescate_turnos, "dispatch_workflow", return_value=True) as dispatch,
    ):
        assert rescate_turnos.rescatar(
            {
                t.clave: umbrales[t.clave]
                for t in rescate_turnos.TURNOS
                # El que esté en marcha ya tiene su run.
                if t.puerta and t.workflow not in en_marcha
            },
            **_REPO,
            ahora=lambda: ahora,
        )
    assert [c.args[1] for c in dispatch.call_args_list] == relanzados


def test_un_turno_cedido_de_los_reprocesos_no_pisa_el_semanal_de_pscp() -> None:
    """Entre las pasadas de las 20:23 y las 00:23 cabría, y a las 21:52 seguiría en marcha."""
    sabado = datetime(2026, 12, 5, 20, 50, tzinfo=UTC)
    assert not rescate_turnos._cabe(_REPROCESOS, sabado)
    assert rescate_turnos._cabe(_REPROCESOS, sabado - timedelta(days=1))


@pytest.mark.parametrize(
    ("conclusion", "jobs", "cubierto"),
    [(None, {}, True), ("success", _HECHO, True), ("success", _CEDIDO, False)],
)
def test_un_turno_cedido_no_lo_cubre(
    conclusion: str | None, jobs: dict[str, str], cubierto: bool
) -> None:
    """El ``schedule`` que llega tarde lo hace si el que encoló el vigía cedió."""
    runs = [_run(2, "08:52"), _run(1, "02:13", conclusion)]
    with (
        patch.object(rescate_turnos, "listar_runs", return_value=(2, runs)),
        patch.object(
            rescate_turnos,
            "job_acabo_bien",
            side_effect=lambda _r, _i, job, token: jobs.get(job) == "success",
        ),
    ):
        assert (
            rescate_turnos.turno_cubierto(
                "reprocesos.yml", run_id=2, repo="Dkalds/Outvey", token="t"
            )
            is cubierto
        )


def test_relanza_solo_el_modelo_que_perdio_su_turno() -> None:
    """Lo del 2026-12: `predictivos` se lanzó a mano y tapaba a `tecnologias`,
    que comparte fichero y no corría desde noviembre."""
    ok, (llamada,) = _rescatar(
        {
            rescate_turnos._JOB_POR_MODELO["predictivos"]: _hace(2 * 24),
            rescate_turnos._JOB_POR_MODELO["tecnologias"]: _hace(35 * 24),
        },
        umbrales=rescate_turnos._umbrales(
            ["ml-entrenar.yml:predictivos=792", "ml-entrenar.yml:tecnologias=792"]
        ),
    )

    assert ok
    assert llamada.args == ("Dkalds/Outvey", "ml-entrenar.yml")
    assert llamada.kwargs["inputs"] == {"modelo": "tecnologias"}


def test_solo_rescata_workflows_programados() -> None:
    """Sin ``schedule:`` no hay turno que GitHub pueda perder.

    El paso 7 del cutover al worker quita el de ``scrape-daily.yml``: si siguiera
    en la lista, el rescate lo encolaría con el worker escribiendo (ADR-012).
    """
    assert _paso()["run"].split() == ["python", "-m", "scheduler.rescate_turnos"]
    assert rescate_turnos.TURNOS
    for turno in rescate_turnos.TURNOS:
        assert _crones(turno.workflow), turno.clave


def test_los_turnos_del_vigia_son_los_cron_del_yaml() -> None:
    """El vigía calcula la hora de cada turno: si el cron se mueve, su lista también."""
    for turno in rescate_turnos.TURNOS:
        crones = _crones(turno.workflow)
        if turno.cada_horas == 24:
            assert crones == [f"{turno.minuto} {turno.hora} * * *"], turno.clave
        elif turno.cada_horas == 7 * 24:
            # En cron el domingo es el 0; en Python, el lunes.
            dia = (turno.dia + 1) % 7
            assert crones == [f"{turno.minuto} {turno.hora} * * {dia}"], turno.clave
        elif turno.cada_horas:
            assert crones == [f"{turno.minuto} */{turno.cada_horas} * * *"], turno.clave
        else:
            assert all(cron.split()[2] != "*" for cron in crones), f"{turno.clave} no es mensual"


def test_cada_entrenamiento_programado_se_rescata_por_su_modelo() -> None:
    """Un cron por modelo en el mismo fichero: todos los que lo tienen están en
    la lista, y el nombre de job con el que se buscan sus runs es el del YAML."""
    programados = {
        modelo: job["name"]
        for modelo, job in leer("ml-entrenar.yml")["jobs"].items()
        if "github.event.schedule" in job["if"]
    }

    assert programados == rescate_turnos._JOB_POR_MODELO
    assert {f"ml-entrenar.yml:{modelo}" for modelo in programados} <= {
        turno.clave for turno in rescate_turnos.TURNOS
    }


def test_el_paso_del_workflow_arranca_con_solo_el_entorno_que_declara(tmp_path: Path) -> None:
    """Del 2026-12-10 al 12-14 cada run del rescate murió al importar.

    El paso no declaraba ``APP_PROFILE``, y ``config.settings`` cae entonces en
    ``ENV=prod`` con ``APP_PROFILE=api``, que exige ``SIGNING_KEY``. La suite corre
    con entorno de desarrollo y no lo vio: aquí el módulo se importa con lo que
    declara el paso y nada más (sin ``.env``: ``cwd`` vacío).
    """
    entorno = {
        clave: "x" if "${{" in str(valor) else str(valor) for clave, valor in _paso()["env"].items()
    }
    entorno |= {k: os.environ[k] for k in ("PATH", "SYSTEMROOT") if k in os.environ}
    entorno["PYTHONPATH"] = str(_RAIZ)

    resultado = subprocess.run(
        [sys.executable, "-c", "import scheduler.rescate_turnos"],
        cwd=tmp_path,
        env=entorno,
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )

    assert resultado.returncode == 0, resultado.stderr[-2000:]


def _main(monkeypatch: pytest.MonkeyPatch, argumentos: list[str], *, ok: bool) -> tuple[int, Any]:
    """``(código de salida, la llamada a rescatar)`` con el entorno de Actions."""
    monkeypatch.setenv("GITHUB_REPOSITORY", _REPO["repo"])
    monkeypatch.setenv("GITHUB_REF_NAME", _REPO["ref"])
    monkeypatch.setenv("GITHUB_TOKEN", _REPO["token"])
    with patch.object(rescate_turnos, "rescatar", return_value=ok) as rescatar:
        return rescate_turnos.main(argumentos), rescatar.call_args


def test_main_lee_los_umbrales_y_el_entorno_de_actions(monkeypatch) -> None:
    codigo, llamada = _main(monkeypatch, ["scrape-daily.yml=5", "healthcheck.yml=7.5"], ok=False)

    assert codigo == 1
    assert llamada.args[0] == {
        "scrape-daily.yml": timedelta(hours=5),
        "healthcheck.yml": timedelta(hours=7.5),
    }
    assert llamada.kwargs == _REPO


def test_sin_argumentos_rescata_toda_la_lista(monkeypatch) -> None:
    codigo, llamada = _main(monkeypatch, [], ok=True)

    assert codigo == 0
    umbrales = llamada.args[0]
    assert umbrales["scrape-daily.yml"] == timedelta(hours=6)
    assert umbrales["reprocesos.yml"] == timedelta(hours=26)
    assert umbrales["ml-entrenar.yml:predictivos"] == timedelta(hours=792)


@pytest.mark.parametrize(
    "argumento", ["scrape-daily.yml", "=5", "scrape-daily.yml=", "ml-entrenar.yml:otro=5"]
)
def test_un_argumento_sin_umbral_aborta(argumento: str) -> None:
    with pytest.raises(SystemExit):
        rescate_turnos.main([argumento])


# ¿Ya está cubierto el turno de este run?


def _run(run_id: int, hora: str, conclusion: str | None = None) -> dict[str, Any]:
    return {"id": run_id, "created_at": f"2026-12-06T{hora}:00Z", "conclusion": conclusion}


_TARDIO = _run(2, "10:05")


@pytest.mark.parametrize(
    ("runs", "cubierto"),
    [
        # El de las 08:23 llega a las 10:05, cuando el vigía ya lo encoló.
        pytest.param([_TARDIO, _run(1, "08:47")], True, id="lo_encolo_el_vigia"),
        pytest.param(
            [_run(2, "08:26"), _run(1, "08:20", "success")], False, id="del_turno_anterior"
        ),
        # Falló el que encoló el vigía: el ``schedule`` que llega tarde es el reintento.
        *(
            pytest.param([_TARDIO, _run(1, "08:47", conclusion)], False, id=conclusion)
            for conclusion in ("cancelled", "failure", "timed_out", "startup_failure")
        ),
        pytest.param(
            [_TARDIO, _run(3, "09:20", "success"), _run(1, "08:47", "failure")],
            True,
            id="uno_bueno_aunque_otro_fallara",
        ),
        pytest.param([_run(3, "08:50"), _run(2, "08:30")], False, id="posterior"),
        # Sin poder saberlo, la pasada corre.
        pytest.param(None, False, id="sin_leer_los_runs"),
        pytest.param([_run(1, "08:47")], False, id="el_propio_aun_no_sale"),
    ],
)
def test_que_runs_cubren_el_turno(runs: list[dict[str, Any]] | None, cubierto: bool) -> None:
    listado = None if runs is None else (len(runs), runs)
    with patch.object(rescate_turnos, "listar_runs", return_value=listado):
        assert (
            rescate_turnos.turno_cubierto(
                "scrape-daily.yml", run_id=2, repo="Dkalds/Outvey", token="t0k3n"
            )
            is cubierto
        )


@pytest.mark.parametrize(
    ("workflow", "job_en_verde", "cubierto"),
    [
        # La auditoría de dependencias lo puso en rojo; los pliegos se leyeron.
        ("pliegos.yml", True, True),
        ("pliegos.yml", False, False),
        # Sin job aparte, un run en rojo es un turno sin hacer.
        ("modelos-ia.yml", True, False),
    ],
)
def test_un_run_en_rojo_cubre_el_turno_si_su_trabajo_salio(
    workflow: str, job_en_verde: bool, cubierto: bool
) -> None:
    runs = [_run(2, "17:29"), _run(1, "09:58", "failure")]
    with (
        patch.object(rescate_turnos, "listar_runs", return_value=(2, runs)),
        patch.object(rescate_turnos, "job_acabo_bien", return_value=job_en_verde),
    ):
        assert (
            rescate_turnos.turno_cubierto(workflow, run_id=2, repo="Dkalds/Outvey", token="t")
            is cubierto
        )


@pytest.mark.parametrize(
    ("workflow", "trabajo"),
    [
        ("scrape-daily.yml", "scrape"),
        ("pliegos.yml", "pliegos"),
        ("modelos-ia.yml", "probar"),
        # Detrás de la puerta va el que trabaja, que no corre si ella no corre.
        ("reprocesos.yml", "puerta"),
        ("relectura-pscp.yml", "puerta"),
    ],
)
def test_un_turno_tardio_pregunta_antes_de_repetir_la_pasada(workflow: str, trabajo: str) -> None:
    jobs = leer(workflow)["jobs"]
    assert jobs["turno"]["if"] == "github.event_name == 'schedule'"
    assert jobs["turno"]["steps"][-1]["run"].endswith(f"--cubierto {workflow}")
    assert jobs["turno"]["permissions"] == {"contents": "read", "actions": "read"}
    assert jobs[trabajo]["needs"] == "turno"
    # Sin `!cancelled()`, lanzado a mano (con `turno` omitido) no correría.
    assert "!cancelled()" in jobs[trabajo]["if"]
    assert "needs.turno.outputs.cubierto != 'true'" in jobs[trabajo]["if"]
    (turno,) = (t for t in rescate_turnos.TURNOS if t.workflow == workflow)
    # La API llama a cada job por su `name:` o, sin él, por su clave.
    assert (turno.puerta or turno.job) in ("", jobs[trabajo].get("name", trabajo))


def test_lo_relanzado_hace_lo_mismo_que_lo_programado() -> None:
    """El vigía lanza sin entradas: un valor por defecto en el YAML pisaría el del código."""
    for turno in rescate_turnos.TURNOS:
        entradas = (leer(turno.workflow)[True]["workflow_dispatch"] or {}).get("inputs") or {}
        for nombre, entrada in entradas.items():
            if not turno.modelo:
                assert not entrada.get("default"), f"{turno.clave}: {nombre}"


def test_la_cli_deja_la_respuesta_en_github_output(tmp_path: Path, monkeypatch) -> None:
    """``scrape-daily.yml`` decide con ``needs.turno.outputs.cubierto``."""
    salida = tmp_path / "salida"
    monkeypatch.setenv("GITHUB_OUTPUT", str(salida))
    monkeypatch.setenv("GITHUB_RUN_ID", "2")
    with patch.object(rescate_turnos, "listar_runs", return_value=(2, [_TARDIO, _run(1, "08:47")])):
        assert rescate_turnos.main(["--cubierto", "scrape-daily.yml"]) == 0
    assert salida.read_text(encoding="utf-8") == "cubierto=true\n"
