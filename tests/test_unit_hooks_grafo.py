"""Hooks del grafo de graphify: la primera búsqueda de un símbolo lo espera, y se refresca solo.

Bloquea cuando debe y solo entonces (un literal, un documento o un fichero ya
conocido pasan), y el refresco no borra la marca de un grafo que se volvió a
ensuciar mientras se rehacía.
"""

from __future__ import annotations

import os
import subprocess
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from tests.hooks_comun import Salida, cargar, escribir_transcript, lanzar, uso

BUSQUEDA = "pretooluse_bash_grep_hint.py"
_SIN_GRAFO = [uso("Bash", command="git status"), uso("Read", file_path="x.py")]


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    raiz = tmp_path / "repo"
    for carpeta in (".git", ".claude", "graphify-out", "services", "docs", "web/src"):
        (raiz / carpeta).mkdir(parents=True)
    (raiz / "graphify-out/graph.json").write_text("{}", encoding="utf-8")
    (raiz / "services/x.py").touch()
    return raiz


@pytest.fixture(autouse=True)
def graphify(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """El CLI está en el PATH y responde; el doble es el ``subprocess.run`` que lo lanza."""
    run = MagicMock(return_value=subprocess.CompletedProcess([], 0))
    monkeypatch.setattr("shutil.which", lambda _nombre: "/bin/graphify")
    monkeypatch.setattr(subprocess, "run", run)
    return run


# Como lo bloquea el Control de aplicaciones de Windows.
_NO_ARRANCA = PermissionError(4551, "Una directiva de Control de aplicaciones bloqueó este archivo")

Buscar = Callable[..., Salida]


@pytest.fixture
def buscar(repo: Path, monkeypatch: pytest.MonkeyPatch) -> Buscar:
    """Lanza el hook de búsqueda en una sesión que hizo ``lineas``."""

    def _buscar(
        comando: str = "rg perfil_empresa",
        *,
        lineas: list[Any] = _SIN_GRAFO,
        grep: dict[str, str] | None = None,
        **payload: str,
    ) -> Salida:
        transcript = repo.parent / "sesion.jsonl"
        escribir_transcript(transcript, lineas)
        entrada = {
            "tool_name": "Grep" if grep else "Bash",
            "tool_input": grep or {"command": comando},
            "cwd": str(repo),
            "transcript_path": str(transcript),
            **payload,
        }
        return lanzar(monkeypatch, BUSQUEDA, entrada)

    return _buscar


def test_la_primera_busqueda_espera_al_grafo(buscar: Buscar) -> None:
    codigo, _, mensaje = buscar()
    assert codigo == 2
    assert "Búsqueda bloqueada" in mensaje
    assert "graphify query" in mensaje


@pytest.mark.parametrize(
    "comando",
    [
        'grep -rn "def classify" services',
        "cd web && grep -rn FichaAcciones src --include=*.tsx",
        r'grep -rln "organo_id\|organos" --include=*.py . 2>/dev/null | head',
        "sed -n 1,40p services/x.py; git grep -n -e _classify -- services",
        "rg -A 3 -g '*.py' '\\bperfil_empresa\\b\\('",
        "grep -n perfil_empresa -A4 services/*.py",
    ],
)
def test_un_simbolo_por_el_codigo_espera_al_grafo(buscar: Buscar, comando: str) -> None:
    assert buscar(comando).codigo == 2


@pytest.mark.parametrize(
    "comando",
    [
        "grep -n '^## ' docs/IMPROVEMENT_BACKLOG.md",
        "grep -n perfil_empresa services/x.py",  # fichero ya conocido
        "grep -rn perfil_empresa docs",
        "rg perfil_empresa -g '*.md'",
        "rg TODO",  # una palabra, no un nombre de código
        "rg DATABASE_URL services",
        'grep -rn "todavía no se sabe leer" .',
        "grep -rn perfil_empresa ..",  # fuera del checkout
        "find . -name 'perfil_empresa*'",
        "python - <<'EOF'\nprint('it's')\nEOF\ngrep -rn perfil_empresa .",  # ilegible para shlex
        "graphify explain perfil_empresa; grep -rn perfil_empresa services",
        "grep -rn perfil_empresa .claude",  # el grafo no lo indexa
        "grep -n perfil_empresa *.md",
        "gh run view 1 --log-failed |\n  grep -E error_code",
        "git ls-files | grep py",  # un filtro de tubería
        "rg -tmd perfil_empresa",
        "grep perfil_empresa <ci.log",
    ],
)
def test_lo_que_el_grafo_no_responde_mejor_no_se_bloquea(buscar: Buscar, comando: str) -> None:
    assert buscar(comando).codigo == 0


@pytest.mark.parametrize(
    ("grep", "codigo"),
    [
        ({"pattern": "perfil_empresa"}, 2),
        ({"pattern": "detalle-x|DetalleSeleccion", "path": "web", "glob": "!**/x/**"}, 2),
        ({"pattern": "perfil_empresa", "type": "py"}, 2),
        ({"pattern": "perfil_empresa", "glob": "*.yml"}, 0),
        ({"pattern": "perfil_empresa", "path": "services/x.py"}, 0),
        ({"pattern": "[Oo]bsidian"}, 0),
    ],
)
def test_la_herramienta_grep_sigue_la_misma_regla(
    buscar: Buscar, grep: dict[str, str], codigo: int
) -> None:
    assert buscar(grep=grep).codigo == codigo


@pytest.mark.parametrize(
    ("linea", "codigo"),
    [
        (uso("Bash", command='graphify query "quién llama a perfil_empresa"'), 0),
        (uso("Bash", command="cd repo && graphify explain _llamar_modelo"), 0),
        (uso("mcp__graphify__query_graph", question="x"), 0),
        # CLAUDE.md y el propio mensaje del hook lo dicen: citarlo no es consultarlo.
        ({"type": "user", "message": {"content": 'usa `graphify query "x"` antes de grep'}}, 2),
    ],
)
def test_tras_consultar_el_grafo_la_busqueda_queda_libre(
    buscar: Buscar, linea: dict[str, Any], codigo: int
) -> None:
    assert buscar(lineas=[*_SIN_GRAFO, linea]).codigo == codigo


@pytest.mark.parametrize(("consulta", "codigo"), [("graphify query x", 0), ("git log", 2)])
def test_dentro_de_un_subagente_cuenta_su_propia_consulta(
    repo: Path, buscar: Buscar, consulta: str, codigo: int
) -> None:
    """`transcript_path` es el de la sesión principal."""
    del_agente = repo.parent / "sesion/subagents/agent-abc123.jsonl"
    escribir_transcript(del_agente, [uso("Bash", command=consulta)])

    assert buscar(agent_id="abc123").codigo == codigo


def test_una_ruta_de_git_bash_se_entiende_en_windows() -> None:
    hook = cargar(BUSQUEDA, "sin_stdin")

    assert hook["carpeta"]("/c/repo/services") == "c:/repo/services"
    assert hook["carpeta"]("/c/repo/tests/test_unit_*.py") == "c:/repo/tests/"


def _sin_cli(_nombre: str) -> None:
    return None


def _path_ilegible(_nombre: str) -> str:
    raise OSError("PATH ilegible")


@pytest.mark.parametrize("which", [_sin_cli, _path_ilegible])
def test_sin_cli_o_con_un_fallo_interno_no_bloquea(
    buscar: Buscar, monkeypatch: pytest.MonkeyPatch, which: Callable[[str], str | None]
) -> None:
    monkeypatch.setattr("shutil.which", which)
    assert buscar().codigo == 0


def test_un_cli_que_no_arranca_no_bloquea_y_remite_a_code_map(
    repo: Path, buscar: Buscar, graphify: MagicMock
) -> None:
    """En el PATH pero bloqueado: exigir `graphify query` sería pedir lo imposible."""
    (repo / "scripts").mkdir()
    (repo / "scripts/code_map.py").touch()
    graphify.side_effect = _NO_ARRANCA

    salida = buscar()
    assert salida.codigo == 0
    assert "code_map.py" in salida.stdout


def test_un_transcript_con_otro_formato_o_ausente_no_bloquea(buscar: Buscar) -> None:
    """Sin bloques ``tool_use`` no se sabe si consultó el grafo."""
    ajeno = {"type": "response_item", "payload": {"type": "function_call", "name": "shell"}}
    assert buscar(lineas=[ajeno]).codigo == 0
    assert buscar(transcript_path="").codigo == 0


def test_una_entrada_que_no_es_json_no_bloquea(monkeypatch: pytest.MonkeyPatch) -> None:
    assert lanzar(monkeypatch, BUSQUEDA, "no es json").codigo == 0


def test_lineas_ilegibles_y_bloques_sin_llamada_se_saltan(buscar: Buscar) -> None:
    texto = {"message": {"content": [{"type": "text", "text": "tool_use"}]}}
    assert buscar(lineas=["{no es json tool_use", texto, *_SIN_GRAFO]).codigo == 2


# ── Arranque de sesión: no prometer lo que la máquina no puede hacer ───────


def test_el_arranque_avisa_solo_si_graphify_no_arranca(graphify: MagicMock) -> None:
    assert cargar("session_start_contexto.py")["aviso_graphify"]() == ""
    graphify.side_effect = _NO_ARRANCA
    assert "code_map.py" in cargar("session_start_contexto.py")["aviso_graphify"]()


@pytest.mark.parametrize(("salida", "hay"), [("", False), ("U\x00b\x00u\x00n\x00t\x00u\x00", True)])
def test_wsl_solo_cuenta_con_alguna_distro(graphify: MagicMock, salida: str, hay: bool) -> None:
    """Windows trae `wsl.exe` siempre; sin distro, `wsl -l -q` sale vacío."""
    graphify.return_value = subprocess.CompletedProcess([], 0, stdout=salida)
    assert cargar("session_start_contexto.py")["hay_distro_wsl"]() is hay


# ── Refresco al acabar el turno ─────────────────────────────────────────────


@pytest.fixture
def refresco() -> dict[str, Any]:
    return cargar("stop_graph_refresh.py")


@pytest.fixture
def marca(repo: Path) -> Path:
    """El grafo quedó viejo al editar."""
    ruta = repo / "graphify-out/.graph_stale"
    ruta.touch()
    return ruta


@pytest.fixture
def popen(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    doble = MagicMock()
    monkeypatch.setattr(subprocess, "Popen", doble)
    return doble


def test_sin_marca_no_lanza_nada(repo: Path, refresco: dict[str, Any], popen: MagicMock) -> None:
    assert refresco["lanzar"](repo) is False
    popen.assert_not_called()


@pytest.mark.usefixtures("marca")
@pytest.mark.parametrize("sistema", ["nt", "posix"])
def test_con_marca_lanza_una_vez_desligado_del_turno(
    repo: Path,
    refresco: dict[str, Any],
    popen: MagicMock,
    monkeypatch: pytest.MonkeyPatch,
    sistema: str,
) -> None:
    monkeypatch.setattr(os, "name", sistema)

    assert refresco["lanzar"](repo) is True
    assert refresco["lanzar"](repo) is False  # el primero sigue en marcha
    popen.assert_called_once()
    opciones = popen.call_args.kwargs
    assert ("creationflags" in opciones) is (sistema == "nt")
    assert opciones.get("start_new_session", False) is (sistema != "nt")


@pytest.mark.parametrize("codigo", [0, 1])
def test_solo_un_refresco_bueno_borra_la_marca(
    repo: Path, refresco: dict[str, Any], marca: Path, graphify: MagicMock, codigo: int
) -> None:
    cerrojo = repo / "graphify-out/.refrescando"
    cerrojo.touch()
    graphify.return_value = subprocess.CompletedProcess([], codigo)

    assert refresco["refrescar"](repo) == codigo
    assert marca.exists() is (codigo != 0)
    assert not cerrojo.exists()


def test_una_edicion_durante_el_refresco_conserva_la_marca(
    repo: Path, refresco: dict[str, Any], marca: Path, graphify: MagicMock
) -> None:
    antes = marca.stat().st_mtime

    def editar(*_: object, **__: object) -> subprocess.CompletedProcess[bytes]:
        os.utime(marca, (time.time(), antes + 5))
        return subprocess.CompletedProcess([], 0)

    graphify.side_effect = editar
    refresco["refrescar"](repo)
    assert marca.exists()


def test_sin_cli_el_refresco_no_hace_nada(
    repo: Path, refresco: dict[str, Any], marca: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr("shutil.which", _sin_cli)
    assert refresco["refrescar"](repo) == 1
    assert marca.exists()


def test_main_lanza_desde_el_cwd_y_refresca_con_su_argumento(
    repo: Path, marca: Path, popen: MagicMock, monkeypatch: pytest.MonkeyPatch
) -> None:
    script = "stop_graph_refresh.py"
    monkeypatch.setattr("sys.argv", [script])
    lanzar(monkeypatch, script, {"cwd": str(repo / "graphify-out")})
    popen.assert_called_once()
    lanzar(monkeypatch, script, "no es json")  # una entrada ilegible no rompe ni lanza otro
    popen.assert_called_once()

    monkeypatch.setattr("sys.argv", [script, "--refrescar", str(repo)])
    lanzar(monkeypatch, script, "")
    assert not marca.exists()


def test_sin_pistas_la_raiz_es_la_del_propio_hook(refresco: dict[str, Any]) -> None:
    assert refresco["raiz_del_checkout"]("", "relativa") == refresco["ROOT"]
