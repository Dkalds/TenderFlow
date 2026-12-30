"""Plantillas de webhook por formato, validadas contra su esquema.

Los esquemas viven en ``tests/fixtures/`` porque son el contrato con dos plataformas
externas: si Microsoft o Slack cambian la forma, lo que se actualiza es el fichero.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from shared.events import renderizar

_FIXTURES = Path(__file__).parent / "fixtures"
_TIMESTAMP = "2026-09-06T08:00:00+00:00"
_TITULO = "Servicios de mantenimiento SAP"
_PAYLOAD = {
    "pursuit_id": 42,
    "licitacion_id": "PLACSP:2026/000123",
    "titulo": _TITULO,
    "organization_id": 7,
    "responsible_user_id": 3,
    "actor_user_id": 1,
}


def _renderizado(formato: str, payload: dict[str, Any], esquema: str) -> Any:
    """El cuerpo del aviso, ya validado contra el esquema de su plataforma."""
    cuerpo = renderizar("pursuit.assigned", payload, formato=formato, timestamp=_TIMESTAMP)
    jsonschema.validate(cuerpo, json.loads((_FIXTURES / esquema).read_text(encoding="utf-8")))
    return cuerpo


def test_la_plantilla_de_teams_es_una_adaptive_card_15_con_el_expediente() -> None:
    cuerpo = _renderizado("teams_adaptive_card", _PAYLOAD, "adaptive_cards_schema.json")
    tarjeta = cuerpo["attachments"][0]["content"]
    assert tarjeta["version"] == "1.5"
    assert _TITULO in tarjeta["body"][0]["text"]


@pytest.mark.parametrize(
    "payload",
    [_PAYLOAD, {**_PAYLOAD, "titulo": _TITULO + "T" * 400}],
    ids=["normal", "titulo_largo"],
)
def test_la_plantilla_de_slack_es_block_kit_con_el_expediente(payload: dict[str, Any]) -> None:
    cuerpo = _renderizado("slack_blocks", payload, "block_kit_schema.json")
    assert _TITULO in cuerpo["text"]
    cabecera = cuerpo["blocks"][0]
    assert cabecera["type"] == "header"
    # Slack rechaza el mensaje si se pasa, y el esquema no lo puede expresar por tipo de bloque.
    assert len(cabecera["text"]["text"]) <= 150


def test_slack_trocea_los_campos_en_secciones_de_diez(monkeypatch: pytest.MonkeyPatch) -> None:
    """Block Kit admite como mucho 10 ``fields`` por ``section``.

    El recorte de ``_hechos`` deja hoy ocho, así que el troceo solo se ve dándole más
    pares de los que caben en una sección.
    """
    payload = {f"campo_{i:02d}": f"valor {i}" for i in range(30)}

    def _campos_por_seccion() -> list[int]:
        bloques = _renderizado("slack_blocks", payload, "block_kit_schema.json")["blocks"]
        return [len(bloque["fields"]) for bloque in bloques if bloque["type"] == "section"]

    assert _campos_por_seccion() == [8]

    pares = [(f"campo_{i:02d}", f"valor {i}") for i in range(23)]
    monkeypatch.setattr("shared.events._hechos", lambda _payload: pares)
    assert _campos_por_seccion() == [10, 10, 3]


@pytest.mark.parametrize("formato", ["json", None, "", "formato_que_no_existe"])
def test_sin_plantilla_especifica_cae_al_json_de_siempre(formato: str | None) -> None:
    """``{event, data, timestamp}`` es contrato con receptores en producción."""
    cuerpo = renderizar("pursuit.created", _PAYLOAD, formato=formato, timestamp=_TIMESTAMP)
    assert cuerpo == {"event": "pursuit.created", "data": _PAYLOAD, "timestamp": _TIMESTAMP}
