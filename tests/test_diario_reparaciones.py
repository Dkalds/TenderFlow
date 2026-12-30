"""Diario de reparaciones: qué anota, qué conserva y qué deshace (``v230``)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest

from db.connection import _PgConnAdapter
from db.database import connect
from db.diario_reparaciones import activar, cambios
from db.empresas import create_empresa
from db.retention import purgar_por_fecha

pytestmark = pytest.mark.usefixtures("tmp_db")

CORRIDA = "prueba:v1"


def filas(sql: str, *parametros: object) -> list[tuple[Any, ...]]:
    with connect() as c:
        return [tuple(f) for f in c.execute(sql, parametros).fetchall()]


def renombrar(conn: _PgConnAdapter, empresa_id: int, nombre: str) -> None:
    conn.execute(
        "UPDATE empresas SET nombre_canonico = %s WHERE empresa_id = %s", (nombre, empresa_id)
    )


# ── Anotar ───────────────────────────────────────────────────────────────────


def test_sin_activar_no_anota_nada() -> None:
    with connect() as c:
        empresa_id = create_empresa(c, nombre_canonico="Acme")
        renombrar(c, empresa_id, "Acme SL")
        c.execute("DELETE FROM empresas WHERE empresa_id = %s", (empresa_id,))
    assert filas("SELECT count(*) FROM diario_reparaciones") == [(0,)]


def test_activado_anota_alta_cambio_y_borrado() -> None:
    with connect() as c:
        activar(c, CORRIDA)
        empresa_id = create_empresa(c, nombre_canonico="Acme")
        renombrar(c, empresa_id, "Acme SL")
        c.execute("DELETE FROM empresas WHERE empresa_id = %s", (empresa_id,))
        alta, cambio, borrado = cambios(c)

    assert [(x.tabla, x.op) for x in (alta, cambio, borrado)] == [
        ("empresas", "I"),
        ("empresas", "U"),
        ("empresas", "D"),
    ]
    assert alta.antes is None and borrado.despues is None
    assert cambio.columnas() == {"nombre_canonico"}
    assert borrado.antes is not None and borrado.antes["nombre_canonico"] == "Acme SL"
    assert filas("SELECT DISTINCT corrida, clave FROM diario_reparaciones") == [
        (CORRIDA, {"empresa_id": empresa_id})
    ]


def test_solo_ve_los_cambios_de_su_transaccion() -> None:
    for _ in range(2):
        with connect() as c:
            activar(c, CORRIDA)
            create_empresa(c, nombre_canonico="Acme")
            assert len(cambios(c)) == 1


def test_no_se_queda_activado_en_la_conexion_del_pool() -> None:
    with connect() as c:
        activar(c, CORRIDA)
        create_empresa(c, nombre_canonico="Acme")
    for _ in range(3):
        with connect() as c:
            create_empresa(c, nombre_canonico="Otra")
    assert filas("SELECT count(*) FROM diario_reparaciones") == [(1,)]


# ── Purga ────────────────────────────────────────────────────────────────────


def test_la_purga_conserva_lo_borrado_sin_datos_personales() -> None:
    viejo = datetime.now(UTC) - timedelta(days=31)
    with connect() as c:
        for tabla, op, deshecho in (
            ("licitaciones_history", "D", None),
            ("licitaciones_history", "D", viejo),
            ("empresa_aliases", "D", None),
            ("empresas", "U", None),
            ("empresas", "I", None),
        ):
            c.execute(
                "INSERT INTO diario_reparaciones "
                "(corrida, tabla, clave, op, registrado_at, deshecho_at) "
                "VALUES (%s, %s, '{}', %s, %s, %s)",
                (CORRIDA, tabla, op, viejo, deshecho),
            )
    resultado = purgar_por_fecha(
        [("diario_reparaciones", "registrado_at", 30)], dlq_days=0, apply=True
    )
    assert resultado["diario_reparaciones"] == 4
    assert filas("SELECT tabla, op, deshecho_at FROM diario_reparaciones") == [
        ("licitaciones_history", "D", None)
    ]
