#!/usr/bin/env python3
"""Genera ``scripts/setup_pg_role_mcp.sql``: el rol de solo lectura del MCP interno.

La política (qué tablas y columnas ve el rol) vive en ``mcp_server/catalogo.py``;
este script solo la vuelca a SQL para que un humano con el rol dueño la ejecute.
No toca ninguna base de datos. Mismo patrón que ``gen_rfc_index.py``: el
fichero es un artefacto calculado y ``--check`` falla si está desfasado.

Uso::

    python scripts/gen_mcp_grants.py            # reescribe el SQL
    python scripts/gen_mcp_grants.py --check    # sale con 1 si está desfasado
"""

from __future__ import annotations

import difflib
import sys
from pathlib import Path

_REPO_ROOT = Path(__file__).resolve().parent.parent
if str(_REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(_REPO_ROOT))

from mcp_server.catalogo import (  # noqa: E402
    ROL_MCP,
    ROL_SERVICIO,
    sentencias_grants,
    sentencias_grants_servicio,
    sentencias_rol,
    sentencias_rol_servicio,
)

SALIDA = _REPO_ROOT / "scripts" / "setup_pg_role_mcp.sql"

_CABECERA = """\
-- GENERADO por scripts/gen_mcp_grants.py a partir de mcp_server/catalogo.py.
-- No lo edites a mano: cambia el catálogo y regenera con
--   python scripts/gen_mcp_grants.py
-- (`--check` falla en CI/tests si este fichero está desfasado).
--
-- Rol `tenderflow_mcp` del MCP interno de solo lectura: SELECT sobre las tablas
-- de mercado del catálogo. Las de clientes, usuarios y auditoría solo las lee
-- `tenderflow_mcp_clientes`, un rol sin login que el MCP asume, consulta a consulta,
-- desde `consultar_sql_clientes`. Ninguno ve credenciales ni secretos (api_keys,
-- sessions, TOTP, tokens, tablas OAuth del MCP, cadena de auditoría), ni columnas
-- con hashes de contraseña o secretos de webhook.
-- Transacciones de solo lectura, timeouts y 8 conexiones como máximo.
--
-- Cómo ejecutar (acción manual del usuario — gate secrets+ops, AGENTS.md §6):
--   1. Generar una password fuerte: openssl rand -base64 32
--   2. Sustituir el placeholder <GENERAR_PASSWORD_FUERTE> abajo con esa password.
--   3. Aplicar antes las migraciones (`alembic upgrade head`): el script exige que
--      existan todas las tablas visibles del catálogo y aborta si falta alguna.
--   4. Ejecutar contra Supabase con el rol ADMIN (dueño del schema, DATABASE_ADMIN_URL),
--      de forma atómica (sin estos flags un error a medias deja el rol sin permisos):
--        psql -v ON_ERROR_STOP=1 --single-transaction "$DATABASE_ADMIN_URL" \\
--             -f scripts/setup_pg_role_mcp.sql
--   5. Construir MCP_DATABASE_URL con este rol:
--        postgresql://tenderflow_mcp:<password>@<host>:5432/postgres?sslmode=verify-full
--
-- Idempotente: seguro de re-ejecutar (con los flags de arriba, todo o nada). Los GRANT parten de un REVOKE completo, así
-- que una tabla o columna que el catálogo oculte después pierde el acceso.
-- Fallo cerrado: no hay ALTER DEFAULT PRIVILEGES; una tabla nueva es invisible
-- para este rol hasta clasificarla en el catálogo y regenerar este fichero.

-- ── 1. Rol ──────────────────────────────────────────────────────────────────

DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{rol}') THEN
        CREATE ROLE {rol} LOGIN PASSWORD '<GENERAR_PASSWORD_FUERTE>';  -- pragma: allowlist secret
    END IF;
END $$;

"""


def generar() -> str:
    """Contenido completo y determinista del SQL del rol."""
    partes = [_CABECERA.format(rol=ROL_MCP)]
    partes.append(
        "-- ── 2. Límites del rol ──────────────────────────────────────────────────────\n"
    )
    partes.extend(f"{s};\n" for s in sentencias_rol(ROL_MCP))
    partes.append(
        "\n-- ── 3. Privilegios de lectura y política RLS ───────────────────────────────\n"
    )
    partes.extend(f"{s};\n" for s in sentencias_grants(ROL_MCP, "public"))
    partes.append(
        "\n-- ── 4. Rol del proceso del MCP (su DATABASE_URL) ────────────────────────────\n"
        "-- Nace sin login ni contraseña; lo activa el propietario a mano:\n"
        "-- docs/runbooks/mcp-interno.md, «Rol propio para DATABASE_URL».\n"
    )
    partes.extend(f"{s};\n" for s in sentencias_rol_servicio(ROL_SERVICIO))
    partes.extend(f"{s};\n" for s in sentencias_grants_servicio(ROL_SERVICIO, "public"))
    return "".join(partes)


def main(argv: list[str]) -> int:
    esperado = generar()
    if "--check" in argv:
        actual = SALIDA.read_text(encoding="utf-8") if SALIDA.exists() else ""
        if actual == esperado:
            return 0
        diff = difflib.unified_diff(
            actual.splitlines(), esperado.splitlines(), "commiteado", "generado", lineterm=""
        )
        print("\n".join(list(diff)[:40]))
        print(
            "scripts/setup_pg_role_mcp.sql está desfasado: "
            "ejecuta `python scripts/gen_mcp_grants.py`.",
            file=sys.stderr,
        )
        return 1
    SALIDA.write_text(esperado, encoding="utf-8")
    print(f"Escrito {SALIDA.relative_to(_REPO_ROOT)}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
