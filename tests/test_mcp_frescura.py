"""Hasta cuándo llegan los datos de una respuesta del MCP."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from unittest.mock import MagicMock, patch

import pytest
from psycopg import OperationalError

from db.repositories.licitaciones import LicitacionRepository
from db.repositories.source_health import SourceHealthRepository
from mcp_server.tools import frescura
from mcp_server.tools.frescura import con_frescura

ULTIMA = "2026-12-31T06:00:00+00:00"


def _placsp(hace_horas: float) -> dict[str, object]:
    visto = (datetime.now(UTC) - timedelta(hours=hace_horas)).isoformat()
    return {"source": "placsp", "status": "success", "last_seen_updated": visto}


@pytest.fixture()
def ultima() -> Iterator[MagicMock]:
    frescura.olvidar()
    with (
        patch.object(LicitacionRepository, "get_last_extraction_date", return_value=ULTIMA) as m,
        patch.object(SourceHealthRepository, "list_health", return_value=[_placsp(1)]),
    ):
        yield m
    frescura.olvidar()


def _tool(limite: int = 1) -> dict[str, object]:
    """Una tool."""
    return {"total": limite}


def test_la_respuesta_dice_hasta_cuando_llegan_los_datos(ultima: MagicMock) -> None:
    assert con_frescura(_tool)(limite=3) == {"total": 3, "datos_hasta": ULTIMA}


def test_nombra_la_fuente_que_no_trae_datos_nuevos(ultima: MagicMock) -> None:
    """Con PLACSP congelado y TED al día, ``datos_hasta`` solo diría que es de hoy."""
    parada = _placsp(24 * 7)
    with patch.object(SourceHealthRepository, "list_health", return_value=[parada]):
        (fuente,) = con_frescura(_tool)()["fuentes_paradas"]
    assert "PLACSP" in fuente["nombre"]
    assert fuente["ultimo_dato"] == parada["last_seen_updated"]


def test_no_lo_consulta_en_cada_llamada(ultima: MagicMock) -> None:
    tool = con_frescura(_tool)
    assert tool() == tool()
    assert ultima.call_count == 1


def test_sin_saberlo_la_respuesta_sale_igual(ultima: MagicMock) -> None:
    ultima.side_effect = OperationalError("sin conexión")
    tool = con_frescura(_tool)
    assert tool() == {"total": 1}

    ultima.side_effect = None  # y no se queda con el fallo
    assert tool()["datos_hasta"] == ULTIMA
