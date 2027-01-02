"""``shared/cache.py``: backends Memory y Redis, y las claves de ``cache_response``."""

from __future__ import annotations

import asyncio
import json
import threading
import time
from collections.abc import Callable, Iterator
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
import redis
from pydantic import BaseModel, SecretStr
from redis.retry import Retry
from starlette.responses import Response

import config
import shared.cache as mod
from api.cache_http import _clave_de_peticion, cache_response
from shared.cache import _MemoryBackend, _RedisBackend, _RespuestaCacheada
from shared.redis_client import (
    DEFAULT_BREAKER_S,
    DEFAULT_CONNECT_TIMEOUT_S,
    DEFAULT_SOCKET_TIMEOUT_S,
)
from tests.redis_falso import RedisFalso, backend_con

_CLAVE_REDIS_FALSA = "s3creta"  # pragma: allowlist secret
_NS = "test-shared-cache"


@pytest.fixture(autouse=True)
def _cache_limpia() -> Iterator[None]:
    mod.reset_cache()
    yield
    mod.reset_cache()


def _llamar(handler: Callable[..., Any], *llamadas: dict[str, Any]) -> list[Any]:
    """Los resultados de invocar ``handler`` en serie, una vez por juego de argumentos."""

    async def _todas() -> list[Any]:
        return [await handler(**kwargs) for kwargs in llamadas]

    return asyncio.run(_todas())


class TestMemoryBackend:
    def test_ciclo_de_vida_de_una_entrada(self):
        c = _MemoryBackend()
        assert c.get("k") is None

        c.set("k", {"a": 1}, ttl=60)
        assert c.get("k") == {"a": 1}
        c.set("k", "v2", ttl=60)
        assert c.get("k") == "v2"

        c.set("b", 2, ttl=60)
        c.clear()
        assert c.get("k") is None
        assert c.get("b") is None

    def test_expired_entry_returns_none(self):
        c = _MemoryBackend()
        c.set("k", "v", ttl=0.001)
        time.sleep(0.05)
        assert c.get("k") is None

    @pytest.mark.parametrize("ttl", [0, -1])
    def test_ttl_no_positivo_no_caduca(self, ttl):
        c = _MemoryBackend()
        c.set("k", "v", ttl=ttl)
        assert c.get("k") == "v"

    @pytest.mark.parametrize(("leida", "expulsada"), [(None, "a"), ("a", "b")])
    def test_llena_expulsa_la_menos_usada(self, leida, expulsada):
        c = _MemoryBackend(max_size=3)
        for clave in ("a", "b", "c"):
            c.set(clave, clave, ttl=60)
        if leida:
            c.get(leida)
        c.set("d", "d", ttl=60)

        assert c.get(expulsada) is None
        assert set(c._store) == {"a", "b", "c", "d"} - {expulsada}

    def test_evicts_expired_before_lru(self):
        c = _MemoryBackend(max_size=3)
        c.set("b", 2, ttl=60)
        c.set("expired", "x", ttl=0.001)
        c.set("c", 3, ttl=60)
        time.sleep(0.05)
        c.set("d", 4, ttl=60)
        assert c.get("b") == 2  # la más antigua sigue: salió la caducada
        assert c.get("d") == 4

    def test_concurrent_access_no_crash(self):
        c = _MemoryBackend(max_size=50)
        errors: list[Exception] = []

        def worker(start: int) -> None:
            try:
                for i in range(100):
                    c.set(f"k{start + i}", i, ttl=60, indices=(f"i{start}",))
                    c.get(f"k{start + i}")
                    c.invalidar_por_indice(f"i{start}")
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=worker, args=(i * 100,)) for i in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        assert errors == []


class _RedisEspia(RedisFalso):
    """Anota además desde qué hilo se usa el cliente."""

    def __init__(self) -> None:
        super().__init__()
        self.hilos: list[int] = []

    def _usar(self, op: str) -> None:
        self.hilos.append(threading.get_ident())
        super()._usar(op)


@pytest.fixture()
def cliente() -> _RedisEspia:
    return _RedisEspia()


@pytest.fixture()
def backend(cliente: _RedisEspia) -> _RedisBackend:
    """Con el PING del arranque ya olvidado: los contadores empiezan a cero."""
    backend = backend_con(cliente)
    cliente.hilos.clear()
    cliente.llamadas.clear()
    return backend


class TestRedisBackend:
    """Lo demás del formato en Redis está en ``tests/test_unit_cache_bytes_redis.py``."""

    def test_operaciones_solo_tocan_su_namespace(self, cliente, backend):
        cliente.datos["ajeno:k"] = "1"
        backend._limpiar_namespace_en_redis()
        assert "delete" not in cliente.llamadas, "Redis rechaza un DEL sin claves"

        backend.set("a", 1, ttl=30)
        backend.set("b", 2, ttl=-1)
        assert backend.get("k") is None
        assert sorted(cliente.datos) == ["ajeno:k", "ns:a", "ns:b"]

        backend._limpiar_namespace_en_redis()
        assert list(cliente.datos) == ["ajeno:k"]

    @pytest.mark.parametrize(
        ("operacion", "esperado"), [("get", None), ("invalidar_por_indice", 0)]
    )
    def test_un_error_de_redis_no_se_propaga(self, cliente, backend, operacion, esperado):
        cliente.error = ConnectionError("down")
        assert getattr(backend, operacion)("k") == esperado


class TestGetCache:
    """La factory singleton y su caída a memoria."""

    @staticmethod
    def _con_redis_url(monkeypatch: pytest.MonkeyPatch, url: str, **campos: object) -> None:
        monkeypatch.setattr(config, "settings", SimpleNamespace(REDIS_URL=url, **campos))

    def test_returns_memory_backend_when_no_redis_url(self, monkeypatch):
        self._con_redis_url(monkeypatch, "")
        assert isinstance(mod.get_cache(_NS), _MemoryBackend)

    def test_singleton_por_namespace_hasta_que_se_resetea(self, monkeypatch):
        self._con_redis_url(monkeypatch, "")
        a, b = mod.get_cache("a"), mod.get_cache("b")
        assert mod.get_cache("a") is a
        assert a is not b

        mod.reset_cache("a")
        assert mod.get_cache("a") is not a
        assert mod.get_cache("b") is b

        mod.reset_cache()
        assert mod.get_cache("b") is not b

    @pytest.mark.parametrize("entorno", ["dev", "prod"])
    def test_redis_connection_failure_returns_memory(self, monkeypatch, entorno):
        self._con_redis_url(monkeypatch, "redis://bad:6379/0")
        monkeypatch.setenv("ENV", entorno)
        with patch("shared.cache._RedisBackend", side_effect=ConnectionError("down")):
            assert isinstance(mod._try_redis(_NS), _MemoryBackend)

    def test_settings_import_failure_returns_memory(self):
        with patch.dict("sys.modules", {"config": None}):
            assert isinstance(mod._try_redis(_NS), _MemoryBackend)

    def test_try_redis_pasa_redis_password(self, monkeypatch):
        """Sin la contraseña, contra un Redis con ``requirepass`` fallaría el PING."""
        self._con_redis_url(
            monkeypatch, "redis://redis:6379/0", REDIS_PASSWORD=SecretStr(_CLAVE_REDIS_FALSA)
        )
        with patch("shared.cache._RedisBackend") as backend:
            mod._try_redis("ns")

        backend.assert_called_once_with(
            "redis://redis:6379/0", namespace="ns", password=_CLAVE_REDIS_FALSA
        )


class TestInvalidacionDirigida:
    """Un descarte no espera al TTL, y no tira la caché de los demás."""

    def test_borra_solo_las_entradas_de_ese_usuario_y_esa_funcion(self):
        @cache_response(ttl=60, namespace=_NS)
        def scoring(*, limit, _user):
            return {"limit": limit}

        @cache_response(ttl=60, namespace=_NS)
        def otra_funcion(*, _user):
            return {}

        # El 10 está para que ``1`` no case como prefijo suyo.
        _llamar(
            scoring,
            {"limit": 24, "_user": {"user_id": 1}},
            {"limit": 50, "_user": {"user_id": 1}},
            {"limit": 24, "_user": {"user_id": 10}},
        )
        _llamar(otra_funcion, {"_user": {"user_id": 1}})

        assert mod.invalidate_user_scoped(_NS, "scoring", 1) == 2
        otra, scoring_10 = sorted(mod.get_cache(_NS)._store)
        assert otra.startswith("otra_funcion|") and '"principal":"1"' in otra
        assert scoring_10.startswith("scoring|") and '"principal":"10"' in scoring_10

    def test_un_parametro_no_puede_hacerse_pasar_por_un_usuario(self):
        """El texto de la marca dentro de un parámetro va escapado: no casa."""

        @cache_response(ttl=60, namespace=_NS, user_scoped=False)
        def scoring(*, q, _user):
            return {"q": q}

        _llamar(scoring, {"q": 'x","principal":"2', "_user": {"user_id": 1}})
        assert mod.invalidate_user_scoped(_NS, "scoring", 2) == 0

    def test_organization_invalidation_reaches_all_members_only_in_that_organization(self):
        @cache_response(ttl=60, namespace=_NS)
        def scoring(*, _user):
            return dict(_user)

        miembros = ((1, 7), (2, 7), (3, 8))
        _llamar(
            scoring, *({"_user": {"user_id": u, "organization_id": org}} for u, org in miembros)
        )

        assert mod.invalidate_organization_scoped(_NS, "scoring", 7) == 2
        (restante,) = mod.get_cache(_NS)._store
        assert '"organization":"8"' in restante


class TestCacheResponseIdentity:
    """Las respuestas personalizadas nunca comparten entrada entre usuarios."""

    @pytest.mark.parametrize(
        ("user_scoped", "una", "otra", "comparten"),
        [
            pytest.param(
                True, {"_user": {"user_id": 1}}, {"_user": {"user_id": 2}}, False, id="usuarios"
            ),
            pytest.param(
                True,
                {"_user": {"user_id": 1, "organization_id": 1}},
                {"_user": {"user_id": 1, "organization_id": 2}},
                False,
                id="organizaciones",
            ),
            # ADR-030: la identidad es el ``user_id``, no la clave derivada del correo.
            pytest.param(
                True,
                {"_user": {"user_id": 7, "user_key": "a", "auth_method": "session"}},
                {"_user": {"user_id": 7, "user_key": "b", "auth_method": "api_key"}},
                True,
                id="mismo-usuario-por-sesion-y-api-key",
            ),
            pytest.param(
                False,
                {"_user": {"user_id": 1}},
                {"_user": {"user_id": 2}},
                True,
                id="dato-global-entre-usuarios",
            ),
            pytest.param(
                False,
                {"ccaa": "Madrid", "_user": {"user_id": 1}},
                {"ccaa": "Galicia", "_user": {"user_id": 2}},
                False,
                id="dato-global-con-otros-parametros",
            ),
            # Con la clave ``k:v`` unida por ``|`` se podía sembrar la entrada de otra consulta.
            pytest.param(
                False,
                {"ccaa": "Madrid|cpv:72", "_user": {"user_id": 1}},
                {"ccaa": "Madrid", "cpv": "72", "_user": {"user_id": 2}},
                False,
                id="valor-con-separadores",
            ),
        ],
    )
    def test_quien_comparte_entrada(self, user_scoped, una, otra, comparten):
        calculadas: list[dict[str, Any]] = []

        @cache_response(ttl=60, namespace=_NS, user_scoped=user_scoped)
        def handler(*, ccaa=None, cpv=None, _user):
            calculadas.append({"ccaa": ccaa, "cpv": cpv, "_user": _user})
            return calculadas[-1]

        primera, segunda, repetida = _llamar(handler, una, otra, una)

        vacia = {"ccaa": None, "cpv": None}
        assert primera == repetida == vacia | una
        assert segunda == vacia | (una if comparten else otra)
        assert len(calculadas) == (1 if comparten else 2)

    def test_un_principal_sin_user_id_no_aporta_identidad_a_la_clave(self):
        @cache_response(ttl=60, namespace=_NS)
        def personalized(*, _user):
            return {"ok": True}

        _llamar(personalized, {"_user": {"email": None}})
        (clave,) = mod.get_cache(_NS)._store
        assert '"principal"' not in clave

    @pytest.mark.parametrize(
        ("uno", "otro"),
        [
            ({"ccaa": "Madrid|cpv:72"}, {"ccaa": "Madrid", "cpv": "72"}),
            ({"a": "1|b:2"}, {"a": "1", "b": "2"}),
            ({"q": 'x","y":"z'}, {"q": "x", "y": "z"}),
            ({"q": "None"}, {"q": None}),
        ],
    )
    def test_la_clave_distingue_los_separadores_clasicos(self, uno, otro):
        clave_uno, clave_otro = (
            _clave_de_peticion("f", p, user_scoped=False, huella="h") for p in (uno, otro)
        )
        assert clave_uno != clave_otro

    def test_modulo_y_principal_sin_guion_bajo_en_clave_de_peticion(self):
        def clave(params: dict[str, Any], **opciones: Any) -> str:
            return _clave_de_peticion("f", params, huella="h", **opciones)

        assert clave({}, user_scoped=False, modulo="api.a") != clave(
            {}, user_scoped=False, modulo="api.b"
        )

        cinco = {"user": {"user_id": 5, "organization_id": 9, "auth_method": "session"}}
        seis = {"user": {"user_id": 6, "auth_method": "session"}}
        personal = clave(cinco, user_scoped=True)
        assert '"principal":"5"' in personal
        assert '"organization":"9"' in personal
        assert clave(cinco, user_scoped=False) == clave(seis, user_scoped=False)

    def test_un_dto_distinto_no_sirve_las_entradas_del_anterior(self):
        """El cuerpo guardado sale tal cual, así que la forma del DTO va en la clave."""

        class Antes(BaseModel):
            total: int

        class Despues(BaseModel):
            total: int
            nuevo: str = "x"

        llamadas: list[str] = []

        def _version(modelo):
            def resumen(*, _user):
                llamadas.append(modelo.__name__)
                return modelo(total=1)

            # Tipo real: el texto de una anotación diferida no resuelve un tipo local.
            resumen.__annotations__ = {"return": modelo}
            return cache_response(ttl=60, namespace=_NS, user_scoped=False)(resumen)

        for modelo in (Antes, Despues, Despues):
            _llamar(_version(modelo), {"_user": {}})

        assert llamadas == ["Antes", "Despues"], "el despliegue nuevo calcula una vez y reutiliza"
        assert len(mod.get_cache(_NS)._store) == 2


class TestSingleFlight:
    """El lock por clave que usan los handlers con caché propio."""

    def test_deduplica_corrutinas_concurrentes(self):
        """N corrutinas con el caché frío sobre la misma clave calculan una sola vez."""
        ejecuciones = 0
        store: dict[str, str] = {}

        async def calcular():
            nonlocal ejecuciones
            async with mod.single_flight("single-flight:dedup"):
                if "k" not in store:
                    ejecuciones += 1
                    await asyncio.sleep(0.02)  # deja entrar a las demás si no hay lock
                    store["k"] = "valor"
                return store["k"]

        async def invoke():
            return await asyncio.gather(*(calcular() for _ in range(5)))

        assert asyncio.run(invoke()) == ["valor"] * 5
        assert ejecuciones == 1

    def test_claves_distintas_no_se_bloquean(self):
        """Cada una espera dentro de su lock a que la otra haya entrado en el suyo."""

        async def invoke():
            juntas = asyncio.Barrier(2)

            async def calcular(clave: str):
                async with mod.single_flight(clave):
                    await juntas.wait()
                    return clave

            tareas = asyncio.gather(calcular("single-flight:a"), calcular("single-flight:b"))
            return await asyncio.wait_for(tareas, timeout=5)

        assert asyncio.run(invoke()) == ["single-flight:a", "single-flight:b"]

    def test_libera_el_lock_si_el_bloque_lanza(self):
        async def invoke():
            with pytest.raises(RuntimeError, match="boom"):
                async with mod.single_flight("single-flight:error"):
                    raise RuntimeError("boom")
            async with mod.single_flight("single-flight:error"):
                return "ok"

        async def con_limite():
            # Un lock filtrado falla el test en vez de colgar el job de CI.
            return await asyncio.wait_for(invoke(), timeout=5)

        assert asyncio.run(con_limite()) == "ok"


class TestRedisTimeoutsYCortacircuitos:
    """Un Redis colgado no puede costar un timeout por petición, ni parar el proceso."""

    def test_el_cliente_se_crea_con_timeouts_y_un_solo_reintento(self):
        with patch.object(redis.Redis, "from_url") as from_url:
            _RedisBackend("redis://localhost:6379/0", namespace="x", password=_CLAVE_REDIS_FALSA)

        capturado = from_url.call_args.kwargs
        assert capturado["password"] == _CLAVE_REDIS_FALSA
        assert capturado["socket_timeout"] == DEFAULT_SOCKET_TIMEOUT_S <= 1.0
        assert capturado["socket_connect_timeout"] == DEFAULT_CONNECT_TIMEOUT_S
        retry = capturado["retry"]
        assert isinstance(retry, Retry)
        # ``get_retries`` en redis-py reciente; ``_retries`` en la 5.x.
        assert (retry.get_retries() if hasattr(retry, "get_retries") else retry._retries) == 1

    def test_tras_un_fallo_se_salta_redis_y_se_usa_la_memoria(self, cliente, backend):
        cliente.error = TimeoutError("redis colgado")
        antes = time.monotonic()
        backend.set("k", {"v": 1}, ttl=60)  # falla: abre el circuito y guarda en memoria
        usos_tras_el_fallo = len(cliente.llamadas)

        assert 0 < backend._saltar_hasta - antes <= DEFAULT_BREAKER_S + 1
        assert DEFAULT_BREAKER_S <= 60

        assert backend.get("k") == {"v": 1}, "el respaldo en memoria sirve lo guardado"
        backend.set("otra", 2, ttl=60)
        assert backend.get("otra") == 2
        assert len(cliente.llamadas) == usos_tras_el_fallo, (
            "con el circuito abierto no se toca Redis"
        )

    def test_pasado_el_plazo_vuelve_a_probar_redis_y_vacia_el_respaldo(self, cliente, backend):
        cliente.error = ConnectionError("caído")
        backend.set("k", "durante la caída", ttl=60)

        cliente.error = None
        backend._saltar_hasta = 0.0  # plazo cumplido
        assert backend.get("k") is None, "Redis responde: lo del respaldo no se sirve"
        assert cliente.llamadas[-1] == "get"
        # Recuperado Redis, el respaldo se vacía: sus entradas eran de la caída.
        assert not backend._respaldo._store

    def test_un_valor_ilegible_no_abre_el_circuito(self, cliente, backend):
        cliente.datos["ns:k"] = "{no es json"

        assert backend.get("k") is None
        assert backend._redis_activo()

    def test_ttl_menor_de_un_segundo_no_manda_setex_0(self, cliente, backend):
        backend.set("k", 1, ttl=0.5)

        assert backend._redis_activo(), "SETEX 0 es un error de Redis y abriría el circuito"
        assert "ns:k" in cliente.datos


class TestRespuestaCacheadaEnRedis:
    """``cache_response`` guarda en Redis el JSON ya serializado, sin reparsearlo."""

    # El cuerpo lleva un salto de línea, que también separa los campos del sobre.
    ENTRADA = _RespuestaCacheada('{"a":\n"ñ"}'.encode(), 'W/"abc"', 1_767_312_000.123, 42.5, "a1b2")

    def test_ida_y_vuelta(self, cliente, backend):
        backend.set_respuesta("k", self.ENTRADA, 60, ())

        assert cliente.datos["ns:k"].startswith("tf-respuesta-v2\n")
        assert backend.get_respuesta("k") == self.ENTRADA

    @pytest.mark.parametrize(
        "crudo",
        [
            json.dumps({"total": 3}),
            'tf-respuesta-v1\nW/"abc"\n{}',
            'tf-respuesta-v2\nno-es-hora\n0.0\na1b2\nW/"abc"\n{}',
            "tf-respuesta-v2\n1.0\n0.0",
        ],
        ids=["dict", "v1", "hora-ilegible", "cortada"],
    )
    def test_una_entrada_con_otro_formato_es_un_fallo(self, cliente, backend, crudo):
        cliente.datos["ns:k"] = crudo
        assert backend.get_respuesta("k") is None

    def test_con_el_circuito_abierto_la_respuesta_va_a_memoria(self, cliente, backend):
        cliente.error = TimeoutError("colgado")
        backend.set_respuesta("k", self.ENTRADA, 60, ())
        assert backend.get_respuesta("k") == self.ENTRADA

    def test_las_variantes_async_no_hacen_la_e_s_en_el_loop(self, cliente, backend):
        backend.set_respuesta("k", self.ENTRADA, 60, ())
        cliente.hilos.clear()

        async def _leer():
            entrada = await backend.aget_respuesta("k")
            await backend.aget("k")
            return entrada

        assert asyncio.run(_leer()) == self.ENTRADA
        assert len(cliente.hilos) == 2
        assert threading.get_ident() not in cliente.hilos  # el del loop

    def test_cache_response_con_redis_no_llama_al_cliente_desde_el_loop(self, cliente, backend):
        mod._instances[_NS] = backend

        @cache_response(ttl=60, namespace=_NS)
        def handler(*, _user):
            return {"ok": True}

        primera, segunda = _llamar(
            handler, *({"_user": {}, "_cache_response_temporal": Response()} for _ in range(2))
        )

        assert primera.body == segunda.body == b'{"ok":true}'
        assert segunda.headers["etag"] == primera.headers["etag"]
        assert cliente.datos
        assert threading.get_ident() not in cliente.hilos


class TestConcurrenciaYIndicesOK:
    """Purga atómica tras recuperación del breaker e invalidación O(K) sin SCAN."""

    def test_un_hilo_concurrente_no_lee_clave_obsoleta_mientras_otro_purga(self, cliente, backend):
        """Mientras el hilo A purga pendientes al recuperar Redis, el B espera."""
        backend.set_respuesta("k", _RespuestaCacheada(b"obsoleto", 'W/"x"'), 60, ("f:x",))
        backend._saltar_hasta = time.monotonic() + 60.0
        backend.invalidar_por_indice("f:x")  # encolado: el circuito está abierto

        purga_iniciada = threading.Event()
        permitir_fin_purga = threading.Event()
        delete_orig = cliente.delete

        def _delete_lento(*keys: str) -> int:
            purga_iniciada.set()
            assert permitir_fin_purga.wait(timeout=5.0)
            return delete_orig(*keys)

        cliente.delete = _delete_lento
        backend._saltar_hasta = 0.0

        lecturas: dict[str, object] = {}

        def _hilo_a() -> None:
            lecturas["A"] = backend.get_respuesta("k")

        def _hilo_b() -> None:
            assert purga_iniciada.wait(timeout=5.0)
            lecturas["B"] = backend.get_respuesta("k")

        hilos = [threading.Thread(target=f) for f in (_hilo_a, _hilo_b)]
        for hilo in hilos:
            hilo.start()
        assert purga_iniciada.wait(timeout=5.0)
        # Dar margen para que el hilo B llegue a _purgar_pendientes antes de soltar A.
        time.sleep(0.05)
        permitir_fin_purga.set()
        for hilo in hilos:
            hilo.join(timeout=5.0)

        assert lecturas == {"A": None, "B": None}

    def test_invalidacion_en_redis_usa_indices_sin_scan(self, cliente, backend):
        mod._instances[_NS] = backend

        @cache_response(ttl=60, namespace=_NS)
        def scoring(*, limit: int, _user: dict):
            return {"limit": limit, "u": _user["user_id"]}

        peticiones = ((10, 1, 7), (20, 1, 7), (10, 2, 7), (10, 3, 8))
        _llamar(
            scoring,
            *(
                {"limit": limit, "_user": {"user_id": u, "organization_id": org}}
                for limit, u, org in peticiones
            ),
        )

        assert mod.invalidate_user_scoped(_NS, "scoring", 1) == 2
        assert mod.invalidate_organization_scoped(_NS, "scoring", 7) == 1
        assert mod.invalidate_function(_NS, "scoring") == 1
        assert "scan" not in cliente.llamadas, "la invalidación indexada nunca debe usar SCAN"
