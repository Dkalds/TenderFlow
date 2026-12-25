"""Verifica que las instrucciones de agentes describan el repo real.

Valida, sobre `AGENTS.md`, `CLAUDE.md`, `.github/copilot-instructions.md`,
`docs/AGENT_PLAYBOOK.md` y las configs de cada
herramienta (`.claude/`, `.agents/`, `.codex/`, `.opencode/`):

1. Todo `make <target>` citado existe en el Makefile.
2. Todo slash-command citado existe en `.claude/commands/`.
3. Los skills nombrados en CLAUDE.md existen en `.claude/skills/` y son
   invocables por el modelo.
4. `.claude/skills/` y `.agents/skills/` contienen todo lo que declara
   `skills-lock.json` (los dos árboles no divergen) y su `verifiedHash`
   coincide con el contenido instalado (detecta tamperizado o un lock
   desactualizado; ver `scripts/update_skills_lock_hashes.py`). Cada skill
   también declara `trust` (`first-party`/`community`; ver
   `scripts/classify_skill_trust.py`). Un skill compilado por herramienta
   declara `harnessVariants` (un hash por árbol) en vez de `verifiedHash`.
   Los ficheros ignorados por git no entran en el hash.
5. Toda ruta del repo citada entre backticks o como link markdown existe.
6. Los hooks apuntan a scripts existentes y sin rutas absolutas de una máquina.
7. Los comandos de `.claude/commands/` y sus copias
   `.agents/skills/source-command-*/` no divergen.
8. No hay wikilinks de Obsidian en el cuerpo de `docs/` ni de las
   instrucciones (GitHub no los renderiza; van como links markdown relativos),
   ni anidados dentro de links markdown. El frontmatter sí los admite: dentro
   de una propiedad es el único formato que Obsidian reconoce como link.
9. Codex lanza los hooks de `.claude/hooks/` (no hay copia en `.codex/hooks/`)
   y los plugins OpenCode existen.
10. No se introducen markers pytest manuales de categoría —ni como decorador
    ni vía `pytestmark`— fuera de las excepciones históricas congeladas.
11. Cada regla de `.claude/rules/` declara `paths:` y todos sus patrones casan
    con algún fichero (uno que no casa es una regla que no se carga nunca).
12. Lo que se carga en cada sesión (`AGENTS.md` + `CLAUDE.md`) cabe en
    `TOPE_SIEMPRE_CARGADO`.
13. `skillOverrides` de `.claude/settings.json` nombra skills instalados.

Uso: python scripts/check_agent_docs.py [--verbose]
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import re
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

INSTRUCTION_FILES = [
    "AGENTS.md",
    "CLAUDE.md",
    "web/AGENTS.md",
    ".github/copilot-instructions.md",
    "docs/AGENT_PLAYBOOK.md",
    "docs/windows-happy-path.md",
    ".agents/rules/graphify.md",
    ".agents/workflows/graphify.md",
]

# Documentacion de arquitectura y contrato: no son instrucciones de agente, pero
# un humano las lee para decidir donde tocar y hasta 2026-09 nadie verificaba las
# rutas que citan (C9.2 del plan complementario). Solo entran en check_paths: no
# declaran targets de Make ni hooks, asi que el resto de controles no aplica.
DOCS_ARQUITECTURA = [
    "docs/api-design.md",
    "docs/c4-architecture.md",
]

# Bytes. Se paga en el contexto de todas las sesiones, y una instrucción se pierde
# en un fichero largo. Lo de un área va en `.claude/rules/`: el tope no se sube
# para que quepa.
TOPE_SIEMPRE_CARGADO = 16_000
SIEMPRE_CARGADO = ("AGENTS.md", "CLAUDE.md")

COMMANDS_DIR = ROOT / ".claude/commands"
CLAUDE_SKILLS = ROOT / ".claude/skills"
AGENTS_SKILLS = ROOT / ".agents/skills"
AGENTS_SKILL_PREFIX_ALLOWLIST = ("source-command-",)

VALID_TRUST_LEVELS = frozenset({"first-party", "community"})

CATEGORY_MARKERS = frozenset({"unit", "integration", "e2e", "property", "load"})
MANUAL_CATEGORY_MARKER_ALLOWLIST = frozenset(
    {
        ("tests/test_integration_e2e.py", "integration", "TestE2EPipelineToDatabase"),
        ("tests/test_integration_e2e.py", "integration", "TestE2EHistoryTracking"),
        ("tests/test_integration_e2e.py", "integration", "TestE2EDataLoader"),
        ("tests/test_integration_e2e.py", "integration", "TestE2EFilters"),
        ("tests/test_integration_e2e.py", "integration", "TestE2EKpiPrecompute"),
        ("tests/test_integration_e2e.py", "integration", "TestE2ERateLimiting"),
    }
)

# Tokens que parecen slash-command pero no lo son.
SLASH_ALLOWLIST = {"/api", "/ask", "/me", "/competitive", "/analytics", "/graphify"}

# Rutas citadas que son ejemplos, plantillas o artefactos generados, no
# archivos reales del árbol.
#
# `tests/test_docs_paths.py` mantiene la lista gemela para la documentación de
# arquitectura: lo que se añada aquí por ser un artefacto hay que mirarlo allí
# también, porque los dos verificadores recorren `docs/api-design.md`.
PATH_ALLOWLIST = {
    "graphify-out/wiki/index.md",  # lo genera el CLI, opcional
    "graphify-out/wiki/",
    "graphify-out/GRAPH_REPORT.md",
    "graphify-out/.graph_stale",
    "graphify-out/graph.json",
    # Los produce `make openapi` (`scripts/export_openapi.py`) y están en
    # .gitignore: en un checkout limpio no existen.
    "api/openapi.json",
    "api/openapi-public.json",
}

ABSOLUTE_PATH_PATTERNS = [
    re.compile(r"[A-Za-z]:\\\\"),  # C:\... escapado en JSON
    re.compile(r"[A-Za-z]:\\[A-Za-z]"),  # C:\...
    re.compile(r"/Users/[A-Za-z0-9._-]+/"),
    re.compile(r"/home/[A-Za-z0-9._-]+/"),
]

BACKTICK = re.compile(r"`([^`\n]+)`")
LINK_TARGET = re.compile(r"\]\(([^)\s]+)\)")
# `[[nota]]`, `[[nota#sección|texto]]` y el embed `![[nota]]`. El destino tiene
# que llevar una letra y ningún carácter de código: `[[1]]` o `[["a", "b"]]` son
# listas de Python citadas en un bloque indentado, no links.
WIKILINK = re.compile(
    r"!?\[\[([^\[\]\n|#\"'(),=]*[A-Za-z][^\[\]\n|#\"'(),=]*)(?:[#|][^\[\]\n]*)?\]\]"
)
FRONTMATTER_BLOCK = re.compile(r"\A---\r?\n.*?\r?\n---\r?\n", re.S)
FENCED_CODE = re.compile(r"^(```|~~~).*?^\1[^\n]*$", re.S | re.M)
MAKE_CALL = re.compile(r"\bmake\s+([a-z][a-z0-9-]*)(?![a-z0-9*-])")
HOOK_SCRIPT = re.compile(r"(\.claude|\.codex)/hooks/([\w-]+\.py)")
RULE_PATH = re.compile(r'^  - "([^"]+)"', re.MULTILINE)
FRONTMATTER_NAME = re.compile(r"^name:\s*[\"']?([^\"'\n]+)[\"']?", re.MULTILINE)

errors: list[str] = []
warnings: list[str] = []


def fail(where: str, msg: str) -> None:
    errors.append(f"{where}: {msg}")


def warn(where: str, msg: str) -> None:
    warnings.append(f"{where}: {msg}")


def read(rel: str) -> str:
    p = ROOT / rel
    return p.read_text(encoding="utf-8") if p.exists() else ""


def rule_files() -> list[str]:
    return sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / ".claude/rules").rglob("*.md"))


def make_targets() -> set[str]:
    text = read("Makefile")
    return set(re.findall(r"^([a-z][a-z0-9-]*):", text, re.MULTILINE))


def looks_like_path(token: str) -> bool:
    if any(c in token for c in "*?{}<>$ |"):
        return False
    if token.startswith(("http", "mailto:", "#")):
        return False
    # `/exports/calendario.ics`, `/watchlist/feed.xml`: rutas HTTP, no ficheros.
    # Las rutas del repositorio se citan siempre relativas a la raíz.
    if token.startswith("/"):
        return False
    # Dependencias instaladas: existen o no según el entorno, no según el doc.
    if token.startswith("node_modules/") or "/node_modules/" in token:
        return False
    # `competitive/`, `wiki/`: un solo segmento, se lee relativo al paquete que
    # menciona la prosa alrededor. No es una ruta resoluble desde la raíz.
    if "/" not in token.rstrip("/"):
        return False
    return bool(re.search(r"\.[a-z]{1,5}$", token) or token.endswith("/"))


def check_make_targets(targets: set[str]) -> None:
    sources = [
        *INSTRUCTION_FILES,
        *rule_files(),
        *(f".claude/commands/{p.name}" for p in sorted(COMMANDS_DIR.glob("*.md"))),
    ]
    for rel in sources:
        for target in set(MAKE_CALL.findall(read(rel))):
            if target not in targets:
                fail(rel, f"cita `make {target}`, que no existe en el Makefile")


def check_slash_commands() -> None:
    available = {f"/{p.stem}" for p in COMMANDS_DIR.glob("*.md")}
    for rel in [*INSTRUCTION_FILES, *rule_files()]:
        for token in set(BACKTICK.findall(read(rel))):
            name = token.split()[0]
            if not re.fullmatch(r"/[a-z][a-z0-9-]*", name):
                continue
            if name in SLASH_ALLOWLIST or name in available:
                continue
            fail(rel, f"cita el slash-command `{name}`, que no existe en .claude/commands/")


def skill_overrides() -> dict[str, str]:
    texto = read(".claude/settings.json")
    overrides: dict[str, str] = json.loads(texto).get("skillOverrides", {}) if texto else {}
    return overrides


def check_skill_overrides() -> None:
    for name in skill_overrides():
        if not (CLAUDE_SKILLS / name / "SKILL.md").exists():
            fail(
                ".claude/settings.json", f"`skillOverrides` nombra `{name}`, que no está instalado"
            )


def check_rules() -> None:
    for rel in rule_files():
        cabecera = FRONTMATTER_BLOCK.match(read(rel))
        patrones = RULE_PATH.findall(cabecera.group(0)) if cabecera else []
        if not patrones:
            fail(rel, "no declara `paths:`; sin él se carga en todas las sesiones")
        for patron in patrones:
            if next(ROOT.glob(patron), None) is None:
                fail(rel, f"el patrón `{patron}` de `paths:` no casa con ningún fichero")


def check_always_loaded_size() -> None:
    total = sum(len(read(rel).encode("utf-8")) for rel in SIEMPRE_CARGADO)
    if total > TOPE_SIEMPRE_CARGADO:
        fail(
            " + ".join(SIEMPRE_CARGADO),
            f"{total} bytes, por encima del tope de {TOPE_SIEMPRE_CARGADO}: llevá lo que sea "
            "de un área a .claude/rules/ y los procedimientos al playbook",
        )


def skill_is_model_invocable(skill_dir: Path) -> bool:
    if skill_overrides().get(skill_dir.name) in {"user-invocable-only", "off"}:
        return False
    text = (skill_dir / "SKILL.md").read_text(encoding="utf-8", errors="replace")
    head = text.split("---", 2)[1] if text.startswith("---") else ""
    return "disable-model-invocation: true" not in head


def contenido_normalizado(path: Path) -> bytes:
    """Bytes del fichero con los finales de línea llevados a LF.

    Sin esto la comprobación depende del sistema operativo en el que se ejecute,
    y en Windows falla siempre. ``.gitattributes`` declara ``* text=auto
    eol=lf``, así que LF es la forma canónica del repo y es lo que hay en el
    índice (``git ls-files --eol`` da ``i/lf`` para los 325 ficheros de skills);
    pero una copia de trabajo en Windows puede quedarse con CRLF, y entonces
    comparar bytes crudos reporta como «divergentes» ficheros que en git son
    **el mismo blob** — verificado: ``.claude/hooks/pretooluse_edit_stale.py`` y
    su gemelo de ``.codex`` tienen hashes de blob idénticos y sólo difieren en
    los 31 bytes de sus retornos de carro.

    Que la comparación sea de bytes es correcto (un cambio real de contenido
    tiene que saltar); lo que no lo es, es que el resultado dependa de cómo
    hizo el checkout cada máquina. Normalizar no relaja nada en Linux, donde
    los ficheros ya están en LF: los hashes que produce son los mismos, así que
    los ``verifiedHash`` ya guardados en ``skills-lock.json`` siguen valiendo.
    """
    return path.read_bytes().replace(b"\r\n", b"\n")


def ficheros_versionables(root: Path) -> list[Path]:
    """Los ficheros bajo ``root`` que git versiona o versionaría.

    Un skill puede traer ficheros que no se commitean: el binario que
    `impeccable` descarga en ``scripts/bin/`` pesa ~20 MB y está en
    `.gitignore`. Si entrara en el hash, el lock dependería de si esa máquina
    ya lo descargó. Fuera de un repo git (los tests) se recorre el árbol.
    """
    try:
        proc = subprocess.run(
            ["git", "ls-files", "-z", "-co", "--exclude-standard", "--", "."],  # noqa: S607 -- git del PATH, argumentos fijos
            cwd=root,
            capture_output=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return sorted(path for path in root.rglob("*") if path.is_file())
    rutas = {root / rel for rel in proc.stdout.decode("utf-8").split("\0") if rel}
    return sorted(path for path in rutas if path.is_file())


def tree_hashes(root: Path) -> dict[str, str]:
    """Return stable SHA-256 hashes for every versionable file below ``root``.

    «Stable» incluye *entre plataformas*: ver :func:`contenido_normalizado`, y
    *entre máquinas*: ver :func:`ficheros_versionables`.
    """
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(contenido_normalizado(path)).hexdigest()
        for path in ficheros_versionables(root)
    }


def combined_hash(file_hashes: dict[str, str]) -> str:
    """Return one deterministic hash for a skill tree from its per-file hashes.

    Self-computed and self-verified: unrelated to the `computedHash` field that
    the external `skills add` CLI writes at install time (undocumented,
    proprietary algorithm we cannot reproduce). This one we generate and check
    ourselves via `scripts/update_skills_lock_hashes.py`.
    """
    manifest = "".join(f"{rel}:{file_hashes[rel]}\n" for rel in sorted(file_hashes))
    return hashlib.sha256(manifest.encode("utf-8")).hexdigest()


def check_claude_skills() -> None:
    """Valida los nombres de skill citados en frases que hablan de skills."""
    sentences = [s for s in re.split(r"(?<=[.:])\s", read("CLAUDE.md")) if "skill" in s.lower()]
    if not sentences:
        warn("CLAUDE.md", "no menciona skills; no se validó ningún nombre")
        return
    for sentence in sentences:
        # Los skills de referencia se nombran en la frase que explica por qué no
        # se invocan; ahí `disable-model-invocation: true` es esperado.
        reference_only = "disable-model-invocation" in sentence
        # Una frase que afirma que un skill NO existe se valida al revés: si
        # alguien lo crea, la afirmación pasa a ser falsa y hay que actualizarla.
        negated = "no existe" in sentence.lower()
        for token in BACKTICK.findall(sentence):
            if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", token):
                continue
            skill = CLAUDE_SKILLS / token
            exists = (skill / "SKILL.md").exists()
            if negated:
                if exists:
                    fail(
                        "CLAUDE.md",
                        f"afirma que el skill `{token}` no existe, pero .claude/skills/{token} sí está",
                    )
            elif not exists:
                fail("CLAUDE.md", f"nombra el skill `{token}`, que no existe en .claude/skills/")
            elif not reference_only and not skill_is_model_invocable(skill):
                fail(
                    "CLAUDE.md",
                    f"presenta `{token}` como invocable, pero tiene disable-model-invocation: true "
                    "o `skillOverrides` se lo oculta al modelo",
                )


def check_trust(name: str, entry: dict[str, object]) -> None:
    trust = entry.get("trust")
    if trust is None:
        fail(
            "skills-lock.json",
            f"`{name}` no tiene `trust` (first-party/community); corré "
            "`python scripts/classify_skill_trust.py`",
        )
    elif trust not in VALID_TRUST_LEVELS:
        fail(
            "skills-lock.json",
            f"`{name}` tiene `trust` inválido ({trust!r}); debe ser first-party o community",
        )


def check_harness_variants(name: str, entry: dict[str, object]) -> None:
    """Un skill que el instalador compila distinto para cada herramienta.

    `impeccable` escribe en `.agents/skills/` otra variante que en
    `.claude/skills/` (rutas, `$impeccable` en vez de `/impeccable`, la
    herramienta de preguntas de Codex, subagentes `.toml`): igualarlas daría a
    cada cliente instrucciones de otro. Para esos skills el lock guarda en
    `harnessVariants` un hash por árbol, y lo que se verifica es que cada árbol
    siga siendo el que se instaló; los dos árboles obligatorios siguen siéndolo.
    """
    variants = entry["harnessVariants"]
    if not isinstance(variants, dict):
        fail("skills-lock.json", f"`{name}`: `harnessVariants` debe ser un objeto árbol → hash")
        return
    for tree in (CLAUDE_SKILLS, AGENTS_SKILLS):
        rel = tree.relative_to(ROOT).as_posix()
        if rel not in variants:
            fail("skills-lock.json", f"`{name}`: `harnessVariants` no incluye {rel}")
    for rel, locked_hash in sorted(variants.items()):
        skill_dir = ROOT / rel / name
        if not (skill_dir / "SKILL.md").exists():
            fail("skills-lock.json", f"declara `{name}` en {rel}/ pero no está instalado ahí")
            continue
        if combined_hash(tree_hashes(skill_dir)) != locked_hash:
            fail(
                "skills-lock.json",
                f"`{name}` cambió de contenido en {rel}/ sin actualizar `harnessVariants` "
                "(revisá el cambio y corré `python scripts/update_skills_lock_hashes.py`)",
            )


def check_skill_trees() -> None:
    lock_path = ROOT / "skills-lock.json"
    if not lock_path.exists():
        return
    lock = json.loads(lock_path.read_text(encoding="utf-8")).get("skills", {})
    locked_names = set(lock)
    for name in sorted(lock):
        if "harnessVariants" in lock[name]:
            check_harness_variants(name, lock[name])
            check_trust(name, lock[name])
            continue
        skill_dirs = [tree / name for tree in (CLAUDE_SKILLS, AGENTS_SKILLS)]
        for skill_dir in skill_dirs:
            if not (skill_dir / "SKILL.md").exists():
                fail(
                    "skills-lock.json",
                    f"declara `{name}` pero falta en {skill_dir.parent.relative_to(ROOT)}/ "
                    "(los dos árboles deben coincidir)",
                )
        if all((skill_dir / "SKILL.md").exists() for skill_dir in skill_dirs):
            claude_hashes, agents_hashes = (tree_hashes(skill_dir) for skill_dir in skill_dirs)
            if claude_hashes != agents_hashes:
                differing = sorted(
                    path
                    for path in claude_hashes.keys() | agents_hashes.keys()
                    if claude_hashes.get(path) != agents_hashes.get(path)
                )
                fail(
                    "skills-lock.json",
                    f"el skill `{name}` diverge entre .claude/skills y .agents/skills "
                    f"({len(differing)} archivo/s), p.ej.: {differing[0]}",
                )
            verified = combined_hash(claude_hashes)
            locked_hash = lock[name].get("verifiedHash")
            if locked_hash is None:
                fail(
                    "skills-lock.json",
                    f"`{name}` no tiene `verifiedHash`; corré "
                    "`python scripts/update_skills_lock_hashes.py`",
                )
            elif locked_hash != verified:
                fail(
                    "skills-lock.json",
                    f"`{name}` cambió de contenido sin actualizar `verifiedHash` en el lock "
                    "(revisá el cambio y corré `python scripts/update_skills_lock_hashes.py`)",
                )
            check_trust(name, lock[name])
    for tree in (CLAUDE_SKILLS, AGENTS_SKILLS):
        installed = {path.parent.name for path in tree.glob("*/SKILL.md")}
        extras = installed - locked_names
        if tree == AGENTS_SKILLS:
            extras = {name for name in extras if not name.startswith(AGENTS_SKILL_PREFIX_ALLOWLIST)}
        for name in sorted(extras):
            fail(
                "skills-lock.json",
                f"{tree.relative_to(ROOT)}/{name} no está declarado en el lock "
                "ni es un skill local permitido",
            )
    reported: set[str] = set()
    for tree in (CLAUDE_SKILLS, AGENTS_SKILLS):
        for skill in sorted(tree.glob("*/SKILL.md")):
            declared = FRONTMATTER_NAME.search(skill.read_text(encoding="utf-8", errors="replace"))
            name = declared.group(1).strip() if declared else skill.parent.name
            if name != skill.parent.name and skill.parent.name not in reported:
                reported.add(skill.parent.name)
                warn(
                    f"skills/{skill.parent.name}",
                    f"frontmatter name '{name}' != directorio (vendored upstream; el modelo lo indexa por frontmatter)",
                )


def check_paths() -> None:
    for rel in [*INSTRUCTION_FILES, *rule_files(), *DOCS_ARQUITECTURA]:
        text = read(rel)
        base = (ROOT / rel).parent
        for token in set(BACKTICK.findall(text)):
            token = token.strip().rstrip(",.;:")
            if not looks_like_path(token) or token in PATH_ALLOWLIST:
                continue
            if not (ROOT / token).exists():
                fail(rel, f"cita la ruta `{token}`, que no existe")
        for target in set(LINK_TARGET.findall(text)):
            target = target.split("#")[0]
            if not target or target.startswith(("http", "mailto:")) or "*" in target:
                continue
            if not (base / target).exists():
                fail(rel, f"link roto: {target}")


def check_hooks_and_absolute_paths() -> None:
    configs = [
        ".claude/settings.json",
        ".codex/hooks.json",
        ".opencode/opencode.json",
        *INSTRUCTION_FILES,
        *rule_files(),
    ]
    for rel in configs:
        text = read(rel)
        if not text:
            continue
        for pattern in ABSOLUTE_PATH_PATTERNS:
            if pattern.search(text):
                fail(
                    rel,
                    "contiene una ruta absoluta de una máquina concreta (usá la variable de proyecto)",
                )
                break
        for tool_dir, script in set(HOOK_SCRIPT.findall(text)):
            if not (ROOT / tool_dir / "hooks" / script).exists():
                fail(rel, f"referencia el hook {tool_dir}/hooks/{script}, que no existe")
    for rel in (".claude/settings.json", ".codex/hooks.json"):
        text = read(rel)
        if text and "python" in text and "hooks/" not in text:
            warn(rel, "define hooks sin apuntar a .../hooks/*.py")


def check_hook_parity() -> None:
    """Un solo árbol de hooks: `.codex/hooks.json` apunta a `.claude/hooks/`."""
    for copia in sorted((ROOT / ".codex/hooks").glob("*.py")):
        fail("hooks", f"`.codex/hooks/{copia.name}` es una copia: el hook vive en .claude/hooks/")


def check_opencode_plugins() -> None:
    config_path = ROOT / ".opencode/opencode.json"
    if not config_path.exists():
        return
    try:
        config = json.loads(config_path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        fail(".opencode/opencode.json", f"JSON inválido: {exc.msg}")
        return
    plugins = config.get("plugin", [])
    if not isinstance(plugins, list):
        fail(".opencode/opencode.json", "`plugin` debe ser una lista")
        return
    for plugin in plugins:
        if not isinstance(plugin, str) or not (ROOT / plugin).is_file():
            fail(".opencode/opencode.json", f"referencia un plugin inexistente: {plugin!r}")


def check_command_copies() -> None:
    for command in sorted(COMMANDS_DIR.glob("*.md")):
        copy = AGENTS_SKILLS / f"source-command-{command.stem}/SKILL.md"
        if not copy.exists():
            fail(
                command.relative_to(ROOT).as_posix(),
                f"falta la copia portable {copy.relative_to(ROOT).as_posix()}",
            )
            continue
        body = command.read_text(encoding="utf-8").split("---", 2)[-1].strip()
        copy_text = copy.read_text(encoding="utf-8")
        marker = "## Command Template"
        if marker not in copy_text:
            fail(
                copy.relative_to(ROOT).as_posix(),
                f"no contiene la sección canónica `{marker}`",
            )
            continue
        copy_body = copy_text.split(marker, 1)[1].strip()
        if copy_body != body:
            fail(
                copy.relative_to(ROOT).as_posix(),
                f"divergió de {command.relative_to(ROOT).as_posix()} "
                "(el cuerpo debe coincidir exactamente)",
            )


def docs_markdown() -> list[Path]:
    """Los `.md` de `docs/` que git versiona o versionaría.

    No basta con `rglob`: `docs/codegraph/` (el vault que se genera desde el
    grafo de graphify, miles de notas hechas de wikilinks) y los borradores
    `Sin título*` de Obsidian están en `.gitignore`, pero existen en la máquina
    de quien los genera, y el hook de pre-commit fallaría ahí por ficheros que
    nunca llegan al repo. Fuera de un repo git (los tests) se recorre el árbol.
    """
    try:
        proc = subprocess.run(
            ["git", "ls-files", "-z", "-co", "--exclude-standard", "--", "docs"],  # noqa: S607 -- git del PATH, argumentos fijos
            cwd=ROOT,
            capture_output=True,
            check=True,
        )
    except (OSError, subprocess.CalledProcessError):
        return sorted((ROOT / "docs").rglob("*.md"))
    rutas = {ROOT / rel for rel in proc.stdout.decode("utf-8").split("\0") if rel.endswith(".md")}
    return sorted(path for path in rutas if path.is_file())


def _sin_frontmatter_ni_codigo(text: str) -> str:
    """El texto con el frontmatter y el código tapados, sin mover los saltos de línea."""

    def tapar(m: re.Match[str]) -> str:
        return re.sub(r"[^\n]", " ", m.group(0))

    text = FRONTMATTER_BLOCK.sub(tapar, text, count=1)
    text = FENCED_CODE.sub(tapar, text)
    return BACKTICK.sub(tapar, text)


def check_wikilinks() -> None:
    files = [ROOT / rel for rel in [*INSTRUCTION_FILES, *rule_files()]] + docs_markdown()
    for path in files:
        if not path.exists():
            continue
        rel = path.relative_to(ROOT).as_posix()
        text = path.read_text(encoding="utf-8")
        for target in LINK_TARGET.findall(text):
            if "[[" in target:
                fail(rel, f"wikilink anidado dentro de un link markdown: {target}")
        cuerpo = _sin_frontmatter_ni_codigo(text)
        for m in WIKILINK.finditer(cuerpo):
            linea = cuerpo.count("\n", 0, m.start()) + 1
            fail(
                f"{rel}:{linea}",
                f"wikilink en el cuerpo: {m.group(0)}. GitHub no lo renderiza: usá un link "
                "markdown relativo (en Obsidian, desactivá «Use [[Wikilinks]]»; ver "
                "docs/runbooks/obsidian.md). En el frontmatter sí se admiten.",
            )


def _category_marker(node: ast.AST) -> str | None:
    expression = node.func if isinstance(node, ast.Call) else node
    if not isinstance(expression, ast.Attribute) or expression.attr not in CATEGORY_MARKERS:
        return None
    mark = expression.value
    if not isinstance(mark, ast.Attribute) or mark.attr != "mark":
        return None
    if not isinstance(mark.value, ast.Name) or mark.value.id != "pytest":
        return None
    return expression.attr


def _sentencias_del_ambito(nodo: ast.AST) -> Iterator[ast.stmt]:
    """Sentencias que se ejecutan en el ámbito de ``nodo``: el módulo o una clase.

    Entra en los bloques ``if``/``try``/``with``/…, porque lo que se asigna ahí
    sigue siendo un atributo del módulo o de la clase; no entra en funciones ni
    en clases anidadas, que tienen su propio ámbito.
    """
    for hijo in ast.iter_child_nodes(nodo):
        if isinstance(hijo, ast.stmt):
            yield hijo
        if not isinstance(hijo, (ast.expr, ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            yield from _sentencias_del_ambito(hijo)


def _markers_de_pytestmark(tree: ast.Module) -> Iterator[tuple[str, str]]:
    """``(marker, ámbito)`` de cada marker de categoría asignado a ``pytestmark``.

    Es la vía de marcar que no pasa por un decorador: pytest aplica lo que
    contenga ``pytestmark`` a todos los tests del módulo o de la clase. Y rompe
    lo mismo que el decorador: ``pytest_collection_modifyitems``
    (``tests/conftest.py``) no infiere nada para un test que ya trae categoría,
    así que un ``pytestmark = pytest.mark.unit`` deja en ``unit`` incluso al
    test que abre Postgres, que el auto-marking habría pasado a ``integration``.

    El ámbito es el nombre de la clase, o ``<module>`` para el módulo.
    """
    ambitos: list[tuple[str, ast.AST]] = [("<module>", tree)]
    ambitos += [(node.name, node) for node in ast.walk(tree) if isinstance(node, ast.ClassDef)]
    for ambito, nodo in ambitos:
        for sentencia in _sentencias_del_ambito(nodo):
            if isinstance(sentencia, ast.Assign):
                destinos = sentencia.targets
            elif isinstance(sentencia, (ast.AnnAssign, ast.AugAssign)):
                destinos = [sentencia.target]
            else:
                continue
            if sentencia.value is None or not any(
                isinstance(destino, ast.Name) and destino.id == "pytestmark" for destino in destinos
            ):
                continue
            # Toda la expresión y no solo sus elementos: además de un mark o una
            # lista, `pytestmark` puede ser una concatenación (`[...] + COMUNES`).
            for expresion in ast.walk(sentencia.value):
                marker = _category_marker(expresion)
                if marker is not None:
                    yield marker, ambito


def check_manual_test_markers() -> None:
    found: set[tuple[str, str, str]] = set()
    tests_dir = ROOT / "tests"
    if not tests_dir.exists():
        return
    for path in sorted(tests_dir.rglob("*.py")):
        rel = path.relative_to(ROOT).as_posix()
        try:
            tree = ast.parse(path.read_text(encoding="utf-8"), filename=rel)
        except SyntaxError as exc:
            fail(rel, f"no se pudo analizar para markers manuales: {exc.msg}")
            continue
        for node in ast.walk(tree):
            if not isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for decorator in node.decorator_list:
                marker = _category_marker(decorator)
                if marker is not None:
                    found.add((rel, marker, node.name))
        for marker, scope in _markers_de_pytestmark(tree):
            found.add((rel, marker, scope))

    for rel, marker, scope in sorted(found - MANUAL_CATEGORY_MARKER_ALLOWLIST):
        fail(
            rel,
            f"{scope} introduce `pytest.mark.{marker}` manual; renombrá el test para usar auto-marking",
        )
    for rel, marker, scope in sorted(MANUAL_CATEGORY_MARKER_ALLOWLIST - found):
        fail(
            "marker allowlist",
            f"la excepción `{rel}:{scope}` (`{marker}`) ya no existe; eliminála del ratchet",
        )


def check_scopes_doc() -> None:
    """La matriz de scopes de `docs/api-design.md` la genera `gen_scopes_doc.py`.

    Se invoca en subproceso porque importar `api.app` desde aqui arrastraria
    FastAPI y sus dependencias a un script que hoy corre en pre-commit sin
    ellas. Si el import falla (entorno sin dependencias de API), es un warning:
    un control que no se pudo ejecutar no es un control verde, pero tampoco un
    fallo del documento.

    El subproceso hereda `ENV=dev` cuando el entorno no trae ninguno. Sin eso,
    `config/settings.py` asume `prod` y exige `SIGNING_KEY`, asi que en
    pre-commit —que corre con el entorno limpio— el control moria antes de mirar
    el documento y reportaba un traceback de arranque como si la matriz de
    scopes estuviera desfasada. Este script solo necesita la tabla de rutas: no
    firma nada.
    """
    script = ROOT / "scripts" / "gen_scopes_doc.py"
    if not script.exists():
        fail("scripts/gen_scopes_doc.py", "no existe; docs/api-design.md quedaria sin generar")
        return
    entorno = {**os.environ}
    entorno.setdefault("ENV", "dev")
    proc = subprocess.run(
        [sys.executable, str(script), "--check"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        # Explícito: en Windows `text=True` decodifica con la codepage local y
        # el log estructurado del arranque de la API —que lleva acentos y flechas—
        # reventaba el hilo lector con un `UnicodeDecodeError`. La excepción salía
        # por stderr y la salida capturada quedaba vacía, así que las ramas de
        # abajo que buscan `ValidationError` o `ModuleNotFoundError` no
        # encontraban nada y el fallo se leía como «la matriz está desfasada».
        encoding="utf-8",
        errors="replace",
        env=entorno,
    )
    if proc.returncode == 0:
        return
    salida = (proc.stderr or proc.stdout).strip()
    if "ModuleNotFoundError" in salida or "ImportError" in salida:
        warn(
            "docs/api-design.md",
            "no se pudo verificar la matriz de scopes (faltan dependencias de la API)",
        )
        return
    if "ValidationError" in salida:
        # Un settings que no valida es un problema del entorno, no del doc.
        warn(
            "docs/api-design.md",
            "no se pudo verificar la matriz de scopes (config/settings.py no valida en este entorno)",
        )
        return
    # La primera línea de la salida suele ser una traza JSON del arranque de la
    # app, no el motivo: reportarla convertía «la matriz está desfasada» en
    # `{"event": "brotli_compression_enabled", …}`, que no dice qué hacer. Se
    # busca la última línea que no sea JSON estructurado.
    utiles = [
        linea
        for linea in salida.splitlines()
        if linea.strip() and not linea.lstrip().startswith("{")
    ]
    fail("docs/api-design.md", utiles[-1] if utiles else "matriz de scopes desfasada")


def main() -> int:
    verbose = "--verbose" in sys.argv
    targets = make_targets()
    check_make_targets(targets)
    check_slash_commands()
    check_claude_skills()
    check_skill_overrides()
    check_rules()
    check_always_loaded_size()
    check_skill_trees()
    check_paths()
    check_scopes_doc()
    check_hooks_and_absolute_paths()
    check_hook_parity()
    check_opencode_plugins()
    check_command_copies()
    check_wikilinks()
    check_manual_test_markers()

    for w in warnings:
        print(f"WARN  {w}")
    for e in errors:
        print(f"ERROR {e}")

    if errors:
        print(f"\n{len(errors)} problema/s en las instrucciones de agentes.")
        return 1
    if verbose:
        print(f"Targets del Makefile conocidos: {len(targets)}")
    print(f"Instrucciones de agentes consistentes ({len(warnings)} warning/s).")
    return 0


if __name__ == "__main__":
    sys.exit(main())
