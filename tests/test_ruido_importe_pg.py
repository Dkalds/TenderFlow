"""SQL de la limpieza del ruido de float4 en ``licitaciones_history`` (Postgres).

Qué es ruido se decide y se prueba sin BD en ``tests/test_unit_ruido_importe.py``.
"""

from __future__ import annotations

import json
from typing import Any

import pytest

from db.historial_ruido import borrar_ruido_importe, candidatos_ruido_importe

_A = "ted:ruido-a"
_B = "ted:ruido-b"
_C = "ted:ruido-c"


def _snapshot(id_externo: str, importe: float | None, descripcion: str = "d") -> str:
    # Mismo orden de claves que `db/upsert.py::_HISTORY_SELECT_COLS`.
    return json.dumps(
        {
            "id_externo": id_externo,
            "titulo": "t",
            "descripcion": descripcion,
            "organo_contratacion": "o",
            "importe": importe,
            "estado": "PUB",
        }
    )


def _historial(c: Any, id_externo: str, snapshot: str, cambiados: str) -> int:
    return int(
        c.execute(
            "INSERT INTO licitaciones_history "
            "(id_externo, captured_at, source, snapshot_json, changed_fields) "
            "VALUES (%s, '2026-08-10T10:00:00+00:00', 'ted', %s, %s) RETURNING id",
            (id_externo, snapshot, cambiados),
        ).fetchone()[0]
    )


def _evento(c: Any, history_id: int, id_externo: str, tipo: str, campo: str) -> None:
    c.execute(
        "INSERT INTO contrato_eventos (licitacion_id, tipo, fecha, campo, history_id) "
        "VALUES (%s, %s, '2026-08-10', %s, %s)",
        (id_externo, tipo, campo, history_id),
    )


def _sembrar(c: Any) -> dict[str, int]:
    """Tres licitaciones y su historial; devuelve los ``licitaciones_history.id``."""
    # Importe actual tal como lo dejó v156: el float4 convertido a double.
    for id_externo, importe in ((_A, 12345.669921875), (_B, 200.0), (_C, 50.0)):
        c.execute(
            "INSERT INTO licitaciones (id_externo, titulo, fuente, fecha_extraccion, importe) "
            "VALUES (%s, 't', 'ted', '2026-08-10T10:00:00+00:00', %s)",
            (id_externo, importe),
        )
    ids = {
        "a1": _historial(c, _A, _snapshot(_A, 12345.67), "importe"),
        # Un texto que cita la clave no debe leerse como el importe.
        "a2": _historial(c, _A, _snapshot(_A, 12345.67, 'dice "importe": 1'), "estado"),
        "a3": _historial(c, _A, _snapshot(_A, 12345.67), "importe"),
        "b1": _historial(c, _B, _snapshot(_B, 100.0), "importe"),
        # Truncado antes de llegar al importe, como hace el upsert pasados 50 000.
        "c1": _historial(c, _C, _snapshot(_C, 50.0)[:60] + "...(truncado)", "importe"),
    }
    _evento(c, ids["a1"], _A, "modificacion", "importe")
    _evento(c, ids["a2"], _A, "cambio_estado", "estado")
    _evento(c, ids["b1"], _B, "modificacion", "importe")
    return ids


@pytest.fixture()
def ids(db: Any) -> dict[str, int]:
    with db.connect() as c:
        return _sembrar(c)


def _columna(db: Any, sql: str) -> list[int]:
    with db.connect_read() as c:
        return sorted(r[0] for r in c.execute(sql).fetchall())


def test_integration_candidatos_leen_antes_y_despues(ids: dict[str, int]) -> None:
    filas = {f["history_id"]: (f["antes"], f["despues"]) for f in candidatos_ruido_importe(0, 100)}

    assert sorted(filas) == sorted([ids["a1"], ids["a3"], ids["b1"], ids["c1"]])
    # Después de a1 es el snapshot de a2 (no el texto de su descripción).
    assert filas[ids["a1"]] == (12345.67, 12345.67)
    # La última fila toma el importe actual.
    assert filas[ids["a3"]][1] == 12345.669921875
    assert filas[ids["b1"]] == (100.0, 200.0)
    assert filas[ids["c1"]][0] is None
    # Pagina por id.
    assert [f["history_id"] for f in candidatos_ruido_importe(ids["a1"], 1)] == [ids["a3"]]


def test_integration_borrar_quita_filas_y_eventos_de_importe(db: Any, ids: dict[str, int]) -> None:
    respaldos: list[dict[str, list[dict[str, Any]]]] = []
    # a2 tiene otro cambio: el DELETE no la toca aunque venga en la lista.
    assert borrar_ruido_importe([ids["a1"], ids["a3"], ids["a2"]], respaldos.append) == (1, 2)

    # El respaldo son las filas enteras que se borraron, ni una más.
    (respaldo,) = respaldos
    assert sorted(f["id"] for f in respaldo["licitaciones_history"]) == [ids["a1"], ids["a3"]]
    assert {"snapshot_json", "changed_fields"} <= set(respaldo["licitaciones_history"][0])
    assert [f["campo"] for f in respaldo["contrato_eventos"]] == ["importe"]

    quedan = _columna(db, "SELECT id FROM licitaciones_history")
    assert quedan == sorted([ids["a2"], ids["b1"], ids["c1"]])
    eventos = _columna(db, "SELECT history_id FROM contrato_eventos")
    assert eventos == sorted([ids["a2"], ids["b1"]])


def test_integration_si_el_respaldo_falla_no_se_borra_nada(db: Any, ids: dict[str, int]) -> None:
    def _falla(_: object) -> None:
        raise OSError("disco lleno")

    with pytest.raises(OSError):
        borrar_ruido_importe([ids["a1"], ids["a3"]], _falla)

    assert _columna(db, "SELECT id FROM licitaciones_history") == sorted(ids.values())
