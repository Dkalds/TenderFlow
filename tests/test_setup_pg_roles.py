"""``scripts/setup_pg_roles.sql``: el rol con el que conecta la app en producción."""

from __future__ import annotations

import os
import re
import secrets
from pathlib import Path
from types import ModuleType

import psycopg
import pytest

from tests.rol_sonda import pools_como_rol

_SCRIPT = Path("scripts/setup_pg_roles.sql")
_SENTENCIA = re.compile(r"^DO \$\$.*?^END \$\$;|^[A-Z][^;]*;", re.DOTALL | re.MULTILINE)


def _sentencias() -> str:
    return re.sub(r"--.*", "", _SCRIPT.read_text(encoding="utf-8"))


def test_runtime_role_is_explicitly_non_privileged() -> None:
    script = _sentencias()
    assert "NOBYPASSRLS" in script
    assert "NOCREATEDB" in script
    assert "NOCREATEROLE" in script
    assert "REVOKE CREATE ON SCHEMA public FROM tenderflow_app" in script


def test_se_puede_reaplicar_solo_en_supabase() -> None:
    script = _sentencias()
    # Supabase rechaza escribir el atributo SUPERUSER, y el script lo corre migrate.yml:
    # una contraseña de ejemplo o un LOGIN abrirían el rol sin que nadie lo decida.
    assert "SUPERUSER" not in script.replace("superusuario", "")
    assert "PASSWORD" not in script
    assert re.findall(r"\b(?:NO)?LOGIN\b", script) == ["NOLOGIN"]


@pytest.mark.schema_propio
def test_la_app_funciona_con_el_rol_y_no_puede_tocar_el_esquema(
    tmp_db: tuple[ModuleType, Path],
) -> None:
    from db.connection import _database_url
    from db.repositories.empresas import refrescar_agregados_empresas
    from db.repositories.publico import refrescar_vista_canonicas

    db_mod, _ = tmp_db
    rol = f"tf_app_probe_{os.getpid()}_{secrets.token_hex(4)}"
    with db_mod.connect() as c:
        schema = str(c.execute("SELECT current_schema()").fetchone()[0])
        # Como en producción, donde v181 se lo quita a PUBLIC: el DDL de la suite lo pierde.
        c.execute(f'REVOKE EXECUTE ON ALL FUNCTIONS IN SCHEMA "{schema}" FROM PUBLIC')
    script = re.sub(r"\bpublic\b", schema, _sentencias()).replace("tenderflow_app", rol)
    try:
        # Sentencia a sentencia y en autocommit, como psql: hay un COMMIT dentro de un DO.
        with psycopg.connect(_database_url(), autocommit=True) as c:
            for _vez in range(2):
                for sentencia in _SENTENCIA.findall(script):
                    c.execute(sentencia)
        with pools_como_rol(rol):
            with db_mod.connect() as c:
                c.execute(
                    "INSERT INTO users (email, password_hash, created_at) "
                    "VALUES ('rol@example.com', 'x', '2026-01-01')"
                )
                clave = c.execute("SELECT clave_legada_de_usuario(id) FROM users").fetchone()
            assert clave and clave[0]
            # Dos veces: la primera puebla la vista y la segunda va con CONCURRENTLY.
            for _vez in range(2):
                refrescar_vista_canonicas()
                refrescar_agregados_empresas()
            for ddl in (
                "CREATE TABLE tripwire_ddl (x int)",
                "ALTER TABLE licitaciones ADD COLUMN tripwire_x int",
                "DROP TABLE licitaciones",
                "DELETE FROM alembic_version",
            ):
                with pytest.raises(psycopg.errors.InsufficientPrivilege), db_mod.connect() as c:
                    c.execute(ddl)
    finally:
        with db_mod.connect() as c:
            c.execute(f'DROP OWNED BY "{rol}"')
            c.execute(f'DROP ROLE "{rol}"')
