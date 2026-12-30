"""Hook que impide editar una migración que ya está en origin/master (AGENTS.md §3.3)."""

import subprocess
from pathlib import Path

import pytest

from tests.hooks_comun import Salida, lanzar


def _git(repo: Path, *args: str) -> None:
    ajustes = ("user.name=t", "user.email=t@example.com", "commit.gpgsign=false")
    identidad = [parte for ajuste in ajustes for parte in ("-c", ajuste)]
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


def _editar(monkeypatch: pytest.MonkeyPatch, repo: Path, ruta: str) -> Salida:
    payload = {"tool_input": {"file_path": ruta}, "cwd": str(repo)}
    return lanzar(monkeypatch, "pretooluse_edit_migraciones.py", payload)


@pytest.mark.parametrize("absoluta", [False, True])
def test_bloquea_una_migracion_integrada(
    repo: Path, monkeypatch: pytest.MonkeyPatch, absoluta: bool
) -> None:
    ruta = "db/alembic/versions/v1.py"
    salida = _editar(monkeypatch, repo, str(repo / ruta) if absoluta else ruta)
    assert salida.codigo == 2
    assert "append-only" in salida.stderr


@pytest.mark.parametrize(
    "rel",
    [
        "db/alembic/versions/v2.py",  # commiteada en la rama, sin integrar
        "db/alembic/versions/v3.py",  # nueva
        "otro.py",  # está en origin/master, pero no es una migración
    ],
)
def test_deja_pasar_lo_demas(repo: Path, monkeypatch: pytest.MonkeyPatch, rel: str) -> None:
    assert _editar(monkeypatch, repo, rel).codigo == 0


def test_sin_origin_master_deja_pasar(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    _git(repo, "update-ref", "-d", "refs/remotes/origin/master")
    assert _editar(monkeypatch, repo, "db/alembic/versions/v1.py").codigo == 0
