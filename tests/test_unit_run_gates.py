"""``scripts/run_gates.py``: la lista de gates está completa y no corta en el primero.

El riesgo de agrupar los gates en un paso es dejarse uno fuera sin que nadie lo note.
No los ejecuta: eso es ``make gates``.
"""

from __future__ import annotations

import ast
import re
import sys
from pathlib import Path
from types import SimpleNamespace

from scripts import run_gates as gates

_ROOT = Path(__file__).resolve().parents[1]


def test_todo_check_esta_en_un_grupo_y_solo_en_uno():
    """Un gate nuevo sin clasificar falla aquí: o corre en un grupo o dice por qué no."""
    clasificados = [
        *(g.script for g in gates.STDLIB),
        *(g.script for g in gates.DEPS if g.script.startswith("check_")),
        *gates.FUERA,
    ]

    assert sorted(clasificados) == sorted(p.name for p in (_ROOT / "scripts").glob("check_*.py")), (
        "Clasificá cada scripts/check_*.py en STDLIB, DEPS o FUERA (con motivo) "
        "de scripts/run_gates.py."
    )


def test_los_scripts_citados_existen():
    citados = {g.script for g in (*gates.STDLIB, *gates.DEPS)}
    assert citados <= {p.name for p in (_ROOT / "scripts").glob("*.py")}


def _imports_de_fuera(path: Path) -> set[str]:
    """Módulos de primer nivel que no son de la stdlib, incluidos imports perezosos."""
    arbol = ast.parse(path.read_text(encoding="utf-8"))
    modulos: set[str] = set()
    for nodo in ast.walk(arbol):
        if isinstance(nodo, ast.Import):
            modulos |= {alias.name.split(".")[0] for alias in nodo.names}
        elif isinstance(nodo, ast.ImportFrom) and nodo.module == "scripts._repo":
            # Lo que comparten los gates también tiene que ser solo stdlib.
            modulos |= _imports_de_fuera(_ROOT / "scripts" / "_repo.py")
        elif isinstance(nodo, ast.ImportFrom) and nodo.level == 0 and nodo.module:
            modulos.add(nodo.module.split(".")[0])
    return modulos - sys.stdlib_module_names - {"__future__"}


def test_el_grupo_stdlib_no_importa_nada_de_fuera():
    """``make gates`` corre sin ``.venv``: un import de la app lo mueve a DEPS."""
    culpables = {
        g.script: sorted(fuera)
        for g in gates.STDLIB
        if (fuera := _imports_de_fuera(_ROOT / "scripts" / g.script))
    }

    assert culpables == {}


def test_no_corta_en_el_primer_fallo_y_resume_todos(monkeypatch, capsys):
    llamadas: list[str] = []
    codigos = iter([0, 1, 0])

    def falso_run(argv, **_kwargs):
        llamadas.append(Path(argv[1]).name)
        return SimpleNamespace(returncode=next(codigos))

    trio = ("check_a.py", "check_b.py", "check_c.py")
    monkeypatch.setattr(gates.subprocess, "run", falso_run)
    monkeypatch.setattr(gates, "STDLIB", tuple(gates.Gate(script) for script in trio))

    assert gates.main([]) == 1
    assert llamadas == list(trio)
    salida = capsys.readouterr()
    assert "FALLA (exit 1)  check_b.py" in salida.out
    assert "1 de 3 gates fallaron" in salida.err


def test_el_esquema_openapi_se_comparte_entre_los_gates_de_contrato(monkeypatch):
    """Y con todos en verde sale con 0."""
    rutas: list[str] = []

    def falso_run(argv, **_kwargs):
        rutas.extend(a for a in argv if a.endswith("openapi.json"))
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(gates.subprocess, "run", falso_run)
    deps_openapi = tuple(g for g in gates.DEPS if gates.OPENAPI in g.args)
    monkeypatch.setattr(gates, "DEPS", deps_openapi)

    assert gates.main(["--deps"]) == 0
    assert len(rutas) == len(deps_openapi) == 3
    assert len(set(rutas)) == 1
    assert gates.OPENAPI not in rutas


def test_el_playbook_lleva_la_tabla_al_dia():
    """La copia de docs/AGENT_PLAYBOOK.md §2 es la salida de ``--list``."""
    playbook = (_ROOT / "docs" / "AGENT_PLAYBOOK.md").read_text(encoding="utf-8")
    inicio, fin = "<!-- run_gates:inicio -->\n", "\n<!-- run_gates:fin -->"
    copia = playbook[playbook.index(inicio) + len(inicio) : playbook.index(fin)]

    assert copia == gates.tabla(), (
        "Regenerá la tabla de docs/AGENT_PLAYBOOK.md con python scripts/run_gates.py --list"
    )


#: Gates que CI corre dos veces: en su grupo de ``run_gates.py`` y en un
#: ``tests/test_unit_ratchet*.py`` que los ejecuta sobre el árbol de hoy. Solo encoge:
#: elegir una vía por gate es decisión del propietario.
POR_LAS_DOS_VIAS = frozenset(
    {
        "check_any_count.py",
        "check_api_convencion.py",
        "check_api_surface.py",
        "check_casos_uso.py",
        "check_layers.py",
        "check_prints.py",
    }
)

#: Test que corre el gate sobre el repo real (``test_el_arbol_de_hoy_pasa_el_gate``…).
_SOBRE_EL_ARBOL = re.compile(r"^def test_\w*(?:de_hoy|del_repo)\w*\(", re.M)


def test_la_lista_de_gates_duplicados_solo_encoge():
    """Un ratchet nuevo con su test sobre el árbol y su sitio en run_gates.py falla aquí."""
    en_grupo = {g.script for g in (*gates.STDLIB, *gates.DEPS)}
    duplicados = set()
    for test in (_ROOT / "tests").glob("test_unit_ratchet*.py"):
        fuente = test.read_text(encoding="utf-8")
        if _SOBRE_EL_ARBOL.search(fuente):
            duplicados |= {f"{gate}.py" for gate in re.findall(r"\bcheck_\w+", fuente)} & en_grupo

    assert duplicados <= POR_LAS_DOS_VIAS, (
        f"{sorted(duplicados - POR_LAS_DOS_VIAS)} correrían en CI por dos vías: quitá el "
        "test sobre el árbol o el gate de run_gates.py, no los dos."
    )
    assert duplicados == POR_LAS_DOS_VIAS, (
        f"{sorted(POR_LAS_DOS_VIAS - duplicados)} ya corren por una sola vía: "
        "borralos de POR_LAS_DOS_VIAS."
    )


def test_el_makefile_expone_los_dos_grupos():
    makefile = (_ROOT / "Makefile").read_text(encoding="utf-8")

    assert "\ngates:" in makefile
    assert "python scripts/run_gates.py\n" in makefile
    assert "\ngates-deps:" in makefile
    assert "python scripts/run_gates.py --deps" in makefile
