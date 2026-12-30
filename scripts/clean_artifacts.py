"""Limpieza de artefactos de desarrollo, portable en Windows/Linux/macOS."""

from __future__ import annotations

import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Directorios de cache comunes en el repo.
CACHE_DIRS = [
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
    "htmlcov",
]

# Archivos temporales comunes que generan scripts/CI local.
TEMP_FILES = [
    "cov80.txt",
    "full_cov.txt",
    "_test_summary.txt",
    "pytest-run.txt",
]


if __name__ == "__main__":
    for carpeta in [*ROOT.rglob("__pycache__"), *(ROOT / rel for rel in CACHE_DIRS)]:
        shutil.rmtree(carpeta, ignore_errors=True)
    for rel in TEMP_FILES:
        (ROOT / rel).unlink(missing_ok=True)
