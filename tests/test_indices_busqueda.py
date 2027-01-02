"""Los índices de ``v142``/``v143``/``v172``/``v244`` y las expresiones que consulta la API son las mismas.

Si divergen no falla nada visible: el planificador ignora el índice y la búsqueda
vuelve al escaneo de ~1,64 M filas. Las revisiones congelan su copia en vez de
importarla de ``db/``; este test es el precio.

Si falla la comparación **no** se toca la constante de una revisión ya escrita:
se escribe otra que reconstruya el índice y se apunta aquí a ella (``v92`` → ``v101``).
"""

from __future__ import annotations

import importlib
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest

from db.sql_fragments import fold_expr, tecnologia_tokens_sql
from db.terminos_busqueda import COLUMNAS_LITERALES

_V142: Any = importlib.import_module("db.alembic.versions.v142_lic_tecnologia_tokens_gin")
_V143: Any = importlib.import_module("db.alembic.versions.v143_lic_busqueda_plegada_trgm")
_V172: Any = importlib.import_module("db.alembic.versions.v172_empresas_busqueda_trgm")
_V244: Any = importlib.import_module("db.alembic.versions.v244_lic_ml_tecnologias_tokens_gin")
_TODAS = pytest.mark.parametrize(
    "modulo", [_V142, _V143, _V172, _V244], ids=["v142", "v143", "v172", "v244"]
)


def test_el_indice_de_tecnologia_indexa_la_expresion_del_filtro() -> None:
    assert tecnologia_tokens_sql("tecnologia") == _V142._TOKENS_TECNOLOGIA_SQL
    assert tecnologia_tokens_sql("ml_tecnologias") == _V244._TOKENS_ML_SQL


def test_hay_un_trigram_por_cada_columna_de_la_busqueda_con_su_expresion_plegada() -> None:
    """Un ``OR`` solo usa índices si **todas** sus ramas lo tienen."""
    columnas = {
        "idx_lic_titulo_plegado_trgm": "titulo",
        "idx_lic_descripcion_plegada_trgm": "descripcion",
        "idx_lic_organo_plegado_trgm": "organo_contratacion",
        "idx_lic_id_externo_plegado_trgm": "id_externo",
    }
    assert {i: fold_expr(c) for i, c in columnas.items()} == _V143._INDICES_PLEGADOS
    assert set(columnas.values()) == set(COLUMNAS_LITERALES)


def test_v172_indexa_el_nombre_plegado_que_buscan_la_paleta_y_el_listado() -> None:
    from db.repositories import busqueda, empresas

    assert fold_expr("nombre_canonico") == _V172.NOMBRE_PLEGADO
    assert f"{_V172.NOMBRE_PLEGADO} LIKE %s" in empresas._LISTA_WHERE_BUSQUEDA
    assert "fold_expr('nombre_canonico')" in Path(busqueda.__file__).read_text(encoding="utf-8")


def _sql_emitido(
    modulo: Any, funcion: str, *, dialecto: str = "postgresql", indisvalid: bool | None = None
) -> tuple[list[str], Any]:
    """El DDL de ``upgrade``/``downgrade`` con ``op`` sustituido.

    ``indisvalid`` es lo que contesta ``pg_index``: ``None`` si el índice no existe,
    ``False`` si quedó a medias de un intento fallido.
    """
    emitido: list[str] = []
    with patch.object(modulo, "op") as op_falso:
        op_falso.get_bind.return_value.dialect.name = dialecto
        op_falso.get_bind.return_value.exec_driver_sql.return_value.fetchone.return_value = (
            None if indisvalid is None else (indisvalid,)
        )
        op_falso.execute.side_effect = emitido.append
        getattr(modulo, funcion)()
    return emitido, op_falso


def _crear(nombre: str, tabla: str, indexado: str) -> str:
    return f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {nombre} ON {tabla} USING gin ({indexado})"


@pytest.mark.parametrize(
    ("modulo", "esperado"),
    [
        (
            _V142,
            [
                _crear(
                    "idx_lic_tecnologia_tokens",
                    "licitaciones",
                    f"({tecnologia_tokens_sql('tecnologia')})",
                ),
                "ANALYZE licitaciones",
            ],
        ),
        (
            _V143,
            [
                "CREATE EXTENSION IF NOT EXISTS pg_trgm",
                *(
                    _crear(nombre, "licitaciones", f"({expresion}) gin_trgm_ops")
                    for nombre, expresion in _V143._INDICES_PLEGADOS.items()
                ),
                "ANALYZE licitaciones",
            ],
        ),
        (
            _V172,
            [
                "CREATE EXTENSION IF NOT EXISTS pg_trgm",
                *(
                    _crear(nombre, tabla, f"({expresion}) gin_trgm_ops")
                    for nombre, (tabla, expresion) in _V172.INDICES.items()
                ),
                "ANALYZE empresas",
                "ANALYZE empresa_aliases",
            ],
        ),
        (
            _V244,
            [
                _crear(
                    "idx_lic_ml_tecnologias_tokens",
                    "licitaciones",
                    f"({tecnologia_tokens_sql('ml_tecnologias')})",
                ),
                "ANALYZE licitaciones",
            ],
        ),
    ],
    ids=["v142", "v143", "v172", "v244"],
)
def test_crea_los_indices_sin_bloquear_y_sin_morir_por_timeout(
    modulo: Any, esperado: list[str]
) -> None:
    emitido, op_falso = _sql_emitido(modulo, "upgrade")

    assert emitido == ["SET statement_timeout = 0", "SET lock_timeout = '30s'", *esperado]
    # `CONCURRENTLY` no puede ir dentro de una transacción.
    op_falso.get_context.return_value.autocommit_block.assert_called_once()


@_TODAS
def test_un_indice_invalido_de_un_intento_fallido_se_tira_antes_de_crear(modulo: Any) -> None:
    """El ``IF NOT EXISTS`` de un reintento daría por bueno un índice ``INVALID``."""
    emitido, _ = _sql_emitido(modulo, "upgrade", indisvalid=False)

    tiradas = [s for s in emitido if s.startswith("DROP INDEX CONCURRENTLY IF EXISTS")]
    creadas = [s for s in emitido if s.startswith("CREATE INDEX")]
    assert len(tiradas) == len(creadas) >= 1
    for tirada in tiradas:
        nombre = tirada.rsplit(" ", 1)[1]
        siguiente = emitido[emitido.index(tirada) + 1]
        assert siguiente.startswith(f"CREATE INDEX CONCURRENTLY IF NOT EXISTS {nombre} ")


@_TODAS
def test_un_indice_valido_no_se_toca(modulo: Any) -> None:
    emitido, _ = _sql_emitido(modulo, "upgrade", indisvalid=True)
    assert not [s for s in emitido if s.startswith("DROP INDEX")]


@pytest.mark.parametrize(
    ("modulo", "indices"),
    [
        (_V142, ["idx_lic_tecnologia_tokens"]),
        (_V143, [*reversed(_V143._INDICES_PLEGADOS)]),
        (_V244, ["idx_lic_ml_tecnologias_tokens"]),
    ],
    ids=["v142", "v143", "v244"],
)
def test_los_downgrades_tiran_sus_indices_sin_bloquear(modulo: Any, indices: list[str]) -> None:
    emitido, _ = _sql_emitido(modulo, "downgrade")
    tiradas = [f"DROP INDEX CONCURRENTLY IF EXISTS {nombre}" for nombre in indices]
    assert emitido == ["SET lock_timeout = '30s'", *tiradas]


@_TODAS
@pytest.mark.parametrize("funcion", ["upgrade", "downgrade"])
def test_fuera_de_postgres_no_emite_nada(modulo: Any, funcion: str) -> None:
    assert _sql_emitido(modulo, funcion, dialecto="sqlite")[0] == []
