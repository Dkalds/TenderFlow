"""Postgres y pgvector son los de producción (Supabase) en CI y en el compose.

Otra mayor de Postgres pone límites distintos a los planes paralelos, y otra versión de
pgvector busca de otra forma en el índice HNSW. Subir cualquiera de las dos es un cambio
a mano aquí; Renovate no lo propone. Las sesiones remotas y WSL instalan el pgvector que
publique PGDG: ahí solo se fija la mayor de Postgres.
"""

from __future__ import annotations

import re
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
#: Producción: ``SHOW server_version`` → 17.12 (2026-12-30).
MAYOR = "17"
#: Producción: ``extversion`` de ``vector`` en ``pg_extension`` (2026-12-30).
PGVECTOR = "0.8.2"

_IMAGEN = re.compile(
    r"^\s*image:\s*(?:pgvector/pgvector:(?:[\d.]+-)?pg|postgres:)(\d+)", re.MULTILINE
)
_IMAGEN_PGVECTOR = re.compile(r"^\s*image:\s*pgvector/pgvector:(\S+)", re.MULTILINE)
_PG_MAJOR = re.compile(r"""^PG_MAJOR\s*=\s*"(?:\$\{PG_MAJOR:-)?(\d+)""", re.MULTILINE)


def test_ci_y_los_entornos_locales_usan_la_mayor_de_produccion() -> None:
    con_imagen = [*(REPO / ".github/workflows").glob("*.yml"), *REPO.glob("docker-compose*.yml")]
    guiones = [REPO / ".claude/hooks/session_start_pg.py", REPO / "scripts/dev/wsl_setup.sh"]

    mayores = {
        fichero.name: set(patron.findall(fichero.read_text(encoding="utf-8")))
        for ficheros, patron in ((con_imagen, _IMAGEN), (guiones, _PG_MAJOR))
        for fichero in ficheros
    }

    obligados = {"ci.yml", "docker-compose.yml", "docker-compose.override.yml"}
    sin_fijar = [n for n in obligados | {g.name for g in guiones} if not mayores[n]]
    assert not sin_fijar, "ya no fijan Postgres: la regex no casa"
    distintas = {nombre: vistas for nombre, vistas in mayores.items() if vistas - {MAYOR}}
    assert not distintas, f"producción corre Postgres {MAYOR}"


def test_ci_y_el_compose_fijan_el_pgvector_de_produccion() -> None:
    ficheros = [*(REPO / ".github/workflows").glob("*.yml"), *REPO.glob("docker-compose*.yml")]
    etiquetas = {
        etiqueta
        for fichero in ficheros
        for etiqueta in _IMAGEN_PGVECTOR.findall(fichero.read_text(encoding="utf-8"))
    }

    assert etiquetas == {f"{PGVECTOR}-pg{MAYOR}"}
