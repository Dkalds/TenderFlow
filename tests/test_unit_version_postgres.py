"""La mayor de Postgres es una sola: la de producción (Supabase), en todas partes.

Con CI en la 16 y producción en la 17, la suite fallaba al azar por un límite de
los planes paralelos que producción no tiene. Subir de mayor es un cambio a mano
en los sitios que recorre este test; Renovate no lo propone.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
#: Producción: ``SHOW server_version`` → 17.6 (2026-12-26).
MAYOR = "17"

_IMAGEN = re.compile(r"^\s*image:\s*(?:pgvector/pgvector:pg|postgres:)(\d+)", re.MULTILINE)
_PG_MAJOR = re.compile(r"""^PG_MAJOR\s*=\s*"(?:\$\{PG_MAJOR:-)?(\d+)""", re.MULTILINE)


def test_ci_y_los_entornos_locales_usan_la_mayor_de_produccion() -> None:
    con_imagen = [*(REPO / ".github/workflows").glob("*.yml"), *REPO.glob("docker-compose*.yml")]
    guiones = [REPO / ".claude/hooks/session_start_pg.py", REPO / "scripts/dev/wsl_setup.sh"]

    mayores = {
        fichero.name: set(patron.findall(fichero.read_text(encoding="utf-8")))
        for ficheros, patron in ((con_imagen, _IMAGEN), (guiones, _PG_MAJOR))
        for fichero in ficheros
    }

    for nombre in ("ci.yml", "docker-compose.yml", "docker-compose.override.yml"):
        assert mayores[nombre], f"{nombre} ya no fija Postgres: la regex no casa"
    assert all(mayores[guion.name] for guion in guiones)
    distintas = {nombre: vistas for nombre, vistas in mayores.items() if vistas - {MAYOR}}
    assert not distintas, f"producción corre Postgres {MAYOR}: {distintas}"
