"""Parte la suite en N trozos por fichero para correrlos en máquinas distintas.

Se carga con ``-p tests.particion`` y solo actúa si existe ``TF_PARTE=i/N``
(1 ≤ i ≤ N): la sesión no llega a importar los ficheros de las demás partes.
Es lo que corre el job ``test-partes`` de ``.github/workflows/ci.yml``.

El reparto se decide leyendo el texto de los ficheros, antes de coleccionar:
coleccionar la suite entera para descartar luego lo ajeno costaba en CI entre
64 y 112 s por máquina, y cada worker de xdist lo repite.

Va por fichero, no por test: los fixtures de módulo se montan una vez y un
fichero no se reparte entre máquinas. Es un empaquetado voraz por peso (de más
pesado a más ligero, cada fichero a la parte que menos lleva). El peso es el
número de tests, por 30 si el fichero nombra un fixture que abre Postgres:
medido, ~10 ms por test ``unit`` frente a ~0,35 s por el resto. Es aproximado
(no ve los ``parametrize``), y solo mueve el equilibrio: un fichero que el
reparto no conozca corre en todas las partes, nunca en ninguna.

Solo depende de los ficheros, no de su orden ni de ``hash()``: cada worker de
xdist decide por su cuenta y todos tienen que llegar a la misma selección.
"""

from __future__ import annotations

import os
import re
from collections.abc import Mapping
from pathlib import Path

import pytest

VARIABLE = "TF_PARTE"
PESO_UNIT = 1
PESO_RESTO = 30

_FORMATO = re.compile(r"([0-9]+)/([0-9]+)")
_TEST = re.compile(r"^\s*(?:async )?def test_", re.MULTILINE)
_USA_BD = re.compile(r"\b(?:tmp_db|api_db|client|api_key|auth)\b")
_AJENOS = pytest.StashKey[frozenset[Path]]()


def leer_parte(valor: str) -> tuple[int, int]:
    """``"i/N"`` → ``(i, N)``; cualquier otro valor es un error de uso."""
    casa = _FORMATO.fullmatch(valor)
    if casa is None or not 1 <= int(casa[1]) <= int(casa[2]):
        raise pytest.UsageError(f"{VARIABLE}={valor!r} no es válida: usa i/N con 1 <= i <= N")
    return int(casa[1]), int(casa[2])


def pesar(codigo: str) -> int:
    """Peso aproximado de un fichero de tests a partir de su texto."""
    tests = len(_TEST.findall(codigo)) or 1
    return tests * (PESO_RESTO if _USA_BD.search(codigo) else PESO_UNIT)


def repartir(pesos: Mapping[str, int], partes: int) -> list[set[str]]:
    """Reparte los ficheros en ``partes`` grupos de peso parecido."""
    grupos: list[set[str]] = [set() for _ in range(partes)]
    cargas = [0] * partes
    # El nombre desempata los pesos iguales: sin él mandaría el orden de entrada.
    for fichero in sorted(pesos, key=lambda f: (-pesos[f], f)):
        destino = cargas.index(min(cargas))
        grupos[destino].add(fichero)
        cargas[destino] += pesos[fichero]
    return grupos


def pytest_configure(config: pytest.Config) -> None:
    valor = os.environ.get(VARIABLE)
    if valor is None:
        return
    parte, partes = leer_parte(valor)
    raiz = config.rootpath
    pesos = {
        fichero.relative_to(raiz).as_posix(): pesar(fichero.read_text(encoding="utf-8"))
        for fichero in (raiz / "tests").rglob("test_*.py")
    }
    mios = repartir(pesos, partes)[parte - 1]
    config.stash[_AJENOS] = frozenset(raiz / fichero for fichero in pesos.keys() - mios)


def pytest_ignore_collect(collection_path: Path, config: pytest.Config) -> bool | None:
    # `None` y no `False`: deja decidir a `--ignore` y al resto de plugins.
    return True if collection_path in config.stash.get(_AJENOS, frozenset()) else None
