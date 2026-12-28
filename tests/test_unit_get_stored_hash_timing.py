"""Un fallo de BD al validar una clave de API se propaga y se responde 503, no 401.

Con ``stored_hash`` a ``None`` la comparación sigue siendo de tiempo constante.
"""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import patch

import pytest
from fastapi import HTTPException

from api.auth import require_api_key
from services.auth import ApiKeyRecord, get_stored_hash

_CAIDA = RuntimeError("DB down")
_CLAVE = ApiKeyRecord(key_id=1, user_id=None, expires_at=None, scopes="*")


def test_get_stored_hash_propaga_el_error_de_bd() -> None:
    with patch("db.repositories.api_keys.connect_read") as conectar:
        conectar.return_value.__enter__.side_effect = _CAIDA
        with pytest.raises(RuntimeError, match="DB down"):
            get_stored_hash(999)


@pytest.mark.parametrize(("fila", "esperado"), [(None, None), (("abc123",), "abc123")])
def test_get_stored_hash(fila: tuple[str] | None, esperado: str | None) -> None:
    with patch("db.repositories.api_keys.connect_read") as conectar:
        conectar.return_value.__enter__.return_value.execute.return_value.fetchone.return_value = (
            fila
        )
        assert get_stored_hash(1) == esperado


@pytest.mark.parametrize(
    ("buscar", "leer_hash", "status"),
    [
        # Una caída de la base no puede leerse como «tu clave es inválida».
        pytest.param({"side_effect": _CAIDA}, {}, 503, id="bd_caida_al_buscar"),
        pytest.param({"return_value": _CLAVE}, {"side_effect": _CAIDA}, 503, id="bd_caida_al_leer"),
        pytest.param({"return_value": _CLAVE}, {"return_value": None}, 401, id="sin_hash"),
    ],
)
def test_require_api_key(buscar: dict[str, Any], leer_hash: dict[str, Any], status: int) -> None:
    with (
        patch("api.auth.hash_api_key", return_value="fakehash"),
        patch("api.auth.auth_service.lookup_active_key", **buscar),
        patch("api.auth.auth_service.get_stored_hash", **leer_hash),
        pytest.raises(HTTPException) as exc,
    ):
        asyncio.run(require_api_key(api_key_raw="test-key"))
    assert exc.value.status_code == status
