"""v195: ``idx_lic_organo_slug`` sobre el slug de órgano de la superficie pública.

Un índice de expresión solo se usa si la expresión de la consulta coincide
carácter a carácter con la suya; si divergen no falla nada, el filtro de órgano
vuelve al escaneo completo con regexp. La migración congela su copia (no importa
la app), así que aquí se fija que esa copia es la de
``db.repositories.publico._organo_slug_sql`` y que el listado de un órgano la
recorre en la base migrada. Si diverge, la corrección es una revisión nueva que
reconstruya el índice, no editar ``v195``.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from db.database import connect
from db.repositories.publico import _organo_slug_sql

_RUTA = (
    Path(__file__).resolve().parents[1]
    / "db"
    / "alembic"
    / "versions"
    / "v195_lic_organo_slug_indice.py"
)


def _cargar() -> Any:
    spec = importlib.util.spec_from_file_location("v195_lic_organo_slug_indice", _RUTA)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _emitido(funcion: str, *, dialecto: str = "postgresql") -> list[str]:
    modulo = _cargar()
    emitido: list[str] = []
    with patch.object(modulo, "op") as op_falso:
        op_falso.get_bind.return_value.dialect.name = dialecto
        op_falso.execute.side_effect = emitido.append
        getattr(modulo, funcion)()
    return emitido


def test_encadena_con_v194() -> None:
    modulo = _cargar()
    assert modulo.revision == "v195_lic_organo_slug_indice"
    assert modulo.down_revision == "v194_documentos_origen_retirado"


def test_la_copia_congelada_es_la_expresion_del_filtro() -> None:
    """El alias de la migración es el nombre de la tabla; en la consulta, ``l``."""
    assert _organo_slug_sql("licitaciones") == _cargar().ORGANO_SLUG_SQL


def test_crea_el_indice_concurrente_analiza_y_resetea_los_timeouts() -> None:
    emitido = _emitido("upgrade")
    (crear,) = [s for s in emitido if "CREATE INDEX" in s]
    assert crear.startswith(
        "CREATE INDEX CONCURRENTLY IF NOT EXISTS idx_lic_organo_slug ON licitaciones (("
    )
    assert "ANALYZE licitaciones" in emitido
    assert emitido[-2:] == ["RESET lock_timeout", "RESET statement_timeout"]


def test_un_indice_invalido_de_un_intento_fallido_se_tira_antes_de_crearlo() -> None:
    """Si no, el ``IF NOT EXISTS`` del reintento lo daría por bueno."""
    modulo = _cargar()
    emitido: list[str] = []
    with patch.object(modulo, "op") as op_falso:
        op_falso.get_bind.return_value.dialect.name = "postgresql"
        op_falso.get_bind.return_value.exec_driver_sql.return_value.fetchone.return_value = (False,)
        op_falso.execute.side_effect = emitido.append
        modulo.upgrade()
    tirar = emitido.index("DROP INDEX CONCURRENTLY IF EXISTS idx_lic_organo_slug")
    crear = next(i for i, s in enumerate(emitido) if "CREATE INDEX" in s)
    assert tirar < crear


def test_downgrade_y_fuera_de_postgres() -> None:
    assert _emitido("downgrade") == ["DROP INDEX CONCURRENTLY IF EXISTS idx_lic_organo_slug"]
    assert _emitido("upgrade", dialecto="sqlite") == []


@pytest.mark.usefixtures("tmp_db")
def test_el_listado_de_un_organo_recorre_el_indice() -> None:
    """Con ``enable_seqscan`` apagado el plan solo puede usar un índice que case.

    Con cuatro filas el planificador elegiría el escaneo igualmente; apagarlo
    prueba que la expresión del filtro y la del índice son la misma, que es lo
    que se puede romper.
    """
    # S608 no aplica: la expresión es constante de código y el slug va ligado.
    sql = "SELECT l.id_externo FROM licitaciones l WHERE " + _organo_slug_sql("l") + " = %s"  # noqa: S608
    with connect() as c:
        c.execute("SET enable_seqscan = off")
        plan = "\n".join(
            str(f[0])
            for f in c.execute("EXPLAIN " + sql, ("ayuntamiento-de-sepulveda",)).fetchall()
        )
    assert "idx_lic_organo_slug" in plan
