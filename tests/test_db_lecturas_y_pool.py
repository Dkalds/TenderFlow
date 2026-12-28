"""``db/connection.py`` sin BD: timeout por lectura, lecturas agrupadas y pools.

- ``connect_read(statement_timeout_ms=…)`` baja el timeout solo para el bloque, en
  el mismo viaje que el ``BEGIN``, y nunca sube el techo de la sesión.
- ``lecturas_agrupadas`` reutiliza una conexión y un ámbito para las lecturas
  anidadas, y no las comparte entre hilos ni entre organizaciones.
- Los pools mantienen ``min_size`` conexiones y verifican las ociosas antes de
  entregarlas.
"""

from __future__ import annotations

import contextvars
import threading
import time
import warnings
from collections.abc import Callable
from contextlib import nullcontext
from types import SimpleNamespace
from typing import Any

import psycopg_pool
import pytest
from psycopg.pq import TransactionStatus

import db.connection as conn_mod
from config import settings
from config.settings import Settings
from db.connection import connect_read, lecturas_agrupadas, techo_de_sentencia
from shared.tenant_context import tenant_scope


class _Raw:
    """Conexión psycopg de mentira: sentencias en un registro y estado de transacción."""

    closed = False

    def __init__(self, registro: list[str], *, autocommit: bool = True) -> None:
        self._registro = registro
        self.autocommit = autocommit
        self.info = SimpleNamespace(transaction_status=TransactionStatus.IDLE)
        self.falla_consulta = False

    def execute(self, sql: str, params: Any = None) -> _Raw:
        self._registro.append(sql)
        if sql.startswith(("BEGIN", "ROLLBACK; BEGIN")):
            self.info.transaction_status = TransactionStatus.INTRANS
        return self

    def cursor(self) -> _Cursor:
        return _Cursor(self)

    def rollback(self) -> None:
        self._registro.append("ROLLBACK")
        self.info.transaction_status = TransactionStatus.IDLE

    def commit(self) -> None:
        self._registro.append("COMMIT")


class _Cursor:
    def __init__(self, raw: _Raw) -> None:
        self._raw = raw
        self.description = None
        self.rowcount = 0

    def execute(self, sql: str, params: Any = None) -> None:
        self._raw._registro.append(sql)
        if self._raw.falla_consulta:
            self._raw.info.transaction_status = TransactionStatus.INERROR
            raise RuntimeError("consulta fallida")

    def fetchone(self) -> Any:
        return (1,)


@pytest.fixture()
def pool(monkeypatch: pytest.MonkeyPatch) -> dict[str, Any]:
    """``_get_conn``/``_return_conn`` de mentira: cuentan checkouts y devoluciones."""
    estado: dict[str, Any] = {"checkouts": 0, "devoluciones": 0, "registro": [], "raws": []}

    def _get_conn(*, read_only: bool = False) -> conn_mod._PgConnAdapter:
        estado["checkouts"] += 1
        raw = _Raw(estado["registro"], autocommit=read_only)
        estado["raws"].append(raw)
        return conn_mod._PgConnAdapter(raw, pool=None)

    def _return_conn(_conn: Any) -> None:
        estado["devoluciones"] += 1

    monkeypatch.setattr(conn_mod, "_get_conn", _get_conn)
    monkeypatch.setattr(conn_mod, "_return_conn", _return_conn)
    monkeypatch.setattr(settings, "DB_STATEMENT_TIMEOUT_MS", 30_000)
    return estado


def _leer(sql: str = "SELECT 1", **kwargs: Any) -> conn_mod._PgConnAdapter:
    with connect_read(**kwargs) as c:
        c.execute(sql).fetchone()
    return c


# ── statement_timeout por lectura ────────────────────────────────────────────


@pytest.mark.parametrize(
    ("contexto", "propio", "aplicado"),
    [
        (None, 5_000, 5_000),
        (5_000, None, 5_000),
        (5_000, 2_000, 2_000),
        # Sin nada que bajar, la lectura es un solo viaje: ni BEGIN ni ROLLBACK.
        (None, None, None),
        (0, None, None),
        # Nunca sube el techo de la sesión, que aquí son 30 s.
        (None, 30_000, None),
        (None, 90_000, None),
    ],
)
def test_el_timeout_mas_corto_va_con_el_begin_y_se_revierte(
    pool: dict[str, Any], contexto: int | None, propio: int | None, aplicado: int | None
) -> None:
    with techo_de_sentencia(contexto):
        _leer(statement_timeout_ms=propio)

    assert pool["registro"] == (
        [f"BEGIN; SET LOCAL statement_timeout = {aplicado}", "SELECT 1", "ROLLBACK"]
        if aplicado
        else ["SELECT 1"]
    )
    assert pool["checkouts"] == pool["devoluciones"] == 1


def test_el_techo_del_contexto_no_sobrevive_al_bloque(pool: dict[str, Any]) -> None:
    with techo_de_sentencia(5_000):
        pass
    _leer()

    assert pool["registro"] == ["SELECT 1"]


def test_un_techo_imposible_falla_al_fijarlo() -> None:
    with pytest.raises(ValueError), techo_de_sentencia(-5):
        pass
    with pytest.raises(ValueError):
        conn_mod.fijar_techo_de_sentencia(-5)


def test_timeout_con_ambito_va_en_el_mismo_viaje_que_el_set_local(pool: dict[str, Any]) -> None:
    with tenant_scope(7):
        _leer(statement_timeout_ms=5_000)

    assert pool["registro"] == [
        "BEGIN; SET LOCAL app.organization_id = '7'; SET LOCAL statement_timeout = 5000",
        "SELECT 1",
        "ROLLBACK",
    ]


def test_sin_techo_de_sesion_cualquier_timeout_se_aplica(
    pool: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "DB_STATEMENT_TIMEOUT_MS", 0)
    _leer(statement_timeout_ms=8_000)

    assert pool["registro"][0] == "BEGIN; SET LOCAL statement_timeout = 8000"


@pytest.mark.parametrize("valor", [0, -1, True, 1.5, "8000"])
def test_timeout_invalido_se_rechaza(pool: dict[str, Any], valor: Any) -> None:
    with pytest.raises(ValueError):
        _leer(statement_timeout_ms=valor)
    assert pool["checkouts"] == 0


def test_si_la_consulta_falla_la_conexion_vuelve_sin_el_timeout(pool: dict[str, Any]) -> None:
    with pytest.raises(RuntimeError), connect_read(statement_timeout_ms=5_000) as c:
        pool["raws"][0].falla_consulta = True
        c.execute("SELECT 1")

    assert pool["registro"][-1] == "ROLLBACK"
    assert pool["devoluciones"] == 1


# ── lecturas_agrupadas ───────────────────────────────────────────────────────


_BEGIN_ORG_7 = "BEGIN; SET LOCAL app.organization_id = '7'"
_BEGIN_TECHO = "BEGIN; SET LOCAL statement_timeout = 15000"
_EN_ORG_7 = pytest.param(lambda: tenant_scope(7), _BEGIN_ORG_7, id="con-ambito")
_CON_TECHO = pytest.param(lambda: techo_de_sentencia(15_000), _BEGIN_TECHO, id="con-techo")


@pytest.mark.parametrize(
    ("contexto", "begin"),
    [pytest.param(nullcontext, None, id="sin-transaccion"), _EN_ORG_7, _CON_TECHO],
)
def test_lecturas_agrupadas_usan_una_conexion_y_una_transaccion(
    pool: dict[str, Any], contexto: Callable[[], Any], begin: str | None
) -> None:
    with contexto(), lecturas_agrupadas():
        adaptadores = [_leer(f"SELECT {n}") for n in range(3)]

    assert pool["checkouts"] == pool["devoluciones"] == 1
    lecturas = ["SELECT 0", "SELECT 1", "SELECT 2"]
    assert pool["registro"] == ([begin, *lecturas, "ROLLBACK"] if begin else lecturas)
    # Un adaptador por bloque (cada uno con su cursor) sobre la misma conexión.
    assert len({id(a) for a in adaptadores}) == 3
    assert len({id(a._conn) for a in adaptadores}) == 1


@pytest.mark.parametrize(("contexto", "begin"), [_EN_ORG_7, _CON_TECHO])
def test_una_lectura_fallida_no_contagia_a_la_siguiente(
    pool: dict[str, Any], contexto: Callable[[], Any], begin: str
) -> None:
    """El fallo capturado no deja la transacción del grupo rechazando lo que viene detrás."""
    with contexto(), lecturas_agrupadas():
        raw = pool["raws"][0]
        raw.falla_consulta = True
        with pytest.raises(RuntimeError):  # un loader que captura y devuelve un neutro
            _leer("SELECT roto")
        raw.falla_consulta = False
        _leer("SELECT sano")

    registro = pool["registro"]
    assert registro.index("SELECT sano") > registro.index(f"ROLLBACK; {begin}")
    assert pool["checkouts"] == 1


def test_si_algo_cerro_la_transaccion_del_grupo_se_reabre(pool: dict[str, Any]) -> None:
    with tenant_scope(7), lecturas_agrupadas():
        with connect_read() as c:
            c.rollback()  # alguien cerró la transacción (y con ella el ámbito)
        _leer()

    registro = pool["registro"]
    assert registro.count(_BEGIN_ORG_7) == 2
    assert registro.index("SELECT 1") > 2


def test_otra_organizacion_no_hereda_el_ambito_del_grupo(pool: dict[str, Any]) -> None:
    with tenant_scope(7), lecturas_agrupadas():
        with tenant_scope(8):
            _leer("SELECT de_la_8")
        _leer("SELECT de_la_7")

    assert pool["checkouts"] == 2
    assert "BEGIN; SET LOCAL app.organization_id = '8'" in pool["registro"]


def test_otro_hilo_no_comparte_la_conexion_del_grupo(pool: dict[str, Any]) -> None:
    with lecturas_agrupadas():
        contexto = contextvars.copy_context()  # el grupo es visible desde el otro hilo...
        hilo = threading.Thread(target=contexto.run, args=(_leer,))
        hilo.start()
        hilo.join()

    assert pool["checkouts"] == 2, "...pero no puede usar su conexión"


@pytest.mark.parametrize(("techo", "propio"), [(None, 5_000), (15_000, 2_000)])
def test_un_timeout_propio_sale_del_grupo(
    pool: dict[str, Any], techo: int | None, propio: int
) -> None:
    with techo_de_sentencia(techo), lecturas_agrupadas():
        _leer(statement_timeout_ms=propio)

    assert pool["checkouts"] == 2
    assert f"BEGIN; SET LOCAL statement_timeout = {propio}" in pool["registro"]


def test_anidar_lecturas_agrupadas_no_abre_otro_grupo(pool: dict[str, Any]) -> None:
    with lecturas_agrupadas(), lecturas_agrupadas():
        _leer()

    assert pool["checkouts"] == pool["devoluciones"] == 1


def test_una_excepcion_en_el_grupo_cierra_y_devuelve(pool: dict[str, Any]) -> None:
    with pytest.raises(ZeroDivisionError), tenant_scope(7), lecturas_agrupadas():
        _ = 1 / 0

    assert pool["registro"][-1] == "ROLLBACK"
    assert pool["devoluciones"] == 1
    assert conn_mod._lectura_agrupada.get() is None


# ── Pools: min_size y verificación de ociosas ────────────────────────────────


@pytest.fixture()
def pool_falso(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    """``psycopg_pool.ConnectionPool`` de mentira: guarda los kwargs de cada pool."""
    creados: list[dict[str, Any]] = []
    monkeypatch.setattr(psycopg_pool, "ConnectionPool", lambda **kwargs: creados.append(kwargs))
    monkeypatch.setattr(conn_mod, "_database_url", lambda: "postgresql://u:p@h:5432/d")
    return creados


def test_los_pools_se_crean_con_min_size_y_check(
    pool_falso: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "DB_POOL_SIZE", 12)
    monkeypatch.setattr(settings, "DB_READ_POOL_SIZE", 12)
    monkeypatch.setattr(settings, "DB_POOL_MIN_SIZE", 2)
    monkeypatch.setattr(settings, "DB_READ_POOL_MIN_SIZE", 4)

    conn_mod._build_pool(read_only=False)
    conn_mod._build_pool(read_only=True)

    escritura, lectura = pool_falso
    assert (escritura["min_size"], escritura["max_size"]) == (2, 12)
    assert (lectura["min_size"], lectura["max_size"]) == (4, 12)
    assert callable(escritura["check"]) and callable(lectura["check"])
    assert "num_workers" not in lectura, "crecer no se acelera con más workers"


def test_min_size_nunca_pasa_del_maximo(
    pool_falso: list[dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "DB_POOL_SIZE", 2)
    monkeypatch.setattr(settings, "DB_READ_POOL_SIZE", 3)
    monkeypatch.setattr(settings, "DB_READ_POOL_MIN_SIZE", 50)

    conn_mod._build_pool(read_only=True)

    assert pool_falso[0]["min_size"] == 3


def test_keepalives_en_cada_conexion_salvo_los_de_la_url() -> None:
    kwargs = conn_mod._pg_connect_kwargs("postgresql://h/d")
    assert kwargs["keepalives"] == 1
    assert kwargs["keepalives_idle"] == 30

    explicitos = conn_mod._pg_connect_kwargs("postgresql://h/d?keepalives_idle=5")
    assert "keepalives_idle" not in explicitos, "el valor de la URL gana"
    assert explicitos["keepalives_interval"] == 10


class _ConexionDelPool:
    """Lo que recibe el ``check`` del pool: una conexión psycopg."""

    def __init__(self, *, autocommit: bool = True, rota: bool = False) -> None:
        self.autocommit = autocommit
        self.rota = rota
        self.consultas: list[str] = []

    def execute(self, sql: str, params: object = None) -> None:
        self.consultas.append(sql)
        if self.rota:
            raise ConnectionError("server closed the connection unexpectedly")

    def cursor(self) -> _ConexionDelPool:
        # El `configure` abre un cursor para sus `set_config`; basta con que
        # ejecute sobre la misma lista.
        return self

    def __enter__(self) -> _ConexionDelPool:
        return self

    def __exit__(self, *exc: object) -> None:
        return None

    def commit(self) -> None:
        return None

    @property
    def activa_hace_s(self) -> float:
        return time.monotonic() - float(getattr(self, conn_mod._ATRIBUTO_ACTIVIDAD))


def test_una_conexion_usada_hace_poco_no_se_verifica() -> None:
    conexion = _ConexionDelPool()
    conn_mod._marcar_actividad(conexion)

    conn_mod._make_pg_check(read_only=True)(conexion)

    assert conexion.consultas == [], "con tráfico, verificar sería un viaje por checkout"


def test_una_conexion_ociosa_se_verifica_antes_de_entregarla() -> None:
    conexion = _ConexionDelPool(autocommit=False)
    ociosa_desde = time.monotonic() - conn_mod._VERIFICAR_OCIOSA_TRAS_S - 1
    setattr(conexion, conn_mod._ATRIBUTO_ACTIVIDAD, ociosa_desde)

    conn_mod._make_pg_check(read_only=False)(conexion)

    assert conexion.consultas == [""], "una consulta vacía: un viaje"
    assert conexion.autocommit is False, "la de escritura vuelve a su modo"
    assert conexion.activa_hace_s < 1, "verificada cuenta como actividad"


def test_una_conexion_sin_marca_se_verifica() -> None:
    conexion = _ConexionDelPool()

    conn_mod._make_pg_check(read_only=True)(conexion)

    assert conexion.consultas == [""]


def test_una_ociosa_muerta_purga_las_demas_y_se_descarta(monkeypatch: pytest.MonkeyPatch) -> None:
    purgas: list[int] = []
    monkeypatch.setattr(conn_mod, "_pg_read_pool", SimpleNamespace(check=lambda: purgas.append(1)))

    with pytest.raises(ConnectionError):
        conn_mod._make_pg_check(read_only=True)(_ConexionDelPool(rota=True))

    assert purgas == [1]


def test_devolver_una_conexion_la_marca_como_activa() -> None:
    devueltas: list[Any] = []
    conexion = _ConexionDelPool()

    conn_mod._return_pg_connection(
        conn_mod._PgConnAdapter(conexion, pool=SimpleNamespace(putconn=devueltas.append))
    )

    assert devueltas == [conexion]
    assert conexion.activa_hace_s < 1


def test_una_conexion_recien_abierta_cuenta_como_activa() -> None:
    conexion = _ConexionDelPool()

    conn_mod._make_pg_configure(read_only=False)(conexion)

    assert conexion.activa_hace_s < 1


# ── Settings ─────────────────────────────────────────────────────────────────


def _settings(**kwargs: Any) -> Settings:
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        return Settings(DATABASE_URL="", AUDIT_HMAC_KEY="z" * 32, **kwargs)


@pytest.mark.parametrize(
    ("kwargs", "min_sizes"),
    [
        pytest.param(
            {
                "ENV": "prod",
                "APP_PROFILE": "api",
                "SIGNING_KEY": "k" * 32,
                "API_HMAC_SECRET": "h" * 32,
                "REDIS_URL": "redis://localhost:6379/0",
                "REDIS_PASSWORD": "p" * 32,
            },
            (2, 4),
            id="la-api-de-produccion-las-mantiene-calientes",
        ),
        ({"ENV": "dev", "APP_PROFILE": "api"}, (1, 1)),
        ({"ENV": "prod", "APP_PROFILE": "worker"}, (1, 1)),
        ({"ENV": "prod", "APP_PROFILE": "scraper"}, (1, 1)),
        ({"ENV": "dev", "APP_PROFILE": "scraper"}, (1, 1)),
        pytest.param(
            {"ENV": "dev", "APP_PROFILE": "api", "DB_READ_POOL_MIN_SIZE": 3},
            (1, 3),
            id="el-explicito-gana",
        ),
    ],
)
def test_min_size_por_entorno_y_perfil(kwargs: dict[str, Any], min_sizes: tuple[int, int]) -> None:
    s = _settings(**kwargs)
    assert min_sizes == (s.DB_POOL_MIN_SIZE, s.DB_READ_POOL_MIN_SIZE)


@pytest.mark.parametrize("campo", ["DB_POOL_MIN_SIZE", "DB_READ_POOL_MIN_SIZE"])
def test_min_size_menor_que_uno_se_rechaza(campo: str) -> None:
    with pytest.raises(ValueError, match="MIN_SIZE"):
        _settings(**{campo: 0})


def test_timeout_de_analitica_por_defecto_y_validacion() -> None:
    # Apagado por defecto hasta medir en producción (ver su comentario).
    assert _settings().API_ANALYTICS_STATEMENT_TIMEOUT_MS == 0
    fijado = _settings(API_ANALYTICS_STATEMENT_TIMEOUT_MS=15_000)
    assert fijado.API_ANALYTICS_STATEMENT_TIMEOUT_MS == 15_000
    with pytest.raises(ValueError, match="API_ANALYTICS_STATEMENT_TIMEOUT_MS"):
        _settings(API_ANALYTICS_STATEMENT_TIMEOUT_MS=-1)
