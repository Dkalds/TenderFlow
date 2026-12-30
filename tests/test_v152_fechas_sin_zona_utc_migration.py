"""v152: las fechas en texto sin zona (las de SQLite) se reescriben en ISO como UTC.

Lo que se fija: la normalización convierte solo el formato sin zona, leyéndolo
como UTC, y deja como estaba lo que ya es ISO, lo que lleva offset y lo que no
es una fecha.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path
from typing import Any
from unittest.mock import patch

from db.database import connect

_RUTA = (
    Path(__file__).resolve().parents[1]
    / "db"
    / "alembic"
    / "versions"
    / "v152_fechas_sin_zona_utc.py"
)


def _cargar() -> Any:
    spec = importlib.util.spec_from_file_location("v152_fechas_sin_zona_utc", _RUTA)
    assert spec is not None and spec.loader is not None
    modulo = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(modulo)
    return modulo


def _sql_emitido(funcion: str) -> list[str]:
    modulo = _cargar()
    emitido: list[str] = []
    with patch.object(modulo, "op") as op_falso:
        op_falso.get_bind.return_value.dialect.name = "postgresql"
        op_falso.execute.side_effect = emitido.append
        getattr(modulo, funcion)()
    return emitido


def test_la_normalizacion_lee_como_utc_solo_lo_que_no_tiene_zona(tmp_db) -> None:
    with connect() as c:
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fecha_extraccion) "
            "VALUES ('V152-DAT', 't', '2026-05-21T00:00:00+00:00')"
        )
        for uri, creado in (
            ("https://placsp.test/sqlite.pdf", "2026-05-21 15:02:22"),
            ("https://placsp.test/sqlite-frac.pdf", "2026-05-21 15:02:22.5"),
            ("https://placsp.test/iso.pdf", "2026-05-21T15:02:22+00:00"),
            ("https://placsp.test/con-offset.pdf", "2026-05-21 17:02:22+02"),
            ("https://placsp.test/solo-fecha.pdf", "2026-05-21"),
            ("https://placsp.test/raro.pdf", "ayer por la tarde"),
        ):
            c.execute(
                "INSERT INTO documentos (licitacion_id, tipo, uri, created_at) "
                "VALUES ('V152-DAT', 'technical', %s, %s)",
                (uri, creado),
            )
        for sentencia in _sql_emitido("upgrade"):
            c.execute(sentencia)
        filas = dict(
            c.execute(
                "SELECT uri, created_at FROM documentos WHERE licitacion_id = 'V152-DAT'"
            ).fetchall()
        )
    assert filas == {
        "https://placsp.test/sqlite.pdf": "2026-05-21T15:02:22.000000+00:00",
        "https://placsp.test/sqlite-frac.pdf": "2026-05-21T15:02:22.500000+00:00",
        "https://placsp.test/iso.pdf": "2026-05-21T15:02:22+00:00",
        # Con offset es asunto de v151, no de esta revisión.
        "https://placsp.test/con-offset.pdf": "2026-05-21 17:02:22+02",
        "https://placsp.test/solo-fecha.pdf": "2026-05-21",
        "https://placsp.test/raro.pdf": "ayer por la tarde",
    }
