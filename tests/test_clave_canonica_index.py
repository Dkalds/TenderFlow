"""El índice vigente y la expresión que consulta la API tienen que ser la misma.

Un índice funcional solo sirve si su expresión coincide carácter a carácter con
la del ``WHERE``. Si divergen no falla nada visible: el planificador lo ignora y
la superficie pública muere por ``statement_timeout``.

La revisión congela su copia en vez de importarla de la app. Si este test falla,
no se toca la constante de una revisión ya aplicada: se escribe una nueva que
reconstruya el índice y se mueve ``_REVISION`` a ella, como de ``v92`` a ``v101``.
"""

from __future__ import annotations

import importlib
from unittest.mock import patch

import pytest

from db.sql_fragments import clave_canonica_sql

_REVISION = importlib.import_module("db.alembic.versions.v101_lic_clave_canonica_index_inmutable")


def test_indice_vigente_coincide_con_la_expresion_de_la_query() -> None:
    """El alias es lo único que cambia: en la migración no hay ``FROM`` que lo abrevie."""
    assert clave_canonica_sql("licitaciones") == _REVISION._CLAVE_CANONICA_SQL


def test_clave_es_un_md5_de_todas_sus_componentes_separadas() -> None:
    """Una componente perdida no rompe ninguna consulta: colapsa contratos distintos."""
    clave = clave_canonica_sql("l")

    assert clave.startswith("md5(")
    assert "l.organo_contratacion" in clave
    assert "l.cpv" in clave
    assert "l.fecha_publicacion" in clave
    assert "l.primera_extraccion" in clave
    assert "l.titulo" in clave
    # Tres separadores para cuatro componentes (la fecha sale de dos columnas).
    assert clave.count("chr(31)") == 3


def test_la_clave_propaga_null_en_vez_de_taparlo() -> None:
    """Dos filas sin órgano no colapsan porque ``NULL = NULL`` no es cierto; un
    ``coalesce`` alrededor del hash las haría desaparecer de la superficie pública."""
    clave = clave_canonica_sql("l")

    assert "nullif(" in clave
    assert not clave.startswith("md5(coalesce(")


def _sql_emitido(funcion: str, *, dialecto: str = "postgresql") -> list[str]:
    emitido: list[str] = []
    with patch.object(_REVISION, "op") as op_falso:
        op_falso.get_bind.return_value.dialect.name = dialecto
        op_falso.execute.side_effect = emitido.append
        getattr(_REVISION, funcion)()
    return emitido


def _posicion(emitido: list[str], prefijo: str) -> int:
    return next(i for i, s in enumerate(emitido) if s.startswith(prefijo))


def test_upgrade_crea_el_indice_sin_bloquear_y_sin_morir_por_timeout() -> None:
    emitido = _sql_emitido("upgrade")

    assert "SET statement_timeout = 0" in emitido
    crear = _posicion(emitido, "CREATE INDEX")
    # El viejo se tira después de que el nuevo exista: nunca sin índice.
    assert crear < _posicion(emitido, "DROP INDEX")
    assert "CONCURRENTLY" in emitido[crear]
    assert "IF NOT EXISTS idx_lic_clave_canonica_v101" in emitido[crear]
    assert _REVISION._CLAVE_CANONICA_SQL in emitido[crear]
    # Sin estadísticas de la columna recién rellenada, el planificador lo ignoraría.
    assert emitido[-1] == "ANALYZE licitaciones"


def test_downgrade_deja_el_indice_anterior_tambien_sin_bloquear() -> None:
    emitido = _sql_emitido("downgrade")

    assert any(
        "DROP INDEX CONCURRENTLY IF EXISTS idx_lic_clave_canonica_v101" in s for s in emitido
    )
    crear = emitido[_posicion(emitido, "CREATE INDEX")]
    assert "IF NOT EXISTS idx_lic_clave_canonica " in crear


@pytest.mark.parametrize("funcion", ["upgrade", "downgrade"])
def test_fuera_de_postgres_no_emite_nada(funcion: str) -> None:
    assert _sql_emitido(funcion, dialecto="sqlite") == []
