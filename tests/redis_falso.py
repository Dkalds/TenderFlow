"""Doble de redis-py en memoria para los tests de ``shared/cache.py``."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

from shared.cache import _RedisBackend


class RedisFalso:
    """Un dict y unos conjuntos, con la opción de fallar (``error``) o contar (``llamadas``)."""

    def __init__(self) -> None:
        self.datos: dict[str, str] = {}
        self.sets: dict[str, set[str]] = {}
        self.llamadas: list[str] = []
        self.error: Exception | None = None

    def _usar(self, op: str) -> None:
        self.llamadas.append(op)
        if self.error is not None:
            raise self.error

    def ping(self) -> bool:
        self._usar("ping")
        return True

    def get(self, key: str) -> str | None:
        self._usar("get")
        return self.datos.get(key)

    def setex(self, key: str, ttl: int, value: str) -> None:
        self._usar("setex")
        assert ttl >= 1, "Redis rechaza un SETEX con plazo 0"
        self.datos[key] = value

    def set(self, key: str, value: str) -> None:
        self._usar("set")
        self.datos[key] = value

    def sadd(self, key: str, *values: str) -> None:
        self._usar("sadd")
        self.sets.setdefault(key, set()).update(values)

    def smembers(self, key: str) -> set[str]:
        self._usar("smembers")
        return set(self.sets.get(key, set()))

    def expire(self, key: str, ttl: int) -> None:
        self._usar("expire")

    def delete(self, *keys: str) -> int:
        self._usar("delete")
        for key in keys:
            self.sets.pop(key, None)
        return sum(self.datos.pop(key, None) is not None for key in keys)

    def scan(self, cursor: int = 0, match: str = "*", count: int = 100) -> tuple[int, list[str]]:
        self._usar("scan")
        prefijo = match.rstrip("*")
        return 0, [k for k in (*self.datos, *self.sets) if k.startswith(prefijo)]

    def pipeline(self) -> RedisFalso:
        return self

    def execute(self) -> None:
        self._usar("execute")


def backend_con(cliente: Any, namespace: str = "ns") -> _RedisBackend:
    """``_RedisBackend`` real sobre un cliente simulado."""
    with patch("shared.cache.get_shared_redis_client", return_value=cliente):
        return _RedisBackend("redis://simulado", namespace)
