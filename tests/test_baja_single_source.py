"""Ratchet: la fórmula de baja por-fila vive solo en db/sql_fragments.py.

Comparar el importe adjudicado de UNA fila contra ``l.importe`` (el presupuesto del
expediente, no el del lote) sobreestima la baja de todo procedimiento con lotes.
No es un parser: busca el texto de la fórmula rota en el árbol de producción.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

_REPO_ROOT = Path(__file__).resolve().parents[1]

_SCAN_DIRS = ("api", "db", "scheduler", "scraper", "services")

_ALLOWED_FILES = frozenset(
    {
        "db/sql_fragments.py",
        # Calcula la fórmula rota a propósito, para medir el delta (`make audit-truth`).
        "db/domain_truth_audit.py",
    }
)

_ROTA_SQL = re.compile(
    r"\(\s*l\.importe\s*-\s*a\.importe_adjudicado\s*\)"
    r"|a\.importe_adjudicado\s*\)?\s*/\s*l\.importe\b"
)

# La misma fórmula en Python sobre las claves de una fila ya leída:
# (row["importe"] - row["importe_adjudicado"]) / row["importe"], con float(...), .get() o espacios.
_CLAVE = r"""\[?['"]importe['"]\]?|\.get\(\s*['"]importe['"]\s*\)"""
_CLAVE_ADJ = r"""\[?['"]importe_adjudicado['"]\]?|\.get\(\s*['"]importe_adjudicado['"]\s*\)"""
_ROTA_PYTHON = re.compile(
    rf"(?:{_CLAVE})[^\n]{{0,40}}-[^\n]{{0,40}}(?:{_CLAVE_ADJ})[^\n]{{0,60}}/[^\n]{{0,40}}"
    rf"(?:{_CLAVE})"
)


def _leer(ruta: str) -> str:
    return (_REPO_ROOT / ruta).read_text(encoding="utf-8")


@pytest.mark.parametrize("rota", [_ROTA_SQL, _ROTA_PYTHON], ids=["sql", "python"])
def test_nadie_reinventa_la_formula_rota(rota: re.Pattern[str]) -> None:
    rutas = [
        fichero.relative_to(_REPO_ROOT).as_posix()
        for directorio in _SCAN_DIRS
        for fichero in sorted((_REPO_ROOT / directorio).rglob("*.py"))
    ]
    violaciones = [r for r in rutas if r not in _ALLOWED_FILES and rota.search(_leer(r))]
    assert not violaciones, (
        "Fórmula de baja reinventada: usa BAJA_PCT_SQL/BASE_COMPARABLE_SQL de "
        "db/sql_fragments.py, o el agregado de db/repositories/ml_dataset.py si es en "
        f"Python: {violaciones}"
    )
