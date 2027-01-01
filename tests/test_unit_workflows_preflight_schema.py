"""Los workflows que escriben licitaciones no arrancan contra una BD de otra generación.

Sin el preflight salen en verde mientras escriben claves nuevas junto a las
viejas (#577).
"""

from __future__ import annotations

import re
from typing import Any

import pytest

from tests.workflows_comun import leer

_PREFLIGHT = "python -m db.schema_revision"
_ESCRIBE = re.compile(
    r"scraper\.|scheduler\.(run_update|jobs\.(documentos_embeddings|modelos_ia|nivel1)|reprocesos|dlq_retry)"
    r"|scripts\.releer_fichas"
)


def _pasos_y_ordenes(nombre: str, job_id: str | None) -> tuple[list[dict[str, Any]], list[str]]:
    """Con ``None`` el workflow tiene un solo job: uno nuevo escribiría sin preflight."""
    jobs = leer(nombre)["jobs"]
    (job,) = jobs.values() if job_id is None else [jobs[job_id]]
    return job["steps"], [paso.get("run", "").strip() for paso in job["steps"]]


@pytest.mark.parametrize(
    ("nombre", "job_id"),
    [
        ("scrape-daily.yml", "scrape"),
        ("scrape-bulk.yml", None),
        ("operaciones-datos.yml", "reproceso_lotes"),
        ("operaciones-datos.yml", "reproceso_ted"),
        ("operaciones-datos.yml", "historico_agregadas"),
        ("operaciones-datos.yml", "releer_fichas"),
        ("pliegos.yml", "pliegos"),
        ("reprocesos.yml", "reprocesos"),
        ("relectura-pscp.yml", "relectura"),
        ("modelos-ia.yml", "probar"),
        ("nivel1.yml", "examen"),
        ("nivel1.yml", "modelo"),
    ],
)
def test_nada_escribe_antes_del_preflight_ni_si_falla(nombre: str, job_id: str | None) -> None:
    """Un ``if:`` con ``!cancelled()`` o ``always()`` corre aunque falle el preflight.

    Con ``if:`` así, el paso tiene que exigir el resultado del preflight; sin
    ``if:``, el ``success()`` implícito ya lo salta.
    """
    pasos, ordenes = _pasos_y_ordenes(nombre, job_id)
    escriben = [i for i, orden in enumerate(ordenes) if _ESCRIBE.search(orden)]
    assert ordenes.index(_PREFLIGHT) < escriben[0]
    for i in escriben:
        condicion = str(pasos[i].get("if", ""))
        if "cancelled()" in condicion or "always()" in condicion:
            assert "steps.schema.outcome == 'success'" in condicion, pasos[i]["name"]


@pytest.mark.parametrize(
    ("nombre", "job_id"),
    [
        ("scrape-daily.yml", "scrape"),
        ("ml-scoring.yml", None),
        ("pliegos.yml", "pliegos"),
        ("reprocesos.yml", "reprocesos"),
        ("relectura-pscp.yml", "relectura"),
        ("modelos-ia.yml", "probar"),
        ("nivel1.yml", "examen"),
        ("nivel1.yml", "modelo"),
    ],
)
def test_los_programados_cambian_al_commit_que_casa_con_la_bd(
    nombre: str, job_id: str | None
) -> None:
    """Tras mergear una migración corren el código anterior, sin quedarse parados (ADR-041)."""
    pasos, ordenes = _pasos_y_ordenes(nombre, job_id)

    # La historia entera, para buscar en ella las migraciones.
    assert pasos[0]["uses"].startswith("actions/checkout@")
    assert pasos[0]["with"]["fetch-depth"] == 0

    elegir = next(
        i
        for i, o in enumerate(ordenes)
        if o.startswith("python -m scheduler.generacion_compatible")
    )
    cambiar = next(i for i, o in enumerate(ordenes) if "git checkout" in o)
    assert "git checkout --quiet --detach" in ordenes[cambiar]
    assert elegir < cambiar < ordenes.index(_PREFLIGHT)
    assert f".github/workflows/{nombre}" in ordenes[elegir]
    # Un fallo al elegir deja el checkout de master: decide el preflight.
    assert pasos[elegir]["continue-on-error"] is True
    assert pasos[cambiar]["if"] == "steps.generacion.outputs.cambia == 'true'"

    # Un `uses: ./…` tras el `git checkout` leería la acción del commit viejo.
    assert not any(paso.get("uses", "").startswith("./") for paso in pasos[cambiar:])
