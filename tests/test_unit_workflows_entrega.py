"""Las condiciones que hacen segura la entrega automática (ADR-042).

``entrega.yml`` corre con los secretos de producción en un evento que también
dispara la CI de un fork: lo que se fija aquí es quién puede llegar a ellos, en
qué orden se toca producción y cuándo se vuelve atrás. Y en ``renovate.json``, qué
puede entrar en ``master`` sin una persona.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

import pytest

from scripts import entregas
from tests.workflows_comun import WORKFLOWS, leer, pasos

_HEAD_SHA = "${{ github.event.workflow_run.head_sha }}"
_HORA_DEL_PLAN = "${{ needs.plan.outputs.hora }}"

ENTREGA = leer("entrega.yml")
MIGRATE = leer("migrate.yml")
DEPLOY = leer("deploy.yml")
JOBS: dict[str, Any] = ENTREGA["jobs"]
RENOVATE = json.loads((WORKFLOWS.parents[1] / "renovate.json").read_text(encoding="utf-8"))


def _paso(workflow: dict[Any, Any], job: str, nombre: str) -> dict[str, Any]:
    """El paso, en su job: en otro no ve ni su ``env`` ni los outputs de ``steps.*``."""
    (paso,) = [p for p in workflow["jobs"][job]["steps"] if p.get("name") == nombre]
    return dict(paso)


def _condiciones(job: str) -> set[str]:
    return {c.strip() for c in JOBS[job]["if"].split("&&")}


def test_solo_la_ci_de_master_dispara_la_entrega() -> None:
    assert ENTREGA[True] == {
        "workflow_run": {
            "workflows": [leer("ci.yml")["name"]],
            "types": ["completed"],
            "branches": ["master"],
        }
    }


def test_plan_exige_ci_en_verde_de_un_push_a_master_de_este_repo() -> None:
    assert _condiciones("plan") == {
        "github.event.workflow_run.conclusion == 'success'",
        "github.event.workflow_run.event == 'push'",
        "github.event.workflow_run.head_branch == 'master'",
        "github.event.workflow_run.head_repository.full_name == github.repository",
        "vars.ENTREGA_AUTOMATICA != 'off'",
    }


def test_ningun_job_se_salta_el_plan() -> None:
    for nombre, job in JOBS.items():
        if nombre != "plan":
            needs = job["needs"] if isinstance(job["needs"], list) else [job["needs"]]
            assert "plan" in needs, nombre
        # `always()` correría también con el run cancelado o el plan saltado.
        assert "always()" not in job["if"], nombre


def test_permisos_minimos() -> None:
    assert ENTREGA["permissions"] == {"contents": "read"}
    lectura = {"contents": "read", "actions": "read"}
    estado = {"statuses": "write"}
    assert {n: j["permissions"] for n, j in JOBS.items() if "permissions" in j} == {
        "plan": lectura,
        "migrar": lectura,
        "desplegar": lectura | estado,
        "volver": lectura | estado,
        "web": estado,
        "avisar": lectura | {"checks": "read"},
    }
    # Un reutilizable que pide más de lo que le da quien lo llama no arranca.
    assert DEPLOY["permissions"] == lectura
    assert DEPLOY["jobs"]["web"]["permissions"] == estado
    # Quien escribe el estado no ejecuta código del repo.
    for workflow in (ENTREGA, DEPLOY):
        assert not any("uses" in p for p in workflow["jobs"]["web"]["steps"])


def test_los_secretos_se_pasan_uno_a_uno() -> None:
    for nombre in ("migrar", "desplegar", "volver"):
        assert isinstance(JOBS[nombre]["secrets"], dict), nombre


@pytest.mark.parametrize("nombre", ["entrega.yml", "migrate.yml", "deploy.yml"])
def test_nada_se_interpola_en_un_run(nombre: str) -> None:
    assert not [p.get("name") for p in pasos(leer(nombre)) if "${{" in p.get("run", "")]


def test_se_entrega_el_commit_que_paso_ci_y_no_la_punta() -> None:
    assert JOBS["plan"]["env"]["COMMIT_SHA"] == _HEAD_SHA
    assert '--commit "$COMMIT_SHA"' in _paso(ENTREGA, "plan", "Plan")["run"]
    assert JOBS["migrar"]["with"]["commit"] == _HEAD_SHA
    assert JOBS["migrar"]["with"]["planificada"] == _HORA_DEL_PLAN
    assert JOBS["desplegar"]["with"] == {
        "commit": _HEAD_SHA,
        "planificada": _HORA_DEL_PLAN,
        "servido": "${{ needs.plan.outputs.servido }}",
        "migrada": "${{ needs.migrar.outputs.migrada == 'true' }}",
    }


def test_ningun_checkout_sale_de_lo_que_dice_el_evento() -> None:
    """En ``workflow_run`` ese commit puede ser de un fork: Semgrep lo bloquea."""
    for paso in pasos(ENTREGA):
        if paso.get("uses", "").startswith("actions/checkout@"):
            assert "ref" not in paso.get("with", {})


def test_no_se_despliega_si_la_migracion_no_quedo_aplicada() -> None:
    condicion = JOBS["desplegar"]["if"]
    assert JOBS["desplegar"]["needs"] == ["plan", "migrar"]
    assert "needs.plan.result == 'success'" in condicion
    # `migrada`: el upgrade terminó aunque después fallasen los permisos del MCP.
    assert (
        "(needs.migrar.result == 'success' || needs.migrar.result == 'skipped' "
        "|| needs.migrar.outputs.migrada == 'true')"
    ) in " ".join(condicion.split())
    assert "needs.migrar.outputs.superada != 'true'" in condicion
    assert MIGRATE["jobs"]["migrate"]["outputs"]["migrada"] == (
        "${{ steps.upgrade.outcome == 'success' }}"
    )
    assert _paso(MIGRATE, "migrate", "Apply — alembic upgrade")["id"] == "upgrade"


def test_nunca_dos_entregas_a_la_vez_y_no_se_corta_ninguna() -> None:
    assert ENTREGA["concurrency"]["cancel-in-progress"] is False
    grupo = ENTREGA["concurrency"]["group"]
    # Un run que no va a entregar no puede echar de la cola a uno que sí.
    assert "conclusion == 'success'" in grupo
    assert "head_repository.full_name == github.repository" in grupo
    assert "github.run_id" in grupo


def test_los_reutilizables_no_comparten_grupo_con_quien_los_llama() -> None:
    """Con el mismo grupo, el run se quedaría esperándose a sí mismo."""
    assert DEPLOY["concurrency"] == {"group": "deploy-production", "cancel-in-progress": False}
    assert "'db-migrate'" in MIGRATE["concurrency"]["group"]
    assert MIGRATE["concurrency"]["cancel-in-progress"] is False


def test_la_web_recibe_paso_solo_con_la_api_verificada_o_sin_nada_que_desplegar() -> None:
    en_entrega, en_deploy = JOBS["web"], DEPLOY["jobs"]["web"]
    assert en_entrega["if"] == "needs.plan.outputs.web == 'true'"
    # Ni `skip_smoke` ni un hook aceptado prueban que la API sirva el commit.
    assert {c.strip() for c in en_deploy["if"].split("&&")} == {
        "!cancelled()",
        "!inputs.vuelta_atras",
        "needs.deploy.outputs.api_verificada == 'true'",
    }
    # Vercel espera un único nombre, y sobre el commit que se despliega.
    (paso_entrega,), (paso_deploy,) = en_entrega["steps"], en_deploy["steps"]
    assert paso_entrega["run"] == paso_deploy["run"]
    assert "context=API lista para la web" in paso_entrega["run"]
    assert paso_entrega["env"]["COMMIT_SHA"] == _HEAD_SHA
    assert "COMMIT_SHA" not in paso_deploy["env"]  # el del workflow, el mismo que se despliega


def test_se_vuelve_solo_si_el_commit_nuevo_es_el_culpable() -> None:
    assert _condiciones("volver") == {
        "!cancelled()",
        "needs.desplegar.result == 'failure'",
        "needs.desplegar.outputs.disparado != 'false'",
        "needs.desplegar.outputs.api_verificada != 'true'",
        "needs.plan.outputs.anterior != ''",
        "needs.plan.outputs.smoke_previo == 'success'",
    }
    assert JOBS["volver"]["with"] == {
        "commit": "${{ needs.plan.outputs.anterior }}",
        "vuelta_atras": True,
        "planificada": _HORA_DEL_PLAN,
    }


def test_la_vuelta_atras_no_toca_la_bd() -> None:
    assert "alembic" not in (WORKFLOWS / "deploy.yml").read_text(encoding="utf-8").replace(
        "alembic_version", ""
    ).replace("Apply DB migrations (alembic)", "")
    for paso in MIGRATE["jobs"]["migrate"]["steps"]:
        assert "downgrade" not in paso.get("run", "")


def test_se_comprueba_que_el_plan_sigue_valiendo_antes_de_desplegar() -> None:
    del_deploy = DEPLOY["jobs"]["deploy"]["steps"]
    nombres = [p["name"] for p in del_deploy]
    vigente = nombres.index("Comprobar que lo planeado sigue valiendo")
    assert del_deploy[vigente]["id"] == "vigente"
    assert vigente < nombres.index(entregas.PASO_DEPLOY)
    for paso in del_deploy[vigente + 1 :]:
        if paso["name"] != "Resumen":
            assert "steps.vigente.outputs.retirada != 'true'" in paso["if"], paso["name"]
    # Obligatorio al llamarlo: sin él la comprobación se saltaría en silencio.
    assert DEPLOY[True]["workflow_call"]["inputs"]["planificada"]["required"] is True


@pytest.mark.parametrize(
    ("vuelta_atras", "migrada", "opciones"),
    [
        ("false", "false", "--desde HORA --servido VIEJO --commit NUEVO"),
        # El run 52671128927 migró, master avanzó y se retiró: la BD quedó por delante.
        ("false", "true", "--desde HORA --servido VIEJO"),
        ("true", "false", "--desde HORA"),
    ],
)
def test_solo_se_exige_ser_la_punta_si_no_se_ha_migrado(
    tmp_path: Path, vuelta_atras: str, migrada: str, opciones: str
) -> None:
    """Corre el paso de verdad, con un ``python`` que apunta lo que le pasan."""
    doble = tmp_path / "python"
    doble.write_text('#!/bin/sh\necho "$*"\n', encoding="utf-8")
    doble.chmod(0o755)
    salida = tmp_path / "salida"
    paso = _paso(DEPLOY, "deploy", "Comprobar que lo planeado sigue valiendo")
    subprocess.run(
        ["bash", "-c", paso["run"]],
        check=True,
        env={
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "GITHUB_OUTPUT": str(salida),
            "PLANIFICADA": "HORA",
            "SERVIDO": "VIEJO",
            "COMMIT_SHA": "NUEVO",
            "VUELTA_ATRAS": vuelta_atras,
            "MIGRADA": migrada,
        },
    )
    assert salida.read_text(encoding="utf-8").strip() == f"scripts/entregas.py {opciones}"


def test_el_mcp_se_comprueba_como_la_api() -> None:
    """Render acepta el deploy y puede no arrancarlo: la versión vieja sigue contestando."""
    del_deploy = DEPLOY["jobs"]["deploy"]["steps"]
    nombres = [p["name"] for p in del_deploy]
    espera = _paso(DEPLOY, "deploy", "Esperar a que el MCP sirva el commit desplegado")
    assert nombres.index("Disparar deploy del MCP") < nombres.index(espera["name"])
    assert '--commit "$COMMIT_SHA" --ruta /healthz' in espera["run"]
    assert "steps.mcp.outputs.omitido != 'true'" in espera["if"]
    # Tras una vuelta atrás el commit puede ser anterior a que `/healthz` lo dijera.
    assert "!inputs.vuelta_atras" in espera["if"]
    # Si una espera vence tiene que fallar su paso, no cancelarse el job.
    esperas = sum(p.get("timeout-minutes", 0) for p in del_deploy)
    assert DEPLOY["jobs"]["deploy"]["timeout-minutes"] > esperas


def test_el_historial_se_lee_por_los_nombres_que_tienen_los_workflows() -> None:
    assert JOBS["plan"]["name"] == entregas.JOB_PLAN
    assert JOBS["volver"]["name"] == entregas.JOB_VOLVER
    _paso(DEPLOY, "deploy", entregas.PASO_DEPLOY)
    _paso(DEPLOY, "deploy", entregas.PASO_SMOKE)
    sha = "a" * 40
    titulo = DEPLOY["run-name"].replace("${{ inputs.commit || github.sha }}", sha)
    sufijo = "${{ inputs.vuelta_atras && ' (vuelta atrás)' || '' }}"
    for texto, vuelta in (("", None), (" (vuelta atrás)", " (vuelta atrás)")):
        m = entregas._TITULO_DEPLOY.fullmatch(titulo.replace(sufijo, texto))
        assert m is not None and m.groups() == (sha, vuelta)


def test_deploy_despliega_el_commit_pedido_y_solo_si_esta_en_master() -> None:
    assert DEPLOY["env"] == {"COMMIT_SHA": "${{ inputs.commit || github.sha }}"}
    comprobacion = _paso(DEPLOY, "deploy", "Verificar configuración")["run"]
    assert 'git merge-base --is-ancestor "$COMMIT_SHA" origin/master' in comprobacion
    for nombre in ("Disparar deploy en Render", "Disparar deploy del MCP"):
        assert "&ref=${COMMIT_SHA}" in _paso(DEPLOY, "deploy", nombre)["run"]


def test_api_verificada_solo_tras_el_smoke() -> None:
    assert DEPLOY["jobs"]["deploy"]["outputs"]["api_verificada"] == (
        "${{ steps.smoke.outputs.verificada }}"
    )
    smoke = _paso(DEPLOY, "deploy", "Chequeo sintético post-deploy")
    assert smoke["id"] == "smoke"
    assert re.search(
        r"if python scripts/smoke_prod\.py; then\s+echo \"verificada=true\"", smoke["run"]
    )


def test_migrate_aplica_solo_con_el_plano_de_datos_parado() -> None:
    nombres = [p.get("name") for p in MIGRATE["jobs"]["migrate"]["steps"]]
    hueco = nombres.index("Apply — sin pasadas del plano de datos en curso")
    upgrade = _paso(MIGRATE, "migrate", "Apply — alembic upgrade")
    assert hueco < nombres.index(upgrade["name"]) < nombres.index("Grants del rol del MCP")
    assert "steps.hueco.outputs.superada != 'true'" in upgrade["if"]
    assert "lock_timeout=30s" in upgrade["env"]["PGOPTIONS"]


def test_un_push_no_migra() -> None:
    assert MIGRATE["jobs"]["migrate"]["if"] == "github.event_name != 'push'"
    assert MIGRATE["jobs"]["drift"]["if"] == "github.event_name == 'push'"


def test_los_permisos_del_mcp_van_detras_de_cada_apply() -> None:
    paso = _paso(MIGRATE, "migrate", "Grants del rol del MCP")
    assert "inputs.mode == 'apply'" in paso["if"]
    assert "inputs.mode == 'grants-mcp'" in paso["if"]
    orden = paso["run"]
    # Primero el rol y la revisión, después el fichero.
    assert orden.index("pg_roles") < orden.index("db.schema_revision")
    assert orden.index("db.schema_revision") < orden.index("setup_pg_role_mcp.sql")


def test_renovate_espera_a_todos_los_checks() -> None:
    """``platformAutomerge`` fusionaría con los dos obligatorios y lint en rojo."""
    assert RENOVATE["automerge"] is False
    assert RENOVATE["platformAutomerge"] is False
    assert RENOVATE.get("ignoreTests", False) is False
    assert RENOVATE["minimumReleaseAge"] == "7 days"
    assert "automerge" not in RENOVATE["vulnerabilityAlerts"]


def test_renovate_no_fusiona_solo_una_mayor() -> None:
    for regla in RENOVATE["packageRules"]:
        if regla.get("automerge"):
            assert set(regla["matchUpdateTypes"]) <= {"minor", "patch", "digest"}, regla


def test_renovate_deja_a_mano_modelos_credenciales_y_bd() -> None:
    reglas = RENOVATE["packageRules"]
    (indice,) = [
        i
        for i, r in enumerate(reglas)
        if "scikit-learn" in r.get("matchPackageNames", []) and r.get("automerge") is False
    ]
    a_mano = set(reglas[indice]["matchPackageNames"])
    assert {"numpy", "scipy", "pandas", "joblib", "lightgbm"} <= a_mano
    assert {"cryptography", "argon2-cffi", "bcrypt", "psycopg", "sqlalchemy", "alembic"} <= a_mano
    # Grupo propio: dentro del general, el PR entero dejaría de fusionarse solo.
    otras = reglas[:indice] + reglas[indice + 1 :]
    assert reglas[indice]["groupName"] not in {r.get("groupName") for r in otras}
    # Gana la última regla que casa: ninguna posterior lo vuelve a encender.
    assert not any(r.get("automerge") for r in reglas[indice + 1 :])
