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
import sys
from fnmatch import fnmatch
from pathlib import Path
from typing import Any

import pytest

from scripts import alcance_ci, comparar_puntuacion, ensayo_migracion, entregas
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
        "plan": lectura | {"deployments": "read"},
        "migrar": lectura,
        "desplegar": lectura | estado,
        "volver": lectura | estado,
        "pedir_web": {"contents": "read", "statuses": "read"},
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
    # `grants-mcp`: no había migraciones, y el deploy puede ser lo que levante la API.
    assert (
        "(needs.migrar.result == 'success' || needs.migrar.result == 'skipped' "
        "|| needs.migrar.outputs.migrada == 'true' || needs.plan.outputs.modo_bd == 'grants-mcp')"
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


def test_la_web_se_pide_a_vercel_en_la_entrega_y_en_un_deploy_a_mano() -> None:
    en_entrega, en_deploy = JOBS["pedir_web"], DEPLOY["jobs"]["pedir_web"]
    assert en_entrega["if"] == "needs.plan.outputs.pedir_web == 'true'"
    assert JOBS["plan"]["outputs"]["pedir_web"] == "${{ steps.plan.outputs.pedir_web }}"
    assert "pedir_web" in JOBS["avisar"]["needs"]
    # Llamado desde la entrega no la pide otra vez: gastaría dos despliegues del cupo.
    assert {c.strip() for c in en_deploy["if"].split("&&")} == {
        "!cancelled()",
        "github.event_name == 'workflow_dispatch'",
        "!inputs.vuelta_atras",
        "needs.deploy.outputs.api_verificada == 'true'",
    }
    # El hook construye la punta: de otro commit saldría una web que nadie marca.
    aviso, pedir = en_deploy["steps"]
    assert aviso["if"] == "env.COMMIT_SHA != github.sha"
    assert pedir == en_entrega["steps"][0] | {"if": "env.COMMIT_SHA == github.sha"}
    assert en_entrega["env"] == {"COMMIT_SHA": _HEAD_SHA}
    # La URL es una clave: no la ve ningún código del repo.
    for job in (en_entrega, en_deploy):
        assert job["permissions"] == {"contents": "read", "statuses": "read"}
        assert not any("uses" in p for p in job["steps"])


def test_vercel_solo_construye_lo_que_se_le_pide() -> None:
    """Un push a ``master`` gastaba un despliegue de los 100 diarios, tocase la web o no."""
    vercel = json.loads((WORKFLOWS.parents[1] / "web/vercel.json").read_text(encoding="utf-8"))
    assert vercel["git"]["deploymentEnabled"] == {"**": False, "preview/**": True}


_HOOK = "https://hook.example"
_SIN_CUPO = "2 failure Deployment rate limited"


@pytest.mark.parametrize(
    ("hook", "http", "antes", "despues", "punta", "codigo", "llamadas"),
    [
        (_HOOK, "201", "null null null", "1 pending Building", "ESTE", 0, 1),
        (_HOOK, "429", "null null null", "null null null", "ESTE", 1, 1),
        # El 2026-12-31 Vercel contestó 201 y un segundo después rechazó el despliegue.
        (_HOOK, "201", "null null null", _SIN_CUPO, "ESTE", 1, 1),
        # Al relanzar el job, el rechazo de antes no es la respuesta de ahora.
        (_HOOK, "201", _SIN_CUPO, "3 pending Building", "ESTE", 0, 1),
        # Un 201 al que no sigue nada: Vercel no repite un rechazo igual, o el hook no construye.
        (_HOOK, "201", _SIN_CUPO, _SIN_CUPO, "ESTE", 1, 1),
        # GitHub no contesta: no saberlo no es un verde.
        (_HOOK, "201", "null null null", "null null null", "", 1, 1),
        # Entró otro commit y se construye ese: su entrega pide lo que falte.
        (_HOOK, "201", "null null null", "null null null", "OTRO", 0, 1),
        ("", "", "null null null", "null null null", "ESTE", 1, 0),
    ],
)
def test_pedir_la_web(
    tmp_path: Path,
    hook: str,
    http: str,
    antes: str,
    despues: str,
    punta: str,
    codigo: int,
    llamadas: int,
) -> None:
    """Corre el paso de verdad, con un ``curl`` que apunta lo que le pasan."""
    llamado = tmp_path / "llamado"
    dobles = {
        "curl": f'echo "$*" >> {llamado}\nprintf {http or 0}',
        "gh": f'case "$*" in *commits/master*) echo {punta}; [ -n "{punta}" ];; *ESTE/statuses*) '
        f'if [ -e {llamado} ]; then echo "{despues}"; else echo "{antes}"; fi;; '
        "*) exit 1;; esac",
        "sleep": "",
    }
    for nombre, cuerpo in dobles.items():
        doble = tmp_path / nombre
        doble.write_text(f"#!/bin/sh\n{cuerpo}\n", encoding="utf-8")
        doble.chmod(0o755)
    (paso,) = JOBS["pedir_web"]["steps"]
    r = subprocess.run(
        ["bash", "-c", paso["run"]],
        check=False,
        capture_output=True,
        text=True,
        env={
            "PATH": f"{tmp_path}:{os.environ['PATH']}",
            "RUNNER_TEMP": str(tmp_path),
            "GITHUB_REPOSITORY": "o/r",
            "COMMIT_SHA": "ESTE",
            "DEPLOY_HOOK": hook,
        },
    )
    assert r.returncode == codigo
    if despues == _SIN_CUPO:  # el motivo decide si se espera o se revierte
        assert "rate limited" in r.stdout
    lineas = llamado.read_text(encoding="utf-8").splitlines() if llamado.exists() else []
    assert len(lineas) == llamadas
    assert all(linea.endswith(hook) for linea in lineas)
    assert not hook or hook not in r.stdout + r.stderr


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
    for job in ("ensayo", "migrate"):
        assert MIGRATE["jobs"][job]["if"].startswith("github.event_name != 'push' && ")
    assert MIGRATE["jobs"]["drift"]["if"] == "github.event_name == 'push'"


def test_un_apply_no_migra_sin_pasar_el_ensayo() -> None:
    assert MIGRATE["jobs"]["migrate"]["needs"] == "ensayo"
    # Lo único que lo salta: no ser un apply, o el interruptor puesto a mano.
    assert MIGRATE["jobs"]["migrate"]["if"].endswith(
        "&& needs.ensayo.outputs.superada != 'true' "
        "&& (inputs.mode != 'apply' || vars.ENSAYO_MIGRACIONES == 'off' "
        "|| needs.ensayo.result == 'success')"
    )


def test_una_entrega_superada_ni_se_ensaya_ni_se_migra() -> None:
    del_ensayo = MIGRATE["jobs"]["ensayo"]["steps"]
    hueco = [p.get("id") for p in del_ensayo].index("hueco")
    # Con lo mismo que mira `migrate`: el plano de datos y la punta de master.
    en_migrate = _paso(MIGRATE, "migrate", "Apply — sin pasadas del plano de datos en curso")
    assert (del_ensayo[hueco]["run"], del_ensayo[hueco]["env"]) == (
        en_migrate["run"],
        en_migrate["env"],
    )
    for paso in del_ensayo[hueco + 1 :]:
        assert paso["if"] in (
            "steps.hueco.outputs.superada != 'true'",
            "steps.copia.outputs.pendientes != ''",
        ), paso["name"]
    # `entrega.yml` lo tiene que saber: si no, desplegaría sin migrar.
    assert MIGRATE["jobs"]["ensayo"]["outputs"]["superada"] == "${{ steps.hueco.outputs.superada }}"
    assert MIGRATE[True]["workflow_call"]["outputs"]["superada"]["value"] == (
        "${{ jobs.ensayo.outputs.superada || jobs.migrate.outputs.superada }}"
    )


@pytest.mark.parametrize(
    "paso",
    [p for p in MIGRATE["jobs"]["ensayo"]["steps"] if "python scripts/" in p.get("run", "")],
    ids=lambda p: p["name"],
)
def test_los_scripts_del_ensayo_arrancan_con_el_entorno_de_su_paso(
    paso: dict[str, Any], tmp_path: Path
) -> None:
    """Uno que importe la configuración sin `ENV` muere al arrancar, y nada se migra."""
    (script,) = re.findall(r"python (scripts/\w+\.py)", paso["run"])
    entorno = {k: v for k, v in paso["env"].items() if "${{" not in v}
    # Desde otra carpeta: el `.env` de quien lo lanza taparía lo que falta.
    r = subprocess.run(
        [sys.executable, str(WORKFLOWS.parents[1] / script), "--help"],
        env={"PATH": os.environ["PATH"], **entorno},
        cwd=tmp_path,
        capture_output=True,
        text=True,
    )
    assert r.returncode == 0, r.stderr


@pytest.mark.parametrize("job", ["ensayo", "migrate"])
def test_un_apply_solo_sale_de_master(job: str) -> None:
    paso = MIGRATE["jobs"][job]["steps"][0]  # antes de leer código o producción
    assert paso.get("if", "inputs.mode == 'apply'") == "inputs.mode == 'apply'"
    for ref, codigo in (("refs/heads/master", 0), ("refs/heads/otra", 1)):
        r = subprocess.run(["bash", "-c", paso["run"]], env={"REF": ref}, capture_output=True)
        assert r.returncode == codigo


def test_el_ensayo_lee_produccion_sin_dar_secretos_a_lo_que_migra() -> None:
    ensayo = MIGRATE["jobs"]["ensayo"]
    assert ensayo["permissions"] == {"contents": "read", "actions": "read"}
    con_secretos = [p["name"] for p in ensayo["steps"] if "secrets." in str(p)]
    assert con_secretos == ["Comprobar producción y copiar el esquema"]
    assert _paso(MIGRATE, "ensayo", "Checkout")["with"]["persist-credentials"] is False
    assert "github.token" not in str(ensayo["steps"][-1])
    # Lo que un COPY fallido escribiría en un log público.
    servicio = ensayo["services"]["postgres"]["env"]
    assert "log_min_messages=fatal" in servicio["POSTGRES_INITDB_ARGS"]


def test_el_ensayo_usa_los_topes_con_los_que_se_aplica() -> None:
    upgrade = _paso(MIGRATE, "migrate", "Apply — alembic upgrade")
    assert upgrade["env"]["PGOPTIONS"] == ensayo_migracion.PGOPTIONS


def test_los_permisos_del_mcp_van_detras_de_cada_apply() -> None:
    paso = _paso(MIGRATE, "migrate", "Grants del rol del MCP")
    assert "inputs.mode == 'apply'" in paso["if"]
    assert "inputs.mode == 'grants-mcp'" in paso["if"]
    orden = paso["run"]
    # Primero el rol y la revisión, después el fichero.
    assert orden.index("pg_roles") < orden.index("db.schema_revision")
    assert orden.index("db.schema_revision") < orden.index("setup_pg_role_mcp.sql")


def test_los_permisos_de_la_app_van_detras_de_cada_apply() -> None:
    """Sin ellos, una tabla nueva no le enseña ninguna fila a ``tenderflow_app``."""
    app, mcp = "Permisos del rol de la app", "Grants del rol del MCP"
    paso = _paso(MIGRATE, "migrate", app)
    assert paso["if"] == _paso(MIGRATE, "migrate", mcp)["if"]
    # Con una sola transacción quedarían bloqueadas a la vez todas las tablas.
    assert 'psql -v ON_ERROR_STOP=1 "$DATABASE_URL" -f scripts/setup_pg_roles.sql' in paso["run"]
    nombres = [p.get("name") for p in MIGRATE["jobs"]["migrate"]["steps"]]
    # Antes que el del MCP, que acaba con `exit 0` si su rol no existe.
    assert nombres.index("Apply — alembic upgrade") < nombres.index(app) < nombres.index(mcp)


@pytest.mark.parametrize(("admin", "codigo"), [("postgresql://x", 0), ("", 1)])
def test_sin_credencial_de_administracion_no_se_migra(
    admin: str, codigo: int, tmp_path: Path
) -> None:
    """La de la app no puede cambiar el esquema: mejor parar que fallar a mitad."""
    paso = _paso(MIGRATE, "migrate", "Credencial de migración")
    env = {"DATABASE_ADMIN_URL": admin, "PATH": os.environ["PATH"]}
    env["GITHUB_STEP_SUMMARY"] = str(tmp_path / "resumen.md")
    assert subprocess.run(["bash", "-c", paso["run"]], env=env, check=False).returncode == codigo


def test_renovate_espera_a_todos_los_checks() -> None:
    """``platformAutomerge`` solo esperaría a los checks del ruleset, que se mantiene a mano."""
    assert RENOVATE["automerge"] is False
    assert RENOVATE["platformAutomerge"] is False
    assert RENOVATE.get("ignoreTests", False) is False
    assert RENOVATE["minimumReleaseAge"] == "7 days"
    assert "automerge" not in RENOVATE["vulnerabilityAlerts"]


def test_toda_fusion_sola_dice_de_que_tipo_y_las_mayores_solo_de_python_y_la_web() -> None:
    """Sin ``matchUpdateTypes``, una regla para parches se llevaría también las mayores."""
    solas = [r for r in RENOVATE["packageRules"] if r.get("automerge")]
    assert solas
    for regla in solas:
        assert regla.get("matchUpdateTypes"), regla
        if "major" in regla["matchUpdateTypes"]:
            assert set(regla.get("matchManagers", ["*"])) <= {"pip-compile", "npm"}, regla


def _renovate(
    paquete: str,
    tipo: str,
    gestor: str = "pip-compile",
    version: str = "1.2.3",
    *,
    de_seguridad: bool = False,
) -> tuple[bool, str, str | None]:
    """``(se fusiona solo, antigüedad, grupo)``: la última regla que casa gana."""
    efectiva = {k: RENOVATE[k] for k in ("automerge", "minimumReleaseAge")}
    for regla in RENOVATE["packageRules"]:
        patron = regla.get("matchCurrentVersion", "//").strip("/")
        nombres = regla.get("matchPackageNames") or regla.get("matchDepNames") or ["*"]
        # La única expresión que se usa; otra necesitaría evaluarse aquí.
        solo_seguridad = regla.get("matchJsonata") == ["isVulnerabilityAlert = true"]
        assert solo_seguridad or "matchJsonata" not in regla
        if solo_seguridad and not de_seguridad:
            continue
        if (
            gestor in regla.get("matchManagers", [gestor])
            and tipo in regla.get("matchUpdateTypes", [tipo])
            and any(fnmatch(paquete, nombre) for nombre in nombres)
            and re.search(patron, version)
        ):
            efectiva |= regla
    return efectiva["automerge"], efectiva["minimumReleaseAge"], efectiva.get("groupName")


@pytest.mark.parametrize("gestor", ["pip-compile", "npm"])
def test_renovate_fusiona_las_mayores_de_una_en_una_a_los_14_dias(gestor: str) -> None:
    assert _renovate("cualquiera", "major", gestor) == (True, "14 days", None)


def test_renovate_exige_puntuar_igual_a_lo_que_carga_modelos() -> None:
    (regla,) = [r for r in RENOVATE["packageRules"] if r.get("groupName") == "python modelos"]
    # La misma lista: un paquete de menos aquí se fusionaría sin pasar la comparación.
    assert set(regla["matchPackageNames"]) == comparar_puntuacion.PAQUETES
    for paquete in comparar_puntuacion.PAQUETES:
        assert _renovate(paquete, "minor") == (True, "14 days", "python modelos")
        assert _renovate(paquete, "major") == (True, "14 days", None)


@pytest.mark.parametrize(
    "paquete",
    [
        *("argon2-cffi", "bcrypt", "cryptography", "pyjwt", "httpx2", "mcp"),
        *("psycopg", "psycopg-binary", "psycopg-pool", "sqlalchemy", "alembic"),
    ],
)
def test_renovate_espera_30_dias_a_credenciales_y_bd(paquete: str) -> None:
    assert _renovate(paquete, "patch") == (True, "30 days", "python credenciales y BD")
    assert _renovate(paquete, "major") == (True, "30 days", None)
    # Un parche de seguridad no espera la antigüedad: su mayor no puede entrar sola.
    assert _renovate(paquete, "major", de_seguridad=True)[0] is False
    assert _renovate(paquete, "patch", de_seguridad=True)[0] is True


def test_el_e2e_de_acceso_corre_en_todos_los_pr() -> None:
    """Lo que se exige a credenciales y BD además de los 30 días."""
    assert (WORKFLOWS.parents[1] / "web" / "e2e" / "login.spec.ts").exists()
    e2e = leer("ci.yml")["jobs"]["frontend-e2e-partes"]
    # Su única condición es `base`, que un PR nunca apaga, toque lo que toque.
    assert e2e["if"] == "${{ !cancelled() && needs.cambios.outputs.base != 'false' }}"
    for rutas in ([], ["docs/x.md"], ["shared/auth_core.py"], ["requirements-api.txt"]):
        assert alcance_ci.alcance_pr(rutas)["base"] is True
    # Todas las specs, sin filtro por fichero.
    assert any(
        p.get("run", "").startswith("npx playwright test --project=chromium --shard=")
        and "if" not in p
        for p in e2e["steps"]
    )


@pytest.mark.parametrize(
    ("paquete", "tipo", "gestor", "version"),
    [
        ("cualquiera", "minor", "pip-compile", "0.4.0"),
        ("tokenizers", "minor", "pip-compile", "0.23.3"),
        ("cualquiera", "minor", "npm", "0.4.0"),
        ("ruff", "major", "pip-compile", "1.0.0"),
        ("mypy", "patch", "pip-compile", "1.0.0"),
        ("actions/checkout", "major", "github-actions", "7.0.1"),
        ("otro/accion", "patch", "github-actions", "1.0.0"),
        ("python", "major", "dockerfile", "3.14"),
    ],
)
def test_renovate_deja_a_mano_lo_demas(paquete: str, tipo: str, gestor: str, version: str) -> None:
    assert _renovate(paquete, tipo, gestor, version)[0] is False


def test_los_vetos_con_motivo_siguen() -> None:
    vetos = {
        nombre
        for r in RENOVATE["packageRules"]
        if r.get("enabled") is False or "allowedVersions" in r
        for nombre in r.get("matchPackageNames") or r["matchDepNames"]
        if r["description"]
    }
    assert {"codespell", "scikit-learn", "tokenizers", "typescript-5", "js-yaml", "python"} <= vetos
    assert {"pgvector/pgvector", "prom/prometheus"} <= vetos


def test_el_job_de_puntuacion_corre_sin_secretos_y_abre_con_lo_del_pr() -> None:
    """El que comprueba que los modelos puntúan igual con las dependencias nuevas."""
    job = leer("ci.yml")["jobs"]["puntuacion"]
    assert "secrets." not in str(job)
    comparar = job["steps"][-1]["run"]
    assert "base/bin/python" in comparar.split("guardar")[0]
    assert "pr/bin/python" in comparar.split("guardar")[1]
    # El mismo modelo de embeddings que mide y sirve el resto.
    huellas = re.findall(r"[0-9a-f]{40,64}", str(job["steps"][-2]["run"]))
    medir = leer("busqueda-semantica.yml")["jobs"]["medir"]["steps"]
    (otro,) = [p["run"] for p in medir if "descargar_modelo" in p.get("run", "")]
    assert huellas == re.findall(r"[0-9a-f]{40,64}", otro)
