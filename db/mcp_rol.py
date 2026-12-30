"""SQL de los roles del MCP.

``tenderflow_mcp`` (SQL libre sobre el mercado), ``tenderflow_mcp_clientes`` (el que
asume para leer datos de cliente) y ``tenderflow_mcp_app`` (el proceso).

Las funciones ``sentencias_*`` solo **generan cadenas**. Las ejecuta el rol dueño
(``scripts/setup_pg_role_mcp.sql``, generado por ``scripts/gen_mcp_grants.py``) o
un test contra un rol efímero. La única que consulta la base es
:func:`rol_salta_rls`.

Qué tablas y columnas se conceden no se decide aquí: lo decide el catálogo de
``mcp_server/catalogo.py``, que llama a estas funciones con su lista de tablas
visibles. Este módulo solo sabe escribir el SQL de esa política.

Todo identificador (rol, schema, política, tabla, columna) pasa por una lista
blanca estricta (``^[a-z_][a-z0-9_]*$``) antes de quedar en el texto, entre
comillas dobles o como literal: la lista blanca no admite ni ``'`` ni ``"``.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence

from db.connection import connect_read

__all__ = [
    "SUFIJO_CLIENTES",
    "rol_clientes",
    "rol_salta_rls",
    "sentencias_grants",
    "sentencias_grants_servicio",
    "sentencias_rol",
    "sentencias_rol_clientes",
    "sentencias_rol_servicio",
]

#: Lo que se añade al rol del SQL libre para nombrar al que lee datos de cliente.
SUFIJO_CLIENTES = "_clientes"

_IDENTIFICADOR = re.compile(r"[a-z_][a-z0-9_]*")


def _ident(nombre: str) -> str:
    """Identificador SQL entre comillas dobles tras validarlo contra la lista blanca."""
    if not _IDENTIFICADOR.fullmatch(nombre):  # no `match` + `$`: `$` admite un `\n` final
        raise ValueError(f"Identificador SQL no válido: {nombre!r}")
    return f'"{nombre}"'


def sentencias_rol(rol: str) -> list[str]:
    """``ALTER ROLE`` con los límites del rol de solo lectura (sin ``;`` final).

    No lleva ``NOSUPERUSER``: desde Postgres 16 tocar ese atributo, aunque sea
    para quitarlo, exige ser superusuario, y el ``postgres`` de Supabase no lo
    es (el script abortaba con 42501 en producción). Un rol creado por un no
    superusuario nace ``NOSUPERUSER``; la primera sentencia lo comprueba y
    aborta si no fuera así.

    ``extra_float_digits = 3``: Supabase fija ``0`` en su fichero de
    configuración, y con ``0`` Postgres envía los ``real`` con 6 cifras
    significativas (``11782155`` llega como ``1.17822e+07``). El SQL libre
    devolvería importes adjudicados redondeados a la centena de miles.
    """
    r = _ident(rol)
    return [
        "DO $$ BEGIN IF (SELECT rolsuper FROM pg_roles WHERE rolname = "
        f"'{rol}') THEN RAISE EXCEPTION '{rol} no puede ser superusuario'; "
        "END IF; END $$",
        f"ALTER ROLE {r} NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION "
        "NOBYPASSRLS CONNECTION LIMIT 8",
        f"ALTER ROLE {r} SET default_transaction_read_only = on",
        f"ALTER ROLE {r} SET statement_timeout = '15s'",
        f"ALTER ROLE {r} SET idle_in_transaction_session_timeout = '30s'",
        f"ALTER ROLE {r} SET work_mem = '32MB'",
        f"ALTER ROLE {r} SET search_path = pg_catalog, public",
        f"ALTER ROLE {r} SET extra_float_digits = 3",
    ]


def rol_clientes(rol: str) -> str:
    """El rol que ``rol`` asume para leer datos de cliente (``db.consulta_libre``)."""
    return f"{rol}{SUFIJO_CLIENTES}"


def sentencias_rol_clientes(rol: str) -> list[str]:
    """Crea ``<rol>_clientes``, sin login, y deja que ``rol`` lo asuma pero no lo herede.

    ``INHERIT FALSE``: el SQL libre de mercado no ve una tabla de cliente aunque la
    nombre. Solo la ve la transacción que asume el rol, y el SQL del LLM no puede
    hacerlo: ``SET ROLE`` no es un ``SELECT`` y ``set_config`` está vetada.
    """
    r, c = _ident(rol), _ident(rol_clientes(rol))
    return [
        f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{rol_clientes(rol)}') "
        f"THEN CREATE ROLE {c} NOLOGIN; END IF; END $$",
        "DO $$ BEGIN IF (SELECT rolsuper FROM pg_roles WHERE rolname = "
        f"'{rol_clientes(rol)}') THEN RAISE EXCEPTION '{rol_clientes(rol)} no puede ser "
        "superusuario'; END IF; END $$",
        f"ALTER ROLE {c} NOLOGIN NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS",
        f"GRANT {c} TO {r} WITH INHERIT FALSE, SET TRUE",
    ]


def sentencias_grants(
    rol: str,
    schema: str,
    tablas: Sequence[tuple[str, tuple[str, ...] | None]],
    politica: str,
) -> list[str]:
    """``GRANT`` de solo lectura por tabla y la política RLS ``politica``, sin ``;`` final.

    ``tablas`` lleva, en el orden en que se conceden, ``(tabla, columnas)``:
    ``columnas`` es ``None`` para conceder la tabla entera, o la tupla de
    columnas que el rol puede leer.

    Idempotente: parte de un ``REVOKE`` completo, de modo que volver a ejecutarlo
    tras ocultar una tabla o una columna retira lo que ya no corresponde.

    La primera sentencia aborta con un error claro si falta alguna tabla
    (típico: ejecutar el script antes de ``alembic upgrade head``), antes de
    revocar nada: sin ella, un ``GRANT`` fallido deja pasar el resto y el único
    ``DO`` de políticas se desharía entero, dejando al rol sin filas y sin error.
    """
    r = _ident(rol)
    s = _ident(schema)
    for tabla, columnas in tablas:
        _ident(tabla)
        for c in columnas or ():
            _ident(c)
    nombres = ", ".join(f"'{tabla}'" for tabla, _ in tablas)
    sentencias = [
        "DO $$\n"
        "DECLARE faltan text;\n"
        "BEGIN\n"
        "    SELECT string_agg(t, ', ' ORDER BY t) INTO faltan\n"
        f"    FROM unnest(ARRAY[{nombres}]) AS t\n"
        f"    WHERE to_regclass(format('%I.%I', '{schema}', t)) IS NULL;\n"
        "    IF faltan IS NOT NULL THEN\n"
        "        RAISE EXCEPTION\n"
        f"            'tenderflow_mcp: faltan tablas visibles en {schema}: %. '\n"
        "            'Aplica antes `alembic upgrade head`.', faltan;\n"
        "    END IF;\n"
        "END $$",
        f"REVOKE ALL ON ALL TABLES IN SCHEMA {s} FROM {r}",
        f"REVOKE CREATE ON SCHEMA {s} FROM {r}",
        f"GRANT USAGE ON SCHEMA {s} TO {r}",
    ]
    for tabla, columnas in tablas:
        t = _ident(tabla)
        if columnas is not None:
            lista = ", ".join(_ident(c) for c in columnas)
            sentencias.append(f"GRANT SELECT ({lista}) ON {s}.{t} TO {r}")
        else:
            sentencias.append(f"GRANT SELECT ON {s}.{t} TO {r}")
    sentencias.append(
        _politicas(
            rol, schema, [tabla for tabla, _ in tablas], politica, "FOR SELECT TO %I USING (true)"
        )
    )
    return sentencias


def _politicas(rol: str, schema: str, tablas: Sequence[str], politica: str, regla: str) -> str:
    """Crea ``politica`` para ``rol`` en cada tabla que no la tenga.

    Las tablas tienen RLS activo (v52): sin política el rol vería cero filas.
    ``IF NOT EXISTS`` porque ``CREATE POLICY`` no admite ``OR REPLACE``. Una vista no
    lleva políticas: con ``security_invoker`` valen las de sus tablas.
    """
    _ident(politica)
    nombres = ", ".join(f"'{tabla}'" for tabla in tablas)
    return (
        "DO $$\n"
        "DECLARE t text;\n"
        "BEGIN\n"
        f"    FOREACH t IN ARRAY ARRAY[{nombres}] LOOP\n"
        "        CONTINUE WHEN (SELECT relkind = 'v' FROM pg_class\n"
        f"            WHERE oid = to_regclass(format('%I.%I', '{schema}', t)));\n"
        "        IF NOT EXISTS (\n"
        "            SELECT 1 FROM pg_policies\n"
        f"            WHERE schemaname = '{schema}' AND tablename = t\n"
        f"              AND policyname = '{politica}' AND '{rol}' = ANY (roles)\n"
        "        ) THEN\n"
        "            EXECUTE format(\n"
        f"                'CREATE POLICY {politica} ON %I.%I {regla}',\n"
        f"                '{schema}', t, '{rol}'\n"
        "            );\n"
        "        END IF;\n"
        "    END LOOP;\n"
        "END $$"
    )


def sentencias_rol_servicio(rol: str) -> list[str]:
    """El rol con el que corre el proceso del MCP (su ``DATABASE_URL``), sin login.

    ``NOLOGIN`` a propósito: ``migrate.yml`` reaplica este SQL solo, y un rol con
    la contraseña de ejemplo del fichero sería una puerta abierta. Lo activa el
    propietario con ``ALTER ROLE … LOGIN PASSWORD`` (docs/runbooks/mcp-interno.md);
    como aquí no se vuelve a tocar ``LOGIN``, reaplicar no lo desactiva.

    Los timeouts los fija el pool de ``db/connection.py``. Diez conexiones: dos
    pools de dos, por dos instancias mientras dura un deploy, y margen.
    """
    r = _ident(rol)
    return [
        f"DO $$ BEGIN IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{rol}') "
        f"THEN CREATE ROLE {r} NOLOGIN; END IF; END $$",
        "DO $$ BEGIN IF (SELECT rolsuper FROM pg_roles WHERE rolname = "
        f"'{rol}') THEN RAISE EXCEPTION '{rol} no puede ser superusuario'; "
        "END IF; END $$",
        f"ALTER ROLE {r} NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION "
        "NOBYPASSRLS CONNECTION LIMIT 10",
        f"ALTER ROLE {r} SET search_path = pg_catalog, public",
    ]


def sentencias_grants_servicio(
    rol: str,
    schema: str,
    lectura: Sequence[tuple[str, tuple[str, ...] | None]],
    escritura: Mapping[str, tuple[str, ...]],
    politica: str,
) -> list[str]:
    """Lectura de ``lectura`` y, además, los privilegios de ``escritura`` por tabla.

    Las políticas que se crean son permisivas (``true``): el rol sigue acotado por
    las restrictivas ``tenant_guard_*`` de v128, que es justo lo que un rol con
    ``BYPASSRLS`` se salta.
    """
    r, s = _ident(rol), _ident(schema)
    sentencias = sentencias_grants(rol, schema, lectura, f"{politica}_read")
    for tabla, privilegios in escritura.items():
        if not set(privilegios) <= {"INSERT", "UPDATE", "DELETE"}:
            raise ValueError(f"Privilegio no admitido en {tabla}: {privilegios}")
        sentencias.append(f"GRANT {', '.join(privilegios)} ON {s}.{_ident(tabla)} TO {r}")
    sentencias.append(f"GRANT USAGE ON ALL SEQUENCES IN SCHEMA {s} TO {r}")
    sentencias.append(
        _politicas(
            rol,
            schema,
            list(escritura),
            f"{politica}_write",
            "FOR ALL TO %I USING (true) WITH CHECK (true)",
        )
    )
    return sentencias


def rol_salta_rls() -> str | None:
    """Nombre del rol de ``DATABASE_URL`` si ignora la RLS (superusuario o ``BYPASSRLS``)."""
    with connect_read() as c:
        fila = c.execute(
            "SELECT rolname FROM pg_catalog.pg_roles "
            "WHERE rolname = current_user AND (rolsuper OR rolbypassrls)"
        ).fetchone()
    return str(fila[0]) if fila else None
