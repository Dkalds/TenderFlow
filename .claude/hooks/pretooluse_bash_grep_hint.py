"""PreToolUse(Bash|Grep): el grafo de graphify antes que grep (AGENTS.md §1).

Con el CLI de graphify instalado, el grafo en el checkout y el transcript de la
sesión legible, la **primera** búsqueda de un símbolo por el código se bloquea
(exit 2) hasta que se haya consultado el grafo (`graphify query`, `explain` o
`path`). Después, grep y rg quedan libres. Hasta el 2026-11-03 esto era un aviso
de una vez por sesión, y en la sesión del PR #650 se ignoró de principio a fin
con el grafo disponible.

Solo la de un símbolo (`busca_simbolo`): hasta el 2026-12-13 se bloqueaba
cualquier búsqueda, y de 44 bloqueos en 80 sesiones 35 eran literales,
documentos, logs o ficheros ya conocidos, que el grafo no responde mejor. La
consulta pasaba a ser un trámite: una por sesión y ninguna más.

Dentro de un subagente, `transcript_path` es el de la sesión principal, así que
su propia consulta no se veía y se le seguía bloqueando (17 de los 20 bloqueos
en subagentes). Ahora cuentan los dos, como en `pretooluse_edit_skills.py`.

En lo demás (un literal, otro cliente, CLI sin instalar, sin grafo) queda el
aviso de antes: una vez por sesión y solo cuando el comando *empieza* una
búsqueda, no cuando `grep` filtra la salida de otro comando en una tubería.

«CLI instalado» quiere decir que arranca, no que esté en el PATH: en Windows el
Control de aplicaciones puede bloquear `graphify.exe` (visto el 2026-11-06), y
entonces el bloqueo exigía una consulta imposible.
"""

import io
import json
import pathlib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile

ROOT = pathlib.Path(__file__).resolve().parents[2]

POR_NOMBRE = {"find", "fd"}  # buscan ficheros, no texto
SEARCH_TOOLS = {"grep", "egrep", "fgrep", "rg", "ripgrep", "ack", "ag"} | POR_NOMBRE
_SEPARADORES = "|&;\n"
_ASIGNACION = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")

# Un nombre de código: `def x`, snake_case, _privado o camelCase. Una palabra suelta
# (TODO, licitacion) o una constante (DATABASE_URL) es texto, y ahí grep es lo correcto.
_SIMBOLO = re.compile(
    r"(?:async )?(?:def|class) \w+|(?=\w*[a-z])(?:\w*_\w*|\w*[a-z][A-Z]\w*)",
)
_PATRON = {"-e", "--regexp"}
_FILTRO = {"-g", "--glob", "-t", "--type", "--include"}
_CON_VALOR = {"-f", "-A", "-B", "-C", "-m", "-T", "--exclude", "--exclude-dir"}
# Árboles del checkout sin código en el grafo (`.graphifyignore`; de docs/, solo títulos).
SIN_CODIGO = {"docs", ".claude", ".agents", ".venv", "node_modules", "graphify-out"}
_CODIGO = re.compile(r"\b(py|tsx?)\b")

CON_GRAFO = (
    "graphify: knowledge graph at graphify-out/. For focused questions, "
    'run `graphify query "<question>"` (or `path` / `explain`) before grepping raw files. '
    "Read GRAPH_REPORT.md only for broad architecture context."
)
SIN_GRAFO = (
    "El grafo de graphify no se puede consultar aquí (no hay grafo, o el CLI no está "
    "o no arranca). Para «dónde se define X» o «quién "
    "importa Y» en Python, `python scripts/code_map.py simbolo <nombre>` / "
    "`importadores <módulo>` / `paquete <paquete>` responden desde el AST sin "
    "dependencias; para el resto, búsqueda de texto."
)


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


def comandos(cmd: str) -> list[list[str]]:
    """Las palabras de cada comando de la línea, sin los filtros de tubería.

    Lo que va detrás de `|` filtra la salida de otro comando, no busca en el
    repo. Una línea que `shlex` no sabe leer (comillas sin cerrar) no da nada.
    """
    # Una línea acabada en `\` o en `|` sigue en la siguiente.
    cmd = re.sub(r"(\|&?)\s*\n\s*", r"\1 ", cmd.replace("\\\n", " "))
    lexer = shlex.shlex(cmd, posix=True, punctuation_chars=_SEPARADORES)
    lexer.whitespace = " \t\r"
    lexer.whitespace_split = True
    lexer.commenters = ""
    lineas: list[list[str]] = [[]]
    es_filtro = False
    try:
        for palabra in lexer:
            if palabra and not palabra.strip(_SEPARADORES):
                es_filtro = palabra in ("|", "|&")
                lineas.append([])
            elif not es_filtro and (lineas[-1] or not _ASIGNACION.match(palabra)):
                lineas[-1].append(palabra)
    except ValueError:
        return []
    return [linea for linea in lineas if linea]


def carpeta(ruta: str) -> str:
    """El directorio que recorre una ruta: `db/*.py` recorre `db/`; `*.md` no es código."""
    ruta = re.sub(r"^/([A-Za-z])(?=/)", r"\1:", ruta)  # `/c/x` de Git Bash
    base, comodin, resto = ruta.partition("*")
    if not comodin or ("." in resto and not _CODIGO.search(resto)):
        return ruta
    return base[: base.rfind("/") + 1] or "."


def busquedas(cmd: str, cwd: pathlib.Path) -> list[tuple[list[str], pathlib.Path]]:
    """Cada búsqueda de la línea y el directorio donde corre, siguiendo los `cd`."""
    halladas = []
    for palabras in comandos(cmd):
        if palabras[:2] == ["git", "grep"]:
            palabras = palabras[1:]
        programa = palabras[0].rsplit("/", 1)[-1]
        if programa == "cd" and len(palabras) > 1:
            # shortcut: un `cd "$VAR"` no se resuelve y lo que siga no se bloquea;
            # resolverlo si las búsquedas de símbolos se escapan por ahí.
            cwd = cwd / carpeta(palabras[1])
        elif programa in SEARCH_TOOLS:
            halladas.append(([programa, *palabras[1:]], cwd))
    return halladas


def argumentos(palabras: list[str]) -> tuple[str, list[str], list[str]]:
    """(patrón, rutas, filtros de fichero) de una llamada a grep o rg."""
    patrones: list[str] = []
    sueltos: list[str] = []
    filtros: list[str] = []
    resto = iter(palabras[1:])
    for palabra in resto:
        opcion, igual, valor = palabra.partition("=")
        if opcion in _PATRON | _FILTRO | _CON_VALOR:
            valor = valor if igual else next(resto, "")
            if opcion in _PATRON:
                patrones.append(valor)
            elif opcion in _FILTRO:
                filtros.append(valor)
        elif pegado := re.match(r"-[gt](.+)", palabra):  # `-tpy`, `-g'*.md'`
            filtros.append(pegado[1])
        elif not re.match(r"-|\d*>", palabra):  # ni opción ni salida redirigida
            sueltos.append(palabra)
    if not patrones:
        patrones, sueltos = sueltos[:1], sueltos[1:]
    return "|".join(patrones), sueltos, filtros


def es_simbolo(patron: str) -> bool:
    """¿Alguna alternativa del patrón es un nombre de código?"""
    limpio = re.sub(r"\\b|\\?[()]|[\^$]", "", patron)
    return any(_SIMBOLO.fullmatch(nombre) for nombre in re.split(r"\\?\|", limpio))


def en_el_codigo(rutas: list[pathlib.Path], filtros: list[str], raiz: pathlib.Path) -> bool:
    """¿Recorre algún directorio de código del checkout, y no solo ficheros ya conocidos?"""
    incluidos = [f for f in filtros if not f.startswith("!")]
    if incluidos and not any(_CODIGO.search(f) for f in incluidos):
        return False
    raiz = raiz.resolve()
    return any(
        ruta.is_dir()
        and ruta.is_relative_to(raiz)
        and not SIN_CODIGO.intersection(ruta.relative_to(raiz).parts)
        for ruta in (r.resolve() for r in rutas)
    )


def busca_simbolo(d: dict[str, object], raiz: pathlib.Path) -> bool:
    """¿La llamada busca un nombre de código por el repo? Es lo que el grafo responde mejor."""
    entrada = d.get("tool_input") or d
    if not isinstance(entrada, dict):
        return False
    cwd = pathlib.Path(str(d.get("cwd") or raiz))
    if d.get("tool_name") == "Grep":
        filtros = [str(entrada[k]) for k in ("glob", "type") if entrada.get(k)]
        ruta = cwd / carpeta(str(entrada.get("path") or "."))
        return es_simbolo(str(entrada.get("pattern", ""))) and en_el_codigo([ruta], filtros, raiz)
    comando = str(entrada.get("command", ""))
    if _CONSULTA_GRAFO.search(comando):  # la misma línea ya le pregunta al grafo
        return False
    for palabras, desde in busquedas(comando, cwd):
        if palabras[0] in POR_NOMBRE:
            continue
        patron, rutas, filtros = argumentos(palabras)
        recorridas = [desde / carpeta(ruta) for ruta in rutas or ["."]]
        if es_simbolo(patron) and en_el_codigo(recorridas, filtros, raiz):
            return True
    return False


_CONSULTA_GRAFO = re.compile(r"\bgraphify\s+(query|path|explain)\b")


def grafo_consultado(transcript: pathlib.Path) -> bool | None:
    """¿Se ha consultado el grafo en la sesión? Por Bash o por una herramienta MCP de graphify.

    Solo mira las llamadas a herramientas (bloques ``tool_use`` del transcript de
    Claude Code), no el texto: este mismo hook y CLAUDE.md citan «graphify
    query», y contarlos daría por consultado lo que no se consultó. ``None`` si
    el transcript no tiene ninguna llamada con esa forma (otro cliente, como
    Codex): sin saber leerlo, no se bloquea.
    """
    reconocido = False
    with transcript.open(encoding="utf-8", errors="replace") as fichero:
        for linea in fichero:
            if "tool_use" not in linea:
                continue
            try:
                contenido = json.loads(linea).get("message", {}).get("content")
            except (ValueError, AttributeError):
                continue
            for bloque in contenido if isinstance(contenido, list) else []:
                if not isinstance(bloque, dict) or bloque.get("type") != "tool_use":
                    continue
                reconocido = True
                if "graphify" in str(bloque.get("name") or ""):
                    return True
                comando = str((bloque.get("input") or {}).get("command") or "")
                if _CONSULTA_GRAFO.search(comando):
                    return True
    return False if reconocido else None


BLOQUEO = (
    "Búsqueda bloqueada: buscas un símbolo por el código, este checkout tiene el "
    "grafo de graphify y en esta sesión todavía no se ha consultado (AGENTS.md §1, "
    "«graphify-first»). Pregúntale primero al grafo: `graphify explain <símbolo>`, "
    '`graphify query "<pregunta>"` o `graphify path <A> <B>`. Tras esa primera '
    "consulta, grep y rg quedan libres."
)


def ya_avisado(session_id: str) -> bool:
    """Marca la sesión como avisada; devuelve si ya lo estaba.

    Sin ``session_id`` (clientes que no lo mandan) no hay dónde recordar nada
    y el aviso sale siempre, como antes.
    """
    if not session_id:
        return False
    limpio = re.sub(r"[^A-Za-z0-9_-]", "", session_id)[:80]
    if not limpio:
        return False
    marca = pathlib.Path(tempfile.gettempdir()) / f"tf-pista-busqueda-{limpio}"
    if marca.exists():
        return True
    marca.touch()
    return False


def es_busqueda(d: dict[str, object]) -> bool:
    """La herramienta Grep siempre busca; en Bash, si el comando empieza una búsqueda."""
    if d.get("tool_name") == "Grep":
        return True
    entrada = d.get("tool_input") or d
    return isinstance(entrada, dict) and bool(
        busquedas(str(entrada.get("command", "")), pathlib.Path())
    )


def cli_arranca() -> bool:
    """¿Está el CLI de graphify en el PATH y se deja ejecutar?"""
    binario = shutil.which("graphify")
    if binario is None:
        return False
    try:
        subprocess.run([binario, "--help"], capture_output=True, timeout=15, check=False)
    except (OSError, subprocess.SubprocessError):
        return False
    return True


def transcripts(d: dict[str, object]) -> list[pathlib.Path]:
    """El transcript de la sesión y, dentro de un subagente, también el suyo."""
    principal = pathlib.Path(str(d.get("transcript_path") or ""))
    rutas = [principal]
    agente = str(d.get("agent_id") or "")
    if principal.name and re.fullmatch(r"[\w-]+", agente):
        # Los subagentes de un workflow guardan el suyo en subagents/workflows/<wf>/.
        rutas.extend((principal.with_suffix("") / "subagents").rglob(f"agent-{agente}.jsonl"))
    if d.get("agent_transcript_path"):
        rutas.append(pathlib.Path(str(d["agent_transcript_path"])))
    return [ruta for ruta in rutas if ruta.is_file()]


def hay_que_bloquear(raiz: pathlib.Path, leidos: list[pathlib.Path]) -> bool:
    """Grafo y CLI disponibles, transcript legible y sin consultar el grafo todavía."""
    if not (raiz / "graphify-out/graph.json").is_file():
        return False
    consultado = [grafo_consultado(ruta) for ruta in leidos]
    # El CLI se prueba al final: tras la primera consulta ya no hace falta lanzarlo.
    return False in consultado and True not in consultado and cli_arranca()


try:
    d = json.load(sys.stdin)
    session_id = str(d.get("session_id") or "")
    cwd = str(d.get("cwd") or "")
    busca = es_busqueda(d)
except Exception:
    busca = False
    session_id = ""
    cwd = ""

bloquear = False
try:
    raiz = raiz_del_checkout(cwd)
    bloquear = busca and busca_simbolo(d, raiz) and hay_que_bloquear(raiz, transcripts(d))
except Exception:
    bloquear = False  # un hook roto no bloquea el trabajo
if bloquear:
    if isinstance(sys.stderr, io.TextIOWrapper):
        sys.stderr.reconfigure(encoding="utf-8")  # cp1252 en Windows rompe los acentos
    print(BLOQUEO, file=sys.stderr)
    sys.exit(2)

try:
    if busca and not ya_avisado(session_id):
        raiz = raiz_del_checkout(cwd)
        # Sin CLI queda el MCP sobre graph.json; un CLI que no arranca no sirve de nada.
        hay_grafo = (raiz / "graphify-out/graph.json").is_file() and (
            shutil.which("graphify") is None or cli_arranca()
        )
        hay_mapa = (raiz / "scripts/code_map.py").is_file()
        mensaje = CON_GRAFO if hay_grafo else SIN_GRAFO if hay_mapa else ""
        if mensaje:
            print(
                json.dumps(
                    {
                        "hookSpecificOutput": {
                            "hookEventName": "PreToolUse",
                            "additionalContext": mensaje,
                        }
                    }
                )
            )
except Exception:
    pass
