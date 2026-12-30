"""Ratchet: la fórmula de baja por-fila vive solo en db/sql_fragments.py.

Comparar el importe adjudicado de UNA fila contra ``l.importe`` (el presupuesto del
expediente, no el del lote) sobreestima la baja de todo procedimiento con lotes.
No es un parser: busca el texto de la fórmula rota en el árbol de producción.
"""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from db.sql_fragments import BASE_COMPARABLE_SQL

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
        "Fórmula de baja reinventada: usa BAJA_PCT_SQL/EFFECTIVE_BUDGET_SQL de "
        "db/sql_fragments.py, o el agregado de db/repositories/ml_dataset.py si es en "
        f"Python: {violaciones}"
    )


@pytest.mark.parametrize(
    ("ruta", "piezas"),
    [
        # Un lote adjudicado a dos empresas no puede contar su presupuesto dos veces.
        (
            "db/repositories/ml_dataset.py",
            ("presupuesto_efectivo", "SELECT DISTINCT licitacion_id, lote_id"),
        ),
        ("db/repositories/bajas.py", ("BAJA_PCT_SQL", "VALID_PAIR_LOTE")),
        # Lo que se sabe que lleva IVA queda fuera: una baja del 21 % podía ser el impuesto.
        ("db/repositories/pricing.py", ("BASE_COMPARABLE_SQL", "BASE_DECLARADA_SQL")),
    ],
)
def test_los_consumidores_conocidos_usan_la_formula_compartida(
    ruta: str, piezas: tuple[str, ...]
) -> None:
    texto = _leer(ruta)
    assert all(pieza in texto for pieza in piezas)


def test_el_presupuesto_del_lote_solo_cuenta_si_declara_que_va_sin_iva() -> None:
    assert "lo.importe_tipo = 'sin_iva' THEN lo.importe" in BASE_COMPARABLE_SQL
    assert "COALESCE(lo.importe," not in BASE_COMPARABLE_SQL
