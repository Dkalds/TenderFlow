"""Tests de ``scheduler/rescate_turnos.py``: relanzar lo que GitHub no programó.

GitHub descarta ``schedule`` con carga; el rescate lee el último run de cada
workflow y lo encola por ``workflow_dispatch`` si supera su umbral. Lo que se
fija: cuándo relanza y cuándo no, y que el código de salida marca en rojo un
run que no pudo comprobar o relanzar algo.
"""

from __future__ import annotations

import os
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import yaml

from scheduler import rescate_turnos

_RAIZ = Path(__file__).resolve().parents[1]
_WORKFLOWS = _RAIZ / ".github" / "workflows"


def _paso() -> dict[str, Any]:
    """El paso de ``rescate-turnos.yml`` que lanza el módulo, con el ``env`` que hereda."""
    rescate = yaml.safe_load((_WORKFLOWS / "rescate-turnos.yml").read_text(encoding="utf-8"))
    (job,) = rescate["jobs"].values()
    paso: dict[str, Any] = next(
        s for s in job["steps"] if "scheduler.rescate_turnos" in str(s.get("run", ""))
    )
    paso["env"] = rescate.get("env", {}) | job.get("env", {}) | paso.get("env", {})
    return paso


_AHORA = datetime(2026, 12, 6, 12, 0, tzinfo=UTC)


def _rescatar(
    ultimos: dict[str, datetime | None],
    *,
    despacha: bool = True,
    activo: bool | None = True,
) -> tuple[bool, list[str]]:
    """Corre el rescate con 5 h de umbral por workflow; devuelve (ok, workflows relanzados)."""
    with (
        patch.object(rescate_turnos, "workflow_activo", return_value=activo),
        patch.object(
            rescate_turnos, "ultimo_run", side_effect=lambda _r, wf, token, job: ultimos[wf]
        ),
        patch.object(rescate_turnos, "dispatch_workflow", return_value=despacha) as dispatch,
    ):
        ok = rescate_turnos.rescatar(
            dict.fromkeys(ultimos, timedelta(hours=5)),
            repo="Dkalds/TenderFlow",
            ref="master",
            token="t0k3n",
            ahora=lambda: _AHORA,
        )
    return ok, [c.args[1] for c in dispatch.call_args_list]


def test_relanza_el_workflow_que_lleva_mas_del_umbral_sin_correr(capsys) -> None:
    ok, relanzados = _rescatar({"scrape-daily.yml": _AHORA - timedelta(hours=27.5)})

    assert ok is True
    assert relanzados == ["scrape-daily.yml"]
    assert "::warning title=Turno perdido relanzado::scrape-daily.yml" in capsys.readouterr().err


def test_no_relanza_lo_que_corrio_dentro_del_umbral() -> None:
    ok, relanzados = _rescatar({"scrape-daily.yml": _AHORA - timedelta(hours=4, minutes=59)})

    assert (ok, relanzados) == (True, [])


def test_el_umbral_justo_ya_relanza() -> None:
    _ok, relanzados = _rescatar({"scrape-daily.yml": _AHORA - timedelta(hours=5)})

    assert relanzados == ["scrape-daily.yml"]


def test_cada_workflow_se_decide_por_separado() -> None:
    ok, relanzados = _rescatar(
        {
            "scrape-daily.yml": _AHORA - timedelta(hours=1),
            "healthcheck.yml": _AHORA - timedelta(hours=9),
        }
    )

    assert (ok, relanzados) == (True, ["healthcheck.yml"])


def test_sin_poder_leer_el_ultimo_run_no_relanza_y_falla(capsys) -> None:
    """Relanzar a ciegas cada hora encolaría pasadas de más; mejor el run en rojo."""
    ok, relanzados = _rescatar({"scrape-daily.yml": None})

    assert (ok, relanzados) == (False, [])
    assert "::error title=Turno sin comprobar::" in capsys.readouterr().err


def test_no_relanza_un_workflow_deshabilitado() -> None:
    """El cutover al worker apaga ``scrape-daily.yml`` así: relanzarlo pondría dos planos a escribir."""
    ok, relanzados = _rescatar({"scrape-daily.yml": _AHORA - timedelta(hours=30)}, activo=False)

    assert (ok, relanzados) == (True, [])


def test_sin_saber_si_esta_habilitado_no_relanza_y_falla(capsys) -> None:
    ok, relanzados = _rescatar({"scrape-daily.yml": _AHORA - timedelta(hours=30)}, activo=None)

    assert (ok, relanzados) == (False, [])
    assert "::error title=Turno sin comprobar::" in capsys.readouterr().err


def test_solo_rescata_workflows_programados() -> None:
    """Sin ``schedule:`` no hay turno que GitHub pueda perder.

    El paso 7 del cutover al worker quita el de ``scrape-daily.yml``: si siguiera
    en el comando, el rescate lo encolaría cada pocas horas con el worker
    escribiendo (ADR-012).
    """
    rescatados = [argumento.partition("=")[0] for argumento in _paso()["run"].split()[3:]]

    assert rescatados
    for turno in rescatados:
        nombre = turno.partition(":")[0]
        disparadores = yaml.safe_load((_WORKFLOWS / nombre).read_text(encoding="utf-8"))[True]
        assert "schedule" in disparadores, nombre  # `True` es la clave `on:` en PyYAML


def test_cada_entrenamiento_programado_se_rescata_por_su_modelo() -> None:
    """Un cron por modelo en el mismo fichero: todos los que lo tienen están en
    el comando, y el nombre de job con el que se buscan sus runs es el del YAML."""
    entrenar = yaml.safe_load((_WORKFLOWS / "ml-entrenar.yml").read_text(encoding="utf-8"))
    programados = {
        modelo: job["name"]
        for modelo, job in entrenar["jobs"].items()
        if "github.event.schedule" in job["if"]
    }

    assert programados == rescate_turnos._JOB_POR_MODELO
    assert {f"ml-entrenar.yml:{modelo}" for modelo in programados} <= {
        argumento.partition("=")[0] for argumento in _paso()["run"].split()[3:]
    }


def test_relanza_solo_el_modelo_que_perdio_su_turno() -> None:
    """Lo del 2026-12: `predictivos` se lanzó a mano y tapaba a `tecnologias`,
    que comparte fichero y no corría desde noviembre."""
    ultimos = {
        rescate_turnos._JOB_POR_MODELO["predictivos"]: _AHORA - timedelta(days=2),
        rescate_turnos._JOB_POR_MODELO["tecnologias"]: _AHORA - timedelta(days=35),
    }
    with (
        patch.object(rescate_turnos, "workflow_activo", return_value=True),
        patch.object(
            rescate_turnos, "ultimo_run", side_effect=lambda _r, _wf, token, job: ultimos[job]
        ),
        patch.object(rescate_turnos, "dispatch_workflow", return_value=True) as dispatch,
    ):
        assert rescate_turnos.rescatar(
            rescate_turnos._umbrales(
                ["ml-entrenar.yml:predictivos=792", "ml-entrenar.yml:tecnologias=792"]
            ),
            repo="Dkalds/TenderFlow",
            ref="master",
            token="t0k3n",
            ahora=lambda: _AHORA,
        )

    (llamada,) = dispatch.call_args_list
    assert llamada.args == ("Dkalds/TenderFlow", "ml-entrenar.yml")
    assert llamada.kwargs["inputs"] == {"modelo": "tecnologias"}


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


def test_los_reprocesos_nocturnos_se_rescatan_si_pierden_su_turno() -> None:
    umbrales = rescate_turnos._umbrales(_paso()["run"].split()[3:])
    assert umbrales["reprocesos.yml"] == timedelta(hours=26)


def test_un_dispatch_rechazado_deja_el_run_en_rojo() -> None:
    ok, relanzados = _rescatar({"scrape-daily.yml": _AHORA - timedelta(hours=8)}, despacha=False)

    assert (ok, relanzados) == (False, ["scrape-daily.yml"])


def test_main_lee_los_umbrales_y_el_entorno_de_actions(monkeypatch) -> None:
    monkeypatch.setenv("GITHUB_REPOSITORY", "Dkalds/TenderFlow")
    monkeypatch.setenv("GITHUB_REF_NAME", "master")
    monkeypatch.setenv("GITHUB_TOKEN", "t0k3n")
    with patch.object(rescate_turnos, "rescatar", return_value=False) as rescatar:
        assert rescate_turnos.main(["scrape-daily.yml=5", "healthcheck.yml=7.5"]) == 1

    umbrales = rescatar.call_args.args[0]
    assert umbrales == {
        "scrape-daily.yml": timedelta(hours=5),
        "healthcheck.yml": timedelta(hours=7.5),
    }
    assert rescatar.call_args.kwargs == {
        "repo": "Dkalds/TenderFlow",
        "ref": "master",
        "token": "t0k3n",
    }


@pytest.mark.parametrize(
    "argumento", ["scrape-daily.yml", "=5", "scrape-daily.yml=", "ml-entrenar.yml:otro=5"]
)
def test_un_argumento_sin_umbral_aborta(argumento: str) -> None:
    with pytest.raises(SystemExit):
        rescate_turnos.main([argumento])
