"""``scripts/check_requirements_sync.py``: una sola lista de dependencias.

``pyproject.toml`` las lee de ``requirements.in``; el check impide que vuelva
una segunda lista y que ``requirements.in`` deje de ser legible para setuptools.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

import pytest

from scripts import check_requirements_sync as sync

_PYPROJECT_BUENO = """
[project]
name = "x"
dynamic = ["dependencies"]

[tool.setuptools.dynamic]
dependencies = { file = ["requirements.in"] }
"""


@pytest.fixture()
def comprobar(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Callable[..., int]:
    """Escribe un pyproject y un requirements.in de prueba y devuelve el check."""
    pyproject, requirements_in = tmp_path / "pyproject.toml", tmp_path / "requirements.in"
    monkeypatch.setattr(sync, "PYPROJECT", pyproject)
    monkeypatch.setattr(sync, "REQUIREMENTS_IN", requirements_in)

    def _comprobar(toml: str = _PYPROJECT_BUENO, requirements: str = "httpx>=0.27,<1\n") -> int:
        pyproject.write_text(toml, encoding="utf-8")
        requirements_in.write_text(requirements, encoding="utf-8")
        return sync._comprueba_pyproject()

    return _comprobar


def test_el_repo_de_hoy_pasa_el_check() -> None:
    assert sync.main() == 0


def test_pyproject_lee_de_requirements_in(comprobar) -> None:
    assert comprobar(requirements="# cabecera\nfastapi>=0.141,<1\n\nhttpx>=0.27,<1\n") == 0


@pytest.mark.parametrize(
    ("viejo", "nuevo", "avisos"),
    [
        (
            'dynamic = ["dependencies"]',
            'dependencies = ["fastapi>=0.141,<1"]',
            ["segunda lista", "dynamic"],
        ),
        ('["requirements.in"]', '["requirements.txt"]', ["requirements.txt"]),
    ],
    ids=["lista_a_mano", "otro_fichero"],
)
def test_pyproject_no_puede_llevar_otra_lista(comprobar, capsys, viejo, nuevo, avisos) -> None:
    assert comprobar(_PYPROJECT_BUENO.replace(viejo, nuevo)) == 1
    salida = capsys.readouterr().out
    assert [aviso for aviso in avisos if aviso not in salida] == []


@pytest.mark.parametrize(
    ("linea", "motivo"),
    [
        ("-r requirements-api.in", "opción de pip"),
        ("--index-url https://example.invalid/simple", "opción de pip"),
        ("fastapi>=0.141,<1  # el suelo lo pide api/rutas.py", "comentario al final"),
    ],
)
def test_requirements_in_tiene_que_ser_legible_para_setuptools(
    comprobar, capsys, linea: str, motivo: str
) -> None:
    assert comprobar(requirements=f"httpx>=0.27,<1\n{linea}\n") == 1
    assert motivo in capsys.readouterr().out
