"""Recordatorios de aplazamientos del Radar: el seguidor va por ``user_id``.

Desde v135 ``user_id`` es parte de la PK de ``radar_dismissals``, así que el
recordatorio ya no lleva la ``user_key`` como identidad de repuesto.
"""

from __future__ import annotations

from typing import Any

import pytest

from services import deadline_reminders as mod


def _fila(user_id: int) -> dict[str, Any]:
    return {
        "id_externo": "EXP-1",
        "hasta": "2026-11-22T08:00:00+00:00",
        "organization_id": 7,
        "user_id": user_id,
    }


def test_el_recordatorio_del_radar_nombra_al_seguidor_por_id(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    capturados: list[Any] = []
    monkeypatch.setattr("db.radar_dismissals.pospuestos_vencidos", lambda **_k: [_fila(5)])
    monkeypatch.setattr(mod, "_emitir", lambda candidatos: capturados.extend(candidatos) or 0)

    mod.check_radar_postponements()

    assert len(capturados) == 1
    tipo, clave, payload, organization_id = capturados[0]
    assert tipo == "plazo.recordatorio"
    assert clave == "radar_recordatorio:2026-11-22T08:00:00+00:00:o7:EXP-1:5:7"
    assert organization_id == 7
    assert payload["seguidores"] == [{"user_id": 5, "organization_id": 7}]


def test_posponer_dos_veces_el_mismo_dia_renueva_el_aviso(monkeypatch: pytest.MonkeyPatch) -> None:
    filas = [
        _fila(5),
        {**_fila(5), "hasta": "2026-11-22T09:00:00+01:00"},
        {**_fila(5), "hasta": "2026-11-22T10:00:00+01:00"},
    ]
    monkeypatch.setattr("db.radar_dismissals.pospuestos_vencidos", lambda **_k: filas)
    monkeypatch.setattr(mod, "agregados_con_evento", lambda *_: set())
    avisos: list[str] = []
    monkeypatch.setattr(
        mod, "append_domain_event", lambda *args, **_k: avisos.append(args[3]["aviso"])
    )
    assert mod.check_radar_postponements() == len(set(avisos)) == 2
