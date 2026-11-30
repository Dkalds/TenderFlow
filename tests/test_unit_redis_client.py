"""Tests unitarios para shared/redis_client.py — pool compartido y breaker."""

from __future__ import annotations

from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from pydantic import SecretStr

import shared.redis_client as mod

_CLAVE_FALSA = "s3creta"  # pragma: allowlist secret


def test_get_shared_redis_client_reutiliza_instancia_con_pool_acotado() -> None:
    import redis
    from redis.retry import Retry

    mod.reset_shared_redis_clients()
    capturado: list[dict[str, object]] = []
    clientes = [MagicMock(), MagicMock()]

    def _from_url(url: str, **kwargs: object) -> MagicMock:
        capturado.append({"url": url, **kwargs})
        return clientes[len(capturado) - 1]

    try:
        with patch.object(redis.Redis, "from_url", side_effect=_from_url):
            c1 = mod.get_shared_redis_client("redis://localhost:6379/0", password=_CLAVE_FALSA)
            c2 = mod.get_shared_redis_client("redis://localhost:6379/0", password=_CLAVE_FALSA)
            c3 = mod.get_shared_redis_client(
                "redis://localhost:6379/0", password=_CLAVE_FALSA, decode_responses=False
            )

        assert c1 is c2
        assert c1 is not c3
        assert len(capturado) == 2
        assert capturado[0]["max_connections"] == mod.DEFAULT_MAX_CONNECTIONS
        assert isinstance(capturado[0]["retry"], Retry)
        assert capturado[0]["password"] == _CLAVE_FALSA
    finally:
        mod.reset_shared_redis_clients()

    clientes[0].close.assert_called_once()
    clientes[1].close.assert_called_once()


def test_contrasena_redis_soporta_secretstr_y_str() -> None:
    assert (
        mod.contrasena_redis(SimpleNamespace(REDIS_PASSWORD=SecretStr(_CLAVE_FALSA)))
        == _CLAVE_FALSA
    )
    assert mod.contrasena_redis(SimpleNamespace(REDIS_PASSWORD=SecretStr(""))) is None
    assert mod.contrasena_redis(SimpleNamespace(REDIS_PASSWORD=_CLAVE_FALSA)) == _CLAVE_FALSA
    assert mod.contrasena_redis(SimpleNamespace()) is None


def test_circuit_breaker_abre_enfria_y_se_recupera() -> None:
    breaker = mod.RedisCircuitBreaker(cooldown_s=15.0, componente="test")
    assert breaker.esta_activo() is True

    breaker.abrir("get", ConnectionError("down"))
    assert breaker.esta_activo() is False

    breaker._saltar_hasta = 0.0
    assert breaker.esta_activo() is True
    assert breaker.registrar_exito() is False

    breaker.abrir("set", TimeoutError("slow"))
    breaker._saltar_hasta = 1.0  # vencido (monotonic > 1) pero > 0 para detectar recuperación
    assert breaker.esta_activo() is True
    assert breaker.registrar_exito() is True
    assert breaker.registrar_exito() is False
