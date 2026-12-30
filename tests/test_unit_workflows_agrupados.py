"""Los workflows agrupados encienden un solo job por opción, y cada opción tiene el suyo.

``operaciones-datos.yml`` y ``ml-entrenar.yml`` juntan cada uno varios workflows
de antes y eligen el job con un ``if:`` por entrada (``operacion``, ``modelo``) o
por el ``cron`` que disparó. Ese ``if:`` repite literales de ``on:``: una opción
nueva sin job, un job sin opción o un ``cron`` cambiado en un solo sitio dejan
una operación que no corre nunca, en verde.

Y los ``cron`` de ML se fijan contra la ventana del carril de ingesta: se
comprueba con el ``timeout-minutes`` real de ``scrape-daily.yml``, no con el
que recuerde un comentario.
"""

from __future__ import annotations

import re
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from config.settings import Settings

_WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"


def _doc(nombre: str) -> dict[Any, Any]:
    doc = yaml.safe_load((_WORKFLOWS / nombre).read_text(encoding="utf-8"))
    assert isinstance(doc, dict)
    return doc


def _disparadores(doc: dict[Any, Any]) -> dict[str, Any]:
    """El bloque ``on:``. PyYAML lee esa clave como el booleano ``True``."""
    disparadores = doc.get("on", doc.get(True))
    assert isinstance(disparadores, dict)
    return disparadores


@pytest.mark.parametrize(
    ("nombre", "entrada"),
    [("operaciones-datos.yml", "operacion"), ("ml-entrenar.yml", "modelo")],
)
def test_cada_opcion_enciende_exactamente_un_job(nombre: str, entrada: str) -> None:
    doc = _doc(nombre)
    opciones = _disparadores(doc)["workflow_dispatch"]["inputs"][entrada]["options"]
    condiciones = {job_id: str(job.get("if", "")) for job_id, job in doc["jobs"].items()}

    for opcion in opciones:
        jobs = [
            job_id for job_id, c in condiciones.items() if f"inputs.{entrada} == '{opcion}'" in c
        ]
        assert len(jobs) == 1, f"{opcion}: {jobs}"
    # Y ningún job queda fuera: todos dependen de una opción.
    assert all(f"inputs.{entrada} == '" in c for c in condiciones.values())


def test_cada_cron_de_ml_entrenar_enciende_exactamente_un_job() -> None:
    doc = _doc("ml-entrenar.yml")
    crons = [entrada["cron"] for entrada in _disparadores(doc)["schedule"]]

    for cron in crons:
        jobs = [
            job_id
            for job_id, job in doc["jobs"].items()
            if f"github.event.schedule == '{cron}'" in str(job.get("if", ""))
        ]
        assert len(jobs) == 1, f"{cron}: {jobs}"
    # El job SAP no se programa: lo lanzan una persona o el active learning.
    assert "github.event.schedule" not in str(doc["jobs"]["sap"]["if"])
    # El grupo de concurrencia también elige el modelo por el literal del cron.
    assert f"github.event.schedule == '{crons[0]}'" in doc["concurrency"]["group"]


def _minutos_del_dia(cron: str) -> list[int]:
    """Minutos del día UTC en que arranca un cron ``M H …`` con ``H`` fija o ``*/N``."""
    minuto, hora = cron.split()[:2]
    horas = range(0, 24, int(hora[2:])) if hora.startswith("*/") else [int(hora)]
    return [h * 60 + int(minuto) for h in horas]


def test_los_cron_de_ml_no_caen_dentro_de_una_pasada_de_scrape() -> None:
    """Cada cron de ML, con el techo de su job, cabe en un hueco entre pasadas de ingesta.

    El hueco se calcula con el ``timeout-minutes`` real de ``scrape-daily``: los
    comentarios que fijaban estos horarios contaban 120 min cuando ya eran 155,
    y el cron de las 06:47 caía dentro de la pasada de las 04:23.
    """
    scrape = _doc("scrape-daily.yml")
    duracion_scrape = scrape["jobs"]["scrape"]["timeout-minutes"]
    pasadas = [m for e in _disparadores(scrape)["schedule"] for m in _minutos_del_dia(e["cron"])]

    programados: list[tuple[str, str, int]] = []
    for nombre in ("ml-scoring.yml", "ml-entrenar.yml"):
        doc = _doc(nombre)
        # Si algún job elige por el cron, solo corre el suyo; si no, corren todos.
        por_cron = any(
            "github.event.schedule" in str(j.get("if", "")) for j in doc["jobs"].values()
        )
        for entrada in _disparadores(doc)["schedule"]:
            cron = entrada["cron"]
            jobs = [
                job
                for job in doc["jobs"].values()
                if not por_cron or f"github.event.schedule == '{cron}'" in str(job.get("if", ""))
            ]
            programados += [(nombre, cron, job["timeout-minutes"]) for job in jobs]
    assert programados

    for nombre, cron, duracion in programados:
        for inicio in _minutos_del_dia(cron):
            for pasada in pasadas:
                # Dos intervalos en un día circular: uno arranca dentro del otro.
                solapa = (inicio - pasada) % 1440 < duracion_scrape or (
                    pasada - inicio
                ) % 1440 < duracion
                assert not solapa, (
                    f"{nombre} '{cron}' pisa la pasada de las {pasada // 60}:{pasada % 60:02d}"
                )


def _glob_de_github(patron: str) -> re.Pattern[str]:
    """El patrón de ``on.workflow_run.workflows`` como lo lee GitHub.

    Es un glob, no un literal: ``*``, ``**``, ``?``, ``+`` y ``[...]`` son
    especiales y ``\\`` escapa el carácter siguiente (cheat sheet de «Workflow
    syntax for GitHub Actions»). ``?`` y ``+`` cuantifican el carácter anterior.
    """
    partes: list[str] = []
    i = 0
    while i < len(patron):
        c = patron[i]
        if c == "\\" and i + 1 < len(patron):
            partes.append(re.escape(patron[i + 1]))
            i += 2
            continue
        if patron.startswith("**", i):
            partes.append(".*")
            i += 2
            continue
        if c == "*":
            partes.append("[^/]*")
        elif c in "?+":
            partes.append(c)
        elif c == "[":
            fin = patron.index("]", i)
            partes.append(patron[i : fin + 1])
            i = fin + 1
            continue
        else:
            partes.append(re.escape(c))
        i += 1
    return re.compile("".join(partes))


@pytest.mark.parametrize(
    ("patron", "nombre", "casa"),
    [
        ("Build C\\+\\+", "Build C++", True),  # el ejemplo de la documentación de GitHub
        ("feed \\+ conectores", "feed + conectores", True),
        ("feed + conectores", "feed + conectores", False),  # `+` repite el espacio
        ("feed + conectores", "feed  conectores", True),
        ("Build*", "Build C++", True),
    ],
)
def test_glob_de_github_casa_como_la_documentacion(patron: str, nombre: str, casa: bool) -> None:
    assert bool(_glob_de_github(patron).fullmatch(nombre)) is casa


def test_cada_workflow_run_escucha_un_workflow_que_existe() -> None:
    """Un patrón que no casa con ningún ``name:`` no dispara nunca, y en silencio.

    Le pasó a ``ml-scoring.yml`` del 2026-09-25 al 2026-12-01: el ``+`` de
    «ATOM live feed + conectores» sin escapar, y el scoring solo corrió por cron.
    """
    nombres = {str(_doc(f.name)["name"]) for f in _WORKFLOWS.glob("*.yml")}
    escuchas = 0
    for f in sorted(_WORKFLOWS.glob("*.yml")):
        workflow_run = _disparadores(_doc(f.name)).get("workflow_run")
        if not workflow_run:
            continue
        for patron in workflow_run["workflows"]:
            escuchas += 1
            casan = [n for n in nombres if _glob_de_github(patron).fullmatch(n)]
            assert casan, f"{f.name}: {patron!r} no casa con ningún workflow"
    assert escuchas, "ningún workflow usa workflow_run: sobra este test"


def test_los_overrides_se_exportan_solo_si_estan_definidos() -> None:
    """Una variable vacía exportada pisaría el default del código con un vacío."""
    pasos = [
        (f.name, paso)
        for f in sorted(_WORKFLOWS.glob("*.yml"))
        for job in _doc(f.name)["jobs"].values()
        for paso in job.get("steps", [])
        if str(paso.get("name", "")).startswith("Exportar overrides")
    ]
    assert pasos
    ajustes = set(Settings.model_fields)
    for nombre, paso in pasos:
        entradas = sorted(paso["env"])
        for entrada in entradas:
            assert entrada.removeprefix("IN_") in ajustes, f"{nombre}: {entrada} no es un ajuste"
        # Todas definidas y, por turnos, una vacía, como llega una `vars.X` sin crear.
        for vacia in (None, *entradas):
            valores = {entrada: "" if entrada == vacia else "a b" for entrada in entradas}
            salida = subprocess.run(
                ["bash", "-c", paso["run"]],
                env={"GITHUB_ENV": "/dev/stdout", **valores},
                capture_output=True,
                text=True,
                check=True,
            )
            assert sorted(salida.stdout.splitlines()) == sorted(
                f"{entrada.removeprefix('IN_')}=a b" for entrada in entradas if entrada != vacia
            ), f"{nombre}: con {vacia} vacía"


def test_semgrep_mira_lo_mismo_en_el_pr_que_el_lunes() -> None:
    def motor_y_reglas(nombre: str) -> tuple[str, set[str]]:
        job = _doc(nombre)["jobs"]["semgrep"]
        ordenes = " ".join(paso.get("run", "") for paso in job["steps"])
        return job["container"]["image"], set(re.findall(r"--config=\S+", ordenes))

    assert motor_y_reglas("ci.yml") == motor_y_reglas("security.yml")
