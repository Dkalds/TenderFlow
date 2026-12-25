"""Hook que impide editar una migración que ya está en origin/master (AGENTS.md §3.3)."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

HOOK = Path(__file__).resolve().parents[1] / ".claude/hooks/pretooluse_edit_migraciones.py"


def _git(repo: Path, *args: str) -> None:
    identidad = [
        "-c",
        "user.name=t",
        "-c",
        "user.email=t@example.com",
        "-c",
        "commit.gpgsign=false",
    ]
    subprocess.run(["git", *identidad, *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """Un repo con `v1` en origin/master y `v2` commiteada solo en la rama."""
    versiones = tmp_path / "db/alembic/versions"
    versiones.mkdir(parents=True)
    _git(tmp_path, "init", "-q")
    (versiones / "v1.py").write_text("a = 1\n", encoding="utf-8")
    (tmp_path / "otro.py").write_text("a = 1\n", encoding="utf-8")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "v1")
    _git(tmp_path, "update-ref", "refs/remotes/origin/master", "HEAD")
    (versiones / "v2.py").write_text("a = 2\n", encoding="utf-8")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-qm", "v2")
    return tmp_path


def _editar(repo: Path, ruta: str) -> subprocess.CompletedProcess[bytes]:
    payload = json.dumps({"tool_input": {"file_path": ruta}, "cwd": str(repo)})
    return subprocess.run(
        [sys.executable, str(HOOK)], input=payload.encode(), capture_output=True, check=False
    )


def test_bloquea_una_migracion_integrada(repo: Path) -> None:
    for ruta in ("db/alembic/versions/v1.py", str(repo / "db/alembic/versions/v1.py")):
        proc = _editar(repo, ruta)
        assert proc.returncode == 2
        assert "append-only" in proc.stderr.decode("utf-8")


@pytest.mark.parametrize(
    "rel",
    [
        "db/alembic/versions/v2.py",  # commiteada en la rama, sin integrar
        "db/alembic/versions/v3.py",  # nueva
        "otro.py",  # está en origin/master, pero no es una migración
    ],
)
def test_deja_pasar_lo_demas(repo: Path, rel: str) -> None:
    assert _editar(repo, rel).returncode == 0


def test_sin_origin_master_deja_pasar(repo: Path) -> None:
    _git(repo, "update-ref", "-d", "refs/remotes/origin/master")
    assert _editar(repo, "db/alembic/versions/v1.py").returncode == 0
