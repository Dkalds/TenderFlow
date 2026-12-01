"""Descarte por lotes de las agotadas de la DLQ (``scripts/descartar_dlq_agotadas.py``).

Contra Postgres (``tmp_db``): lo que importa es qué filas cierra y cuáles no.
"""

from __future__ import annotations

import pytest


@pytest.fixture
def dlq(tmp_db) -> dict[str, int]:
    """Una agotada de agosto, una de noviembre y una abierta."""
    from db.database import connect

    casos = {
        "vieja": ("2026-08-01T00:00:00+00:00", "2026-08-02T00:00:00+00:00"),
        "nueva": ("2026-11-20T00:00:00+00:00", "2026-11-21T00:00:00+00:00"),
        "abierta": ("2026-08-01T00:00:00+00:00", None),
    }
    ids: dict[str, int] = {}
    with connect() as c:
        for nombre, (creada, agotada) in casos.items():
            ids[nombre] = c.execute(
                "INSERT INTO failed_extractions (fuente, error_type, payload_ref, "
                "created_at, exhausted_at) VALUES ('pscp', 'UndefinedColumn', %s, %s, %s) "
                "RETURNING id",
                (nombre, creada, agotada),
            ).fetchone()[0]
    return ids


def _resueltas() -> set[int]:
    from db.database import connect

    with connect() as c:
        filas = c.execute(
            "SELECT id FROM failed_extractions WHERE resolved_at IS NOT NULL"
        ).fetchall()
    return {int(f[0]) for f in filas}


def _main(*argv: str) -> int:
    from scripts.descartar_dlq_agotadas import main

    return main(list(argv))


def test_sin_aplicar_solo_cuenta(dlq, capsys) -> None:
    assert _main() == 0

    assert _resueltas() == set()
    assert "Agotadas que se descartarían: 2." in capsys.readouterr().out


def test_aplicar_descarta_las_agotadas_y_no_las_abiertas(dlq) -> None:
    assert _main("--aplicar") == 0

    assert _resueltas() == {dlq["vieja"], dlq["nueva"]}


def test_antes_de_deja_las_agotadas_recientes(dlq) -> None:
    assert _main("--antes-de", "2026-10-01", "--aplicar") == 0

    assert _resueltas() == {dlq["vieja"]}


def test_cada_descarte_queda_en_la_auditoria(dlq, monkeypatch) -> None:
    import scripts.descartar_dlq_agotadas as script
    from shared.audit_events import DLQ_DISCARDED

    auditoria: list[dict[str, object]] = []
    monkeypatch.setattr(script, "log_event", lambda **kw: auditoria.append(kw))

    _main("--aplicar")

    assert {(a["event_type"], a["resource"]) for a in auditoria} == {
        (DLQ_DISCARDED, f"failed_extraction:{dlq['vieja']}"),
        (DLQ_DISCARDED, f"failed_extraction:{dlq['nueva']}"),
    }


def test_una_fecha_ilegible_corta_antes_de_tocar_nada(dlq) -> None:
    with pytest.raises(SystemExit):
        _main("--antes-de", "ayer", "--aplicar")

    assert _resueltas() == set()
