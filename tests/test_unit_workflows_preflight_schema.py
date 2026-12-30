"""Los workflows que escriben licitaciones no arrancan contra una BD de otra generación.

Del 2026-10-26 al 10-28 ``scrape-daily.yml`` y ``scrape-bulk.yml`` corrieron con
el código de la fase B de identidad PLACSP contra una BD sin ``v164`` y salieron
en verde mientras escribían claves nuevas junto a las viejas (#577). Desde
entonces los carriles que escriben con el parser de PLACSP pasan antes por
``python -m db.schema_revision``, el mismo preflight que ``ml-scoring.yml``. Y
desde el 2026-12-06 también ``pliegos.yml``, que escribe documentos y fichas en
producción y hasta entonces no lo miraba.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import yaml

_WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"
_PREFLIGHT = "python -m db.schema_revision"


# (workflow, job): ``None`` cuando el workflow tiene un solo job.
_CARRILES = [
    ("scrape-daily.yml", "scrape"),
    ("scrape-bulk.yml", None),
    ("operaciones-datos.yml", "reproceso_lotes"),
    ("operaciones-datos.yml", "reproceso_ted"),
    ("operaciones-datos.yml", "historico_agregadas"),
    ("pliegos.yml", "pliegos"),
    ("reprocesos.yml", "reprocesos"),
    ("relectura-pscp.yml", "relectura"),
    ("modelos-ia.yml", None),
    ("nivel1.yml", "examen"),
    ("nivel1.yml", "modelo"),
]


def _steps(nombre: str, job_id: str | None) -> list[dict[str, Any]]:
    doc = yaml.safe_load((_WORKFLOWS / nombre).read_text(encoding="utf-8"))
    if job_id is None:
        (job,) = doc["jobs"].values()
    else:
        job = doc["jobs"][job_id]
    steps: list[dict[str, Any]] = job["steps"]
    return steps


def _escribe(step: dict[str, Any]) -> bool:
    run = str(step.get("run", ""))
    return any(
        m in run
        for m in (
            "scraper.",
            "scheduler.run_update",
            "scheduler.jobs.documentos_embeddings",
            "scheduler.jobs.modelos_ia",
            "scheduler.jobs.nivel1",
            "scheduler.reprocesos",
            "scheduler.dlq_retry",
        )
    )


@pytest.mark.parametrize(("nombre", "job_id"), _CARRILES)
def test_el_preflight_va_antes_del_primer_paso_que_escribe(nombre: str, job_id: str | None) -> None:
    steps = _steps(nombre, job_id)
    preflight = next(i for i, s in enumerate(steps) if str(s.get("run", "")).strip() == _PREFLIGHT)
    primero = next(i for i, s in enumerate(steps) if _escribe(s))
    assert preflight < primero


@pytest.mark.parametrize(("nombre", "job_id"), _CARRILES)
def test_ningun_paso_que_escribe_corre_si_el_preflight_falla(
    nombre: str, job_id: str | None
) -> None:
    """Un ``if:`` con ``!cancelled()`` o ``always()`` corre aunque falle el preflight.

    Con ``if:`` así, el paso tiene que exigir el resultado del preflight; sin
    ``if:``, el ``success()`` implícito ya lo salta.
    """
    for step in _steps(nombre, job_id):
        if not _escribe(step):
            continue
        condicion = str(step.get("if", ""))
        if "cancelled()" in condicion or "always()" in condicion:
            assert "steps.schema.outcome == 'success'" in condicion, step["name"]


# Los workflows programados del plano de datos corren la generación de
# código que casa con la BD (ADR-041) en vez de quedarse parados en el
# preflight tras mergear una migración.
_PROGRAMADOS = [
    ("scrape-daily.yml", "scrape"),
    ("ml-scoring.yml", None),
    ("pliegos.yml", "pliegos"),
    ("reprocesos.yml", "reprocesos"),
    ("relectura-pscp.yml", "relectura"),
    ("modelos-ia.yml", None),
    ("nivel1.yml", "examen"),
    ("nivel1.yml", "modelo"),
]
_ELEGIR = "python -m scheduler.generacion_compatible"


@pytest.mark.parametrize(("nombre", "job_id"), _PROGRAMADOS)
def test_cambia_de_commit_antes_del_preflight(nombre: str, job_id: str | None) -> None:
    steps = _steps(nombre, job_id)
    runs = [str(s.get("run", "")).strip() for s in steps]
    elegir = next(i for i, r in enumerate(runs) if r.startswith(_ELEGIR))
    cambiar = next(i for i, r in enumerate(runs) if "git checkout --quiet --detach" in r)
    preflight = runs.index(_PREFLIGHT)
    assert elegir < cambiar < preflight
    # Un fallo al elegir deja el checkout de master: decide el preflight, como antes.
    assert steps[elegir]["continue-on-error"] is True
    assert steps[cambiar]["if"] == "steps.generacion.outputs.cambia == 'true'"
    assert f".github/workflows/{nombre}" in runs[elegir]


@pytest.mark.parametrize(("nombre", "job_id"), _PROGRAMADOS)
def test_el_checkout_trae_la_historia_para_buscar_las_migraciones(
    nombre: str, job_id: str | None
) -> None:
    checkout = _steps(nombre, job_id)[0]
    assert str(checkout["uses"]).startswith("actions/checkout@")
    assert checkout["with"]["fetch-depth"] == 0


@pytest.mark.parametrize(("nombre", "job_id"), _PROGRAMADOS)
def test_ninguna_accion_local_despues_de_cambiar_de_commit(nombre: str, job_id: str | None) -> None:
    """Un ``uses: ./…`` tras el ``git checkout`` leería la acción del commit viejo."""
    steps = _steps(nombre, job_id)
    cambiar = next(i for i, s in enumerate(steps) if "git checkout" in str(s.get("run", "")))
    assert not any(str(s.get("uses", "")).startswith("./") for s in steps[cambiar:])
