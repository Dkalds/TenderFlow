"""El muestreo de mutación muta código de verdad y cuenta lo que mutmut dice."""

from __future__ import annotations

import ast
import os
import shlex
import subprocess
import sys
from pathlib import Path

import pytest

from scripts import run_mutation_sample as muestra

_RAIZ = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize("modulo", sorted(muestra.OBJETIVOS))
def test_cada_objetivo_define_funciones_que_mutar(modulo: str) -> None:
    """Un reexporte (``services/normalization.py`` desde noviembre) solo tiene
    imports: mutmut no encuentra qué romper y la muestra de esa semana no mide nada."""
    arbol = ast.parse((_RAIZ / modulo).read_text(encoding="utf-8"))
    funciones = [n for n in ast.walk(arbol) if isinstance(n, ast.FunctionDef)]
    assert funciones, f"{modulo} no define ninguna función"
    for test in muestra.OBJETIVOS[modulo]:
        assert (_RAIZ / test).is_file(), test


def test_cuenta_muertos_y_supervivientes_por_id(monkeypatch: pytest.MonkeyPatch) -> None:
    """`result-ids` da un id por mutante. En mutmut 2.5.1 el timeout y el
    sospechoso (los tests fallaron, pero tardando) son muertos: se notaron."""
    ids = {"killed": "1 2 3", "timeout": "4", "survived": "5 6", "suspicious": "7"}
    llamadas: list[list[str]] = []

    def run(comando: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        llamadas.append(comando)
        salida = ids.get(comando[-1], "") if comando[1] == "result-ids" else ""
        return subprocess.CompletedProcess(comando, 0, stdout=salida)

    monkeypatch.setattr(muestra.subprocess, "run", run)
    monkeypatch.setattr(muestra, "_mutmut_bin", lambda: "mutmut")
    monkeypatch.setattr(muestra, "_ROOT", Path("/no-existe"))

    assert muestra._ejecutar_mutmut("api/scopes.py") == {"muertos": 5, "supervivientes": 2}
    assert llamadas[0][1] == "run"


@pytest.mark.parametrize(
    ("codigo", "salida"),
    [
        ("def test_pasa():\n    assert True\n", 0),
        ("def test_falla():\n    assert False\n", 1),
        # Un mutante que rompe la sintaxis o la importación: pytest sale con 2.
        ("import (\n", 1),
    ],
)
def test_el_runner_solo_sale_con_1_cuando_los_tests_no_pasan(
    tmp_path: Path, codigo: str, salida: int
) -> None:
    """mutmut 2.5.1 da por superviviente cualquier salida distinta de 1."""
    (tmp_path / "test_mutante.py").write_text(codigo, encoding="utf-8")
    orden = shlex.split(muestra._runner("test_mutante.py"))
    # Sin las variables de pytest-cov: el hijo arrancaría su propia cobertura y
    # sus datos, sin ramas, no se combinan con los del proceso padre.
    entorno = {k: v for k, v in os.environ.items() if not k.startswith("COV_CORE_")}
    resultado = subprocess.run(
        [sys.executable, *orden[1:]], cwd=tmp_path, env=entorno, check=False, capture_output=True
    )
    assert resultado.returncode == salida, resultado.stdout
