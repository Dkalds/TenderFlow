"""Un fallo de BD al validar una clave de API se responde 503, no 401.

El 401 de una clave que no existe, y el de una que existe pero no cuadra con su
hash guardado, están en ``test_unit_validar_api_key.py``.
"""

from __future__ import annotations

import asyncio
from unittest.mock import patch

import pytest
from fastapi import HTTPException

from api.auth import require_api_key


def test_require_api_key_con_la_bd_caida_es_503() -> None:
    """Leído como «tu clave es inválida», el integrador rotaría una clave que está bien."""
    with (
        patch("api.auth._api_key_repo.lookup_for_auth", side_effect=RuntimeError("DB down")),
        pytest.raises(HTTPException) as exc,
    ):
        asyncio.run(require_api_key(api_key_raw="test-key"))
    assert exc.value.status_code == 503
