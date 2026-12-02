"""El muestreo de mutación muta código de verdad y cuenta lo que mutmut dice."""

from __future__ import annotations

import ast
import json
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


def _mutmut_falso(
    monkeypatch: pytest.MonkeyPatch, ids: dict[str, str], salida_run: int
) -> list[list[str]]:
    """``mutmut run`` sale con ``salida_run`` y ``result-ids`` devuelve ``ids``."""
    llamadas: list[list[str]] = []

    def run(comando: list[str], **_: object) -> subprocess.CompletedProcess[str]:
        llamadas.append(comando)
        if comando[1] == "result-ids":
            return subprocess.CompletedProcess(comando, 0, stdout=ids.get(comando[-1], ""))
        return subprocess.CompletedProcess(comando, salida_run, stdout="")

    monkeypatch.setattr(muestra.subprocess, "run", run)
    monkeypatch.setattr(muestra, "_mutmut_bin", lambda: "mutmut")
    monkeypatch.setattr(muestra, "_ROOT", Path("/no-existe"))
    return llamadas


def test_cuenta_muertos_y_supervivientes_por_id(monkeypatch: pytest.MonkeyPatch) -> None:
    """`result-ids` da un id por mutante. En mutmut 2.5.1 el timeout y el
    sospechoso (los tests fallaron, pero tardando) son muertos: se notaron. La
    salida 2|8 (hubo supervivientes y sospechosos) es el informe, no un error."""
    ids = {"killed": "1 2 3", "timeout": "4", "survived": "5 6", "suspicious": "7"}
    llamadas = _mutmut_falso(monkeypatch, ids, salida_run=2 | 8)

    assert muestra._ejecutar_mutmut("api/scopes.py") == {"muertos": 5, "supervivientes": 2}
    assert llamadas[0][1] == "run"


@pytest.mark.parametrize(
    ("ids", "salida_run"),
    [
        pytest.param({}, 1, id="error-fatal-sin-caché"),
        pytest.param({"killed": "1"}, 1 | 2, id="error-fatal-a-medias"),
        pytest.param({}, 0, id="ningún-mutante"),
    ],
)
def test_si_mutmut_no_mide_no_hay_informe_de_cero_sobre_cero(
    monkeypatch: pytest.MonkeyPatch, ids: dict[str, str], salida_run: int, tmp_path: Path
) -> None:
    """Sin BD o con un test roto falla la pasada de referencia: el 0/0 que salía
    parecía un módulo perfecto y el job quedaba en verde sin avisar a nadie."""
    _mutmut_falso(monkeypatch, ids, salida_run)
    monkeypatch.setattr(
        sys,
        "argv",
        ["run_mutation_sample.py", "--modules", "api/scopes.py", "--report", str(tmp_path / "r")],
    )

    assert muestra.main() == 1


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


@pytest.mark.parametrize(
    ("argumentos", "esperado"),
    [
        (["--week", "3"], muestra._rotacion(3)),
        (["--modules", "api/scopes.py", "shared/geo.py"], ["api/scopes.py", "shared/geo.py"]),
    ],
)
def test_el_plan_son_los_modulos_de_la_semana_sin_mutar_nada(
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    argumentos: list[str],
    esperado: list[str],
) -> None:
    """El workflow lanza un job por cada módulo del plan."""
    monkeypatch.setattr(sys, "argv", ["run_mutation_sample.py", "--plan", *argumentos])
    monkeypatch.setattr(muestra, "_mutmut_bin", lambda: pytest.fail("--plan no muta"))

    assert muestra.main() == 0
    salida = capsys.readouterr().out
    # Una sola línea: el workflow la escribe en $GITHUB_OUTPUT como `modulos=<json>`.
    assert salida.count("\n") == 1
    assert json.loads(salida) == esperado
