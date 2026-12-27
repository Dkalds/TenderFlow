"""Qué commit corre el plano de datos: el último de la rama que casa con la BD.

``scrape-daily.yml``, ``ml-scoring.yml`` y ``pliegos.yml`` hacen checkout de ``master``, y
una migración que no es aditiva espera a que alguien lance ``migrate.yml`` (ADR-042).
Hasta 2026-12 un merge con migración dejaba esos workflows parados en el preflight de schema
(``python -m db.schema_revision``) hasta que alguien migraba: del 2026-11-26 al
12-01 la ingesta no escribió una fila con ``behind (v191 < v195)``. Este módulo
elige, antes del preflight, el commit **más nuevo** de la historia del checkout
(``--first-parent``) cuyas migraciones son exactamente las que la BD tiene
aplicadas: el padre del commit que trajo la más antigua de las pendientes. El
workflow cambia a ese commit y el preflight, que sigue siendo el único gate,
confirma la alineación o falla cerrado. Por qué esto y no el commit que sirve la
API está en ADR-041.

CLI (lo invocan los tres workflows antes del preflight)::

    python -m scheduler.generacion_compatible --workflow .github/workflows/scrape-daily.yml

- stdout: ``sha=<commit>`` y ``cambia=true|false``, para ``$GITHUB_OUTPUT``;
- stderr: una anotación de Actions cuando cambia de commit (``warning``), y otra
  si el YAML del workflow cambió desde ese commit (sus pasos pueden llamar a
  algo que el código viejo no tiene);
- exit ``0`` siempre: ante cualquier duda (BD ilegible, historia incompleta, BD
  con revisiones que la rama no conoce) se queda en el commit del checkout y
  el preflight decide.
"""

from __future__ import annotations

import argparse
import re
import subprocess  # nosec B404
import sys
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from pathlib import Path

from db import schema_revision
from observability.acciones_github import anotar
from observability.logging import configure_logging, get_logger

log = get_logger(__name__)

RAIZ = schema_revision.ALEMBIC_DIR.parents[1]

#: revisión → sus ``down_revision`` (vacío para la primera).
Grafo = Mapping[str, tuple[str, ...]]


@dataclass(frozen=True, slots=True)
class Eleccion:
    """El commit a correr y por qué."""

    sha: str
    cambia: bool
    motivo: str
    pendientes: tuple[str, ...] = ()


def revisiones_pendientes(aplicadas: Collection[str], grafo: Grafo) -> frozenset[str] | None:
    """Revisiones del árbol que la BD no tiene. ``None`` si la BD tiene alguna que el árbol no conoce."""
    if any(rev not in grafo for rev in aplicadas):
        return None
    alcanzadas: set[str] = set()
    pila = list(aplicadas)
    while pila:
        rev = pila.pop()
        if rev not in alcanzadas:
            alcanzadas.add(rev)
            pila.extend(grafo[rev])
    return frozenset(grafo) - alcanzadas


def grafo_del_repo() -> tuple[dict[str, tuple[str, ...]], dict[str, str]]:
    """``(grafo, ruta relativa del fichero de cada revisión)`` del checkout actual."""
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    cfg = Config()
    cfg.set_main_option("script_location", str(schema_revision.ALEMBIC_DIR))
    grafo: dict[str, tuple[str, ...]] = {}
    rutas: dict[str, str] = {}
    for rev in ScriptDirectory.from_config(cfg).walk_revisions():
        abajo = rev.down_revision
        grafo[rev.revision] = (abajo,) if isinstance(abajo, str) else tuple(abajo or ())
        rutas[rev.revision] = Path(rev.path).resolve().relative_to(RAIZ).as_posix()
    return grafo, rutas


def _git(raiz: Path, *args: str) -> str:
    # `git` del PATH: es el del runner de Actions, el mismo que hizo el checkout.
    resultado = subprocess.run(  # nosec B607
        ["git", "-C", str(raiz), *args],  # noqa: S607
        capture_output=True,
        text=True,
        check=True,
        timeout=60,
    )
    return resultado.stdout.strip()


def commit_compatible(head: str, rutas_pendientes: Collection[str], raiz: Path) -> str | None:
    """Padre (primer padre) del commit más antiguo que trajo una de ``rutas_pendientes``.

    ``None`` si alguna ruta no aparece en la historia (un clon superficial) o ese
    commit no tiene padre.
    """
    linea = _git(raiz, "rev-list", "--first-parent", head).splitlines()
    posicion = {sha: i for i, sha in enumerate(linea)}
    mas_antiguo: str | None = None
    for ruta in rutas_pendientes:
        # `--first-parent` compara cada merge con su primer padre (git >= 2.31),
        # así que una migración que llegó por un merge devuelve el merge.
        # `--no-renames`: las migraciones no se renombran y sin detección de
        # renombres git no necesita los blobs (el checkout es `blob:none`).
        trajo = _git(
            raiz,
            "log",
            "--first-parent",
            "--no-renames",
            "--diff-filter=A",
            "--format=%H",
            head,
            "--",
            ruta,
        ).splitlines()
        if not trajo or trajo[-1] not in posicion:
            return None
        if mas_antiguo is None or posicion[trajo[-1]] > posicion[mas_antiguo]:
            mas_antiguo = trajo[-1]
    if mas_antiguo is None:
        return None
    padre = posicion[mas_antiguo] + 1
    return linea[padre] if padre < len(linea) else None


def elegir(
    *,
    raiz: Path = RAIZ,
    aplicadas: Callable[[], tuple[str, ...]] = schema_revision.revisiones_aplicadas,
    grafo: Callable[[], tuple[Grafo, Mapping[str, str]]] = grafo_del_repo,
) -> Eleccion:
    """Decide el commit. Nunca propaga: ante un fallo se queda en el del checkout."""
    head = _git(raiz, "rev-parse", "HEAD")
    try:
        arbol, rutas = grafo()
        en_bd = aplicadas()
        if not en_bd:
            # Una BD sin `alembic_version` es otra BD (nueva, o un DSN equivocado),
            # no una producción atrasada: saltar al primer commit del repo no ayuda.
            return Eleccion(head, False, "la BD no tiene ninguna migración aplicada")
        pendientes = revisiones_pendientes(en_bd, arbol)
        if pendientes is None:
            return Eleccion(head, False, "la BD tiene revisiones que esta rama no conoce")
        if not pendientes:
            return Eleccion(head, False, "la BD tiene todas las migraciones de este commit")
        sha = commit_compatible(head, [rutas[rev] for rev in pendientes], raiz)
    except Exception as exc:
        return Eleccion(head, False, f"no se pudo decidir ({type(exc).__name__}: {exc})")
    orden = tuple(sorted(pendientes))
    if sha is None:
        return Eleccion(head, False, "no se encontró en la historia el commit que trajo", orden)
    return Eleccion(sha, True, "migraciones pendientes", orden)


def main(argv: list[str] | None = None) -> Eleccion:
    """Elige, lo deja en el log y anota el run si cambia de commit."""
    parser = argparse.ArgumentParser(description="Commit del plano de datos que casa con la BD")
    parser.add_argument("--workflow", help="YAML del workflow que llama, para avisar si cambió")
    args = parser.parse_args(argv)
    configure_logging()
    eleccion = elegir(raiz=RAIZ)
    log.info(
        "generacion_elegida",
        sha=eleccion.sha,
        cambia=eleccion.cambia,
        motivo=eleccion.motivo,
        pendientes=list(eleccion.pendientes),
    )
    if not eleccion.cambia:
        return eleccion
    head = _git(RAIZ, "rev-parse", "HEAD")
    anotar(
        "warning",
        "Migración pendiente",
        f"La BD no tiene {', '.join(eleccion.pendientes)}: este run corre {eleccion.sha[:12]}, "
        f"el último commit compatible, y no {head[:12]}. entrega.yml la aplica sola si "
        "es aditiva; si ese run está en rojo, lanzá migrate.yml (mode=apply) y después "
        "deploy.yml. Mientras tanto lo mergeado desde entonces no corre aquí.",
    )
    ausentes = modulos_ausentes(RAIZ, eleccion.sha, args.workflow) if args.workflow else []
    if ausentes:
        anotar(
            "warning",
            "Workflow más nuevo que el código",
            f"{args.workflow} llama a {', '.join(ausentes)}, que {eleccion.sha[:12]} no tiene: "
            "esos pasos fallarán hasta que se migre.",
        )
    return eleccion


_PYTHON_M = re.compile(r"python -m ([\w.]+)")
_ESTE_MODULO = "scheduler.generacion_compatible"


def modulos_ausentes(raiz: Path, sha: str, workflow: str) -> list[str]:
    """Los ``python -m <módulo>`` del YAML (el de la punta) que no existen en ``sha``.

    shortcut: solo módulos, no flags ni variables nuevas; ampliarlo si un paso
    falla por un argumento que el commit viejo no acepta.
    """
    texto = (raiz / workflow).read_text(encoding="utf-8")
    ausentes = []
    for modulo in sorted(set(_PYTHON_M.findall(texto))):
        base = modulo.replace(".", "/")
        # Fuera: lo que no es del repo (`pip`) y este módulo, que corre antes del cambio.
        raiz_del_modulo = base.split("/")[0]
        del_repo = (raiz / raiz_del_modulo).is_dir() or (raiz / f"{raiz_del_modulo}.py").is_file()
        if modulo == _ESTE_MODULO or not del_repo:
            continue
        # `ls-tree` y no `cat-file -e`: solo lee árboles, que el clon `blob:none` tiene.
        if not _git(raiz, "ls-tree", "--name-only", sha, "--", f"{base}.py", f"{base}/__main__.py"):
            ausentes.append(modulo)
    return ausentes


if __name__ == "__main__":
    elegida = main()
    print(f"sha={elegida.sha}")
    print(f"cambia={'true' if elegida.cambia else 'false'}")
    sys.exit(0)
