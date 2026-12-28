"""Tests unitarios de serialización binaria y cortacircuitos Redis en shared/cache.py."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import Iterator
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
import redis

import config as config_mod
import shared.cache as cache_mod
from shared.cache import (
    _CLAVE_SOBRE_BYTES,
    _MAX_INVALIDACIONES_PENDIENTES,
    _MemoryBackend,
    _RedisBackend,
    es_compartida,
    get_cache,
    invalidate_user_scoped,
    reset_cache,
)

_PDF_BINARIO = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\x00\xff\xfe\x80\x7f\r\n1 0 obj\n<<>>\nendobj\n%%EOF"


class _FakeRedis:
    """Fake en memoria del cliente redis-py (sin red)."""

    def __init__(self) -> None:
        self.datos: dict[str, str] = {}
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
        assert ttl >= 1
        self.datos[key] = value

    def set(self, key: str, value: str) -> None:
        self._usar("set")
        self.datos[key] = value

    def delete(self, *keys: str) -> int:
        self._usar("delete")
        return sum(self.datos.pop(key, None) is not None for key in keys)

    def scan(self, cursor: int = 0, match: str = "*", count: int = 100) -> tuple[int, list[str]]:
        self._usar("scan")
        prefijo = match.rstrip("*")
        return 0, [k for k in self.datos if k.startswith(prefijo)]


@pytest.fixture
def cliente() -> _FakeRedis:
    return _FakeRedis()


@pytest.fixture
def backend(cliente: _FakeRedis) -> Iterator[_RedisBackend]:
    """Backend del namespace ``ns`` sobre el cliente falso, dado de alta en la factoría."""
    falso = _RedisBackend.__new__(_RedisBackend)
    falso._ns = "ns:"
    falso._r = cliente
    reset_cache()
    cache_mod._instances["ns"] = falso
    yield falso
    reset_cache()


def _abrir_circuito(backend: _RedisBackend) -> None:
    backend._saltar_hasta = time.monotonic() + 60.0


def _vencer_plazo(backend: _RedisBackend) -> None:
    backend._saltar_hasta = 0.0


# ── Serialización de bytes y dicts ───────────────────────────────────────────


@pytest.mark.parametrize(
    ("valor", "ttl", "orden"),
    [
        pytest.param(_PDF_BINARIO, 120, "setex", id="pdf"),
        pytest.param(_PDF_BINARIO, -1, "set", id="pdf-sin-ttl"),
        pytest.param(b"", 30, "setex", id="bytes-vacios"),
        pytest.param({"a": 1, "b": "texto", "nested": [True, None]}, 60, "setex", id="dict"),
        pytest.param({}, 60, "setex", id="dict-vacio"),
        # Un dict que se parece al sobre de los bytes sigue siendo un dict.
        pytest.param({_CLAVE_SOBRE_BYTES: 123}, 60, "setex", id="sobre-no-texto"),
        pytest.param(
            {_CLAVE_SOBRE_BYTES: "YQ==", "otra_clave": "valor"}, 60, "setex", id="sobre-con-mas"
        ),
    ],
)
def test_redis_devuelve_el_mismo_valor_y_tipo(
    cliente: _FakeRedis, backend: _RedisBackend, valor: Any, ttl: float, orden: str
) -> None:
    backend.set("sync", valor, ttl=ttl)
    asyncio.run(backend.aset("async", valor, ttl=ttl))

    assert cliente.llamadas == [orden, orden]
    assert isinstance(cliente.datos["ns:sync"], str)
    for obtenido in (
        backend.get("sync"),
        backend.get("async"),
        asyncio.run(backend.aget("sync")),
    ):
        assert type(obtenido) is type(valor)
        assert obtenido == valor


def test_la_memoria_y_el_respaldo_devuelven_los_mismos_bytes(
    cliente: _FakeRedis, backend: _RedisBackend
) -> None:
    cliente.error = ConnectionError("down")
    for cache in (_MemoryBackend(), backend):
        cache.set("pdf", _PDF_BINARIO, ttl=60)
        assert cache.get("pdf") == _PDF_BINARIO


def test_un_base64_corrupto_no_abre_el_circuito(
    cliente: _FakeRedis, backend: _RedisBackend
) -> None:
    cliente.datos["ns:mal"] = json.dumps({_CLAVE_SOBRE_BYTES: "!!!no-es-base64!!!"})

    assert backend.get("mal") is None
    assert backend._redis_activo()


# ── Cortacircuitos: PING inicial fallido e invalidaciones diferidas ──────────


def test_ping_inicial_fallido_abre_el_circuito_y_reconecta(cliente: _FakeRedis) -> None:
    cliente.error = ConnectionError("redis arrancando")
    ajustes = SimpleNamespace(REDIS_URL="redis://localhost:6379/0", REDIS_PASSWORD=None)

    reset_cache()
    try:
        with (
            patch.object(config_mod, "settings", ajustes),
            patch.object(redis.Redis, "from_url", return_value=cliente),
        ):
            backend = get_cache("arranque")

        assert isinstance(backend, _RedisBackend)
        assert not backend._redis_activo()
        assert not es_compartida(backend)

        # Durante el cooldown usa respaldo local sin tocar Redis.
        llamadas_post_ping = len(cliente.llamadas)
        backend.set("k", "local", ttl=60)
        assert backend.get("k") == "local"
        assert len(cliente.llamadas) == llamadas_post_ping

        # Al vencer el cooldown y volver Redis, reconecta en el mismo singleton.
        cliente.error = None
        _vencer_plazo(backend)
        assert es_compartida(backend)
        backend.set("k2", {"ok": True}, ttl=60)
        assert backend.get("k2") == {"ok": True}
        assert list(cliente.datos) == ["arranque:k2"]
        assert backend._memoria().keys("*") == []
    finally:
        reset_cache()


def test_lo_borrado_con_el_circuito_abierto_se_purga_al_recuperarse(
    cliente: _FakeRedis, backend: _RedisBackend
) -> None:
    for clave in ("k1", "k2", "k3", "conservar"):
        backend.set(clave, f"viejo-{clave}", ttl=60)

    # Se abre el circuito y además hay una copia en respaldo local.
    cliente.error = ConnectionError("down")
    backend.set("k1", "local1", ttl=60)
    llamadas_con_circuito_abierto = len(cliente.llamadas)

    for clave in ("k1", "k2", "k3"):
        backend.delete(clave)

    # Mientras el circuito está abierto no se toca Redis y el respaldo se limpia.
    assert len(cliente.llamadas) == llamadas_con_circuito_abierto
    assert backend.get("k1") is None
    assert "ns:k1" in cliente.datos

    # Al recuperarse Redis, la primera lectura purga las claves pendientes antes de leer.
    cliente.error = None
    _vencer_plazo(backend)
    assert backend.get("k1") is None
    assert list(cliente.datos) == ["ns:conservar"]
    assert backend.get("conservar") == "viejo-conservar"


def test_set_al_recuperarse_purga_pendientes_antes_de_escribir(
    cliente: _FakeRedis, backend: _RedisBackend
) -> None:
    backend.set("k1", "viejo", ttl=60)

    # Fallo durante delete -> abre circuito y encola k1.
    cliente.error = ConnectionError("down")
    backend.delete("k1")
    assert not backend._redis_activo()

    # Al recuperarse, set("k1", "nuevo") no debe borrar su propia escritura.
    cliente.error = None
    _vencer_plazo(backend)
    backend.set("k1", "nuevo", ttl=60)

    assert backend.get("k1") == "nuevo"


def test_la_purga_conserva_la_cola_si_redis_sigue_caido(
    cliente: _FakeRedis, backend: _RedisBackend
) -> None:
    backend.set("k1", "viejo", ttl=60)
    _abrir_circuito(backend)
    backend.delete("k1")

    # Primer intento tras cooldown vuelve a fallar: no pierde k1.
    cliente.error = ConnectionError("aun caido")
    _vencer_plazo(backend)
    assert backend.get("k1") is None
    assert not backend._redis_activo()

    # Segundo intento ya con Redis sano sí borra ns:k1.
    cliente.error = None
    _vencer_plazo(backend)
    assert backend.get("k1") is None
    assert "ns:k1" not in cliente.datos


def test_pendientes_acotadas_escalan_a_clear_del_namespace(
    cliente: _FakeRedis, backend: _RedisBackend
) -> None:
    backend.set("antigua", "x", ttl=60)
    _abrir_circuito(backend)
    for i in range(_MAX_INVALIDACIONES_PENDIENTES + 5):
        backend.delete(f"k{i}")

    assert backend._clear_pendiente is True
    assert not backend._pendientes_borrar

    _vencer_plazo(backend)
    assert backend.get("antigua") is None
    assert cliente.datos == {}


def test_invalidar_a_un_usuario_con_el_circuito_abierto_lo_purga_al_recuperarse(
    backend: _RedisBackend,
) -> None:
    clave_u1 = 'scoring|h|{"parametros":[],"principal":"1"}'
    clave_u2 = 'scoring|h|{"parametros":[],"principal":"2"}'
    backend.set(clave_u1, {"u": 1}, ttl=60)
    backend.set(clave_u2, {"u": 2}, ttl=60)

    _abrir_circuito(backend)
    invalidate_user_scoped("ns", "scoring", 1)

    _vencer_plazo(backend)
    assert backend.get(clave_u1) is None
    assert backend.get(clave_u2) == {"u": 2}
