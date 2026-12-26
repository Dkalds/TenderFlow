"""v206: ``idx_adj_nif_norm`` sobre el NIF normalizado de ``adjudicaciones``.

Como con ``v195``, un índice de expresión solo se usa si la consulta repite su
expresión; si divergen no falla nada, la búsqueda de lo propio vuelve a recorrer
la tabla entera. La migración congela su copia, así que aquí se fija que es la de
``db.repositories.competencia_esperada`` y que el filtro la recorre. Si diverge,
la corrección es una revisión nueva, no editar ``v206``.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from db.database import connect
from db.repositories.competencia_esperada import _NIF_NORMALIZADO

_REVISION = "v206_adj_nif_normalizado_indice"
_RUTA = Path(__file__).resolve().parents[1] / "db" / "alembic" / "versions" / f"{_REVISION}.py"


def _cargar() -> Any:
    spec = importlib.util.spec_from_file_location(_REVISION, _RUTA)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _emitido(
    funcion: str, *, dialecto: str = "postgresql", valido: tuple[bool] | None = None
) -> list[str]:
    modulo = _cargar()
    emitido: list[str] = []
    with patch.object(modulo, "op") as op_falso:
        op_falso.get_bind.return_value.dialect.name = dialecto
        op_falso.get_bind.return_value.exec_driver_sql.return_value.fetchone.return_value = valido
        op_falso.execute.side_effect = emitido.append
        getattr(modulo, funcion)()
    return emitido


def test_encadena_con_v205_y_copia_la_expresion_del_filtro() -> None:
    modulo = _cargar()
    assert modulo.revision == _REVISION
    assert modulo.down_revision == "v205_mv_canonicas_relanzamiento"
    assert _NIF_NORMALIZADO.replace("a.nif", "nif") == modulo.NIF_NORMALIZADO_SQL


def test_crea_el_indice_concurrente_analiza_y_resetea_los_timeouts() -> None:
    emitido = _emitido("upgrade")
    (crear,) = [s for s in emitido if "CREATE INDEX" in s]
    assert crear.startswith(
        "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_adj_nif_norm ON adjudicaciones (("
    )
    assert "ANALYZE adjudicaciones" in emitido
    assert emitido[-2:] == ["RESET lock_timeout", "RESET statement_timeout"]


def test_un_indice_invalido_de_un_intento_fallido_se_tira_antes_de_crearlo() -> None:
    """Si no, el ``IF NOT EXISTS`` del reintento lo daría por bueno."""
    emitido = _emitido("upgrade", valido=(False,))
    tirar = emitido.index("DROP INDEX CONCURRENTLY IF EXISTS idx_adj_nif_norm")
    crear = next(i for i, s in enumerate(emitido) if "CREATE INDEX" in s)
    assert tirar < crear


def test_downgrade_y_fuera_de_postgres() -> None:
    assert "DROP INDEX CONCURRENTLY IF EXISTS idx_adj_nif_norm" in _emitido("downgrade")
    assert _emitido("upgrade", dialecto="sqlite") == []


@pytest.mark.usefixtures("tmp_db")
def test_el_filtro_de_lo_propio_recorre_los_dos_indices() -> None:
    """Empresa **o** NIF: sin índice en una de las dos ramas, se recorre la tabla.

    Con ``enable_seqscan`` apagado el plan solo puede usar índices que casen, que
    es lo que se puede romper; con una tabla vacía elegiría el escaneo igual.
    """
    # S608 no aplica: la expresión es constante de código y los valores van ligados.
    sql = (
        "SELECT a.licitacion_id FROM adjudicaciones a "  # noqa: S608
        f"WHERE a.empresa_id = ANY(%s) OR {_NIF_NORMALIZADO} = ANY(%s)"
    )
    with connect() as c:
        c.execute("SET enable_seqscan = off")
        plan = "\n".join(
            str(f[0]) for f in c.execute("EXPLAIN " + sql, ([1], ["B12345674"])).fetchall()
        )
    assert "idx_adj_nif_norm" in plan
    assert "idx_adj_empresa" in plan
