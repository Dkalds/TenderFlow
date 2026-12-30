"""``GET /api/v1/security/csp-violations``: la vista agrupada, sin base de datos.

El SQL contra Postgres está en ``tests/test_csp_violations_agrupadas.py``.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import MagicMock, patch

import httpx2 as httpx
import pytest
from fastapi.testclient import TestClient

from api.app import app
from tests.usuarios import autenticado_como, principal_de_sesion

_FILA = {
    "directiva": "frame-src",
    "origen": "https://www.youtube.com",
    "veces": 14,
    "primera_vez": "2026-11-01T10:00:00+00:00",
    "ultima_vez": "2026-11-08T09:30:00+00:00",
    "documento_ejemplo": "https://app.example.test/licitaciones/abc",
}


@pytest.fixture
def agrupadas() -> Iterator[MagicMock]:
    with patch("db.repositories.csp_violations.agrupadas", return_value=[_FILA]) as mock:
        yield mock


def _pedir(*, is_admin: bool = True, **params: int) -> httpx.Response:
    with autenticado_como(principal_de_sesion(1, is_admin=is_admin)):
        return TestClient(app).get("/api/v1/security/csp-violations", params=params)


@pytest.mark.parametrize(
    ("peticion", "status"),
    [
        ({"is_admin": False}, 403),
        ({"dias": 0}, 422),
        ({"dias": 91}, 422),
        ({"limit": 0}, 422),
        ({"limit": 201}, 422),
    ],
)
def test_lo_que_se_rechaza_no_llega_al_sql(
    agrupadas: MagicMock, peticion: dict[str, Any], status: int
) -> None:
    assert _pedir(**peticion).status_code == status
    agrupadas.assert_not_called()


def test_devuelve_las_filas_agrupadas_con_su_forma(agrupadas: MagicMock) -> None:
    resp = _pedir()
    assert resp.status_code == 200, resp.text
    assert resp.json() == {"dias": 30, "items": [_FILA]}


def test_dias_se_traduce_en_el_desde_del_sql(agrupadas: MagicMock) -> None:
    antes = datetime.now(UTC)
    assert _pedir(dias=7, limit=5).status_code == 200

    kwargs = agrupadas.call_args.kwargs
    assert kwargs["limit"] == 5
    desde = datetime.fromisoformat(kwargs["desde"]) + timedelta(days=7)
    assert antes <= desde <= datetime.now(UTC)
