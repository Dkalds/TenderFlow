"""Ejemplos SQL del glosario del MCP, para comprobar que siguen siendo válidos."""

from __future__ import annotations

import re

from mcp_server.tools.esquema import glosario

_BLOQUE_SQL = re.compile(r"^```sql\n(.*?)^```", re.DOTALL | re.MULTILINE)


def ejemplos_sql_del_glosario() -> list[str]:
    """Los bloques ```sql del glosario."""
    return [m.group(1).strip() for m in _BLOQUE_SQL.finditer(glosario())]
