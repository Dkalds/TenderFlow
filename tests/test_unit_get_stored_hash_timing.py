"""Issue #48: un fallo de BD al validar la clave es 503, no 401."""

from __future__ import annotations

import asyncio
from unittest.mock import patch

import pytest


class TestApiAuthHandlesDbError:
    """api/auth.py require_api_key must return 503 on DB error, not 401.

    Una caída de la base no puede leerse como «tu clave es inválida»: el
    integrador rotaría una clave que está bien.

    El 401 de una clave que no existe, y el de una que existe pero no cuadra
    con su hash guardado, están en ``test_unit_validar_api_key.py``.
    """

    def test_db_error_returns_503(self) -> None:
        from fastapi import HTTPException

        from api.auth import require_api_key

        with (
            patch("api.auth.hash_api_key", return_value="fakehash"),
            patch("api.auth._api_key_repo.lookup_for_auth", side_effect=RuntimeError("DB down")),
        ):
            with pytest.raises(HTTPException) as exc_info:
                asyncio.run(require_api_key(api_key_raw="test-key"))
            assert exc_info.value.status_code == 503
