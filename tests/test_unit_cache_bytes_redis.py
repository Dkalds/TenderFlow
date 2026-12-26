"""Tests unitarios de serialización binaria y cortacircuitos Redis en shared/cache.py."""

from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace
from unittest.mock import patch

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
        self.ping_error: Exception | None = None

    def _usar(self, op: str) -> None:
        self.llamadas.append(op)
        if self.error is not None:
            raise self.error

    def ping(self) -> bool:
        self.llamadas.append("ping")
        if self.ping_error is not None:
            raise self.ping_error
        if self.error is not None:
            raise self.error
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
        borradas = 0
        for key in keys:
            if key in self.datos:
                del self.datos[key]
                borradas += 1
        return borradas

    def scan(self, cursor: int = 0, match: str = "*", count: int = 100) -> tuple[int, list[str]]:
        self._usar("scan")
        prefijo = match.rstrip("*")
        return 0, [k for k in self.datos if k.startswith(prefijo)]


def _crear_backend(cliente: _FakeRedis, namespace: str = "ns") -> _RedisBackend:
    backend = _RedisBackend.__new__(_RedisBackend)
    backend._ns = f"{namespace}:" if namespace else ""
    backend._r = cliente
    return backend


# ---------------------------------------------------------------------------
# Serialización de bytes y dicts en _RedisBackend / _MemoryBackend
# ---------------------------------------------------------------------------


def test_redis_backend_roundtrip_bytes_pdf_sync_y_async() -> None:
    cliente = _FakeRedis()
    backend = _crear_backend(cliente)

    backend.set("export:pdf", _PDF_BINARIO, ttl=120)

    assert "setex" in cliente.llamadas
    assert isinstance(cliente.datos["ns:export:pdf"], str)
    obtenido = backend.get("export:pdf")
    assert isinstance(obtenido, bytes)
    assert obtenido == _PDF_BINARIO

    obtenido_async = asyncio.run(backend.aget("export:pdf"))
    assert isinstance(obtenido_async, bytes)
    assert obtenido_async == _PDF_BINARIO


def test_redis_backend_roundtrip_bytes_sin_ttl_y_vacio() -> None:
    cliente = _FakeRedis()
    backend = _crear_backend(cliente)

    asyncio.run(backend.aset("sin_ttl", _PDF_BINARIO, ttl=-1))
    backend.set("vacio", b"", ttl=30)

    assert "set" in cliente.llamadas
    assert backend.get("sin_ttl") == _PDF_BINARIO
    assert backend.get("vacio") == b""
    assert isinstance(backend.get("vacio"), bytes)


def test_memory_backend_y_respaldo_roundtrip_bytes_identicos() -> None:
    mem = _MemoryBackend()
    mem.set("pdf", _PDF_BINARIO, ttl=60)
    assert mem.get("pdf") == _PDF_BINARIO
    assert isinstance(mem.get("pdf"), bytes)

    cliente = _FakeRedis()
    backend = _crear_backend(cliente)
    cliente.error = ConnectionError("down")
    backend.set("pdf", _PDF_BINARIO, ttl=60)
    assert backend.get("pdf") == _PDF_BINARIO
    assert isinstance(backend.get("pdf"), bytes)


def test_redis_backend_dict_normal_sin_colision_con_sobre_bytes() -> None:
    cliente = _FakeRedis()
    backend = _crear_backend(cliente)

    casos: list[dict[str, object]] = [
        {"a": 1, "b": "texto", "nested": [True, None]},
        {},
        {_CLAVE_SOBRE_BYTES: 123},
        {_CLAVE_SOBRE_BYTES: "YQ==", "otra_clave": "valor"},
    ]
    for idx, original in enumerate(casos):
        clave = f"dict:{idx}"
        backend.set(clave, original, ttl=60)
        recuperado = backend.get(clave)
        assert type(recuperado) is dict
        assert recuperado == original
        assert asyncio.run(backend.aget(clave)) == original


def test_redis_backend_base64_corrupto_no_abre_circuito() -> None:
    cliente = _FakeRedis()
    backend = _crear_backend(cliente)
    cliente.datos["ns:mal"] = json.dumps({_CLAVE_SOBRE_BYTES: "!!!no-es-base64!!!"})

    assert backend.get("mal") is None
    assert backend._redis_activo()


# ---------------------------------------------------------------------------
# Cortacircuitos: PING inicial fallido e invalidaciones diferidas
# ---------------------------------------------------------------------------


def test_ping_inicial_fallido_devuelve_redis_backend_con_circuito_abierto_y_reconecta() -> None:
    import redis

    import config as config_mod

    cliente = _FakeRedis()
    cliente.ping_error = ConnectionError("redis arrancando")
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
        cliente.ping_error = None
        backend._saltar_hasta = 0.0
        assert es_compartida(backend)
        backend.set("k2", {"ok": True}, ttl=60)
        assert backend.get("k2") == {"ok": True}
        assert "ns" not in cliente.datos
        assert "arranque:k2" in cliente.datos
        assert backend._memoria().keys("*") == []
    finally:
        reset_cache()


def test_sin_redis_url_sigue_devolviendo_memory_backend() -> None:
    import config as config_mod

    ajustes = SimpleNamespace(REDIS_URL="", REDIS_PASSWORD=None)
    reset_cache()
    try:
        with patch.object(config_mod, "settings", ajustes):
            backend = get_cache("sin_url")
        assert isinstance(backend, _MemoryBackend)
    finally:
        reset_cache()


def test_delete_con_circuito_abierto_purgan_redis_al_recuperarse() -> None:
    cliente = _FakeRedis()
    backend = _crear_backend(cliente)

    # Entradas previas a la caída presentes en Redis.
    backend.set("k1", "viejo1", ttl=60)
    backend.set("k2", "viejo2", ttl=60)
    backend.set("k3", "viejo3", ttl=60)
    backend.set("conservar", "vivo", ttl=60)

    # Se abre el circuito y además hay una copia en respaldo local.
    cliente.error = ConnectionError("down")
    backend.set("k1", "local1", ttl=60)
    llamadas_con_circuito_abierto = len(cliente.llamadas)

    backend.delete("k1")
    for k in ("k2", "k3"):
        backend.delete(k)

    # Mientras el circuito está abierto no se toca Redis y el respaldo se limpia.
    assert len(cliente.llamadas) == llamadas_con_circuito_abierto
    assert backend.get("k1") is None
    assert "ns:k1" in cliente.datos

    # Al recuperarse Redis, la primera lectura purga las claves pendientes antes de leer.
    cliente.error = None
    backend._saltar_hasta = 0.0
    assert backend.get("k1") is None
    assert "ns:k1" not in cliente.datos
    assert "ns:k2" not in cliente.datos
    assert "ns:k3" not in cliente.datos
    assert backend.get("conservar") == "vivo"


def test_set_al_recuperarse_purga_pendientes_antes_de_escribir() -> None:
    cliente = _FakeRedis()
    backend = _crear_backend(cliente)
    backend.set("k1", "viejo", ttl=60)

    # Fallo durante delete -> abre circuito y encola k1.
    cliente.error = ConnectionError("down")
    backend.delete("k1")
    assert not backend._redis_activo()

    # Al recuperarse, set("k1", "nuevo") no debe borrar su propia escritura.
    cliente.error = None
    backend._saltar_hasta = 0.0
    backend.set("k1", "nuevo", ttl=60)

    assert backend.get("k1") == "nuevo"


def test_purga_pendientes_conserva_cola_si_redis_sigue_caido() -> None:
    cliente = _FakeRedis()
    backend = _crear_backend(cliente)
    backend.set("k1", "viejo", ttl=60)

    backend._saltar_hasta = time.monotonic() + 60.0
    backend.delete("k1")

    # Primer intento tras cooldown vuelve a fallar: no pierde k1.
    cliente.error = ConnectionError("aun caido")
    backend._saltar_hasta = 0.0
    assert backend.get("k1") is None
    assert not backend._redis_activo()

    # Segundo intento ya con Redis sano sí borra ns:k1.
    cliente.error = None
    backend._saltar_hasta = 0.0
    assert backend.get("k1") is None
    assert "ns:k1" not in cliente.datos


def test_pendientes_acotadas_escalan_a_clear_del_namespace() -> None:
    cliente = _FakeRedis()
    backend = _crear_backend(cliente)
    backend.set("antigua", "x", ttl=60)

    backend._saltar_hasta = time.monotonic() + 60.0
    claves = [f"k{i}" for i in range(_MAX_INVALIDACIONES_PENDIENTES + 5)]
    for k in claves:
        backend.delete(k)

    assert backend._clear_pendiente is True
    assert not backend._pendientes_borrar

    backend._saltar_hasta = 0.0
    assert backend.get("antigua") is None
    assert cliente.datos == {}


def test_invalidate_user_scoped_con_circuito_abierto_purga_al_recuperarse() -> None:
    cliente = _FakeRedis()
    backend = _crear_backend(cliente, namespace="inv_u")
    reset_cache()
    cache_mod._instances["inv_u"] = backend
    try:
        clave_u1 = 'scoring|h|{"parametros":[],"principal":"1"}'
        clave_u2 = 'scoring|h|{"parametros":[],"principal":"2"}'
        backend.set(clave_u1, {"u": 1}, ttl=60)
        backend.set(clave_u2, {"u": 2}, ttl=60)

        backend._saltar_hasta = time.monotonic() + 60.0
        invalidate_user_scoped("inv_u", "scoring", 1)

        # Al volver Redis se purga el usuario 1 y se conserva el usuario 2.
        backend._saltar_hasta = 0.0
        assert backend.get(clave_u1) is None
        assert backend.get(clave_u2) == {"u": 2}
    finally:
        reset_cache()
