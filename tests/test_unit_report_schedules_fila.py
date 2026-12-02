"""`db.repositories.report_schedules._fila`: la fila en la forma de `ReportScheduleOut`."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from db.repositories.report_schedules import _fila, _FilaCruda


def _cruda(destinatarios_json: str | None) -> _FilaCruda:
    return {
        "id": 4,
        "organization_id": 9,
        "tipo": "pipeline_semanal",
        "activo": True,
        "dia_semana": 0,
        "hora_utc": 7,
        "destinatarios_json": destinatarios_json,
        "ultimo_envio_at": None,
        "ultimo_estado": None,
        "created_at": datetime(2026, 12, 1, 8, tzinfo=UTC),
        "updated_at": datetime(2026, 12, 1, 9, tzinfo=UTC),
    }


@pytest.mark.parametrize(
    ("destinatarios_json", "esperado"),
    [
        pytest.param(None, None, id="sin_lista"),
        pytest.param('["a@x.es", "b@x.es"]', ["a@x.es", "b@x.es"], id="lista"),
        # Un JSON corrupto cae en «sin lista»: los owner/admin de la organización.
        pytest.param("[no es json", None, id="json_corrupto"),
        pytest.param('{"a": 1}', None, id="json_que_no_es_lista"),
    ],
)
def test_destinatarios_solo_acepta_una_lista_json(
    destinatarios_json: str | None, esperado: list[str] | None
) -> None:
    assert _fila(_cruda(destinatarios_json))["destinatarios"] == esperado


def test_las_fechas_salen_en_iso() -> None:
    fila = _fila(_cruda(None))

    assert fila["created_at"] == "2026-12-01T08:00:00+00:00"
    assert fila["updated_at"] == "2026-12-01T09:00:00+00:00"
    assert fila["ultimo_envio_at"] is None
