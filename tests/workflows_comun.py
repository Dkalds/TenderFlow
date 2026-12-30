"""Lectura de ``.github/workflows/`` para los tests que comprueban sus YAML."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml

WORKFLOWS = Path(__file__).resolve().parents[1] / ".github" / "workflows"


def leer(nombre: str) -> dict[Any, Any]:
    """El workflow entero. PyYAML lee la clave ``on:`` como el booleano ``True``."""
    doc = yaml.safe_load((WORKFLOWS / nombre).read_text(encoding="utf-8"))
    assert isinstance(doc, dict)
    return doc


def todos() -> dict[str, dict[Any, Any]]:
    """Cada workflow del repo por el nombre de su fichero."""
    return {f.name: leer(f.name) for f in sorted(WORKFLOWS.glob("*.yml"))}


def pasos(doc: dict[Any, Any]) -> list[dict[str, Any]]:
    """Los pasos de todos los jobs; un job que llama a un reutilizable no tiene."""
    return [paso for job in doc["jobs"].values() for paso in job.get("steps", [])]
