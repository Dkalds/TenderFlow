"""``scripts/check_public_surface.py`` corre en CI y en ``make``, y hoy pasa.

Es el único control de que la superficie anónima no expone adjudicatarios, NIF ni analítica
propia, y estuvo escrito sin que lo invocara nadie.
"""

from __future__ import annotations

import re
from pathlib import Path

from scripts import check_public_surface as guard
from scripts.run_gates import STDLIB
from tests.workflows_comun import leer, pasos

_ROOT = Path(__file__).resolve().parents[1]
_TARGET = "check-public-surface"


def test_makefile_expone_el_target() -> None:
    makefile = (_ROOT / "Makefile").read_text(encoding="utf-8")
    receta = re.search(rf"^{_TARGET}:.*?##.*?\n((?:\t.*\n)+)", makefile, re.MULTILINE)
    assert receta and "scripts/check_public_surface.py" in receta.group(1)
    # Sin .PHONY, un fichero homónimo daría el target por hecho y no correría nada.
    phony = re.findall(r"^\.PHONY:(.*)$", makefile, re.MULTILINE)
    assert _TARGET in " ".join(phony).split()


def test_ci_ejecuta_el_guard_en_modo_estricto() -> None:
    assert any("make gates" in paso.get("run", "").splitlines() for paso in pasos(leer("ci.yml")))
    # Sin `--strict` informa del hallazgo y sale 0.
    assert [g.args for g in STDLIB if g.script == "check_public_surface.py"] == [("--strict",)]


def test_el_guard_pasa_sobre_el_arbol_actual() -> None:
    assert [h for ruta in guard._ficheros() for h in guard._escanear(ruta)] == []
