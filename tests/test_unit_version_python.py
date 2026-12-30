"""La versión de Python es una sola: la de ``.python-version``.

Si esto falla en un PR de Renovate, no se fusiona: subir de menor es un cambio a mano en
``.python-version``, ``docker/Dockerfile.api``, los workflows, ``pyproject.toml`` (suelo y
mypy) y ``make lock``.
"""

from __future__ import annotations

import json
import re
import tomllib
from pathlib import Path

from tests.workflows_comun import WORKFLOWS

REPO = Path(__file__).resolve().parents[1]
VERSION = (REPO / ".python-version").read_text(encoding="utf-8").strip()

_PYTHON_VERSION = re.compile(r"""^\s*python-version:\s*["']?(\d[\d.]*)["']?\s*$""", re.MULTILINE)


def test_los_workflows_usan_la_version_de_python_version() -> None:
    encontradas = {
        (workflow.name, version)
        for workflow in WORKFLOWS.glob("*.yml")
        for version in _PYTHON_VERSION.findall(workflow.read_text(encoding="utf-8"))
    }

    assert encontradas, "ningún workflow fija python-version: la regex ya no casa"
    assert {(nombre, v) for nombre, v in encontradas if v != VERSION} == set()


def test_la_ci_y_preparar_python_instalan_con_el_mismo_uv() -> None:
    """Si divergen, los crons instalan con una versión que ningún PR ha probado."""
    ficheros = (".github/workflows/ci.yml", ".github/actions/preparar-python/action.yml")
    versiones = {
        fichero: re.findall(
            r'^\s*UV_VERSION: "(.+)"$', (REPO / fichero).read_text(encoding="utf-8"), re.MULTILINE
        )
        for fichero in ficheros
    }

    assert all(len(encontradas) == 1 for encontradas in versiones.values()), versiones
    assert len({encontradas[0] for encontradas in versiones.values()}) == 1, versiones


def test_la_imagen_base_es_un_parche_de_esa_version() -> None:
    dockerfile = (REPO / "docker" / "Dockerfile.api").read_text(encoding="utf-8")
    etiquetas = re.findall(r"^FROM python:(\S+)", dockerfile, re.MULTILINE)

    assert etiquetas, "docker/Dockerfile.api ya no parte de python:<versión>"
    assert [e for e in etiquetas if not e.startswith(f"{VERSION}.")] == []


def test_renovate_no_propone_la_version_de_python_de_los_workflows() -> None:
    reglas = json.loads((REPO / "renovate.json").read_text(encoding="utf-8"))["packageRules"]

    def regla(manager: str, clave: str) -> dict[str, str | bool]:
        (unica,) = [
            r for r in reglas if r.get("matchManagers") == [manager] and r.get(clave) == ["python"]
        ]
        return unica

    assert regla("github-actions", "matchDepNames")["enabled"] is False
    permitidas = re.compile(
        str(regla("dockerfile", "matchPackageNames")["allowedVersions"]).strip("/")
    )
    mayor, menor = VERSION.split(".")
    assert permitidas.search(f"{VERSION}.0")
    assert not permitidas.search(f"{mayor}.{int(menor) + 1}.0")


def test_pyproject_comprueba_contra_la_version_que_se_despliega() -> None:
    """Suelo y mypy, la de producción; ruff, 3.13: los hooks usan el ``python`` del sistema."""
    datos = tomllib.loads((REPO / "pyproject.toml").read_text(encoding="utf-8"))
    assert datos["project"]["requires-python"] == f">={VERSION}"
    assert datos["tool"]["ruff"]["target-version"] == "py313"
    assert datos["tool"]["mypy"]["python_version"] == VERSION
