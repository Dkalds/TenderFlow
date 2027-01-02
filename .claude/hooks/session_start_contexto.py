"""SessionStart: dice con qué entorno arranca la sesión y qué trabajo hay en curso.

Dos cosas que cada sesión redescubría a mano, y a veces mal:

* **El entorno del checkout.** Un worktree nuevo no trae ``.venv``, ``.env`` ni
  ``web/node_modules``; sin saberlo, un agente corre los controles con el
  Python del sistema, carga ``settings`` con ``ENV=prod`` o da la suite por no
  ejecutable cuando la parte sin BD sí corre.
* **El trabajo ajeno.** Con varias sesiones en paralelo, dos acababan haciendo
  el mismo arreglo en ramas distintas. La lista de PR abiertos y de ramas con
  commits recientes cuesta dos comandos, y nadie los lanzaba antes de empezar.
* **El plano de datos en rojo.** Del 2026-11-26 al 12-01 ``scrape-daily.yml``
  falló en todas las pasadas mientras se mergeaban una veintena de PR desde
  sesiones como esta; el aviso solo iba por correo, entre el ruido de cada
  día. Si la última pasada de un workflow de datos falló, se dice aquí con su
  causa.

A GitHub se le pregunta siempre por la API REST: ``gh pr list`` es GraphQL y en
una sesión remota no responde.

Además siembra el grafo de graphify en un worktree nuevo copiándolo del
checkout principal: ``graphify-out/`` no se versiona, y el hook ``post-checkout``
de graphify solo reconstruye el grafo donde ya existe uno.

Es **best-effort y no bloqueante**, como ``session_start_pg.py``: cada
comprobación tiene su plazo, y un fallo se traduce en una línea menos, nunca en
una sesión que no arranca.
"""

import functools
import importlib.util
import json
import os
import pathlib
import shutil
import subprocess
import sys
import time

# Raíz por defecto: el checkout que aloja este fichero. `main` la cambia por la
# del `cwd` que manda el cliente, porque en un worktree de Claude Code los
# hooks se lanzan desde el checkout principal y esta sería la de otro árbol.
ROOT = pathlib.Path(__file__).resolve().parents[2]

# Una rama cuenta como «viva» si tiene un commit en este plazo.
HORAS_RAMA_VIVA = 48
MAX_RAMAS = 12
MAX_PRS = 15
# Autores de PR que no son trabajo de una sesión.
BOTS = ("dependabot", "renovate")
# Workflows programados del plano de datos: su rojo se dice al empezar. Con una
# migración pendiente los dos primeros siguen en verde (ADR-041) y quien queda
# en rojo, con la causa anotada, es `healthcheck.yml`. Cada uno, con los eventos
# que lo lanzan, que son los únicos que cuentan.
WORKFLOWS_DE_DATOS = {
    "scrape-daily.yml": ("schedule", "workflow_dispatch"),
    "ml-scoring.yml": ("schedule", "workflow_dispatch", "workflow_run"),
    "healthcheck.yml": ("schedule", "workflow_dispatch"),
}
# Pasadas que se leen por workflow: una racha así de larga se dice «al menos».
RACHA_MAXIMA = 30
ARTEFACTOS_DEL_GRAFO = ("graph.json", "GRAPH_REPORT.md")


def raiz_del_checkout(*pistas: str) -> pathlib.Path:
    """El checkout donde trabaja la sesión, que no siempre aloja este fichero.

    En un worktree de Claude Code los hooks se lanzan desde el checkout
    principal (`$CLAUDE_PROJECT_DIR`), así que la raíz deducida de `__file__`
    es la de otro árbol. Las pistas —el `cwd` que manda el cliente, la ruta que
    se edita— dicen cuál es el de verdad: el primer ancestro con `.git`
    (directorio en el checkout principal, fichero en un worktree).
    """
    for pista in pistas:
        if not pista:
            continue
        inicio = pathlib.Path(pista)
        if not inicio.is_absolute():
            continue
        for candidato in (inicio, *inicio.parents):
            if (candidato / ".git").exists():
                return candidato
    return ROOT


def run(cmd: list[str], timeout: float) -> str:
    """Salida de *cmd*, o cadena vacía si falla, no existe o tarda demasiado."""
    try:
        proc = subprocess.run(
            cmd,
            cwd=ROOT,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=timeout,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return ""
    return proc.stdout.strip() if proc.returncode == 0 else ""


def checkout_principal() -> pathlib.Path | None:
    """Raíz del checkout principal si este es un worktree enlazado; si no, ``None``."""
    comun = run(["git", "rev-parse", "--path-format=absolute", "--git-common-dir"], 5)
    if not comun:
        return None
    principal = pathlib.Path(comun).parent
    try:
        if principal.resolve() == ROOT.resolve():
            return None
    except OSError:
        return None
    return principal


def python_del_venv(base: pathlib.Path) -> pathlib.Path | None:
    for rel in (".venv/Scripts/python.exe", ".venv/bin/python"):
        candidato = base / rel
        if candidato.is_file():
            return candidato
    return None


@functools.cache
def graphify_arranca() -> bool:
    """¿Está el CLI de graphify y se deja ejecutar? (el Control de aplicaciones de Windows puede bloquearlo)"""
    binario = shutil.which("graphify")
    if binario is None:
        return False
    try:
        subprocess.run([binario, "--help"], capture_output=True, timeout=15, check=False)
    except (OSError, subprocess.SubprocessError):
        return False
    return True


def aviso_graphify() -> str:
    """Si el CLI está en el PATH pero no arranca, el grafo ni se consulta ni se refresca."""
    if shutil.which("graphify") is None or graphify_arranca():
        return ""
    return (
        "Grafo: `graphify` está en el PATH pero no arranca (en Windows, el Control de "
        "aplicaciones puede bloquear `graphify.exe`): el grafo no se consulta ni se refresca. "
        "Navegá con `python scripts/code_map.py` (AGENTS.md §1)."
    )


def hay_distro_wsl() -> bool:
    """`wsl -l -q` sale vacío sin distros, y entonces `wsl_run.sh` falla (lista en UTF-16)."""
    return bool(run(["wsl.exe", "-l", "-q"], 10).replace("\x00", "").strip())


def sembrar_grafo(principal: pathlib.Path | None) -> str:
    """Copia el grafo del checkout principal a un worktree que no tiene ninguno."""
    destino = ROOT / "graphify-out"
    if (destino / "graph.json").is_file():
        return ""
    if principal is None or not graphify_arranca():
        return ""
    origen = principal / "graphify-out"
    if not (origen / "graph.json").is_file():
        return ""
    destino.mkdir(exist_ok=True)
    for nombre in ARTEFACTOS_DEL_GRAFO:
        if (origen / nombre).is_file():
            shutil.copy2(origen / nombre, destino / nombre)
    return (
        "Grafo: copiado del checkout principal (puede ir unos commits por detrás); "
        "`graphify update .` lo pone al día."
    )


def dependencias_en_el_python_del_sistema() -> bool:
    """¿El Python que lanza el hook ya tiene el proyecto instalado? (sesiones remotas)"""
    return all(importlib.util.find_spec(nombre) is not None for nombre in ("fastapi", "pytest"))


def hook_de_git_instalado() -> bool:
    """¿Hay `hooks/pre-commit` en el repo? (en un worktree vive en el checkout principal)"""
    ruta = run(["git", "rev-parse", "--git-path", "hooks/pre-commit"], 5)
    # Sin git no hay forma de saberlo: mejor callar que avisar en falso.
    return not ruta or (ROOT / ruta).is_file()


def env_definido() -> bool:
    """¿Alguien fija ``ENV``? Sin ella, ``config.settings`` asume producción."""
    if os.environ.get("ENV"):
        return True
    try:
        lineas = (ROOT / ".env").read_text(encoding="utf-8").splitlines()
    except OSError:
        return False
    return any(linea.strip().startswith("ENV=") for linea in lineas)


def entorno(principal: pathlib.Path | None) -> list[str]:
    lineas: list[str] = []
    propio = python_del_venv(ROOT)
    if propio is None:
        heredado = python_del_venv(principal) if principal else None
        if heredado is not None:
            lineas.append(
                f"Python: este checkout no tiene `.venv`; el del checkout principal es "
                f"`{heredado.as_posix()}`. Su `pip install -e` apunta al principal: lanzá los "
                'scripts con `PYTHONPATH="$PWD"` o importarán el código de allí. Puede ir '
                "desfasado respecto al lock (un rojo en un módulo que no tocaste suele ser eso)."
            )
        elif not dependencias_en_el_python_del_sistema():
            lineas.append(
                "Python: no hay `.venv` y a este Python le faltan las dependencias: "
                "`pip install -r requirements-dev.txt` (trae también lo de producción) y "
                "`pip install -e .` antes de lint, typecheck o tests."
            )
    if not env_definido():
        lineas.append(
            "`ENV` no está definida (ni en el entorno ni en `.env`), así que `config.settings` "
            "arranca en `prod` y aborta pidiendo `SIGNING_KEY`. Prefijá `ENV=dev` (lo que usa "
            "CI) en tests y scripts."
        )
    if os.environ.get("DATABASE_URL") or os.environ.get("ENV") == "prod":
        lineas.append(
            "El entorno de la sesión exporta configuración de la app (`DATABASE_URL` o "
            "`ENV=prod`, y con ellas suele venir el resto: Redis, LLM, plano del scheduler), "
            "que gana sobre `.env`: la suite falla por ella y un script apuntaría a esa base. "
            "Lanzá tests y scripts con el entorno limpio: "
            '`env -i PATH="$PWD/.venv/bin:$PATH" HOME="$HOME" ENV=dev <comando>`.'
        )
    if (ROOT / ".pre-commit-config.yaml").is_file() and not hook_de_git_instalado():
        lineas.append(
            "Pre-commit: su hook de git no está instalado, así que `git commit` no pasa ruff, "
            "detect-secrets ni el resto (AGENTS.md §3.7) y el fallo lo verá el CI. Con el `.venv` "
            "activo: `pre-commit install`."
        )
    if (ROOT / "web/package.json").is_file() and not (ROOT / "web/node_modules").is_dir():
        lineas.append(
            "Frontend: falta `web/node_modules`; `npm ci` en `web/` antes de lint o tests."
        )
    if (ROOT / "scripts/dev/wsl_run.sh").is_file() and shutil.which("wsl.exe") and hay_distro_wsl():
        lineas.append(
            "WSL: `bash scripts/dev/wsl_run.sh <comando>` ejecuta con los pines del lock y "
            "Postgres de tests (p. ej. `bash scripts/dev/wsl_run.sh make check`)."
        )
    aviso = aviso_graphify()
    if aviso:
        lineas.append(aviso)
    return lineas


def prs_abiertos() -> list[str] | None:
    """Los PR abiertos que no son de un bot. ``None`` si no se pudo consultar.

    De los de fuera —de un fork, o de alguien sin escritura— solo se dice cuántos
    hay, y no ocupan sitio de los propios.
    """
    if shutil.which("gh") is None:
        return None
    prs = _gh_api("pulls?state=open&per_page=100")
    if not isinstance(prs, list):
        return None
    lineas = []
    de_fuera = 0
    for pr in prs:
        autor = str((pr.get("user") or {}).get("login") or "")
        rama = str((pr.get("head") or {}).get("ref") or "")
        if any(bot in autor or rama.startswith(bot) for bot in BOTS):
            continue
        origen, destino = (
            ((pr.get(lado) or {}).get("repo") or {}).get("id") for lado in ("head", "base")
        )
        con_escritura = pr.get("author_association") in ("OWNER", "MEMBER", "COLLABORATOR")
        if origen is None or origen != destino or not con_escritura:
            de_fuera += 1
            continue
        lineas.append(f"#{pr.get('number')} {pr.get('title')} ({rama})")
    aviso = [f"{de_fuera} de fuera, sin leer su título"] if de_fuera else []
    return lineas[:MAX_PRS] + aviso


def ramas_vivas() -> list[str]:
    """Ramas locales, salvo la actual, con un commit dentro del plazo."""
    actual = run(["git", "rev-parse", "--abbrev-ref", "HEAD"], 5)
    # `--no-merged`: fuera las ramas cuya punta ya está en master (recién creadas
    # o fusionadas sin squash); su último commit es de master, no trabajo propio.
    hay_origen = run(["git", "rev-parse", "--verify", "-q", "origin/master"], 5)
    base = "origin/master" if hay_origen else "HEAD"
    crudo = run(
        [
            "git",
            "for-each-ref",
            "--sort=-committerdate",
            f"--no-merged={base}",
            "--format=%(refname:short)\t%(committerdate:unix)\t%(subject)",
            "refs/heads",
        ],
        8,
    )
    limite = time.time() - HORAS_RAMA_VIVA * 3600
    lineas = []
    for fila in crudo.splitlines():
        partes = fila.split("\t", 2)
        if len(partes) != 3 or not partes[1].isdigit():
            continue
        rama, fecha, asunto = partes
        if rama in (actual, "master", "main") or int(fecha) < limite:
            continue
        lineas.append(f"{rama}: {asunto[:90]}")
    return lineas[:MAX_RAMAS]


def trabajo_en_curso() -> list[str]:
    lineas: list[str] = []
    prs = prs_abiertos()
    if prs is None:
        lineas.append(
            "PR abiertos: no se pudieron consultar con `gh`. Antes de empezar, listalos con "
            "`gh api 'repos/{owner}/{repo}/pulls?state=open'` o con la herramienta MCP de GitHub."
        )
    elif prs:
        lineas.append("PR abiertos: " + "; ".join(prs) + ".")
    ramas = ramas_vivas()
    if ramas:
        lineas.append(
            f"Ramas con commits en las últimas {HORAS_RAMA_VIVA} h: " + "; ".join(ramas) + "."
        )
    if lineas:
        lineas.append(
            "Si tu tarea toca lo mismo que alguno de esos, decíselo al usuario antes de empezar."
        )
    return lineas


def _gh_api(ruta: str) -> object:
    """``gh api`` REST sobre el repo del checkout. ``None`` si no responde JSON."""
    crudo = run(["gh", "api", f"repos/{{owner}}/{{repo}}/{ruta}"], 8)
    try:
        return json.loads(crudo) if crudo else None
    except json.JSONDecodeError:
        return None


def causa_del_fallo(run_id: object) -> str:
    """Título y mensaje de la primera anotación de error del run (``::error title=…``)."""
    jobs = _gh_api(f"actions/runs/{run_id}/jobs")
    for job in jobs.get("jobs", []) if isinstance(jobs, dict) else []:
        if job.get("conclusion") != "failure":
            continue
        notas = _gh_api(f"check-runs/{job.get('id')}/annotations")
        for nota in notas if isinstance(notas, list) else []:
            if nota.get("annotation_level") == "failure" and nota.get("title"):
                return f"{nota['title']}: {str(nota.get('message', ''))[:400]}"
    return ""


def _ultimas_pasadas(workflow: str, eventos: tuple[str, ...]) -> list[dict[str, object]]:
    """Las últimas terminadas, de la más nueva a la más vieja; ninguna si GitHub no contesta."""
    runs: list[dict[str, object]] = []
    for evento in eventos:
        datos = _gh_api(
            f"actions/workflows/{workflow}/runs"
            f"?status=completed&per_page={RACHA_MAXIMA}&event={evento}"
        )
        del_evento = datos.get("workflow_runs") if isinstance(datos, dict) else None
        if not isinstance(del_evento, list):
            return []
        runs += del_evento
    runs.sort(key=lambda r: str(r.get("created_at")), reverse=True)
    return runs[:RACHA_MAXIMA]


def plano_de_datos_en_rojo() -> list[str]:
    """Una línea por workflow de datos cuya última pasada terminada falló."""
    if shutil.which("gh") is None:
        return []
    lineas = []
    for workflow, eventos in WORKFLOWS_DE_DATOS.items():
        runs = _ultimas_pasadas(workflow, eventos)
        rojos = []
        hasta_el_final = True
        for corrida in runs:
            conclusion = corrida.get("conclusion")
            if conclusion in ("cancelled", "skipped"):
                continue  # una cancelada a mano no dice que se haya arreglado
            if conclusion not in ("failure", "timed_out"):
                hasta_el_final = False
                break
            rojos.append(corrida)
        if not rojos:
            continue
        causa = causa_del_fallo(rojos[0].get("id"))
        sin_principio = hasta_el_final and len(runs) >= RACHA_MAXIMA
        cuantas = f"al menos {len(rojos)}" if sin_principio else str(len(rojos))
        lineas.append(
            f"`{workflow}`: {cuantas} pasada(s) seguidas en rojo desde "
            f"{rojos[-1].get('created_at')}"
            + (f" («{causa}»)" if causa else "")
            + f". Última: {rojos[0].get('html_url')}"
        )
    return lineas


def fallos_abiertos() -> list[str]:
    """Issues que abre `fallos.yml` cuando un workflow acaba en rojo en `master`.

    Se filtra por la etiqueta, que en un repo público solo pone quien tiene
    escritura: el título de una issue de fuera no entra en el contexto.
    """
    if shutil.which("gh") is None:
        return []
    issues = _gh_api("issues?state=open&labels=fallo-automatico&per_page=20")
    return [
        f"{i.get('title')} (desde {str(i.get('created_at'))[:10]}): {i.get('html_url')}"
        for i in (issues if isinstance(issues, list) else [])
    ]


def master_al_dia() -> bool:
    """Trae `origin/master`. ``False`` si hay ese remoto y no se pudo actualizar.

    El clon de una sesión remota lo trae de cuando se creó la imagen: contra
    esa referencia, `revisor` y el aviso de revisión visual ven como propios
    los commits que ya están en master. Y viene recortado a 50 commits: `git log`
    y `git blame`, que es donde está el porqué de las reglas, mienten sin avisar.
    Completarlo va después y aparte: si tarda de más, `origin/master` ya está al día.
    """
    if not run(["git", "remote", "get-url", "origin"], 5):
        return True  # sin remoto no hay nada que traer ni que avisar
    al_dia = _fetch(10)
    if al_dia and run(["git", "rev-parse", "--is-shallow-repository"], 5) == "true":
        _fetch(25, "--unshallow")
    return al_dia


def firmar_como_el_propietario() -> None:
    """En una sesión remota git firma como Claude, y el squash lo deja de coautor.

    Solo cambia el autor: el *committer* sigue siendo el de la clave que firma el commit.
    """
    if run(["git", "config", "user.email"], 5) != "noreply@anthropic.com":
        return
    run(["git", "config", "author.name", "Dkalds"], 5)
    run(["git", "config", "author.email", "118471470+Dkalds@users.noreply.github.com"], 5)


def _fetch(tope: int, *opciones: str) -> bool:
    try:
        proc = subprocess.run(
            ["git", "fetch", "--quiet", *opciones, "origin", "master"],  # noqa: S607 - git del PATH, como el resto de hooks
            cwd=ROOT,
            capture_output=True,
            timeout=tope,
            check=False,
            # Sin esto, un clon HTTPS sin credencial la pide por la terminal.
            env={**os.environ, "GIT_TERMINAL_PROMPT": "0"},
        )
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0


def emit(message: str) -> None:
    """Devuelve contexto al agente por el protocolo de hooks."""
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "SessionStart",
                    "additionalContext": message,
                }
            }
        )
    )


def main() -> None:
    global ROOT
    try:
        entrada = json.load(sys.stdin) if not sys.stdin.isatty() else {}
    except ValueError:
        entrada = {}
    ROOT = raiz_del_checkout(str(entrada.get("cwd") or ""))
    firmar_como_el_propietario()
    principal = checkout_principal()
    bloques: list[str] = []
    lineas = entorno(principal)
    if not master_al_dia():
        lineas.append(
            "No se pudo traer `origin/master` (sin red o sin credenciales): puede ir atrasado, "
            "y entonces `origin/master...HEAD` cuenta como tuyos commits que ya están en master."
        )
    grafo = sembrar_grafo(principal)
    if grafo:
        lineas.append(grafo)
    if lineas:
        bloques.append("Entorno de este checkout:\n" + "\n".join(f"- {x}" for x in lineas))
    # La racha con su causa, y las issues del resto de workflows.
    lineas = plano_de_datos_en_rojo() + fallos_abiertos()
    if lineas:
        bloques.append(
            "Producción en rojo (GitHub Actions; decíselo al usuario antes de empezar, "
            "aunque su tarea sea otra; se arregla si lo pide o si esta es la rutina diaria):\n"
            + "\n".join(f"- {x}" for x in lineas)
        )
    lineas = trabajo_en_curso()
    if lineas:
        bloques.append(
            "Trabajo en curso (para no duplicar):\n" + "\n".join(f"- {x}" for x in lineas)
        )
    if bloques:
        emit("\n\n".join(bloques))


if __name__ == "__main__":
    try:
        main()
    except Exception:  # un hook nunca debe romper el arranque de la sesión
        pass
