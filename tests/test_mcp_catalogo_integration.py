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

from db.mcp_rol import rol_clientes
from mcp_server.catalogo import (
    CATALOGO,
    COLUMNAS_REVISADAS,
    Visibilidad,
    sentencias_grants,
    sentencias_rol,
    tablas_visibles,
)

_PARECE_SECRETO = re.compile(
    r"(hash|secret|token|password|passwd|clave|key|totp|salt|webhook|credential|encrypt"
    r"|signature|private|bearer|cookie)",
    re.I,
)


@pytest.fixture()
def reales(db: ModuleType) -> dict[str, set[str]]:
    """Columnas de las tablas del schema del test (sin ``alembic_version``) y de la única vista visible."""
    with db.connect() as c:
        filas = c.execute(
            """
            SELECT t.table_name, array_agg(c.column_name::text)
            FROM information_schema.tables t
            JOIN information_schema.columns c USING (table_schema, table_name)
            WHERE table_schema = current_schema()
              AND (t.table_type = 'BASE TABLE' OR table_name = 'licitaciones_unicas')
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
            for r in (rol_clientes(nombre), nombre):
                # El de clientes solo existe si el test llegó a aplicar los grants.
                if c.execute("SELECT 1 FROM pg_roles WHERE rolname = %s", (r,)).fetchone():
                    c.execute(f'DROP OWNED BY "{r}"')
                    c.execute(f'DROP ROLE "{r}"')


def test_grants_aplican_en_postgres(db: ModuleType, rol: str) -> None:
    with db.connect() as c:
        schema = str(c.execute("SELECT current_schema()").fetchone()[0])
        grants = sentencias_grants(rol, schema)
        for sentencia in (*sentencias_rol(rol), *grants):
            c.execute(sentencia)
        # Repetirlos es idempotente, y retira la tabla entera a quien ya la leía.
        c.execute(f'GRANT SELECT ON "{schema}"."watchlist_items" TO "{rol_clientes(rol)}"')
        for sentencia in grants:
            c.execute(sentencia)

        config, *limites = c.execute(
            "SELECT rolconfig, rolconnlimit, rolinherit, rolbypassrls FROM pg_roles "
            "WHERE rolname = %s",
            (rol,),
        ).fetchone()
        assert {"default_transaction_read_only=on", "statement_timeout=15s"} <= set(config)
        assert limites == [8, False, False]
        escritura = c.execute(
            "SELECT count(*) FROM information_schema.role_table_grants "
            "WHERE grantee = ANY (%s) AND privilege_type <> 'SELECT'",
            ([rol, rol_clientes(rol)],),
        ).fetchone()
        assert escritura[0] == 0
        # La política existe en cada tabla que lee cada rol y no en las ocultas.
        con_politica: dict[str, set[str]] = {}
        for tabla, politica in c.execute(
            "SELECT tablename, policyname FROM pg_policies WHERE schemaname = %s "
            "AND policyname LIKE 'tenderflow_mcp%%_read'",
            (schema,),
        ).fetchall():
            con_politica.setdefault(str(politica), set()).add(str(tabla))
        # Una vista no admite políticas: valen las de sus tablas.
        visibles = [e for e in tablas_visibles() if e.tabla != "licitaciones_unicas"]
        assert con_politica == {
            "tenderflow_mcp_read": {e.tabla for e in visibles if not e.de_cliente},
            "tenderflow_mcp_clientes_read": {e.tabla for e in visibles},
        }

        def lee(quien: str, tabla: str, columna: str) -> bool:
            fila = c.execute(
                "SELECT has_column_privilege(%s, %s, %s, 'SELECT')",
                (quien, f"{schema}.{tabla}", columna),
            ).fetchone()
            return bool(fila[0])

        # Columna a columna, cada rol lee lo que dice la etiqueta de su tabla y nada más.
        legibles: dict[str, dict[str, set[str]]] = {rol: {}, rol_clientes(rol): {}}
        columnas: dict[str, set[str]] = {}
        for quien, tabla, columna, puede in c.execute(
            "SELECT r.rol, t.relname::text, a.attname::text, "
            "       has_column_privilege(r.rol, t.oid, a.attnum, 'SELECT') "
            "FROM unnest(%s::text[]) AS r(rol), pg_class t "
            "JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum > 0 AND NOT a.attisdropped "
            "WHERE t.relnamespace = to_regnamespace(%s) AND t.relkind IN ('r', 'p', 'v', 'm')",
            (list(legibles), schema),
        ).fetchall():
            columnas.setdefault(tabla, set()).add(columna)
            if puede:
                legibles[quien].setdefault(tabla, set()).add(columna)
        segun_etiqueta = {
            e.tabla: columnas[e.tabla] - set(e.columnas_excluidas)
            for e in CATALOGO.values()
            if e.visibilidad is not Visibilidad.OCULTA
        }
        assert legibles[rol_clientes(rol)] == segun_etiqueta
        assert legibles[rol] == {
            tabla: cols for tabla, cols in segun_etiqueta.items() if not CATALOGO[tabla].de_cliente
        }

        # El de mercado no ve a ningún cliente, ni heredando del que puede asumir.
        assert lee(rol, "licitaciones", "titulo")
        assert not lee(rol, "users", "email")
        assert not lee(rol, "pursuits", "id")
        # password_hash no es legible para nadie, el resto de users sí para el de clientes.
        assert lee(rol_clientes(rol), "users", "email")
        assert lee(rol_clientes(rol), "licitaciones", "titulo")
        assert not lee(rol_clientes(rol), "users", "password_hash")
        assert not lee(rol_clientes(rol), "api_keys", "id")
        # Lo que la pantalla llama privado no se lee; el resto de la fila, sí.
        for tabla, privada in (
            ("watchlist_items", "nota"),
            ("radar_dismissals", "motivo"),
            ("pursuit_attachments", "filename"),
            ("pursuit_attachments", "index_error"),
        ):
            assert lee(rol_clientes(rol), tabla, "id")
            assert not lee(rol_clientes(rol), tabla, privada), tabla


def test_lo_que_identifica_a_un_cliente_no_es_de_mercado(reales: dict[str, set[str]]) -> None:
    """Una columna nueva que señale a una persona no puede colarse en ``consultar_sql``."""
    delatan = re.compile(r"(user_id|user_key|organization_id|actor_id|_by|_por)$|email")
    coladas = {
        (e.tabla, col)
        for e in tablas_visibles()
        if not e.de_cliente
        for col in reales[e.tabla]
        if delatan.search(col) and col not in e.columnas_excluidas
    }
    # `auto:<regla>` o el id de quien decidió, sin correo: el glosario la explica.
    coladas -= {("licitaciones_duplicados", "resolved_by")}
    assert coladas == set(), "Tabla a _TABLAS_DE_CLIENTE o columna fuera, en mcp_server/catalogo.py"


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
