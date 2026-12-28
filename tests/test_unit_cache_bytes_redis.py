"""Tests unitarios de serialización binaria y cortacircuitos Redis en shared/cache.py."""

from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace
from unittest.mock import patch

from shared.cache import (
    _CLAVE_SOBRE_BYTES,
    _MAX_INVALIDACIONES_PENDIENTES,
    _MemoryBackend,
    _RedisBackend,
    _RespuestaCacheada,
    es_compartida,
    get_cache,
    reset_cache,
)
from tests.redis_falso import RedisFalso, backend_con

_PDF_BINARIO = b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\x00\xff\xfe\x80\x7f\r\n1 0 obj\n<<>>\nendobj\n%%EOF"


def _guardar(backend: _RedisBackend, clave: str, cuerpo: bytes = b"viejo") -> None:
    """Guarda como ``cache_response``: con el índice ``i:<clave>`` por el que se invalida."""
    backend.set_respuesta(clave, _RespuestaCacheada(cuerpo, 'W/"x"'), 60, (f"i:{clave}",))


# ---------------------------------------------------------------------------
# Serialización de bytes y dicts en _RedisBackend / _MemoryBackend
# ---------------------------------------------------------------------------


def test_redis_backend_roundtrip_bytes_pdf_sync_y_async() -> None:
    cliente = RedisFalso()
    backend = backend_con(cliente)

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
    cliente = RedisFalso()
    backend = backend_con(cliente)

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

    cliente = RedisFalso()
    backend = backend_con(cliente)
    cliente.error = ConnectionError("down")
    backend.set("pdf", _PDF_BINARIO, ttl=60)
    assert backend.get("pdf") == _PDF_BINARIO
    assert isinstance(backend.get("pdf"), bytes)


def test_redis_backend_dict_normal_sin_colision_con_sobre_bytes() -> None:
    cliente = RedisFalso()
    backend = backend_con(cliente)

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
    cliente = RedisFalso()
    backend = backend_con(cliente)
    cliente.datos["ns:mal"] = json.dumps({_CLAVE_SOBRE_BYTES: "!!!no-es-base64!!!"})

    assert backend.get("mal") is None
    assert backend._redis_activo()


# ---------------------------------------------------------------------------
# Cortacircuitos: PING inicial fallido e invalidaciones diferidas
# ---------------------------------------------------------------------------


def test_ping_inicial_fallido_devuelve_redis_backend_con_circuito_abierto_y_reconecta() -> None:
    import redis

    import config as config_mod

    cliente = RedisFalso()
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
        backend._saltar_hasta = 0.0
        assert es_compartida(backend)
        backend.set("k2", {"ok": True}, ttl=60)
        assert backend.get("k2") == {"ok": True}
        assert "ns" not in cliente.datos
        assert "arranque:k2" in cliente.datos
        assert not backend._respaldo._store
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


def test_invalidar_con_circuito_abierto_purga_redis_al_recuperarse() -> None:
    cliente = RedisFalso()
    backend = backend_con(cliente)

    # Entradas previas a la caída presentes en Redis.
    for k in ("k1", "k2", "conservar"):
        _guardar(backend, k)

    # Se abre el circuito y además hay una copia en respaldo local.
    cliente.error = ConnectionError("down")
    _guardar(backend, "k1", b"local")
    llamadas_con_circuito_abierto = len(cliente.llamadas)

    for k in ("k1", "k2"):
        backend.invalidar_por_indice(f"i:{k}")

    # Mientras el circuito está abierto no se toca Redis y el respaldo se limpia.
    assert len(cliente.llamadas) == llamadas_con_circuito_abierto
    assert backend.get_respuesta("k1") is None
    assert "ns:k1" in cliente.datos

    # Al recuperarse Redis, la primera lectura purga lo pendiente antes de leer.
    cliente.error = None
    backend._saltar_hasta = 0.0
    assert backend.get_respuesta("k1") is None
    assert set(cliente.datos) == {"ns:conservar"}


def test_escribir_al_recuperarse_purga_pendientes_antes() -> None:
    cliente = RedisFalso()
    backend = backend_con(cliente)
    _guardar(backend, "k1")

    # Fallo al invalidar -> abre circuito y encola el índice.
    cliente.error = ConnectionError("down")
    backend.invalidar_por_indice("i:k1")
    assert not backend._redis_activo()

    # Al recuperarse, la escritura nueva no se borra a sí misma.
    cliente.error = None
    backend._saltar_hasta = 0.0
    _guardar(backend, "k1", b"nuevo")

    entrada = backend.get_respuesta("k1")
    assert entrada is not None
    assert entrada.cuerpo == b"nuevo"


def test_purga_pendientes_conserva_cola_si_redis_sigue_caido() -> None:
    cliente = RedisFalso()
    backend = backend_con(cliente)
    _guardar(backend, "k1")

    backend._saltar_hasta = time.monotonic() + 60.0
    backend.invalidar_por_indice("i:k1")

    # Primer intento tras cooldown vuelve a fallar: no pierde k1.
    cliente.error = ConnectionError("aun caido")
    backend._saltar_hasta = 0.0
    assert backend.get_respuesta("k1") is None
    assert not backend._redis_activo()

    # Segundo intento ya con Redis sano sí borra ns:k1.
    cliente.error = None
    backend._saltar_hasta = 0.0
    assert backend.get_respuesta("k1") is None
    assert "ns:k1" not in cliente.datos


def test_pendientes_acotadas_escalan_a_clear_del_namespace() -> None:
    cliente = RedisFalso()
    backend = backend_con(cliente)
    backend.set("antigua", "x", ttl=60)

    backend._saltar_hasta = time.monotonic() + 60.0
    for i in range(_MAX_INVALIDACIONES_PENDIENTES + 5):
        backend.invalidar_por_indice(f"i:{i}")

    assert backend._clear_pendiente is True
    assert not backend._indices_pendientes

    backend._saltar_hasta = 0.0
    assert backend.get("antigua") is None
    assert cliente.datos == {}
