"""Hooks que exigen los skills obligatorios de CLAUDE.md antes de editar código."""

import json
import subprocess
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock

import pytest

from tests.hooks_comun import Salida, cargar, escribir_transcript, lanzar, uso

HOOK = "pretooluse_edit_skills.py"


def _skills(*nombres: str) -> list[Any]:
    return [uso("Skill", skill=nombre) for nombre in nombres]


_SQL = "db/repositories/x.py"
_LOS_DE_SQL = _skills("ponytail", "supabase-postgres-best-practices")


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    (tmp_path / "repo/.git").mkdir(parents=True)
    return tmp_path / "repo"


def _editar(
    monkeypatch: pytest.MonkeyPatch, repo: Path, rel: str, lineas: list[Any] | None, **payload: str
) -> Salida:
    """Lanza el hook sobre `repo/rel`; sin `lineas`, la sesión no tiene transcript."""
    transcript = repo.parent / "sesion.jsonl"
    if lineas is not None:
        escribir_transcript(transcript, lineas)
    entrada = {
        "tool_input": {"file_path": str(repo / rel)},
        "cwd": str(repo),
        "transcript_path": str(transcript),
        **payload,
    }
    return lanzar(monkeypatch, HOOK, entrada)


@pytest.mark.parametrize(
    ("rel", "esperados"),
    [
        ("services/x.py", ["ponytail"]),
        ("web/src/app/page.tsx", ["ponytail", "impeccable"]),
        ("web/src/app/globals.css", ["impeccable"]),
        ("db/repositories/x.py", ["ponytail", "supabase-postgres-best-practices"]),
        (
            "db/alembic/versions/v1.py",
            ["ponytail", "sqlalchemy-alembic-expert-best-practices-code-review"],
        ),
        ("api/routes/x.py", ["ponytail"]),
        ("tests/test_unit_x.py", ["ponytail"]),
        ("docs/README.md", []),
        ("pyproject.toml", []),
        ("web/node_modules/lib/index.ts", []),
        (".claude/skills/impeccable/scripts/x.py", []),
    ],
)
def test_tabla_area_skill(rel: str, esperados: list[str]) -> None:
    assert [skill for skill, _ in cargar(HOOK)["skills_exigidos"](rel)] == esperados


def test_bloquea_sql_sin_el_skill_de_postgres(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    codigo, _, stderr = _editar(monkeypatch, repo, _SQL, _skills("ponytail"))

    assert codigo == 2
    assert "`supabase-postgres-best-practices`" in stderr
    assert "`ponytail`" not in stderr


_SLASH = {"type": "user", "message": {"content": "<command-name>/impeccable</command-name>"}}


@pytest.mark.parametrize(
    ("rel", "lineas"),
    [
        pytest.param(
            _SQL,
            _skills("ponytail", "supabase:supabase-postgres-best-practices"),
            id="cargados-uno-con-prefijo-de-plugin",
        ),
        pytest.param("web/src/app/globals.css", [_SLASH], id="slash-command-del-usuario"),
        pytest.param("docs/README.md", [], id="los-documentos-no-exigen-nada"),
        pytest.param(
            "services/x.py", ['{"Skill": roto', *_skills("ponytail")], id="lineas-ilegibles"
        ),
        pytest.param("services/x.py", None, id="sin-transcript"),
    ],
)
def test_deja_pasar(
    repo: Path, monkeypatch: pytest.MonkeyPatch, rel: str, lineas: list[Any] | None
) -> None:
    assert _editar(monkeypatch, repo, rel, lineas) == (0, "", "")


@pytest.mark.parametrize(
    ("carpeta", "lineas", "codigo"),
    [
        ("subagents", _LOS_DE_SQL, 0),
        ("subagents/workflows/wf_1", _LOS_DE_SQL, 0),
        ("subagents", _skills("ponytail"), 2),
    ],
)
def test_dentro_de_un_subagente_cuentan_sus_skills(
    repo: Path, monkeypatch: pytest.MonkeyPatch, carpeta: str, lineas: list[Any], codigo: int
) -> None:
    """El hook recibe el transcript principal (vacío) y el `agent_id` del subagente."""
    escribir_transcript(repo.parent / "sesion" / carpeta / "agent-abc123.jsonl", lineas)
    assert _editar(monkeypatch, repo, _SQL, [], agent_id="abc123").codigo == codigo


def test_un_agent_id_raro_no_sale_del_directorio(tmp_path: Path) -> None:
    principal = tmp_path / "sesion.jsonl"
    principal.touch()
    payload = {"transcript_path": str(principal), "agent_id": "../../x"}

    assert cargar(HOOK)["transcripts"](payload) == [principal]


def test_fuera_del_repo_no_exige_nada(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Sin `.git` por encima, la raíz cae en el repo del hook."""
    assert _editar(monkeypatch, tmp_path / "scratch", "x.py", []).codigo == 0


def _entregar(monkeypatch: pytest.MonkeyPatch, comando: str, diff: str) -> tuple[str, bool]:
    """Lo que dice el aviso de revisión visual, y si llegó a mirar el diff."""
    git = MagicMock(return_value=subprocess.CompletedProcess([], 0, stdout=diff, stderr=""))
    monkeypatch.setattr(subprocess, "run", git)
    payload = {"tool_input": {"command": comando}}
    salida = lanzar(monkeypatch, "pretooluse_bash_revision_visual.py", payload)
    return salida.stdout, git.called


@pytest.mark.parametrize(
    "comando",
    [
        'git commit -m "x"',
        "gh pr create --fill",
        "cd web && git commit -m x",
        "ENV=dev gh pr create --fill",
        'env -i PATH="$PATH" HOME="$HOME" ENV=dev git commit -m x',
        "env -u DATABASE_URL git commit -m x",
        'GIT_AUTHOR_NAME="a b" git commit -m x',
        "echo msg | git commit -F -",
        "if true; then :; else git commit -m x; fi",
        "npm run dev & git commit -m x",
    ],
)
def test_avisa_de_la_revision_visual_si_se_entrega_web_src(
    monkeypatch: pytest.MonkeyPatch, comando: str
) -> None:
    salida, _ = _entregar(monkeypatch, comando, "web/src/a.tsx\napi/x.py\n")

    contexto = json.loads(salida)["hookSpecificOutput"]["additionalContext"]
    assert "web/src/a.tsx" in contexto
    assert "api/x.py" not in contexto
    assert "pantallas renderizadas en local" in contexto


def test_una_entrega_sin_web_src_no_avisa(monkeypatch: pytest.MonkeyPatch) -> None:
    comando = 'git commit -m "docs: antes de gh pr create, lanzar el revisor"'
    assert _entregar(monkeypatch, comando, "api/x.py\n") == ("", True)


@pytest.mark.parametrize(
    "comando",
    [
        "python - <<'EOF'\ntexto = 'antes de gh pr create'\nEOF",
        "git log --grep 'git commit'",
        "git status",
    ],
)
def test_citar_la_entrega_no_es_entregar(monkeypatch: pytest.MonkeyPatch, comando: str) -> None:
    assert _entregar(monkeypatch, comando, "web/src/a.tsx\n") == ("", False)
