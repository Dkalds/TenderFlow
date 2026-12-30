"""Qué se salta la CI, y que saltárselo no deje pasar un PR sin probar.

Un check requerido de un job saltado cuenta como verde en GitHub: por eso se fija
qué condición lleva cada uno, además de las reglas de ``scripts/alcance_ci.py``.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any

import pytest
import yaml

from scripts import alcance_ci

_REPO = Path(__file__).resolve().parents[1]
_JOBS: dict[str, Any] = yaml.safe_load(
    (_REPO / ".github/workflows/ci.yml").read_text(encoding="utf-8")
)["jobs"]
_ARBOL = "a" * 40


@pytest.mark.parametrize(
    ("rutas", "hacen_falta"),
    [
        (["docs/x.md", "README.md"], set()),
        (["tests/test_x.py"], set()),
        (["web/src/a.tsx"], {"web"}),
        (["api/routes/x.py"], {"api"}),
        (["shared/dto/x.py"], {"api"}),
        (["db/alembic/versions/x.py"], {"api"}),
        (["docs/x.md", "scripts/seed_dev.py"], {"api"}),
        (["api/openapi.json"], {"web", "api"}),
        # El job del fuzzing instala este y no los de cada variante.
        (["requirements.txt"], {"api", "docker"}),
        (["requirements-mcp.txt"], {"docker"}),
        # Pueden dar un 5xx, pero lo busca `master`: ver `API`.
        (["db/upsert.py", "services/x.py"], set()),
        ([".github/workflows/deploy.yml"], set()),
        ([".github/workflows/ci.yml"], {"web", "api", "docker"}),
    ],
)
def test_que_corre_un_pr_segun_lo_que_toca(rutas: list[str], hacen_falta: set[str]) -> None:
    alcance = alcance_ci.alcance_pr(rutas)
    assert alcance.pop("base") is True
    assert {parte for parte, si in alcance.items() if si} == hacen_falta


def _github(nombre: str, **run: Any) -> Any:
    """La API con un solo artefacto, ``nombre``, subido por ``run``."""
    propio = {
        "event": "pull_request",
        "conclusion": "success",
        "path": ".github/workflows/ci.yml",
        "head_repository_id": 1,
    } | run

    def consulta(ruta: str) -> Any:
        if ruta == "actions/runs/7":
            return propio
        origen = {"id": 7, "repository_id": 1, "head_repository_id": propio["head_repository_id"]}
        existe = ruta == f"actions/artifacts?name={nombre}"
        return {"artifacts": [{"workflow_run": origen}] if existe else []}

    return consulta


_TODO = {"base": True, "web": True, "api": True, "docker": True}


@pytest.mark.parametrize("web", [True, False])
@pytest.mark.parametrize("api", [True, False])
def test_master_corre_lo_que_se_salto_el_pr(web: bool, api: bool) -> None:
    nombre = alcance_ci.nombre_prueba(_ARBOL, web=web, api=api)
    assert alcance_ci.alcance_push(_ARBOL, _github(nombre)) == {
        "base": False,
        "web": not web,
        "api": not api,
        "docker": True,
    }


@pytest.mark.parametrize(
    "run",
    [
        {"conclusion": "failure"},
        {"conclusion": None},
        {"event": "workflow_dispatch"},
        {"path": ".github/workflows/otro.yml"},
        {"head_repository_id": 2},  # un fork
    ],
)
def test_master_corre_todo_si_la_prueba_no_vale(run: dict[str, Any]) -> None:
    nombre = alcance_ci.nombre_prueba(_ARBOL, web=True, api=True)
    assert alcance_ci.alcance_push(_ARBOL, _github(nombre, **run)) == _TODO


def test_master_corre_todo_si_ningun_pr_probo_el_arbol() -> None:
    otro = alcance_ci.nombre_prueba("b" * 40, web=True, api=True)
    assert alcance_ci.alcance_push(_ARBOL, _github(otro)) == _TODO


def test_en_un_pr_compara_la_fusion_con_la_base(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    """El primer padre del commit de fusión, no la punta de la rama."""

    def git(*args: str) -> None:
        identidad = ["-c", "user.name=t", "-c", "user.email=t@t", "-c", "commit.gpgsign=false"]
        subprocess.run(["git", *identidad, *args], cwd=tmp_path, check=True, capture_output=True)

    def commit(ruta: str) -> None:
        (tmp_path / ruta).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / ruta).write_text("x", encoding="utf-8")
        git("add", ".")
        git("commit", "-m", ruta)

    git("init", "-b", "master")
    commit("inicio.txt")
    git("checkout", "-b", "rama")
    commit("web/ñ.ts")
    git("checkout", "master")
    commit("db/de_otro_pr.py")
    git("merge", "--no-ff", "rama")
    monkeypatch.chdir(tmp_path)

    alcance_ci.main("pr")

    salida = dict(linea.split("=") for linea in capsys.readouterr().out.splitlines())
    prueba = salida.pop("prueba")
    assert salida == {"base": "true", "web": "true", "api": "false", "docker": "false"}
    assert prueba.startswith("arbol-") and prueba.endswith("-web")


# ── El cableado de ci.yml ────────────────────────────────────────────────────


def test_todo_job_que_se_puede_saltar_corre_si_falta_el_alcance() -> None:
    """``!= 'false'``: sin salidas de ``cambios`` corre todo."""
    for nombre, job in _JOBS.items():
        for condicion in [job.get("if", ""), *(p.get("if", "") for p in job["steps"])]:
            assert str(condicion).count("cambios.outputs") == str(condicion).count("!= 'false'"), (
                nombre
            )


def test_quien_espera_a_cambios_no_se_salta_si_cambios_falla() -> None:
    # Sin una función de estado, un `needs` fallido deja el job «skipped», que es verde.
    for nombre, job in _JOBS.items():
        if "cambios" in job.get("needs", []):
            assert "always()" in job["if"] or "!cancelled()" in job["if"], nombre


def test_los_checks_requeridos_existen_y_ninguno_con_matrix_se_salta_entero() -> None:
    """Un job con ``matrix`` saltado no publica el nombre que ``master`` espera."""
    reglas = json.loads((_REPO / ".github/ruleset-master.json").read_text(encoding="utf-8"))
    (parametros,) = [
        r["parameters"] for r in reglas["rules"] if r["type"] == "required_status_checks"
    ]
    nombres: dict[str, dict[str, Any]] = {}
    for job in _JOBS.values():
        partes = job.get("strategy", {}).get("matrix", {}).get("parte", [None])
        for parte in partes:
            nombre = job["name"].replace("${{ matrix.parte }}", str(parte))
            nombres[nombre.replace("${{ strategy.job-total }}", str(len(partes)))] = job
    de_otro_workflow = {"Commitlint (PR titles)", "Reglas del PR"}
    requeridos = {c["context"] for c in parametros["required_status_checks"]} - de_otro_workflow

    assert requeridos <= nombres.keys()
    for requerido in requeridos:
        job = nombres[requerido]
        assert "matrix" not in job.get("strategy", {}) or "outputs" not in job.get("if", "")


def test_quien_resume_unas_partes_se_salta_solo_con_ellas() -> None:
    """Si mirasen partes distintas, un resumen saltado taparía unas partes en rojo."""
    for nombre, job in _JOBS.items():
        partes = [n for n in job.get("needs", []) if n != "cambios"]
        if not partes or nombre == "docker-build":
            continue
        for parte in partes:
            assert _JOBS[parte]["if"].split("&&")[1].strip(" }") == job["if"].split("&&")[1].strip()
    # Este no se salta nunca: sin imagen que construir, prueba los imports.
    assert _JOBS["docker-build"]["if"] == "always()"
