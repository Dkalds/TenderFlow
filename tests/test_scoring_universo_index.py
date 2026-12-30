"""El predicado de universo que activa el índice parcial de ``v84``, sin BD.

Postgres solo usa un índice parcial si demuestra que el ``WHERE`` implica su
predicado, y no normaliza variantes del ``COALESCE``. Reescribirlo no cambia el
resultado: el plan vuelve en silencio al Parallel Seq Scan de 9,5 s.
"""

from __future__ import annotations

import re
from pathlib import Path
from unittest.mock import MagicMock

import pytest

from db.alembic.versions.v84_lic_universo_cpv_index import INDEX_PREDICATE
from db.repositories.aggregates import AggregateRepository, filtros
from db.sql_fragments import TECHNOLOGY_OBSERVED_SQL

_REPO_ROOT = Path(__file__).resolve().parents[1]


def test_el_predicado_del_indice_es_el_del_fragmento_compartido() -> None:
    # Un ``CREATE INDEX`` no tiene ``FROM``, así que no lleva el alias.
    assert TECHNOLOGY_OBSERVED_SQL.replace("l.", "") == INDEX_PREDICATE


def test_la_consulta_de_competencia_interpola_el_fragmento(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    conexion = MagicMock()
    cursor = conexion.__enter__.return_value.execute
    cursor.return_value = MagicMock(
        description=(("cpv4",), ("media_ofertas",)),
        fetchall=MagicMock(return_value=[]),
        fetchone=MagicMock(return_value=None),
    )
    monkeypatch.setattr(filtros, "connect_read", lambda: conexion)

    assert AggregateRepository().competencia_ofertas_por_cpv4(
        cutoff_iso="2024-08-17T00:00:00+00:00"
    ) == ([], None)

    por_cpv4, _media_global = ejecutadas = [llamada.args[0] for llamada in cursor.call_args_list]
    assert all(TECHNOLOGY_OBSERVED_SQL in sql for sql in ejecutadas)
    # Lo que el índice cubre: sus dos columnas y la del predicado, que el índice ya
    # implica. Una cuarta obliga a bajar al heap sin cambiar ni un resultado.
    assert set(re.findall(r"\bl\.(\w+)", por_cpv4)) == {"id_externo", "cpv", "analysis_universe"}


def test_ningun_modulo_escribe_una_variante_del_predicado() -> None:
    """Da igual el espaciado (Postgres compara árboles), no el valor por defecto ni el comparado."""
    # Busca solo el arranque, para que una variante a medias también cuente.
    arranque = re.compile(r"COALESCE\(\s*(?:\w+\.)?analysis_universe\b")
    canonico = re.compile(
        arranque.pattern + r"\s*,\s*'technology_observed'\s*\)\s*=\s*'technology_observed'"
    )
    vistos = 0
    # ``tests/`` queda fuera: un test puede querer el predicado a mano.
    for paquete in ("db", "services", "scheduler", "api", "scraper"):
        for fichero in sorted((_REPO_ROOT / paquete).rglob("*.py")):
            texto = fichero.read_text(encoding="utf-8")
            for candidato in arranque.finditer(texto):
                linea = texto.count("\n", 0, candidato.start()) + 1
                assert canonico.match(texto, candidato.start()), (
                    f"{fichero.relative_to(_REPO_ROOT)}:{linea}: variante del predicado de "
                    "universo; no la servirá el índice parcial de v84"
                )
                vistos += 1
    assert vistos, "el escáner no ha encontrado ninguna copia: ¿paths mal?"
