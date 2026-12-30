#!/usr/bin/env python3
"""Ampliar y contraer: qué tiene que cumplir una migración que no es aditiva (ADR-047).

Una aditiva no pasa por aquí. Las demás solo entran en ``master`` si su módulo dice::

    PREPARADA_POR = "v241_columna_nueva"
    COMPROBACION_PREVIA = {"nif repetido": "SELECT COUNT(*) FROM ..."}

- ``PREPARADA_POR``: la migración anterior con la que el código ya funcionaba sin lo
  que esta quita. Tiene que llevar 7 días en producción; 30 si aquí se borra una
  tabla o una columna.
- ``COMPROBACION_PREVIA``: por cada restricción nueva, una consulta que cuenta las filas
  que la incumplen. Se lanza en producción al empezar el ensayo
  (``scripts/ensayo_migracion.py``).

Además: lo que cambia filas no va en una migración (va en una reparación,
ADR-043), y una tabla o columna se borra solo si antes se renombró a ``retirada_…``.

Lo que no puede juzgar: si la que se declara es de verdad la que preparó el cambio.

Uso (``.github/workflows/pr-title.yml``)::

    GH_TOKEN=… GITHUB_REPOSITORY=o/r python scripts/contraer_migracion.py historial > h.json
    python scripts/contraer_migracion.py juzgar --historial h.json db/alembic/versions/v250_x.py
"""

from __future__ import annotations

import argparse
import ast
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Collection, Mapping, Sequence
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from scripts import clasificar_migracion as cm  # noqa: E402

DIAS_PREPARADA = 7
DIAS_RETIRADA = 30
RETIRADA = "retirada_"

_DEFINICION = re.compile(r"(?:create|alter|drop|comment|grant|revoke)\b")
_CAMBIA_FILAS = re.compile(r"(?:truncate|delete|update|insert|merge)\b")
_DINAMICO = re.compile(r"\bexecute (?!function\b|procedure\b|on\b)")
_RESTRICCION = re.compile(
    r"\badd (?:constraint|unique|check|primary key|foreign key|exclude)\b"
    r"|\bvalidate constraint\b|\bset not null\b|^create unique index\b"
)
_VALIDA = re.compile(r"\bvalidate constraint (\w+)")
_TIRA_TABLA = re.compile(r"\bdrop table (?:if exists )?([^()]+?)(?: cascade| restrict)?$")
_TIRA_COLUMNA = re.compile(r"\bdrop column (?:if exists )?([a-z_]\w*)")
#: ``ALTER TABLE t DROP x``: la palabra COLUMN es opcional.
_TIRA_SIN_DECIRLO = re.compile(r"drop (?!column\b|constraint\b)(?:if exists )?([a-z_]\w*)")

#: ``commits_en_produccion(días)``: los que tienen que llevar ya la preparadora, o ``None``.
Historial = Callable[[int], "Sequence[str] | None"]


def declarado(ruta: Path, nombre: str) -> Any:
    """El literal que el módulo asigna a ``nombre``, sin ejecutarlo. ``None`` si no hay."""
    for nodo in ast.parse(ruta.read_text(encoding="utf-8")).body:
        destinos = nodo.targets if isinstance(nodo, ast.Assign) else []
        if isinstance(nodo, ast.AnnAssign) and nodo.value is not None:
            destinos = [nodo.target]
        if any(isinstance(d, ast.Name) and d.id == nombre for d in destinos):
            try:
                return ast.literal_eval(nodo.value)  # type: ignore[attr-defined]  # lo filtran las dos ramas
            except ValueError:
                return None
    return None


def comprobaciones(ruta: Path) -> dict[str, str]:
    """``COMPROBACION_PREVIA`` si está bien escrita: consultas de recuento con nombre."""
    dicho = declarado(ruta, "COMPROBACION_PREVIA")
    if dicho is None:
        return {}
    if not isinstance(dicho, dict) or not all(
        isinstance(n, str) and isinstance(q, str) and cm.consulta_de_recuento(q)
        for n, q in dicho.items()
    ):
        raise ValueError(
            "COMPROBACION_PREVIA tiene que ser {nombre: «SELECT COUNT(…) …»}, cada una una "
            "sola consulta que solo lea"
        )
    return dicho


def _borradas(s: str, nuevas: Collection[str]) -> set[str]:
    """Tablas y columnas que quita la sentencia, sin las que nacieron en esta migración."""
    if re.search(r"\bdrop (?:schema|owned|database)\b", s):
        return {"un esquema entero"}
    quitadas = set(_TIRA_COLUMNA.findall(s))
    if tabla := _TIRA_TABLA.search(s):
        quitadas |= {t.strip().removeprefix("public.") for t in tabla[1].split(",")}
    if alterada := cm._ALTERA.fullmatch(s):
        acciones = cm._por_comas(alterada[2])
        quitadas |= {m[1] for a in acciones if (m := _TIRA_SIN_DECIRLO.match(a))}
    return quitadas - set(nuevas)


def no_aditivas(ruta: Path, texto_anterior: str) -> tuple[list[tuple[str, str]], set[str]]:
    """``((motivo, sentencia) de lo que no es aditivo, tablas que nacen aquí)``."""
    con_reparo: list[tuple[str, str]] = []
    nuevas: set[str] = set()
    for camino in cm.caminos_sql(ruta):
        con_reparo += cm.sentencias_con_reparo(camino, texto_anterior)
        nuevas |= cm.tablas_nuevas(cm.partir(camino), texto_anterior)
        # Una vista que se rehace: su índice único es de la definición nueva.
        nuevas |= {m[1] for s in cm.partir(camino) if (m := cm._CREA_VISTA.fullmatch(s))}
    return list(dict.fromkeys(con_reparo)), nuevas


def _restringida(s: str) -> str | None:
    """La tabla a la que la sentencia pone una restricción; «?» si no se sabe cuál."""
    if not _RESTRICCION.search(s):
        return None
    if alterada := cm._ALTERA.search(s):
        return alterada[1]
    indice = cm._CREA_INDICE.fullmatch(s)
    return indice[4] if indice else "?"


def _cuantas_restricciones(sentencias: Sequence[str]) -> int:
    """Restricciones que ponen; añadir una sin validar y validarla después es la misma."""
    todas = "; ".join(sentencias)
    repetidas = sum(f"add constraint {nombre} " in todas for nombre in _VALIDA.findall(todas))
    return sum(len(_RESTRICCION.findall(s)) for s in sentencias) - repetidas


def tablas_restringidas(ruta: Path) -> set[str]:
    """Tablas a las que esta migración pone una restricción."""
    sentencias = (s for camino in cm.caminos_sql(ruta) for s in cm.partir(camino))
    return {t for s in sentencias if (t := _restringida(s))}


def juzgar(
    revision: str,
    grafo: Mapping[str, tuple[str, ...]],
    rutas: Mapping[str, Path],
    en_produccion: Historial,
    contiene: Callable[[str, Path], bool],
) -> list[str]:
    """Qué le falta a la migración para poder entrar. Vacío si nada, o si es aditiva."""
    ruta, previas = rutas[revision], cm.antecesoras(revision, grafo)
    texto_anterior = "\n".join(rutas[a].read_text(encoding="utf-8") for a in previas)
    try:
        if cm._reparos_del_codigo(ast.parse(ruta.read_text(encoding="utf-8"))):
            raise cm.NoEntendida("hace cosas que la simulación no sigue")
        sentencias, nuevas = no_aditivas(ruta, texto_anterior)
    except cm.NoEntendida as exc:
        return [f"no se puede analizar ({exc}): escribila con sentencias que se puedan leer"]
    if not sentencias:
        return []

    fallos = []
    borradas: set[str] = set()
    for motivo, s in sentencias:
        if _CAMBIA_FILAS.match(s) or (
            not _DEFINICION.match(s) and cm._OTRA_ESCRITURA.search(s) is not None
        ):
            fallos.append(f"cambia filas, y eso va en una reparación (ADR-043): {s[:90]}")
        elif _DINAMICO.search(s) or motivo == "no se puede leer entera":
            fallos.append(f"lleva SQL que no se puede leer: {s[:90]}")
        elif "lock_timeout" in motivo:
            fallos.append(motivo)
        borradas |= _borradas(s, nuevas)

    sin_renombrar = sorted(b for b in borradas if not b.startswith(RETIRADA))
    if sin_renombrar:
        fallos.append(
            f"borra {', '.join(sin_renombrar)}: primero se renombra a `{RETIRADA}…`, y se borra "
            f"cuando lleve {DIAS_RETIRADA} días así"
        )
    try:
        ponen = [s for _, s in sentencias if _restringida(s) not in {None, *nuevas}]
        faltan = _cuantas_restricciones(ponen) - len(comprobaciones(ruta))
        if faltan > 0:
            fallos.append(
                f"faltan {faltan} consultas en COMPROBACION_PREVIA: una por restricción "
                "nueva, que cuente las filas que la incumplen"
            )
    except ValueError as exc:
        fallos.append(str(exc))

    preparadora = declarado(ruta, "PREPARADA_POR")
    if not isinstance(preparadora, str) or preparadora not in previas:
        return [
            *fallos,
            f"no es aditiva ({sentencias[0][0]}) y no declara en PREPARADA_POR la migración "
            "anterior que la preparó",
        ]
    fuente = rutas[preparadora].read_text(encoding="utf-8")
    if ajenas := sorted(b for b in borradas if b.startswith(RETIRADA) and b not in fuente):
        fallos.append(f"PREPARADA_POR ({preparadora}) no es la que renombró {', '.join(ajenas)}")
    dias = DIAS_RETIRADA if borradas else DIAS_PREPARADA
    commits = en_produccion(dias)
    if commits is None:
        fallos.append(f"no se sabe qué servía producción hace {dias} días")
    elif not all(contiene(c, rutas[preparadora]) for c in commits):
        fallos.append(f"{preparadora} no lleva {dias} días seguidos en producción")
    return fallos


def _en_el_commit(commit: str, ruta: Path) -> bool:
    """Si ``commit`` trae el fichero. Uno que git no conoce, no."""
    orden = ["git", "-C", str(_REPO_ROOT), "ls-tree", "--name-only", commit, "--"]
    listado = subprocess.run(
        [*orden, ruta.relative_to(_REPO_ROOT).as_posix()],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )
    return listado.returncode == 0 and bool(listado.stdout.strip())


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    sub = parser.add_subparsers(dest="orden", required=True)
    sub.add_parser("historial", help="qué ha servido producción, según los runs de Actions")
    para_juzgar = sub.add_parser("juzgar")
    para_juzgar.add_argument("--historial", type=Path)
    para_juzgar.add_argument("ficheros", nargs="+")
    args = parser.parse_args(argv)

    if args.orden == "historial":
        from scripts.entregas import en_produccion_desde

        repo, ahora = os.environ["GITHUB_REPOSITORY"], datetime.now(UTC)
        plazos = (DIAS_PREPARADA, DIAS_RETIRADA)
        print(json.dumps({d: en_produccion_desde(repo, d, ahora) for d in plazos}))
        return 0

    from scheduler.generacion_compatible import grafo_del_repo

    leido = args.historial and args.historial.is_file()
    historial = json.loads(args.historial.read_text(encoding="utf-8") or "{}") if leido else {}
    grafo, relativas = grafo_del_repo()
    rutas = {rev: _REPO_ROOT / ruta for rev, ruta in relativas.items()}
    fallos = [f"{f}: no es una revisión" for f in args.ficheros if f not in relativas.values()]
    fallos += [
        f"{revision}: {fallo}"
        for revision, ruta in relativas.items()
        if ruta in args.ficheros
        for fallo in juzgar(
            revision, grafo, rutas, lambda dias: historial.get(str(dias)), _en_el_commit
        )
    ]
    for fallo in fallos:
        print(f"CONTRAER {fallo}")
    return 1 if fallos else 0


if __name__ == "__main__":
    sys.exit(main())
