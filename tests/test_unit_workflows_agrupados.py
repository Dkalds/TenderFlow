"""Los workflows agrupados encienden un solo job por opción, y cada opción tiene el suyo.

``operaciones-datos.yml`` y ``ml-entrenar.yml`` eligen el job con un ``if:`` por
entrada o por el ``cron`` que disparó, que repite literales de ``on:``: si dejan
de casar, una operación no corre nunca, en verde.
"""

from __future__ import annotations

import os
import re
import subprocess
from itertools import chain
from pathlib import Path
from typing import Any

import pytest

from config.settings import Settings
from tests.workflows_comun import leer, pasos, todos


def _literales_por_job(doc: dict[Any, Any], expresion: str) -> dict[str, list[str]]:
    """Los valores con los que el ``if:`` de cada job compara ``expresion``."""
    patron = re.compile(rf"{re.escape(expresion)} == '([^']+)'")
    return {job_id: patron.findall(str(job.get("if", ""))) for job_id, job in doc["jobs"].items()}


@pytest.mark.parametrize(
    ("nombre", "entrada"),
    [("operaciones-datos.yml", "operacion"), ("ml-entrenar.yml", "modelo")],
)
def test_cada_opcion_enciende_exactamente_un_job(nombre: str, entrada: str) -> None:
    doc = leer(nombre)
    por_job = _literales_por_job(doc, f"inputs.{entrada}")
    assert all(por_job.values()), "hay un job que no depende de ninguna opción"
    opciones = doc[True]["workflow_dispatch"]["inputs"][entrada]["options"]
    assert sorted(chain(*por_job.values())) == sorted(opciones)


def test_cada_cron_de_ml_entrenar_enciende_exactamente_un_job() -> None:
    doc = leer("ml-entrenar.yml")
    crons = [entrada["cron"] for entrada in doc[True]["schedule"]]
    por_job = _literales_por_job(doc, "github.event.schedule")
    assert sorted(chain(*por_job.values())) == sorted(crons)
    # El grupo de concurrencia también elige el modelo por el literal del cron.
    assert f"github.event.schedule == '{crons[0]}'" in doc["concurrency"]["group"]


def _minutos_del_dia(cron: str) -> list[int]:
    """Minutos del día UTC en que arranca un cron ``M H …`` con ``H`` fija o ``*/N``."""
    minuto, hora = cron.split()[:2]
    horas = range(0, 24, int(hora[2:])) if hora.startswith("*/") else [int(hora)]
    return [h * 60 + int(minuto) for h in horas]


@pytest.mark.parametrize("nombre", ["ml-scoring.yml", "ml-entrenar.yml"])
def test_los_cron_de_ml_no_caen_dentro_de_una_pasada_de_scrape(nombre: str) -> None:
    """Cada cron de ML, con el techo de su job, cabe en un hueco entre pasadas de ingesta.

    Se mide con los ``timeout-minutes`` reales, no con los que recuerde un comentario.
    """
    scrape = leer("scrape-daily.yml")
    duracion_scrape = scrape["jobs"]["scrape"]["timeout-minutes"]
    pasadas = [m for e in scrape[True]["schedule"] for m in _minutos_del_dia(e["cron"])]

    doc = leer(nombre)
    por_job = _literales_por_job(doc, "github.event.schedule")
    # Si algún job elige por el cron, solo corre el suyo; si no, corren todos.
    programados = [
        (entrada["cron"], doc["jobs"][job_id]["timeout-minutes"])
        for entrada in doc[True]["schedule"]
        for job_id, crons in por_job.items()
        if entrada["cron"] in crons or not any(por_job.values())
    ]
    assert programados

    # Dos intervalos en un día circular se pisan si uno arranca dentro del otro.
    choques = [
        f"'{cron}' pisa la pasada de las {pasada // 60}:{pasada % 60:02d}"
        for cron, duracion in programados
        for inicio in _minutos_del_dia(cron)
        for pasada in pasadas
        if (inicio - pasada) % 1440 < duracion_scrape or (pasada - inicio) % 1440 < duracion
    ]
    assert not choques


def _glob_de_github(patron: str) -> re.Pattern[str]:
    """El patrón de ``on.workflow_run.workflows`` como lo lee GitHub.

    Es un glob, no un literal (cheat sheet de «Workflow syntax for GitHub
    Actions»): ``\\`` escapa el carácter siguiente y ``?`` y ``+`` cuantifican el
    anterior.
    """

    def a_regex(m: re.Match[str]) -> str:
        pieza = m[0]
        if pieza == "**":
            return ".*"
        if pieza == "*":
            return "[^/]*"
        if pieza in "?+" or pieza.startswith("["):
            return pieza
        return re.escape(pieza[-1])

    return re.compile(re.sub(r"\\.|\*\*|\[[^]]*\]|.", a_regex, patron))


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
    """Un patrón que no casa con ningún ``name:`` no dispara nunca, y en silencio."""
    docs = todos()
    escuchas = [
        (fichero, patron)
        for fichero, doc in docs.items()
        for patron in doc[True].get("workflow_run", {"workflows": []})["workflows"]
    ]
    assert escuchas, "ningún workflow usa workflow_run: sobra este test"
    nombres = [doc["name"] for doc in docs.values()]
    sin_origen = [
        (fichero, patron)
        for fichero, patron in escuchas
        if not any(map(_glob_de_github(patron).fullmatch, nombres))
    ]
    assert not sin_origen


def test_los_overrides_se_exportan_solo_si_estan_definidos() -> None:
    """Una variable vacía exportada pisaría el default del código con un vacío."""
    overrides = [
        (nombre, paso)
        for nombre, doc in todos().items()
        for paso in pasos(doc)
        if str(paso.get("name", "")).startswith("Exportar overrides")
    ]
    assert overrides
    for nombre, paso in overrides:
        entradas = sorted(paso["env"])
        ajenas = {e.removeprefix("IN_") for e in entradas} - set(Settings.model_fields)
        assert not ajenas, f"{nombre}: no son ajustes"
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


def test_quien_recibe_redis_url_recibe_su_contrasena() -> None:
    """Puede ir aparte de la URL: sin ella el paso no conecta y sigue en verde, sin el dato."""
    con_redis = [
        (f"{nombre}: {bloque.get('name', '')}", bloque["env"])
        for nombre, doc in todos().items()
        for bloque in (doc, *doc["jobs"].values(), *pasos(doc))
        if "REDIS_URL" in (bloque.get("env") or {})
    ]
    assert con_redis
    sin_contrasena = [
        donde
        for donde, env in con_redis
        if env.get("REDIS_PASSWORD") != "${{ secrets.REDIS_PASSWORD }}"
    ]
    assert not sin_contrasena


def test_semgrep_mira_lo_mismo_en_el_pr_que_el_lunes() -> None:
    def motor_y_reglas(nombre: str) -> tuple[str, set[str]]:
        job = leer(nombre)["jobs"]["semgrep"]
        ordenes = " ".join(paso.get("run", "") for paso in job["steps"])
        return job["container"]["image"], set(re.findall(r"--config=\S+", ordenes))

    assert motor_y_reglas("ci.yml") == motor_y_reglas("security.yml")


def test_el_contrato_se_compara_con_el_master_de_la_mezcla(tmp_path: Path) -> None:
    """Lo que otro PR añade a ``master`` con la CI en marcha no es un campo que borre este."""
    (paso,) = [p for p in pasos(leer("ci.yml")) if p.get("name") == "Export OpenAPI (base)"]
    # `uv` no instala nada y el Python de la base copia el contrato de su árbol.
    for nombre, cuerpo in {"uv": "", "venv-base/bin/python": 'cp contrato "$2"'}.items():
        (tmp_path / nombre).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / nombre).write_text(f"#!/bin/sh\n{cuerpo}\n", encoding="utf-8")
        (tmp_path / nombre).chmod(0o755)
    preparar = """
        git init -q -b master
        git config user.name t && git config user.email t@example.com
        echo antes > contrato && touch .python-version
        git add . && git commit -qm base
        git checkout -qb otro && echo despues > contrato && git commit -qam otro
        git update-ref refs/remotes/origin/master otro
        git checkout -qb pr master && echo del_pr > contrato && git commit -qam pr
        git checkout -q --detach master && git merge -q --no-ff -m mezcla pr
    """
    (tmp_path / "repo").mkdir()
    exportar = paso["run"].replace("/tmp/", f"{tmp_path}/")  # noqa: S108 -- se quita, no se usa
    for orden in (preparar, exportar):
        subprocess.run(
            ["bash", "-euc", orden],
            cwd=tmp_path / "repo",
            env={"PATH": f"{tmp_path}:{os.environ['PATH']}", "BASE_REF": "master"},
            check=True,
        )
    assert (tmp_path / "openapi-base.json").read_text(encoding="utf-8") == "antes\n"
