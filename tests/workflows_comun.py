"""Lectura de ``.github/workflows/`` para los tests que comprueban sus YAML."""

from __future__ import annotations

from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlsplit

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


def runs_de_github(ruta: str, runs: list[dict[str, Any]]) -> dict[str, Any]:
    """Lo que contesta GitHub a ``…/runs?…`` si el workflow tiene ``runs``, del más nuevo
    al más viejo: filtra y cuenta antes de cortar la página. Sin ``event``, es del cron."""
    pedido = dict(parse_qsl(urlsplit(ruta).query))
    evento, estado = pedido.get("event"), pedido.get("status")
    casan = [
        r
        for r in runs
        if (evento is None or r.get("event", "schedule") == evento)
        and (estado is None or estado in (r.get("status"), r.get("conclusion")))
    ]
    tope, pagina = int(pedido.get("per_page", 30)), int(pedido.get("page", 1))
    return {"total_count": len(casan), "workflow_runs": casan[(pagina - 1) * tope : pagina * tope]}
