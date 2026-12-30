"""Tests unitarios de serialización binaria y cortacircuitos Redis en shared/cache.py."""

from __future__ import annotations

import asyncio
import json
import time
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
import redis

import config as config_mod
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


@pytest.fixture
def cliente() -> RedisFalso:
    return RedisFalso()


@pytest.fixture
def backend(cliente: RedisFalso) -> _RedisBackend:
    return backend_con(cliente)


def _guardar(backend: _RedisBackend, clave: str, cuerpo: bytes = b"viejo") -> None:
    """Guarda como ``cache_response``: con el índice ``i:<clave>`` por el que se invalida."""
    backend.set_respuesta(clave, _RespuestaCacheada(cuerpo, 'W/"x"'), 60, (f"i:{clave}",))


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
    cliente: RedisFalso, backend: _RedisBackend, valor: Any, ttl: float, orden: str
) -> None:
    backend.set("sync", valor, ttl=ttl)
    asyncio.run(backend.aset("async", valor, ttl=ttl))

    assert cliente.llamadas == ["ping", orden, orden]
    assert isinstance(cliente.datos["ns:sync"], str)
    for obtenido in (
        backend.get("sync"),
        backend.get("async"),
        asyncio.run(backend.aget("sync")),
    ):
        assert type(obtenido) is type(valor)
        assert obtenido == valor


def test_la_memoria_y_el_respaldo_devuelven_los_mismos_bytes(
    cliente: RedisFalso, backend: _RedisBackend
) -> None:
    cliente.error = ConnectionError("down")
    for cache in (_MemoryBackend(), backend):
        cache.set("pdf", _PDF_BINARIO, ttl=60)
        assert cache.get("pdf") == _PDF_BINARIO


def test_un_base64_corrupto_no_abre_el_circuito(
    cliente: RedisFalso, backend: _RedisBackend
) -> None:
    cliente.datos["ns:mal"] = json.dumps({_CLAVE_SOBRE_BYTES: "!!!no-es-base64!!!"})

    assert backend.get("mal") is None
    assert backend._redis_activo()


# ── Cortacircuitos: PING inicial fallido e invalidaciones diferidas ──────────


def test_ping_inicial_fallido_abre_el_circuito_y_reconecta(cliente: RedisFalso) -> None:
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
        assert not backend._respaldo._store
    finally:
        reset_cache()


def test_lo_invalidado_con_el_circuito_abierto_se_purga_al_recuperarse(
    cliente: RedisFalso, backend: _RedisBackend
) -> None:
    for clave in ("k1", "k2", "conservar"):
        _guardar(backend, clave)

    # Se abre el circuito y además hay una copia en respaldo local.
    cliente.error = ConnectionError("down")
    _guardar(backend, "k1", b"local")
    llamadas_con_circuito_abierto = len(cliente.llamadas)

    for clave in ("k1", "k2"):
        backend.invalidar_por_indice(f"i:{clave}")

    # Mientras el circuito está abierto no se toca Redis y el respaldo se limpia.
    assert len(cliente.llamadas) == llamadas_con_circuito_abierto
    assert backend.get_respuesta("k1") is None
    assert "ns:k1" in cliente.datos

    # Al recuperarse Redis, la primera lectura purga lo pendiente antes de leer.
    cliente.error = None
    _vencer_plazo(backend)
    assert backend.get_respuesta("k1") is None
    assert list(cliente.datos) == ["ns:conservar"]
    conservada = backend.get_respuesta("conservar")
    assert conservada is not None and conservada.cuerpo == b"viejo"


def test_escribir_al_recuperarse_purga_pendientes_antes(
    cliente: RedisFalso, backend: _RedisBackend
) -> None:
    _guardar(backend, "k1")

    # Fallo al invalidar -> abre circuito y encola el índice.
    cliente.error = ConnectionError("down")
    backend.invalidar_por_indice("i:k1")
    assert not backend._redis_activo()

    # Al recuperarse, la escritura nueva no se borra a sí misma.
    cliente.error = None
    _vencer_plazo(backend)
    _guardar(backend, "k1", b"nuevo")

    entrada = backend.get_respuesta("k1")
    assert entrada is not None and entrada.cuerpo == b"nuevo"


def test_la_purga_conserva_la_cola_si_redis_sigue_caido(
    cliente: RedisFalso, backend: _RedisBackend
) -> None:
    _guardar(backend, "k1")
    _abrir_circuito(backend)
    backend.invalidar_por_indice("i:k1")

    # Primer intento tras cooldown vuelve a fallar: no pierde k1.
    cliente.error = ConnectionError("aun caido")
    _vencer_plazo(backend)
    assert backend.get_respuesta("k1") is None
    assert not backend._redis_activo()

    # Segundo intento ya con Redis sano sí borra ns:k1.
    cliente.error = None
    _vencer_plazo(backend)
    assert backend.get_respuesta("k1") is None
    assert "ns:k1" not in cliente.datos


def test_pendientes_acotadas_escalan_a_clear_del_namespace(
    cliente: RedisFalso, backend: _RedisBackend
) -> None:
    backend.set("antigua", "x", ttl=60)
    _abrir_circuito(backend)
    for i in range(_MAX_INVALIDACIONES_PENDIENTES + 5):
        backend.invalidar_por_indice(f"i:{i}")

    assert backend._clear_pendiente is True
    assert not backend._indices_pendientes

    _vencer_plazo(backend)
    assert backend.get("antigua") is None
    assert cliente.datos == {}
