"""Ratchet del catálogo del MCP interno contra el esquema real migrado.

Cada tabla nueva de una migración obliga a clasificarla en
``mcp_server/catalogo.py``; cada columna con nombre de secreto obliga a
excluirla o a dejar escrito por qué no lo es (``COLUMNAS_REVISADAS``).
"""

from __future__ import annotations

import os
import re
import secrets
from collections.abc import Iterator
from types import ModuleType

import pytest

from mcp_server.catalogo import (
    CATALOGO,
    COLUMNAS_REVISADAS,
    Visibilidad,
    sentencias_grants,
    sentencias_rol,
)

_PARECE_SECRETO = re.compile(
    r"(hash|secret|token|password|passwd|clave|key|totp|salt|webhook|credential|encrypt"
    r"|signature|private|bearer|cookie)",
    re.I,
)


@pytest.fixture()
def reales(db: ModuleType) -> dict[str, set[str]]:
    """Columnas de las BASE TABLE del schema del test, sin ``alembic_version``."""
    with db.connect() as c:
        filas = c.execute(
            """
            SELECT t.table_name, array_agg(c.column_name::text)
            FROM information_schema.tables t
            JOIN information_schema.columns c USING (table_schema, table_name)
            WHERE table_schema = current_schema()
              AND t.table_type = 'BASE TABLE'
              AND table_name <> 'alembic_version'
            GROUP BY 1
            """
        ).fetchall()
    return {str(tabla): set(columnas) for tabla, columnas in filas}


def test_toda_tabla_clasificada(reales: dict[str, set[str]]) -> None:
    sin_clasificar = set(reales) - set(CATALOGO)
    assert sin_clasificar == set(), f"Clasifica en mcp_server/catalogo.py: {sorted(sin_clasificar)}"
    # Una entrada que apunta a una tabla inexistente es un renombrado olvidado.
    huerfanas = set(CATALOGO) - set(reales)
    assert huerfanas == set(), f"Entradas sin tabla real: {sorted(huerfanas)}"


def test_columnas_de_tablas_con_exclusiones_cubiertas(reales: dict[str, set[str]]) -> None:
    for entrada in CATALOGO.values():
        if entrada.visibilidad is Visibilidad.COLUMNAS_EXCLUIDAS:
            declaradas = {*entrada.columnas_permitidas, *entrada.columnas_excluidas}
            assert reales[entrada.tabla] == declaradas, entrada.tabla


def test_ninguna_columna_visible_parece_secreta_sin_revisar(reales: dict[str, set[str]]) -> None:
    visibles = {
        (e.tabla, col)
        for e in CATALOGO.values()
        if e.visibilidad is not Visibilidad.OCULTA
        for col in e.columnas_permitidas or reales[e.tabla]
    }
    sospechosas = {(t, col) for t, col in visibles if _PARECE_SECRETO.search(col)}
    assert sospechosas <= set(COLUMNAS_REVISADAS), (
        "Columnas con nombre de secreto: exclúyelas en mcp_server/catalogo.py o "
        "añádelas a COLUMNAS_REVISADAS con el motivo"
    )


def test_columnas_revisadas_existen(reales: dict[str, set[str]]) -> None:
    for tabla, col in COLUMNAS_REVISADAS:
        assert col in reales.get(tabla, set()), f"COLUMNAS_REVISADAS obsoleta: {tabla}.{col}"


@pytest.fixture()
def rol(db: ModuleType) -> Iterator[str]:
    """Rol con nombre único (los roles son globales al clúster y hay paralelismo)."""
    nombre = f"tf_mcp_probe_{os.getpid()}_{secrets.token_hex(4)}"
    with db.connect() as c:
        c.execute(f'CREATE ROLE "{nombre}" NOLOGIN NOBYPASSRLS')
    try:
        yield nombre
    finally:
        with db.connect() as c:
            c.execute(f'DROP OWNED BY "{nombre}"')
            c.execute(f'DROP ROLE IF EXISTS "{nombre}"')


def test_grants_aplican_en_postgres(db: ModuleType, rol: str) -> None:
    with db.connect() as c:
        schema = str(c.execute("SELECT current_schema()").fetchone()[0])
        grants = sentencias_grants(rol, schema)
        for sentencia in (*sentencias_rol(rol), *grants, *grants):  # dos veces: es idempotente
            c.execute(sentencia)

        config, *limites = c.execute(
            "SELECT rolconfig, rolconnlimit, rolinherit, rolbypassrls FROM pg_roles "
            "WHERE rolname = %s",
            (rol,),
        ).fetchone()
        assert {"default_transaction_read_only=on", "statement_timeout=15s"} <= set(config)
        assert limites == [5, False, False]
        escritura = c.execute(
            "SELECT count(*) FROM information_schema.role_table_grants "
            "WHERE grantee = %s AND privilege_type <> 'SELECT'",
            (rol,),
        ).fetchone()
        assert escritura[0] == 0
        politicas = c.execute(
            "SELECT tablename FROM pg_policies WHERE schemaname = %s "
            "AND policyname = 'tenderflow_mcp_read'",
            (schema,),
        ).fetchall()
        visibles = {e.tabla for e in CATALOGO.values() if e.visibilidad is not Visibilidad.OCULTA}
        assert {str(r[0]) for r in politicas} == visibles
        puede = c.execute(
            "SELECT has_column_privilege(%s, %s, 'password_hash', 'SELECT'), "
            "has_column_privilege(%s, %s, 'email', 'SELECT'), "
            "has_table_privilege(%s, %s, 'SELECT')",
            (rol, f"{schema}.users", rol, f"{schema}.users", rol, f"{schema}.api_keys"),
        ).fetchone()
        assert tuple(puede) == (False, True, False)


@pytest.mark.schema_propio  # tira `ute_miembros`
def test_grants_abortan_sin_revocar_si_falta_una_tabla_visible(db: ModuleType, rol: str) -> None:
    """Ejecutar antes de las migraciones no puede dejar el rol a medias."""
    with db.connect() as c:
        schema = str(c.execute("SELECT current_schema()").fetchone()[0])
        # Estado previo: un permiso que un REVOKE a medias se llevaría por delante.
        c.execute(f'GRANT USAGE ON SCHEMA "{schema}" TO "{rol}"')
        c.execute(f'GRANT SELECT ON "{schema}"."lotes" TO "{rol}"')
        c.execute(f'DROP TABLE "{schema}"."ute_miembros" CASCADE')

    with (
        db.connect() as c,
        pytest.raises(Exception, match=r"(?s)faltan tablas visibles.*ute_miembros"),
    ):
        for sentencia in sentencias_grants(rol, schema):
            c.execute(sentencia)

    with db.connect() as c:
        estado = c.execute(
            "SELECT has_table_privilege(%s, %s, 'SELECT'), (SELECT count(*) FROM pg_policies "
            "WHERE policyname = 'tenderflow_mcp_read' AND schemaname = %s)",
            (rol, f"{schema}.lotes", schema),
        ).fetchone()
    assert tuple(estado) == (True, 0)
