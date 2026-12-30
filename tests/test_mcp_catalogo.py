"""Catálogo de visibilidad del MCP interno: reglas y SQL generado (unitarios).

Los permisos que ese SQL deja en Postgres los mira ``test_mcp_catalogo_integration.py``.
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

import pytest

from db.consulta_libre import _POOL_MAX
from mcp_server.catalogo import (
    CATALOGO,
    DOMINIOS,
    Visibilidad,
    entrada_visible,
    sentencias_grants,
    sentencias_rol,
    tablas_visibles,
)

_RAIZ = Path(__file__).resolve().parent.parent


@pytest.mark.parametrize(
    "fragmento",
    [
        "default_transaction_read_only = on",
        "statement_timeout = '15s'",
        "idle_in_transaction_session_timeout = '30s'",
        "work_mem = '32MB'",
        "search_path = pg_catalog, public",
        "extra_float_digits = 3",
        "NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS",
        "CONNECTION LIMIT 8",
        "no puede ser superusuario",
    ],
)
def test_rol_lleva_los_limites_del_spec(fragmento: str) -> None:
    assert fragmento in "\n".join(sentencias_rol("tenderflow_mcp"))


def test_dos_instancias_del_mcp_caben_en_el_rol() -> None:
    # Render solapa la instancia vieja y la nueva en cada deploy.
    limite = re.search(r"CONNECTION LIMIT (\d+)", "\n".join(sentencias_rol("tenderflow_mcp")))
    assert limite is not None
    assert int(limite[1]) > 2 * _POOL_MAX


def test_rol_no_toca_el_atributo_superuser() -> None:
    # Postgres 16+ exige ser superusuario para tocar SUPERUSER, aunque sea para
    # quitarlo, y el `postgres` de Supabase no lo es: el script abortaba con 42501.
    sql = "\n".join(sentencias_rol("tenderflow_mcp"))
    assert re.search(r"\b(NO)?SUPERUSER\b", sql) is None


@pytest.mark.parametrize(
    "tabla",
    [
        "api_keys",
        "sessions",
        "totp_secrets",
        "totp_recovery_codes",
        "password_reset_tokens",
        "idempotency_keys",
        "rate_limits",
        "audit_chain_state",
        "mcp_oauth_clients",
        "mcp_oauth_tokens",
    ],
)
def test_tablas_de_credenciales_ocultas(tabla: str) -> None:
    assert CATALOGO[tabla].visibilidad is Visibilidad.OCULTA


def test_los_grants_son_de_lectura_y_no_nombran_lo_oculto() -> None:
    comprobacion, revoke, *_ = sentencias = sentencias_grants()
    # Lo primero es ver que existen las tablas visibles: sin ellas no se revoca nada.
    assert "faltan tablas visibles" in comprobacion and "to_regclass" in comprobacion
    assert "REVOKE" not in comprobacion and revoke.startswith("REVOKE")

    sql = "\n".join(sentencias).replace('"', "")
    for ausente in ("api_keys", "password_hash", "INSERT", "UPDATE", "DELETE"):
        assert ausente not in sql
    for presente in (
        "GRANT SELECT ON public.licitaciones",
        "GRANT SELECT (",
        "CREATE POLICY tenderflow_mcp_read",
        "FOR SELECT",
        "USING (true)",
        "IF NOT EXISTS",
    ):
        assert presente in sql


@pytest.mark.parametrize("nombre", ["api_keys", "Licitaciones", 'users"; --', "pg_shadow"])
def test_entrada_visible_es_exacta(nombre: str) -> None:
    assert entrada_visible("licitaciones") is not None
    assert entrada_visible(nombre) is None


def test_tablas_visibles_ordenadas_y_sin_ocultas() -> None:
    visibles = tablas_visibles()
    assert visibles
    assert all(e.visibilidad is not Visibilidad.OCULTA for e in visibles)
    clave = [(DOMINIOS.index(e.dominio), e.tabla) for e in visibles]
    assert clave == sorted(clave)


def test_cada_entrada_del_catalogo_esta_completa() -> None:
    for e in CATALOGO.values():
        assert e.dominio in DOMINIOS, e.tabla
        assert e.descripcion.strip(), e.tabla
        assert CATALOGO[e.tabla] is e
        if e.visibilidad is Visibilidad.COLUMNAS_EXCLUIDAS:
            assert e.columnas_permitidas and e.columnas_excluidas, e.tabla
            assert not set(e.columnas_permitidas) & set(e.columnas_excluidas), e.tabla
        else:
            assert not e.columnas_permitidas and not e.columnas_excluidas, e.tabla


# `$` casa antes de un `\n` final: con `.match` ese nombre pasaba la lista blanca.
@pytest.mark.parametrize("nombre", ['x"; DROP ROLE y; --', "nombre\n"])
def test_identificadores_peligrosos_se_rechazan(nombre: str) -> None:
    with pytest.raises(ValueError):
        sentencias_rol(nombre)
    with pytest.raises(ValueError):
        sentencias_grants("tenderflow_mcp", nombre)


def test_sql_generado_al_dia() -> None:
    res = subprocess.run(
        [sys.executable, "scripts/gen_mcp_grants.py", "--check"],
        cwd=_RAIZ,
        capture_output=True,
        text=True,
    )
    assert res.returncode == 0, res.stdout + res.stderr
