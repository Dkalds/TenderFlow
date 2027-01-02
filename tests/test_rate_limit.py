"""El limitador de peticiones: la factory de backends, Redis y la tabla ``rate_limits``."""

from __future__ import annotations

import time
from collections.abc import Iterator
from unittest.mock import MagicMock, patch

import pytest
from redis.exceptions import TimeoutError as RedisTimeoutError
from redis.retry import Retry

import services.rate_limit_redis as rl_redis
from db.database import connect
from db.rate_limits import cleanup_expired, is_login_locked_out, record_failed_login
from services.rate_limiting import (
    DbRateLimiter,
    RedisRateLimiter,
    get_rate_limiter,
    reset_rate_limiter,
)

_CLAVE_REDIS_FALSA = "s3creta"  # pragma: allowlist secret


@pytest.fixture(autouse=True)
def _sin_estado_de_modulo() -> Iterator[None]:
    """Limiter, cliente y enfriamiento son estado de módulo: cada test parte de cero."""
    reset_rate_limiter()
    rl_redis.reset_client()
    yield
    reset_rate_limiter()
    rl_redis.reset_client()


@pytest.fixture
def redis_falso(monkeypatch: pytest.MonkeyPatch) -> MagicMock:
    """``Redis.from_url`` de mentira, con ``REDIS_URL`` configurada y un contador a 1."""
    modulo = MagicMock()
    modulo.Redis.from_url.return_value = _cliente(cuenta=1)
    monkeypatch.setattr(rl_redis, "redis", modulo)
    monkeypatch.setenv("REDIS_URL", "redis://cache:6379/0")
    return modulo.Redis.from_url


def _cliente(*, cuenta: int) -> MagicMock:
    cliente = MagicMock()
    cliente.pipeline.return_value.execute.return_value = [None, None, cuenta, None]
    return cliente


# ── La factory ───────────────────────────────────────────────────────────────


@pytest.mark.parametrize(
    ("backend", "hay_redis", "esperado"),
    [
        # Sin la variable rige ``auto``: Redis si lo hay y, si no, la BD.
        (None, False, DbRateLimiter),
        (None, True, RedisRateLimiter),
        ("auto", False, DbRateLimiter),
        ("auto", True, RedisRateLimiter),
        # ``db`` es el interruptor para volver a la BD sin desplegar.
        ("db", True, DbRateLimiter),
        # El valor histórico pudo quedar fijado en un despliegue vivo.
        ("sqlite", True, DbRateLimiter),
        ("memcached", True, RedisRateLimiter),
        ("redis", True, RedisRateLimiter),
        # Pedir Redis y no tenerlo degrada a BD, nunca a «sin límite».
        ("redis", False, DbRateLimiter),
    ],
)
def test_eleccion_de_backend(monkeypatch, backend, hay_redis, esperado) -> None:
    if backend is None:
        monkeypatch.delenv("RATE_LIMIT_BACKEND", raising=False)
    else:
        monkeypatch.setenv("RATE_LIMIT_BACKEND", backend)
    monkeypatch.setattr(rl_redis, "has_redis", lambda: hay_redis)
    assert isinstance(get_rate_limiter(), esperado)


def test_el_limitador_es_un_singleton_hasta_que_se_reinicia(monkeypatch, redis_falso) -> None:
    monkeypatch.setenv("RATE_LIMIT_BACKEND", "db")
    primero = get_rate_limiter()
    monkeypatch.setenv("RATE_LIMIT_BACKEND", "redis")
    assert get_rate_limiter() is primero
    reset_rate_limiter()
    assert isinstance(get_rate_limiter(), RedisRateLimiter)


def test_si_redis_no_puede_decidir_decide_la_bd() -> None:
    with (
        patch("services.rate_limit_redis.check_rate_limit_redis", return_value=None),
        patch("db.rate_limits.check_rate_limit_db", return_value=False) as db_check,
    ):
        assert RedisRateLimiter().check("k", max_calls=1, window_seconds=60) is False
    db_check.assert_called_once()


def test_auto_con_redis_caido_resuelve_en_bd_sin_reintentar_cada_vez(
    monkeypatch, redis_falso
) -> None:
    """El limiter sigue siendo el de Redis: cuando vuelva, se usará."""
    monkeypatch.delenv("RATE_LIMIT_BACKEND", raising=False)
    redis_falso.return_value.ping.side_effect = ConnectionError("refused")

    with patch("db.rate_limits.check_rate_limit_db", return_value=True) as db_check:
        limiter = get_rate_limiter()
        assert isinstance(limiter, RedisRateLimiter)
        assert limiter.check("k", max_calls=10, window_seconds=60) is True
        assert limiter.check("k", max_calls=10, window_seconds=60) is True

    assert db_check.call_count == 2
    assert redis_falso.call_count == 1


def test_un_error_de_bd_deniega() -> None:
    with patch("db.rate_limits._connect", side_effect=RuntimeError("pool agotado")):
        assert DbRateLimiter().check("k", max_calls=10, window_seconds=60) is False


# ── Redis ────────────────────────────────────────────────────────────────────


@pytest.mark.parametrize(("url", "esperado"), [("redis://localhost", True), ("", False)])
def test_has_redis(monkeypatch, url, esperado) -> None:
    monkeypatch.setenv("REDIS_URL", url)
    assert rl_redis.has_redis() is esperado


def test_sin_redis_no_decide(monkeypatch) -> None:
    monkeypatch.delenv("REDIS_URL", raising=False)
    assert rl_redis.check_rate_limit_redis("k") is None


def test_se_conecta_una_vez_y_con_los_reintentos_acotados(monkeypatch, redis_falso) -> None:
    """redis-py ≥ 6 reintenta tres veces con backoff: ~10 s por comprobación con un Redis colgado."""
    monkeypatch.setenv("REDIS_PASSWORD", _CLAVE_REDIS_FALSA)  # puede venir aparte de la URL
    assert rl_redis._get_client() is redis_falso.return_value
    assert rl_redis._get_client() is redis_falso.return_value

    redis_falso.return_value.ping.assert_called_once()
    kwargs = redis_falso.call_args.kwargs
    assert isinstance(kwargs["retry"], Retry)
    assert kwargs["socket_timeout"] <= 1.0
    assert kwargs["socket_connect_timeout"] <= 1.0
    assert kwargs["password"] == _CLAVE_REDIS_FALSA


@pytest.mark.parametrize(("cuenta", "permitida"), [(5, True), (120, True), (121, False)])
def test_la_denegada_no_consume_cuota(redis_falso, cuenta, permitida) -> None:
    """Se retira del set el mismo miembro que se añadió, como el backend de BD.

    Si no, cada 429 alargaría la ventana del cliente que reintenta. Las claves
    llevan prefijo propio: el Redis es el de la caché, cuyo namespace es ``api:``.
    """
    cliente = redis_falso.return_value = _cliente(cuenta=cuenta)
    assert rl_redis.check_rate_limit_redis("api:ip:1.2.3.4", max_calls=120) is permitida

    pipe = cliente.pipeline.return_value
    clave, miembros = pipe.zadd.call_args.args
    assert clave == pipe.zcard.call_args.args[0] == "rl:api:ip:1.2.3.4"
    retirados = [llamada.args for llamada in cliente.zrem.call_args_list]
    assert retirados == ([] if permitida else [(clave, *miembros)])


def test_dos_peticiones_del_mismo_instante_son_miembros_distintos(monkeypatch, redis_falso) -> None:
    """Con el mismo miembro, el segundo ``ZADD`` solo mueve el score y no cuenta."""
    # La referencia `time` del módulo, no `time.time`, que cambiaría en todo el proceso.
    reloj_parado = MagicMock()
    reloj_parado.time.return_value = 1_700_000_000.0
    reloj_parado.monotonic.return_value = 1.0
    monkeypatch.setattr(rl_redis, "time", reloj_parado)
    rl_redis.check_rate_limit_redis("k")
    rl_redis.check_rate_limit_redis("k")

    zadd = redis_falso.return_value.pipeline.return_value.zadd
    primero, segundo = (llamada.args[1] for llamada in zadd.call_args_list)
    assert primero.keys() != segundo.keys()


def test_un_redis_caido_no_se_reintenta_hasta_el_fin_del_enfriamiento(redis_falso) -> None:
    caido, sano = MagicMock(), MagicMock()
    caido.ping.side_effect = Exception("NOAUTH")
    redis_falso.side_effect = [ConnectionError("refused"), caido, sano]

    for intentos in (1, 2):
        for _ in range(5):
            assert rl_redis._get_client() is None
        assert redis_falso.call_count == intentos
        rl_redis._sin_redis_hasta = 0.0
    # Un ``ping`` que falla tras conectar dejaba un socket abierto.
    caido.close.assert_called_once()

    # Cuando vuelve se usa, y queda cacheado.
    assert rl_redis._get_client() is sano
    assert rl_redis._get_client() is sano
    assert redis_falso.call_count == 3


def test_un_fallo_en_plena_operacion_tambien_enfria_y_suelta_el_cliente(redis_falso) -> None:
    """Un Redis colgado no puede costar un timeout por petición."""
    cliente = redis_falso.return_value
    # El de redis-py no hereda del `TimeoutError` de Python.
    cliente.pipeline.return_value.execute.side_effect = RedisTimeoutError("timeout")

    assert rl_redis.check_rate_limit_redis("k") is None
    cliente.close.assert_called_once()
    # En enfriamiento: ni operación ni reconexión.
    assert rl_redis.check_rate_limit_redis("k") is None
    assert redis_falso.call_count == 1
    assert cliente.pipeline.call_count == 1


def test_si_falla_la_retirada_de_la_denegada_sigue_denegada(redis_falso) -> None:
    """``None`` pasaría la decisión a la BD, con la cuota intacta: entraría quien ya la agotó."""
    cliente = redis_falso.return_value = _cliente(cuenta=121)
    cliente.zrem.side_effect = RedisTimeoutError("timeout")

    assert rl_redis.check_rate_limit_redis("k", max_calls=120) is False
    cliente.zrem.assert_called_once()
    cliente.close.assert_called_once()
    # En enfriamiento: la siguiente ni opera ni reconecta.
    assert rl_redis.check_rate_limit_redis("k", max_calls=120) is None
    assert redis_falso.call_count == 1


@pytest.mark.parametrize(
    ("enesima", "espera"),
    [([(b"m", 1_000.0)], 40.0), ([], 0.0)],
    ids=["ventana-llena", "ya-hay-hueco"],
)
def test_redis_dice_cuando_vuelve_a_haber_hueco(
    monkeypatch, redis_falso, enesima: list[tuple[bytes, float]], espera: float
) -> None:
    """Cabe otra cuando caduca la enésima más reciente, no cuando se vacía la ventana."""
    reloj = MagicMock()
    reloj.time.return_value, reloj.monotonic.return_value = 1_020.0, 1.0
    monkeypatch.setattr(rl_redis, "time", reloj)
    cliente = redis_falso.return_value
    cliente.zrevrange.return_value = enesima

    assert RedisRateLimiter().espera("k", max_calls=3, window_seconds=60) == espera
    cliente.zrevrange.assert_called_once_with("rl:k", 2, 2, withscores=True)


def test_la_espera_sale_de_la_bd_si_redis_no_contesta(redis_falso) -> None:
    redis_falso.return_value.zrevrange.side_effect = RedisTimeoutError("timeout")
    with patch("db.rate_limits.segundos_hasta_hueco", return_value=7.0) as en_bd:
        assert RedisRateLimiter().espera("k", max_calls=3, window_seconds=60) == 7.0
    en_bd.assert_called_once_with("k", max_calls=3, window_seconds=60)


def test_mientras_otro_hilo_conecta_no_se_espera(redis_falso) -> None:
    """Va a la BD en vez de esperar el timeout del otro hilo."""
    with rl_redis._lock:
        assert rl_redis._get_client() is None
    redis_falso.assert_not_called()


# ── La tabla rate_limits ─────────────────────────────────────────────────────


def test_los_fallos_de_login_se_cuentan(tmp_db) -> None:
    assert [record_failed_login("cliente") for _ in range(2)] == [1, 2]
    # Por debajo del máximo no hay bloqueo ni segundos de espera que anunciar.
    assert is_login_locked_out("cliente", max_attempts=5) == (False, 0.0)


def test_la_bd_dice_cuando_vuelve_a_haber_hueco(tmp_db) -> None:
    limiter = DbRateLimiter()
    assert limiter.espera("k", max_calls=2, window_seconds=600) == 0.0
    ahora = time.time()
    with connect() as c:
        # La de hace 500 s ya no es la que estorba: había una de más (tope rebajado).
        for hace in (500, 300, 100):
            c.execute("INSERT INTO rate_limits (key, ts) VALUES (%s, %s)", ("k", ahora - hace))

    assert limiter.check("k", max_calls=2, window_seconds=600) is False
    assert limiter.espera("k", max_calls=2, window_seconds=600) == pytest.approx(300, abs=5)


def test_sin_bd_la_espera_no_se_sabe() -> None:
    with patch("db.database.connect_read", side_effect=RuntimeError("pool agotado")):
        assert DbRateLimiter().espera("k", max_calls=2, window_seconds=600) is None


def test_la_limpieza_borra_lo_caducado_y_respeta_lo_vigente(tmp_db) -> None:
    """Borrar lo vigente levantaría un bloqueo de login."""
    ahora = time.time()
    with connect() as c:
        for clave, ts in (("vieja", ahora - 2 * 86_400), ("vigente", ahora)):
            c.execute("INSERT INTO rate_limits (key, ts) VALUES (%s, %s)", (clave, ts))

    assert cleanup_expired() == 1

    with connect() as c:
        assert c.execute("SELECT key FROM rate_limits").fetchall() == [("vigente",)]
