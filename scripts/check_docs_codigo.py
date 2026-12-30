#!/usr/bin/env python3
"""Lo que la documentación viva cita del código tiene que existir.

``check_agent_docs.py`` y ``tests/test_docs_paths.py`` comprueban rutas y
enlaces, y nadie comprobaba lo demás: el playbook mandaba usar
``Depends(get_api_key)`` meses después de que esa función desapareciera, y dos
runbooks de incidentes importaban funciones inexistentes. Quien sigue un
documento al pie de la letra —un agente siempre lo hace— no lo descubre hasta
que falla, y en un incidente ya es tarde.

Mira los documentos que describen el estado actual (``README.md``, ``docs/``,
``.claude/rules/`` y ``.claude/commands/``) y falla si uno cita:

* un ``from <paquete del repo> import X`` cuyo módulo o cuyo nombre no existe;
* ``ruta.py::Simbolo`` o ``paquete.modulo.simbolo`` que no se resuelve;
* un fichero del repo que no está;
* un ``Depends(x)`` de algo que nadie define;
* un ``make <target>`` que no está en el Makefile;
* SQL con marcadores ``?``: psycopg usa ``%s`` y el comando fallaría;
* una alerta («Alerta `nombre`», «Logs con `nombre`») que nada emite.

Y, al revés, si un comentario o docstring del código manda a un documento de
``docs/`` o a un ``.py`` que ya no existe, o cita un código interno (``S2.1``,
``D16``) que ``docs/codigos-internos.md`` no define.

Fuera quedan los documentos que cuentan una decisión en su fecha (ADR, RFC,
planes) y el backlog, que habla de lo que aún no existe.

Uso: ``python scripts/check_docs_codigo.py``
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from functools import cache
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]

PAQUETES = (
    "api",
    "config",
    "db",
    "llm",
    "mcp_server",
    "observability",
    "scheduler",
    "scraper",
    "scripts",
    "services",
    "shared",
)

#: Documentos con fecha: cuentan lo que había, no lo que hay.
HISTORICOS = (
    "docs/adr/",
    "docs/rfc/",
    "docs/plans/",
    "docs/IMPROVEMENT_BACKLOG.md",
    "docs/UX_AUDIT.md",
)

#: Rutas que genera un comando y no están en un checkout limpio.
GENERADAS = ("graphify-out/", "data/", "api/openapi", "web/.next/", "web/coverage/", "mlruns/")

_IMPORT = re.compile(
    rf"\bfrom\s+((?:{'|'.join(PAQUETES)})(?:\.\w+)*)\s+import\s+(\([^)]*\)|[\w, ]+(?: as \w+)?)"
)
_BACKTICK = re.compile(r"`([^`\n]+)`")
_FICHERO_SIMBOLO = re.compile(r"^([\w./-]+\.py)::([\w.]+)")
_PUNTEADO = re.compile(rf"^((?:{'|'.join(PAQUETES)})(?:\.\w+)+)(?:\(.*\))?$")
_RUTA = re.compile(
    rf"^(?:{'|'.join((*PAQUETES, 'tests', 'web', 'docs', 'docker'))}|\.github|\.claude)"
    r"/[\w./()\[\]@-]*\.[a-z]{1,5}$"
)
_DEPENDS = re.compile(r"\bDepends\((\w+)\)")
_MAKE = re.compile(r"\bmake[ \t]+([a-z][a-z0-9-]*)(?![a-z0-9*-])")
_BLOQUE = re.compile(r"^\s*```.*?^\s*```", re.S | re.M)
_ALERTA = re.compile(r"(?:[Aa]lertas?|[Ll]ogs con)\s+`([a-z]+(?:_[a-z0-9]+)+)`")
#: Un `?` de marcador dentro de una sentencia SQL.
_MARCADOR_SQLITE = re.compile(r"\b(?:WHERE|AND|OR|VALUES)\b[^\n?]*[=<>(,]\s*\?")
_RETIRADO = re.compile(r"retir(?:ó|aron|ad[oa]s?)\b")
_DOC_CITADO = re.compile(r"(?<![\w/.-])docs/[\w./-]+\.md\b")
#: En código: una ruta con directorio entre backticks simples o dobles.
_PY_CITADO = re.compile(r"``?((?:[\w-]+/)+[\w-]+\.py)(?:::([\w.]+))?``?")

GLOSARIO = "docs/codigos-internos.md"
#: Los códigos de plan que no se confunden con otra cosa (`F1` es una métrica).
_CODIGO_INTERNO = re.compile(r"\b(?:[SCFO]\d\.\d{1,2}|D[1-9]\d)\b")


def versionados(root: Path, *patrones: str) -> list[str]:
    """Rutas que git versiona o versionaría; un fichero recién creado cuenta."""
    salida = subprocess.run(
        ["git", "ls-files", "-co", "--exclude-standard", "--", *patrones],  # noqa: S607 -- git del PATH, argumentos fijos
        cwd=root,
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    ).stdout
    return sorted({r for r in salida.splitlines() if (root / r).is_file()})


def documentos(root: Path) -> list[str]:
    candidatos = versionados(
        root, "*.md", ":!.claude/skills", ":!.claude/agents/impeccable*", ":!tests"
    )
    return [d for d in candidatos if not d.startswith(HISTORICOS)]


@cache
def nombres_de(fichero: Path) -> dict[str, set[str]] | None:
    """Nombre de nivel de módulo → miembros, si es una clase. ``None`` si no parsea."""
    try:
        arbol = ast.parse(fichero.read_text(encoding="utf-8"))
    except (OSError, SyntaxError, ValueError):
        return None
    nombres: dict[str, set[str]] = {}

    def recorrer(sentencias: list[ast.stmt]) -> None:
        for nodo in sentencias:
            if isinstance(nodo, ast.ClassDef):
                miembros = {n.id for n in ast.walk(nodo) if isinstance(n, ast.Name)}
                miembros |= {n.attr for n in ast.walk(nodo) if isinstance(n, ast.Attribute)}
                miembros |= {
                    n.name
                    for n in ast.walk(nodo)
                    if isinstance(n, ast.FunctionDef | ast.AsyncFunctionDef)
                }
                # Con una base ajena un miembro puede venir heredado: no se juzga.
                nombres[nodo.name] = set() if nodo.bases else miembros
            elif isinstance(nodo, ast.FunctionDef | ast.AsyncFunctionDef):
                nombres[nodo.name] = set()
            elif isinstance(nodo, ast.Import | ast.ImportFrom):
                nombres.update({(a.asname or a.name).split(".")[0]: set() for a in nodo.names})
            elif isinstance(nodo, ast.If | ast.Try):
                recorrer(nodo.body)
                recorrer(nodo.orelse)
                for manejador in getattr(nodo, "handlers", []):
                    recorrer(manejador.body)
            else:
                nombres.update({n.id: set() for n in ast.walk(nodo) if isinstance(n, ast.Name)})

    recorrer(arbol.body)
    return nombres


def fichero_de_modulo(root: Path, modulo: str) -> Path | None:
    base = root / modulo.replace(".", "/")
    if base.with_suffix(".py").is_file():
        return base.with_suffix(".py")
    if (base / "__init__.py").is_file():
        return base / "__init__.py"
    return base if base.is_dir() else None


def _define(fichero: Path, simbolo: str) -> bool:
    if fichero.is_dir():
        return False
    nombres = nombres_de(fichero)
    # `import *` y `__getattr__` de módulo: el nombre puede venir de otro sitio.
    if nombres is None or "*" in nombres or "__getattr__" in nombres:
        return True
    cabeza, _, resto = simbolo.partition(".")
    if cabeza not in nombres:
        return False
    miembros = nombres[cabeza]
    return not resto or not miembros or resto.split(".")[0] in miembros


def _nombra(fichero: Path, simbolo: str) -> bool:
    """¿El fichero define ``simbolo``, también como método citado sin su clase?"""
    hoja = re.escape(simbolo.rpartition(".")[2])
    patron = rf"\b(?:def|class) {hoja}\b|^\s*{hoja}\b\s*[:=]"
    return bool(re.search(patron, fichero.read_text(encoding="utf-8"), re.M))


def resuelve(root: Path, punteado: str) -> bool:
    """¿``paquete.modulo.simbolo`` es un módulo, o un nombre dentro de uno?"""
    partes = punteado.split(".")
    for corte in range(len(partes), 0, -1):
        fichero = fichero_de_modulo(root, ".".join(partes[:corte]))
        if fichero is not None:
            return corte == len(partes) or _define(fichero, ".".join(partes[corte:]))
    return False


def _codigo(root: Path) -> str:
    """Todo lo que puede emitir una alerta o definir una dependencia, concatenado."""
    fuentes = versionados(root, "*.py", "*.yml", "*.yaml", "*.json", ":!tests", ":!web")
    return "\n".join((root / f).read_text(encoding="utf-8", errors="replace") for f in fuentes)


def _targets(root: Path) -> set[str]:
    makefile = root / "Makefile"
    texto = makefile.read_text(encoding="utf-8") if makefile.is_file() else ""
    return set(re.findall(r"^([a-z][a-z0-9-]*):", texto, re.M))


def _tokens_vigentes(texto: str) -> list[str]:
    """Lo citado entre backticks, salvo en un párrafo que dice que algo se retiró.

    Cada fila de una tabla cuenta como un párrafo: una fila retirada no exime al resto.
    """
    parrafos = re.split(r"\n\s*\n|\n(?=\|)", _BLOQUE.sub("\n\n", texto))
    return [t for p in parrafos if not _RETIRADO.search(p) for t in _BACKTICK.findall(p)]


def fallos_de_documento(root: Path, doc: str, codigo: str, targets: set[str]) -> list[str]:
    texto = (root / doc).read_text(encoding="utf-8")
    fallos: list[str] = []

    for modulo, importados in _IMPORT.findall(texto):
        if fichero_de_modulo(root, modulo) is None:
            fallos.append(f"importa de `{modulo}`, que no existe")
            continue
        for nombre in re.split(r"[,\s()]+", re.sub(r"\s+as\s+\w+", "", importados)):
            # `import X`: una letra suelta es el hueco de un ejemplo.
            if len(nombre) > 1 and not resuelve(root, f"{modulo}.{nombre}"):
                fallos.append(f"`from {modulo} import {nombre}`: ese nombre no existe")

    if any(_MARCADOR_SQLITE.search(bloque) for bloque in _BLOQUE.findall(texto)):
        fallos.append("tiene SQL con marcadores `?`; psycopg usa `%s`")

    for token in _tokens_vigentes(texto):
        limpio = token.strip().rstrip(".,;:")
        if limpio.startswith(GENERADAS) or (root / doc).parent.joinpath(limpio).exists():
            continue
        if con_simbolo := _FICHERO_SIMBOLO.match(limpio):
            ruta, simbolo = con_simbolo.groups()
            if "/" in ruta and not (root / ruta).is_file():
                fallos.append(f"cita `{ruta}`, que no existe")
            elif "/" in ruta and not (
                _define(root / ruta, simbolo) or _nombra(root / ruta, simbolo)
            ):
                fallos.append(f"cita `{ruta}::{simbolo}`, que ese fichero no define")
        elif _RUTA.match(limpio):
            if not (root / limpio).exists():
                fallos.append(f"cita `{limpio}`, que no existe")
        elif (punteado := _PUNTEADO.match(limpio)) and not (
            limpio.endswith(".py") or resuelve(root, punteado[1])
        ):
            fallos.append(f"cita `{punteado[1]}`, que no se resuelve")

    for nombre in _DEPENDS.findall(texto):
        if not re.search(rf"\b(?:def|class) {nombre}\b|^{nombre} *[:=]", codigo, re.M):
            fallos.append(f"manda `Depends({nombre})`, que nadie define")
    en_codigo = _BACKTICK.findall(texto) + _BLOQUE.findall(texto)
    for target in {t for trozo in en_codigo for t in _MAKE.findall(trozo)} - targets:
        fallos.append(f"cita `make {target}`, que no está en el Makefile")
    for alerta in _ALERTA.findall(texto):
        if alerta not in codigo:
            fallos.append(f"cita la alerta `{alerta}`, que nada emite")
    return sorted(set(fallos))


def documentos_perdidos(root: Path) -> list[str]:
    """Comentarios del código que mandan a un ``docs/*.md`` que ya no está."""
    fallos = []
    ficheros = versionados(
        root, "*.py", "*.ts", "*.tsx", "*.yml", ":!db/alembic/versions", ":!tests", ":!.claude"
    )
    for fichero in ficheros:
        texto = (root / fichero).read_text(encoding="utf-8", errors="replace")
        for doc in sorted(set(_DOC_CITADO.findall(texto))):
            if "NNN" not in doc and not (root / doc).exists():
                fallos.append(f"{fichero}: manda a `{doc}`, que no existe")
    return fallos


def comentarios_falsos(root: Path) -> list[str]:
    """Rutas ``.py`` que un comentario da por existentes, y códigos sin definición.

    Los tests quedan fuera de lo primero: citan ficheros inventados a propósito.
    """
    glosario = root / GLOSARIO
    definidos = set(
        re.findall(r"`([A-Z][\d.]+)`", glosario.read_text(encoding="utf-8"))
        if glosario.is_file()
        else ()
    )
    fallos = []
    ficheros = versionados(
        root, "*.py", "*.ts", "*.tsx", "*.yml", ":!db/alembic/versions", ":!.claude"
    )
    for fichero in ficheros:
        texto = (root / fichero).read_text(encoding="utf-8", errors="replace")
        for codigo in sorted(set(_CODIGO_INTERNO.findall(texto)) - definidos):
            fallos.append(f"{fichero}: cita `{codigo}`, que no está en `{GLOSARIO}`")
        if fichero.startswith("tests/"):
            continue
        for parrafo in re.split(r"\n\s*[#*]*\s*\n", texto):
            if _RETIRADO.search(parrafo):
                continue
            for ruta, simbolo in _PY_CITADO.findall(parrafo):
                if ruta.startswith(GENERADAS) or (root / fichero).parent.joinpath(ruta).is_file():
                    continue
                # Un módulo que creció a paquete (`x.py` → `x/`) se sigue encontrando.
                paquete = (root / ruta).with_suffix("")
                modulos = [root / ruta] if (root / ruta).is_file() else [*paquete.glob("*.py")]
                if not modulos:
                    fallos.append(f"{fichero}: cita `{ruta}`, que no existe")
                elif simbolo and not any(
                    _define(m, simbolo) or _nombra(m, simbolo) for m in modulos
                ):
                    fallos.append(f"{fichero}: cita `{ruta}::{simbolo}`, que no lo define")
    return sorted(set(fallos))


def main(root: Path = _ROOT) -> int:
    codigo, targets = _codigo(root), _targets(root)
    docs = documentos(root)
    fallos = [
        f"{doc}: {f}" for doc in docs for f in fallos_de_documento(root, doc, codigo, targets)
    ]
    fallos += documentos_perdidos(root) + comentarios_falsos(root)
    if fallos:
        print("\n".join(fallos), file=sys.stderr)
        print(
            f"\n{len(fallos)} citas falsas. Corregí el documento, o borrá la frase si ya no aplica.",
            file=sys.stderr,
        )
        return 1
    print(f"{len(docs)} documentos vivos: todo lo que citan del código existe.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
