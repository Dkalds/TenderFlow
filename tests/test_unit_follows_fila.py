"""`db.repositories.follows._fila`: la fila de `follows` en la forma de `FollowItem`."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from db.repositories.follows import _fila, _FilaFollowCruda


def _cruda(channels_json: str | None, *, hasta: datetime | None = None) -> _FilaFollowCruda:
    return {
        "id": 7,
        "organization_id": 3,
        "user_id": 11,
        "user_key": "u:11",
        "target_type": "licitacion",
        "target_id": "placsp:1",
        "kind": "seguir",
        "visibility": "private",
        "channels_json": channels_json,
        "hasta": hasta,
        "created_at": datetime(2026, 12, 1, 9, 30, tzinfo=UTC),
    }


@pytest.mark.parametrize(
    ("channels_json", "esperado"),
    [
        pytest.param(None, None, id="sin_canales"),
        pytest.param('{"email": true}', {"email": True}, id="objeto"),
        pytest.param("{no es json", None, id="json_corrupto"),
        # El DTO declara un objeto: una lista válida no puede llegar a él.
        pytest.param('["email"]', None, id="json_que_no_es_objeto"),
    ],
)
def test_channels_solo_pasa_un_objeto_json(
    channels_json: str | None, esperado: dict[str, object] | None
) -> None:
    assert _fila(_cruda(channels_json))["channels"] == esperado


def test_las_fechas_salen_en_iso_y_el_orden_de_claves_es_el_del_export() -> None:
    fila = _fila(_cruda(None, hasta=datetime(2026, 12, 8, tzinfo=UTC)))

    assert fila["created_at"] == "2026-12-01T09:30:00+00:00"
    assert fila["hasta"] == "2026-12-08T00:00:00+00:00"
    assert list(fila) == [
        "id",
        "organization_id",
        "user_id",
        "user_key",
        "target_type",
        "target_id",
        "kind",
        "visibility",
        "hasta",
        "created_at",
        "channels",
    ]
