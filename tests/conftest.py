"""Fixtures compartidos para aislar la BD en tests."""

from __future__ import annotations

import functools
import ipaddress
import itertools
import os
import re
import socket
import sys
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType
from typing import TYPE_CHECKING, Any, NoReturn

import pytest
from fastapi.testclient import TestClient

if TYPE_CHECKING:
    from psycopg import Connection

# ── Auto-marking de tests por convención de nombre + uso de fixtures ────────
# Evita anotar manualmente los tests. Reglas, en orden:
#   - módulo test_*property* / palabra `performance` o `load`  → property/load
#   - test_*e2e* / test_visual_regression / test_dashboard_smoke → e2e
#   - ruta con /integration/ o función con `integration_` en el nombre → integration
#     (el nombre del módulo no cuenta: `test_x_integration.py` lo es por fixture)
#   - cierre de fixtures incluye tmp_db/api_db → integration (BD real)
#   - todo lo demás                            → unit (sin I/O externo, ahora
#                                                de verdad: un test que abre
#                                                Postgres nunca queda `unit`)
_E2E_TOKENS = ("_e2e", "visual_regression", "dashboard_smoke", "dashboard_pages")
# `load`/`property` solo se miran en la RUTA del módulo, no en el nombre del
# test: como substring del nombre dan falsos positivos masivos (`test_load_
# dataframe`, `test_upsert_result_properties`, `test_ml_model_pin::test_load_
# rejects_when_pin_mismatch`, ~100 tests que cargan datos o verifican
# propiedades de un objeto, sin relación con load-testing ni Hypothesis).
# Detectado 2026-08-03 auditando el merge con master: esos tests quedaban
# marcados `load`/`property`, ninguno de los dos en el `-m "(unit or
# integration) and not slow"` de `make check` -- fuera del gate sin que nadie
# lo notara. Los módulos que sí son load/property-testing llevan el token en
# su propio nombre de archivo (`test_performance.py`, `test_property_based.py`,
# `test_load_scraper_placsp.py`, …), así que la ruta basta como señal — la
# ruta DENTRO del repo, nunca la absoluta (ver `_ruta_relativa`).
#
# Los de carga casan además como PALABRA de la ruta, no como subcadena: `load`
# vive dentro de «download», y `test_bulk_downloader.py` y
# `test_exports_download_session.py` (30 tests) estuvieron fuera de `make check`
# por eso. Qué módulos reales quedan `load` lo fija, con sus nombres,
# `tests/test_markers_automarking.py`.
_LOAD_TOKENS = frozenset({"performance", "load"})
_SEPARADOR_DE_PALABRAS = re.compile(r"[^a-z0-9]+")
_PROPERTY_TOKENS = ("property", "properties", "property_based")

# Fixtures raíz que abren el schema Postgres aislado (ambas piden
# `_pg_schema` vía `getfixturevalue`, que es dinámico y NO aparece en el
# cierre estático — por eso se detectan las raíces declaradas, no
# `_pg_schema`). `item.fixturenames` sí contiene el cierre transitivo de lo
# DECLARADO, así que esto cubre también lo construido encima de `api_db`
# (`client`, `api_key`, `auth`, …) sin enumerarlo.
_PG_FIXTURES = frozenset({"tmp_db", "api_db"})


def _infer_marker(path: str, name: str) -> str:
    """Infiere el marker de categoría de un test por convención de ruta y nombre.

    ``path`` es la ruta del módulo relativa a la raíz del repo (la que devuelve
    `_ruta_relativa`), nunca la absoluta.
    """
    p = path.lower().replace("\\", "/")
    n = name.lower()
    for token in _E2E_TOKENS:
        if token in p or token in n:
            return "e2e"
    if _LOAD_TOKENS & set(_SEPARADOR_DE_PALABRAS.split(p)):
        return "load"
    for token in _PROPERTY_TOKENS:
        if token in p:
            return "property"
    # integration: explicit /integration/ path segment or test_integration_* name prefix
    if "/integration/" in p or "integration_" in n:
        return "integration"
    return "unit"


def pytest_configure(config):
    # Un solo hilo de BLAS/OpenMP por proceso. Los pools se dimensionan al importar
    # numpy, y con `-n N` cada worker abría uno del tamaño de la máquina: 4 workers
    # x 4 hilos girando en 4 CPUs. Los tests que entrenan (sklearn) pasaban de ~8 s
    # a más de 10 min, y de ahí la varianza de la suite en CI (medido el 2026-11-19:
    # 71 tests de `test_ml_baja_*` en 18 s con un hilo frente a >600 s). Va aquí y no
    # en un fixture porque tiene que ejecutarse antes de la colección;
    # `setdefault` deja a quien quiera otro valor fijarlo desde fuera.
    for var in ("OMP_NUM_THREADS", "OPENBLAS_NUM_THREADS", "MKL_NUM_THREADS"):
        os.environ.setdefault(var, "1")
    # `schema_propio` no es un marker de categoría (no lo toca el auto-marking
    # ni `scripts/check_agent_docs.py`): dice que el test altera el DDL y
    # necesita un schema de usar y tirar aunque la suite corra con
    # `TF_TEST_SCHEMA_STRATEGY=truncate`. Se registra aquí y no en
    # `pyproject.toml` para que viva junto a la estrategia que lo lee.
    config.addinivalue_line(
        "markers",
        "schema_propio: el test altera el DDL (DROP/ALTER/CREATE); recibe un schema "
        "propio también con TF_TEST_SCHEMA_STRATEGY=truncate",
    )
    if ESTRATEGIA_SCHEMA not in ESTRATEGIAS_SCHEMA:
        # Un valor mal escrito caía en silencio a `schema`: quien creía estar
        # midiendo `truncate` medía el camino de siempre.
        raise pytest.UsageError(
            f"TF_TEST_SCHEMA_STRATEGY={ESTRATEGIA_SCHEMA!r} no es válida; "
            f"usa una de {sorted(ESTRATEGIAS_SCHEMA)}"
        )

    import db.connection
    import db.job_locks  # noqa: F401
    import shared.outbound_http  # noqa: F401
    from llm.budget import register_libro_de_gasto
    from scheduler.worker import registrar_colaboradores_extraccion

    registrar_colaboradores_extraccion()
    # Cada gasto abriría un hilo contra la base: lo registra el test que lo prueba.
    register_libro_de_gasto(None)


def _ruta_relativa(item: pytest.Item, raiz: Path) -> str:
    """Ruta del módulo relativa a la raíz del repo, que es lo que se clasifica.

    Con la ruta absoluta entraban en la inferencia los directorios donde vive
    el checkout: un worktree llamado ``app-performance-optimization-…`` marcaba
    ``load`` la suite entera, y ``-m "unit and not slow"`` no seleccionaba
    ningún test y salía con exit 0 — un verde sin suite (detectado el
    2026-09-24). Solo la parte del repo describe al test.

    Si el módulo cae fuera de ``raiz`` (un ``--rootdir`` que apunta a otro
    sitio), se clasifica solo por el nombre del fichero: volver a la ruta
    absoluta reabriría el mismo fallo. ``raiz`` es ``config.rootpath`` y no
    ``Path(__file__).resolve()``: pytest construye la raíz y las rutas de los
    items de la misma forma, sin resolver enlaces, así que un checkout detrás
    de un symlink o una junction sigue quedando dentro.
    """
    try:
        return item.path.relative_to(raiz).as_posix()
    except ValueError:
        return item.path.name


def pytest_collection_modifyitems(config, items):
    for item in items:
        marks_existing = {m.name for m in item.iter_markers()}
        if marks_existing & {"unit", "integration", "e2e", "property", "load"}:
            continue
        marker_name = _infer_marker(_ruta_relativa(item, config.rootpath), item.name)
        if marker_name == "unit" and _PG_FIXTURES & set(getattr(item, "fixturenames", ())):
            marker_name = "integration"
        item.add_marker(getattr(pytest.mark, marker_name))


# ── Guard de red: un test `unit` no sale de la máquina ──────────────────────
_SALIDAS_A_LA_RED = pytest.StashKey[list[str]]()
_NOMBRES_LOCALES = frozenset({"", "localhost", "localhost.localdomain", "ip6-localhost"})


def _ip_literal(host: object) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    """La dirección si ``host`` es un literal de IP; ``None`` si es un nombre."""
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    try:
        # `%eth0` es el ámbito de una IPv6 link-local, no parte de la dirección.
        return ipaddress.ip_address(str(host).split("%", 1)[0])
    except ValueError:
        return None


def _es_nombre_local(host: object) -> bool:
    if host is None:
        return True
    if isinstance(host, bytes):
        host = host.decode("ascii", "replace")
    return str(host).strip().lower().rstrip(".") in _NOMBRES_LOCALES


def _resuelve_sin_red(host: object) -> bool:
    """``getaddrinfo(host)`` no consulta a nadie: nombre local o literal de IP."""
    return _es_nombre_local(host) or _ip_literal(host) is not None


def _conecta_sin_red(sock: socket.socket, address: object) -> bool:
    """``sock.connect(address)`` se queda en la máquina.

    Solo se vigilan los sockets de internet: uno ``AF_UNIX`` no sale por
    definición y su dirección ni siquiera es una tupla.
    """
    if sock.family not in (socket.AF_INET, socket.AF_INET6):
        return True
    host = address[0] if isinstance(address, tuple) and address else address
    ip = _ip_literal(host)
    return ip.is_loopback if ip is not None else _es_nombre_local(host)


@pytest.fixture(autouse=True)
def _sin_red_en_tests_unitarios(request, monkeypatch):
    """Hace **fallar** al test ``unit`` que resuelve o conecta fuera de la máquina.

    ``unit`` significa «sin I/O externo» y nada lo imponía. El 2026-09-27 la
    Release *latest* empezó a publicar ``tech_classifier.pkl`` y un test cuyo
    parche no llegaba a ``settings`` pasó de «sin modelo» a bajar 11,5 MB de
    GitHub: CI en rojo en un PR que no tocaba nada de eso.

    Falla con ``pytest.fail`` y no simulando «sin red» con un ``OSError``:
    ``pytest.fail`` lanza una ``BaseException``, que atraviesa los ``except
    Exception`` del código bajo prueba. ``shared/release_assets.py`` tiene uno,
    y con un stub silencioso aquel test habría seguido en verde con el parche
    roto.

    Quedan abiertos el loopback (el ``socketpair`` del event loop en Windows, un
    servidor de pega) y resolver un literal de IP, que no consulta a ningún DNS.
    Un test que necesite una respuesta DNS la declara parcheando
    ``socket.getaddrinfo``: su parche se instala después de este y lo sustituye.

    Solo ``unit``: los ``integration`` hablan con Postgres, y extenderlo es un
    cambio con su propia medición.

    Devuelve la lista de salidas cortadas (``None`` fuera de ``unit``), que
    `pytest_runtest_call` vuelve a mirar al acabar el test. Solo la vacía quien
    provoca el corte a propósito: `tests/test_guard_de_red.py`.
    """
    if request.node.get_closest_marker("unit") is None:
        yield None
        return

    salidas: list[str] = []
    request.node.stash[_SALIDAS_A_LA_RED] = salidas
    getaddrinfo_real = socket.getaddrinfo
    connect_real = socket.socket.connect
    connect_ex_real = socket.socket.connect_ex

    def _cortar(operacion: str, destino: object) -> NoReturn:
        salidas.append(f"{operacion}({destino!r})")
        pytest.fail(
            f"test `unit` saliendo a la red: {operacion}({destino!r}). Un test unitario "
            "no hace I/O externo: falta un mock, o el parche no llega al objeto que "
            "lee el código. Si necesita una respuesta DNS, parcheá `socket.getaddrinfo`."
        )

    def getaddrinfo(host, *args, **kwargs):
        if not _resuelve_sin_red(host):
            _cortar("getaddrinfo", host)
        return getaddrinfo_real(host, *args, **kwargs)

    def connect(self, address):
        if not _conecta_sin_red(self, address):
            _cortar("connect", address)
        return connect_real(self, address)

    def connect_ex(self, address):
        if not _conecta_sin_red(self, address):
            _cortar("connect_ex", address)
        return connect_ex_real(self, address)

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)
    monkeypatch.setattr(socket.socket, "connect", connect)
    monkeypatch.setattr(socket.socket, "connect_ex", connect_ex)
    yield salidas


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item):
    """Un test que salió a la red no pasa, aunque su código se tragara el corte.

    El ``pytest.fail`` del guard atraviesa un ``except Exception``, pero no un
    ``except BaseException``, ni un hilo suelto, ni un
    ``asyncio.gather(return_exceptions=True)``: ahí el corte se pierde y el
    test acabaría en verde habiendo intentado salir. Si el cuerpo del test
    termina sin error y aun así quedaron salidas anotadas, falla aquí.
    """
    resultado = yield
    salidas = item.stash.get(_SALIDAS_A_LA_RED, None)
    if salidas:
        pytest.fail(
            "test `unit` saliendo a la red (el código bajo prueba se tragó el corte): "
            + ", ".join(salidas),
            pytrace=False,
        )
    return resultado


@pytest.fixture(autouse=True)
def _isolate_database_url(monkeypatch):
    """Evita que un ``DATABASE_URL`` real en ``.env`` contamine tests unitarios.

    pydantic-settings carga ``.env`` al construir ``settings`` sin importar el
    entorno del proceso -- limpiar solo ``os.environ`` (vía ``monkeypatch.delenv``)
    no alcanza porque ``_database_url()`` cae a ``settings.DATABASE_URL`` como
    fallback (ADR-016). Detectado en F3b (2026-07-05) al configurar Supabase:
    varios tests de detección de backend/search_backend empezaron a fallar
    porque ``.env`` ya trae un DATABASE_URL real. Blanquear solo el atributo de
    ``settings`` (no ``os.environ``) preserva el opt-in real de correr el test
    de paridad Postgres exportando la variable en el shell antes de pytest.
    """
    from config import settings

    monkeypatch.setattr(settings, "DATABASE_URL", "", raising=False)


@pytest.fixture(autouse=True)
def _isolate_dotenv_from_fresh_settings(monkeypatch):
    """Evita que el ``.env`` del desarrollador entre en un ``Settings(...)`` nuevo.

    ``_isolate_database_url`` (arriba) blanquea el singleton ya construido, pero
    no cubre a los tests que instancian ``Settings`` ellos mismos con inputs
    controlados: pydantic-settings mezcla ``.env`` en **cada** construcción, así
    que los kwargs explícitos del test conviven con valores reales de la
    máquina.

    Detectado 2026-08-21: ``.env`` define ``GOOGLE_CLIENT_ID`` sin
    ``OAUTH_ALLOWED_DOMAINS``/``_EMAILS``, y eso encendía Google OAuth en dos
    tests de ``test_config_settings.py`` que no hablan de OAuth. Uno fallaba con
    el error del allowlist de OAuth; el otro, peor, esperaba un fallo por
    ``sslmode`` y recibía el de OAuth — un test verde-por-el-motivo-equivocado a
    un paso de distancia.

    Se neutralizan **solo las credenciales de OAuth**, no el dotenv entero:
    desactivarlo por completo (``env_file=None``) rompe otros 16 tests de
    ``test_config_settings.py``, que dan por hecho que ``.env`` aporta los
    secretos obligatorios del perfil ``api``. Ese acoplamiento se queda: el
    ``.env`` es un paso de arranque documentado (README) y desmontarlo es un
    cambio con alcance propio. Lo que sí arregla este fixture es que el
    **contenido** de ese fichero, que varía de una máquina a otra y no está
    versionado, decida el resultado de tests que no hablan de OAuth.

    Poner la variable a cadena vacía en el entorno basta porque en
    pydantic-settings el entorno del proceso **gana** al dotenv. Un test que
    necesite OAuth encendido lo sigue pudiendo declarar explícitamente en los
    kwargs de ``Settings``.
    """
    for credencial in ("GOOGLE_CLIENT_ID", "GOOGLE_CLIENT_SECRET"):
        monkeypatch.setenv(credencial, "")


@pytest.fixture(autouse=True)
def _disable_rate_limiter(monkeypatch):
    """Disable rate limiting in tests to avoid 429s from shared state."""

    class _NoopLimiter:
        def check(self, key, *, max_calls=120, window_seconds=60.0):
            return True

    monkeypatch.setattr("api.middleware.get_rate_limiter", lambda: _NoopLimiter())


@pytest.fixture(autouse=True)
def _clear_service_data_caches():
    """Limpia las cachés en memoria de la capa de servicios entre tests.

    Las señales de scoring cachean su snapshot agregado (TTL + señal de
    ingesta). En tests que mutan la BD y luego leen, una caché caliente
    serviría datos obsoletos; limpiarla antes/después aísla cada test. (Las
    cachés full-table de licitaciones/adjudicaciones se retiraron con la
    migración ADR-023 — la analítica agrega en SQL y no cachea en proceso.)

    El vector de cada consulta también se recuerda, y cada test pone el suyo.
    """
    from mcp_server.tools.frescura import olvidar as olvidar_frescura
    from services.analytics.organos_lista import olvidar_listas
    from services.analytics.scoring_signals import clear_scoring_signals_cache
    from services.investigador.search_engine import codificar_consulta
    from services.licitaciones_fuera_de_plazo import olvidar_fuera_de_plazo
    from services.licitaciones_lista import olvidar_certificaciones
    from services.ml.pricing_scenarios import clear_historico_cache
    from services.ml.vigilancia import olvidar_cifras
    from services.modelos_llm import olvidar

    clear_scoring_signals_cache()
    clear_historico_cache()
    olvidar_cifras()
    codificar_consulta.cache_clear()
    olvidar()
    olvidar_listas()
    olvidar_certificaciones()
    olvidar_fuera_de_plazo()
    olvidar_frescura()
    yield
    clear_scoring_signals_cache()
    clear_historico_cache()
    olvidar_cifras()
    codificar_consulta.cache_clear()
    olvidar()
    olvidar_listas()
    olvidar_certificaciones()
    olvidar_fuera_de_plazo()


@pytest.fixture(autouse=True)
def _senal_de_ingesta_por_proceso(monkeypatch, tmp_path_factory):
    """Da a cada proceso de pytest su propio fichero de señal de ingesta.

    El de ``DATA_DIR`` lo comparten todos los de ``-n auto``: un test que avisa de
    una ingesta invalidaba la caché que otro estaba midiendo en ese momento.
    """
    ruta = tmp_path_factory.getbasetemp() / ".cache_invalidation"
    monkeypatch.setattr("db.cache_signal._signal_path", lambda: ruta)


@pytest.fixture(autouse=True)
def _vacia_buffer_ops_events():
    """Empieza cada test con el buffer de ``ops_events`` vacío.

    Los caminos de error que un test ejercita dejan eventos en el buffer en
    memoria (``observability.errores.ContadorDeErrores``), y el siguiente
    ``connect()`` con commit los vuelca a la base del test que toque: un test de
    healthcheck que espera ``ops_events_6h == {}`` vería los de otro.
    """
    import observability.errores as errores
    import observability.ops_events as ops_events

    with ops_events._lock:
        ops_events._buffer.clear()
    errores._reiniciar_para_tests()


@pytest.fixture(autouse=True)
def _sin_sujeto_de_presupuesto_llm_heredado():
    """Empieza cada test sin usuario ni organización ligados al presupuesto LLM.

    ``bind_budget_subject`` y ``bind_budget_org`` no devuelven token de reset:
    producción las llama en un contexto ya copiado, que muere con su hilo. Un
    test que las alcanza desde el hilo principal deja la organización puesta en
    el worker, y el siguiente ``BudgetGuard.record(coste, usuario)`` sin
    organización se la atribuye a ella.
    """
    from llm.budget import bind_budget_org, bind_budget_subject

    bind_budget_subject(None)
    bind_budget_org(None)


# ── Backend de la suite: Postgres (único motor, ADR-021) ────────────────────
#
# ``TEST_DATABASE_URL`` es **obligatoria**: las fixtures ``tmp_db`` y ``api_db``
# crean un schema aislado por test sobre esa instancia. Levantá el Postgres de
# dev con ``docker compose up -d postgres``.
#
# Históricamente la suite corría sobre ficheros SQLite temporales mientras
# producción era Postgres (ADR-016), y toda diferencia de dialecto quedaba sin
# cubrir — el bug de ``round()`` documentado en db/sql_fragments.py llegó
# al frontend por esa vía. ADR-018 construyó esta infraestructura; ADR-021
# retiró el otro camino.

_PG_SCHEMA_SEQ = itertools.count()


def _pg_test_url() -> str:
    """URL del Postgres de tests: entorno primero, ``.env`` como fallback.

    El fallback existe para las sesiones remotas de agentes, donde el hook
    ``SessionStart`` (``.claude/hooks/session_start_pg.py``) provisiona el
    cluster y deja la URL en ``.env``: un hook no puede exportar variables al
    shell del agente, así que sin este fallback habría que recordar el
    ``export`` en cada invocación y la suite seguiría abortando por olvido.
    El entorno mantiene la precedencia — CI la inyecta por ``env:`` y no debe
    verse afectado por un ``.env`` que ni siquiera está versionado.
    """
    from_env = os.environ.get("TEST_DATABASE_URL", "")
    if from_env:
        return from_env
    env_file = Path(__file__).resolve().parents[1] / ".env"
    if not env_file.is_file():
        return ""
    for raw in env_file.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if line.startswith("TEST_DATABASE_URL="):
            return line.split("=", 1)[1].strip().strip("\"'")
    return ""


@pytest.fixture(scope="session")
def _pg_schema_ddl(tmp_path_factory):
    """DDL completo del schema, materializado una vez por sesión.

    Aplicar ``alembic upgrade head`` por test (≈50 tablas + índices) sería
    inviable en tiempo. Se aplica una vez sobre ``public`` y se vuelca su DDL
    con ``pg_dump --schema-only``; cada test lo reproyecta sobre su propio
    schema, que es un par de órdenes de magnitud más barato.

    Bajo pytest-xdist (opt-in: ``make test-parallel``) cada worker es un
    proceso con su propia fixture de sesión — sin coordinación, N workers
    materializarían el DDL N veces (el advisory lock de
    ``_materialize_schema_ddl`` solo los pone en fila). Un lock de fichero en
    el tmp compartido del run lo evita: el primer worker materializa y deja el
    DDL cacheado; el resto lo lee. (Los nombres de schema por test ya llevan el
    pid, así que no colisionan entre workers.)

    Returns:
        Tupla ``(url_base, ddl)``.
    """
    url = _pg_test_url()
    if not url:
        raise pytest.UsageError(
            "TEST_DATABASE_URL no configurada (ni en el entorno ni en .env). "
            "Postgres es el único motor soportado (ADR-021): levantá el de dev "
            "con `docker compose up -d postgres` y exportá "
            "TEST_DATABASE_URL=postgresql://tenderflow:tenderflow@localhost:5432/tenderflow"  # pragma: allowlist secret -- contenedor local de dev
            ". En una sesión remota de agente lo provisiona el hook "
            "`.claude/hooks/session_start_pg.py`; si no corrió, ejecutalo a mano."
        )

    if os.environ.get("PYTEST_XDIST_WORKER") is None:
        return url, _materialize_schema_ddl(url)

    import fcntl

    shared_dir = tmp_path_factory.getbasetemp().parent
    cache = shared_dir / "tf_pg_schema_ddl.sql"
    with open(shared_dir / "tf_pg_schema_ddl.lock", "w") as lock_f:
        fcntl.flock(lock_f, fcntl.LOCK_EX)
        try:
            if cache.exists():
                return url, cache.read_text(encoding="utf-8")
            ddl = _materialize_schema_ddl(url)
            cache.write_text(ddl, encoding="utf-8")
            return url, ddl
        finally:
            fcntl.flock(lock_f, fcntl.LOCK_UN)


def _materialize_schema_ddl(url: str) -> str:
    """alembic → pg_dump → DDL reproyectable.

    Se migra en una base hermana ``<base>_ddl`` con ``public`` recién creado,
    no en la de los tests: una migración que busca un objeto por nombre en el
    catálogo (v171: ``pg_constraint`` por ``conname``) veía el de un schema de
    test vivo de otra sesión, o huérfano de una pasada interrumpida, se saltaba
    el ``ADD CONSTRAINT`` y fallaba en el ``VALIDATE``. La base hermana no se
    borra (``DROP DATABASE`` espera un checkpoint de todo el cluster) y un
    advisory lock serializa a las sesiones que comparten base. Crearla la
    primera vez exige que el rol de ``TEST_DATABASE_URL`` tenga ``CREATEDB``
    (el de CI y el del hook de sesión remota son superusuarios).
    """
    import subprocess
    from urllib.parse import urlsplit, urlunsplit

    import psycopg
    from psycopg import sql

    partes = urlsplit(url)
    base_ddl = f"{partes.path.lstrip('/')}_ddl"
    url_ddl = urlunsplit(partes._replace(path=f"/{base_ddl}"))

    with psycopg.connect(url, autocommit=True) as conn:
        # Se suelta al cerrar la conexión, al final de la materialización.
        conn.execute("SELECT pg_advisory_lock(hashtext('tf_pg_schema_ddl'))")
        if not conn.execute("SELECT 1 FROM pg_database WHERE datname = %s", (base_ddl,)).fetchone():
            conn.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(base_ddl)))
        with psycopg.connect(url_ddl, autocommit=True) as ddl_conn:
            ddl_conn.execute("DROP SCHEMA IF EXISTS public CASCADE")
            ddl_conn.execute("CREATE SCHEMA public")

        env = {**os.environ, "DATABASE_URL": url_ddl, "ENV": "dev", "APP_PROFILE": "scraper"}
        subprocess.run(
            [sys.executable, "-m", "alembic", "upgrade", "head"],
            check=True,
            env=env,
            capture_output=True,
        )
        dump = _volcar_public(url_ddl)
        if conn.info.server_version < 170000:
            # Para quien siga en local con una mayor anterior a la de producción y CI:
            # su bloque EXCEPTION abre una subtransacción, y hasta Postgres 17 eso
            # falla dentro de un plan paralelo. El planner elige uno solo si la tabla
            # ha engordado con los tests anteriores: fallaba al azar.
            dump += "\nALTER FUNCTION nucleo_iso_a_timestamptz(text) PARALLEL UNSAFE;"

        # El dump descarta los CREATE EXTENSION: las que crean las migraciones
        # (pg_trgm, vector, unaccent) tienen que existir también en la base de
        # los tests, donde se aplica el DDL. En CI la base nace sin ninguna.
        with psycopg.connect(url_ddl) as ddl_conn:
            extensiones = [
                r[0]
                for r in ddl_conn.execute(
                    "SELECT extname FROM pg_extension WHERE extname <> 'plpgsql'"
                ).fetchall()
            ]
        for ext in extensiones:
            conn.execute(sql.SQL("CREATE EXTENSION IF NOT EXISTS {}").format(sql.Identifier(ext)))

        # La base de los tests no se migra, pero una migrada a mano (o por una
        # versión anterior de esta fixture) conserva tablas en `public`. El
        # search_path de cada test es `<schema_del_test>, public`: si `public`
        # las tuviera, actuaría de red de seguridad silenciosa —un test que
        # borre o altere una tabla en su schema seguiría viendo la de `public`
        # y pasaría sin ejercitar nada—. `public` solo aporta los objetos de
        # extensión (tipos de pgvector, operadores de pg_trgm).
        tablas = [
            r[0]
            for r in conn.execute(
                "SELECT tablename FROM pg_tables WHERE schemaname = 'public'"
            ).fetchall()
        ]
        for t in tablas:
            conn.execute(f'DROP TABLE IF EXISTS public."{t}" CASCADE')

    return dump


def _volcar_public(url: str) -> str:
    """DDL y semillas de ``public`` de ``url``, reproyectables a cualquier schema."""
    import subprocess

    dump = subprocess.run(
        ["pg_dump", "--schema-only", "--no-owner", "--no-privileges", "--schema=public", url],
        check=True,
        capture_output=True,
        text=True,
    ).stdout

    # Datos semilla que insertan las propias migraciones (p. ej. las tres filas
    # de `api_key_tiers` en v28). Con `--schema-only` se perdían: cada test
    # veía la tabla vacía y cualquier aserción sobre ellos fallaba, o peor,
    # pasaba vacunada. Recién migrada, la BD no contiene más datos que esos
    # seeds, así que volcarlos enteros es seguro. `--inserts` evita el COPY,
    # que psycopg no ejecuta desde `conn.execute`.
    dump += subprocess.run(
        [
            "pg_dump",
            "--data-only",
            "--inserts",
            "--no-owner",
            "--no-privileges",
            "--schema=public",
            url,
        ],
        check=True,
        capture_output=True,
        text=True,
    ).stdout

    # pg_dump cualifica todo como `public.`; se reproyecta al schema del test.
    # Se descartan: sentencias de extensión (son globales a la base), las de
    # search_path (lo fija la propia conexión) y los meta-comandos de psql
    # (`\restrict` / `\unrestrict`, que pg_dump >= 16.10 emite y psycopg no
    # entiende porque no son SQL). `check_function_bodies = false` se conserva:
    # pg_dump crea las funciones antes que las tablas, y sin él el cuerpo de una
    # función `LANGUAGE sql` que cita una tabla (v181) falla al validarse.
    lines = [
        ln
        for ln in dump.splitlines()
        if ln.startswith("SET check_function_bodies")
        or not ln.startswith(
            (
                "SET ",
                "SELECT pg_catalog.set_config",
                "CREATE EXTENSION",
                "COMMENT ON EXTENSION",
                "CREATE SCHEMA",
                "COMMENT ON SCHEMA",
                "\\",
            )
        )
    ]
    # Se **elimina** la cualificación `public.` en vez de reescribirla al
    # schema del test: así los objetos propios (tablas, índices) se crean sin
    # cualificar —y caen en el primer schema del search_path, el del test—
    # mientras que los que aporta una extensión y viven en `public`
    # (`vector` de pgvector, `gin_trgm_ops` de pg_trgm) siguen resolviéndose
    # por el search_path sin necesidad de enumerarlos uno a uno.
    return "\n".join(lines).replace("public.", "")


#: Estrategia de aislamiento de la BD entre tests (C3.4).
#:
#: - ``truncate`` (por defecto desde 2026-11-19): un solo schema por sesión (por
#:   worker bajo xdist) vaciado entre tests (``DELETE`` sin triggers;
#:   ``TRUNCATE`` si el rol no puede, ver `_limpia_schema`). El nombre se queda
#:   por compatibilidad.
#: - ``schema``: un schema Postgres nuevo por test, lo que se hacía hasta
#:   2026-11; su coste es el DDL completo —más de cien tablas con sus índices—
#:   en cada test de integración. Queda como vuelta atrás por variable.
#:
#: Medido el 2026-11-18 (4 CPU, `-n auto`, `(unit or integration) and not
#: slow`): 1.618 s con ``schema`` y 508 s con ``truncate``. Desde el 2026-11-20
#: la suite pasa también en orden barajado con las dos estrategias; ver
#: `docs/runbooks/suite-schema-por-sesion.md`.
#:
#: Para volver al camino lento:
#:
#:     TF_TEST_SCHEMA_STRATEGY=schema make test-integration
#:
#: Lo que la estrategia ``truncate`` garantiza además del vaciado (2026-09-19,
#: los huecos que había que cerrar antes de poder plantear el cambio de
#: default; ver ``docs/runbooks/suite-schema-por-sesion.md``):
#:
#: - **Secuencias como recién migradas**, no a 1: ``RESTART IDENTITY`` las ponía
#:   a 1 y las semillas vuelven con sus ids explícitos, así que el primer
#:   ``INSERT`` de un test en una tabla sembrada chocaba con la clave de la
#:   semilla. Se fotografían tras el DDL y se restauran con ``setval``, también
#:   las que no son de ninguna tabla (``RESTART IDENTITY`` ni las tocaba).
#: - **Semillas sin columnas generadas** y con ``OVERRIDING SYSTEM VALUE``: un
#:   ``INSERT … VALUES`` de ``SELECT *`` falla contra una columna ``GENERATED``.
#: - **Deriva de DDL por huella de catálogo**, no sólo por lista de tablas:
#:   columnas, restricciones, índices, triggers, funciones y vistas. Un test que
#:   suelta un CHECK o cambia un tipo dejaba la lista de tablas igual.
#: - **El schema envenenado se reconstruye** antes de fallar: el error señala al
#:   test culpable y los siguientes reciben un schema limpio, en vez de heredar
#:   la deriva y fallar lejos de su causa.
#: - ``@pytest.mark.schema_propio``: el test que altera el DDL a propósito recibe
#:   un schema de usar y tirar aunque la sesión use ``truncate``.
ESTRATEGIA_SCHEMA = os.environ.get("TF_TEST_SCHEMA_STRATEGY", "truncate").strip().lower()
ESTRATEGIAS_SCHEMA = frozenset({"schema", "truncate"})

#: Tablas que las migraciones siembran y que un `TRUNCATE` se llevaría por
#: delante. Se recargan tras cada truncado desde el snapshot de la sesión.
#:
#: No se enumeran a mano: se descubre por catálogo qué tablas tienen filas justo
#: después de aplicar el DDL, que es la definición exacta de "dato de semilla".


def _tablas_del_schema(conn, schema: str) -> list[str]:
    return [
        r[0]
        for r in conn.execute(
            "SELECT tablename FROM pg_tables WHERE schemaname = %s ORDER BY tablename",
            [schema],
        ).fetchall()
    ]


def _vistas_materializadas(conn, schema: str) -> list[str]:
    return [
        r[0]
        for r in conn.execute(
            "SELECT c.relname FROM pg_class c "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE c.relkind = 'm' AND n.nspname = %s",
            [schema],
        ).fetchall()
    ]


def _columnas_insertables(conn, schema: str, tabla: str) -> list[str]:
    """Columnas de ``tabla`` que admiten un valor explícito en un ``INSERT``.

    Fuera las generadas (``attgenerated``): ``fecha_pub_date`` de v68 es
    ``GENERATED ALWAYS … STORED`` y Postgres rechaza cualquier valor que no sea
    ``DEFAULT``. Las de identidad sí entran (con ``OVERRIDING SYSTEM VALUE``).
    """
    return [
        r[0]
        for r in conn.execute(
            "SELECT a.attname FROM pg_attribute a "
            "JOIN pg_class c ON c.oid = a.attrelid "
            "JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = %s AND c.relname = %s AND a.attnum > 0 "
            "AND NOT a.attisdropped AND a.attgenerated = '' "
            "ORDER BY a.attnum",
            [schema, tabla],
        ).fetchall()
    ]


def _snapshot_semillas(
    conn, schema: str, tablas: list[str]
) -> dict[str, tuple[list[str], list[tuple]]]:
    """Filas presentes justo tras aplicar el DDL: las que sembró una migración.

    `api_key_tiers` (v28) es el caso conocido, pero enumerarlo a mano obligaría
    a volver aquí cada vez que una migración siembre algo nuevo — y el fallo
    sería silencioso: la tabla vacía y el test pasando vacunado.

    Devuelve ``{tabla: (columnas, filas)}``: las columnas se nombran porque un
    ``SELECT *`` arrastraría las generadas, que luego no se pueden reinsertar.
    """
    semillas: dict[str, tuple[list[str], list[tuple]]] = {}
    for tabla in tablas:
        columnas = _columnas_insertables(conn, schema, tabla)
        if not columnas:
            continue
        lista = ", ".join(f'"{c}"' for c in columnas)
        # `schema`, `tabla` y las columnas salen del catálogo, no de una entrada
        # externa; psycopg no parametriza identificadores. De ahí el S608.
        filas = conn.execute(f'SELECT {lista} FROM "{schema}"."{tabla}"').fetchall()  # noqa: S608
        if filas:
            semillas[tabla] = (columnas, filas)
    return semillas


def _restaura_semillas(
    conn, schema: str, semillas: dict[str, tuple[list[str], list[tuple]]]
) -> None:
    for tabla, (columnas, filas) in semillas.items():
        if not filas:
            continue
        lista = ", ".join(f'"{c}"' for c in columnas)
        marcadores = ", ".join(["%s"] * len(columnas))
        for fila in filas:
            # Identificadores del catálogo; los VALORES sí van parametrizados,
            # que es donde podría entrar algo externo. De ahí el S608 silenciado.
            # `OVERRIDING SYSTEM VALUE`: sin él, una columna `GENERATED ALWAYS
            # AS IDENTITY` rechaza el id de la semilla; en tablas sin identidad
            # no hace nada.
            conn.execute(
                f'INSERT INTO "{schema}"."{tabla}" ({lista}) '  # noqa: S608
                f"OVERRIDING SYSTEM VALUE VALUES ({marcadores}) ON CONFLICT DO NOTHING",
                list(fila),
            )


def _snapshot_secuencias(conn, schema: str) -> dict[str, tuple[int, bool]]:
    """``{secuencia: (last_value, is_called)}`` justo tras aplicar el DDL.

    Es el estado que un schema recién creado tendría, y el que hay que
    devolver tras el ``TRUNCATE``: una semilla insertada por la migración ya
    consumió valores (``api_key_tiers`` tiene tres filas → su secuencia va por
    3). Reiniciarla a 1, que es lo que hace ``RESTART IDENTITY``, deja el primer
    ``INSERT`` del test chocando con la clave de la semilla.
    """
    secuencias: dict[str, tuple[int, bool]] = {}
    for (nombre,) in conn.execute(
        "SELECT c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE c.relkind = 'S' AND n.nspname = %s ORDER BY c.relname",
        [schema],
    ).fetchall():
        fila = conn.execute(
            f'SELECT last_value, is_called FROM "{schema}"."{nombre}"'  # noqa: S608
        ).fetchone()
        secuencias[nombre] = (int(fila[0]), bool(fila[1]))
    return secuencias


def _restaura_secuencias(conn, schema: str, secuencias: dict[str, tuple[int, bool]]) -> None:
    """Todas en una sola sentencia: de una en una eran ~86 idas y vueltas y ~28 ms
    por test, dos tercios de la limpieza (medido el 2026-11-19)."""
    if not secuencias:
        return
    conn.execute(
        "SELECT " + ", ".join(["setval(%s, %s, %s)"] * len(secuencias)),
        [
            dato
            for nombre, (valor, llamada) in secuencias.items()
            for dato in (f'"{schema}"."{nombre}"', valor, llamada)
        ],
    )


def _tablas_con_indice_aproximado(conn, schema: str) -> set[str]:
    """Tablas con un índice de vecinos aproximados de pgvector (HNSW o IVFFlat).

    Un ``DELETE`` deja sus filas muertas en el grafo del índice hasta el
    siguiente VACUUM, y la búsqueda solo mira los ``hnsw.ef_search`` vecinos
    más cercanos: como los tests reinsertan los mismos vectores, las copias
    muertas a distancia cero llenaban esos candidatos y una búsqueda filtrada
    devolvía vacío (reproducido el 2026-11-19 repitiendo los ficheros de
    vectores en un mismo worker). Estas tablas se vacían con ``TRUNCATE``.
    """
    return {
        r[0]
        for r in conn.execute(
            "SELECT DISTINCT t.relname FROM pg_index i "
            "JOIN pg_class t ON t.oid = i.indrelid "
            "JOIN pg_class ix ON ix.oid = i.indexrelid "
            "JOIN pg_am am ON am.oid = ix.relam "
            "JOIN pg_namespace n ON n.oid = t.relnamespace "
            "WHERE n.nspname = %s AND am.amname IN ('hnsw', 'ivfflat')",
            [schema],
        ).fetchall()
    }


def _relaciones_con_filas(conn, schema: str, relaciones: list[str]) -> set[str]:
    """Las tablas o vistas materializadas de ``relaciones`` que tienen alguna fila.

    Una sola consulta (~1 ms con un centenar de relaciones): tras un test típico
    solo un puñado tiene filas, y vaciar o refrescar una relación vacía no cambia
    nada.
    """
    if not relaciones:
        return set()
    sondeo = " UNION ALL ".join(
        # Identificadores del catálogo, no entrada externa.
        f'SELECT {i} WHERE EXISTS (SELECT 1 FROM "{schema}"."{r}")'  # noqa: S608
        for i, r in enumerate(relaciones)
    )
    return {relaciones[i] for (i,) in conn.execute(sondeo).fetchall()}


#: Qué entra en la huella del DDL. Cada consulta devuelve filas ordenadas de un
#: aspecto del catálogo del schema; la huella es la tupla de todas. Basta con
#: que un test suelte un CHECK (`test_analytics_quality`), cambie un tipo
#: (`test_db_upsert`) o tire una tabla (`test_ops_events`) para que cambie.
_CONSULTAS_HUELLA: tuple[str, ...] = (
    # Columnas: nombre, tipo, nulabilidad y default.
    "SELECT table_name, column_name, data_type, is_nullable, column_default "
    "FROM information_schema.columns WHERE table_schema = %s ORDER BY 1, 2",
    # Restricciones con su definición (CHECK, FK, UNIQUE, PK).
    "SELECT cl.relname, c.conname, pg_get_constraintdef(c.oid) "
    "FROM pg_constraint c JOIN pg_namespace n ON n.oid = c.connamespace "
    "LEFT JOIN pg_class cl ON cl.oid = c.conrelid "
    "WHERE n.nspname = %s ORDER BY 1, 2",
    "SELECT tablename, indexname, indexdef FROM pg_indexes WHERE schemaname = %s ORDER BY 1, 2",
    "SELECT event_object_table, trigger_name, action_statement "
    "FROM information_schema.triggers WHERE trigger_schema = %s ORDER BY 1, 2, 3",
    "SELECT p.proname, pg_get_function_identity_arguments(p.oid), md5(p.prosrc) "
    "FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
    "WHERE n.nspname = %s ORDER BY 1, 2",
    # Vistas y vistas materializadas (su existencia; la definición la fija
    # la columna de `information_schema.columns` de arriba).
    "SELECT c.relname, c.relkind FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
    "WHERE n.nspname = %s AND c.relkind IN ('v', 'm') ORDER BY 1",
    # RLS y permisos: los tests de RLS crean políticas y grants sobre el schema
    # del test y los retiran al salir; si uno no los retira, el siguiente
    # heredaría un schema con otras reglas de acceso.
    "SELECT tablename, policyname, cmd, roles::text, qual, with_check "
    "FROM pg_policies WHERE schemaname = %s ORDER BY 1, 2",
    # `COALESCE` con `acldefault`: un `REVOKE … FROM rol` sobre una tabla con
    # permisos por defecto materializa el ACL del dueño (NULL → explícito), y
    # retirar luego el rol no lo devuelve a NULL. Son los mismos permisos.
    "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity, "
    "COALESCE(c.relacl, acldefault((CASE c.relkind WHEN 'S' THEN 's' ELSE 'r' END)::\"char\", "
    "c.relowner))::text "
    "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
    "WHERE n.nspname = %s ORDER BY 1",
)


def _huella_ddl(conn, schema: str) -> tuple:
    """Huella del DDL del schema: si cambia, un test lo alteró.

    Fija antes el ``search_path``: ``pg_get_constraintdef``, ``indexdef`` y los
    ``nextval(...)`` de los defaults cualifican un nombre sólo si no es visible
    desde el ``search_path``, así que dos conexiones con distinto camino darían
    dos huellas del mismo DDL — y una deriva que no existe.
    """
    conn.execute(f'SET search_path TO "{schema}", public')
    return tuple(
        tuple(conn.execute(consulta, [schema]).fetchall()) for consulta in _CONSULTAS_HUELLA
    )


#: Event triggers que anotan qué schemas tocó el DDL, para calcular la huella
#: (~25 ms por test en frío, ~70 ms con 4 workers: el 19 % de la suite no
#: unitaria, medido el 2026-11-19) solo cuando pudo cambiar. La huella sigue
#: siendo la que decide; esto solo dice cuándo merece la pena mirarla.
#:
#: Comprobado en un laboratorio de Postgres 16 (2026-11-19), sentencia a
#: sentencia frente a la huella real, con y sin el ``search_path`` del test:
#:
#: - Cada evento se anota con el schema de su objeto. Triggers, políticas y
#:   reglas llegan con ``schema_name`` NULL y se atribuyen por la dirección del
#:   objeto (`pg_identify_object_as_address`).
#: - ``GRANT``, ``REVOKE``, ``ALTER DEFAULT PRIVILEGES`` y ``DROP OWNED`` no
#:   traen objeto: se anotan como comodín (``schema_name`` NULL) y cuentan para
#:   todos los schemas (`_hubo_ddl`). ``DROP OWNED`` siempre: cuando solo saca a
#:   un rol de una política con varios no deja ningún comando.
#: - ``ENABLE ALWAYS``: disparan también con ``session_replication_role = replica``.
#: - No anotan ``REFRESH MATERIALIZED VIEW`` (no cambia el DDL), ni ``pg_temp``,
#:   ``pg_toast`` o el propio ``tf_ddl``; ``TRUNCATE`` y ``setval`` no disparan.
#: - ``tf.ddl_silencio = on`` los calla en las conexiones que crean o borran un
#:   schema entero (la huella se recalcula entonces de todas formas).
#: - ``SECURITY DEFINER``: un rol sin permisos sobre ``tf_ddl`` puede hacer DDL.
#: - No ven ``REASSIGN OWNED`` ni el schema de origen de un ``ALTER … SET
#:   SCHEMA`` (ningún test los usa), ni el DDL de objetos globales, que la huella
#:   tampoco mira. Por eso la huella se calcula igualmente cada
#:   `_HUELLA_CADA_N_TESTS`: una deriva que se escape no dura más que eso.
_HUELLA_CADA_N_TESTS = 50

_SQL_VIGILANCIA_DDL = """
CREATE SCHEMA IF NOT EXISTS tf_ddl;
CREATE TABLE IF NOT EXISTS tf_ddl.eventos (
    id bigserial PRIMARY KEY,
    schema_name text,
    momento timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX IF NOT EXISTS eventos_schema ON tf_ddl.eventos (schema_name, id);
DELETE FROM tf_ddl.eventos WHERE momento < now() - interval '1 day';

-- ddl_command_end. Triggers, políticas y reglas llegan con schema_name NULL: su
-- schema es el de su tabla (pg_identify_object_as_address). '' = objeto sin schema
-- que la huella no mira; pg_temp/pg_toast fuera; REFRESH no cambia el DDL.
CREATE OR REPLACE FUNCTION tf_ddl.anotar() RETURNS event_trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    IF current_setting('tf.ddl_silencio', true) = 'on' THEN RETURN; END IF;
    INSERT INTO tf_ddl.eventos (schema_name)
    SELECT DISTINCT s FROM (
        SELECT CASE
                   WHEN c.classid IS NULL THEN NULL
                   WHEN c.object_type IN ('trigger', 'policy', 'rule', 'schema') THEN
                       (pg_identify_object_as_address(c.classid, c.objid, c.objsubid)).object_names[1]
                   ELSE coalesce(c.schema_name, '')
               END AS s
        FROM pg_event_trigger_ddl_commands() c
        WHERE c.command_tag <> 'REFRESH MATERIALIZED VIEW'
        -- DROP OWNED que solo saca al rol de una política con varios roles no deja comando.
        UNION ALL SELECT NULL WHERE TG_TAG = 'DROP OWNED'
    ) x
    WHERE s IS NULL OR (s <> '' AND s !~ '^pg_' AND s NOT IN ('information_schema', 'tf_ddl'));
END $$;

-- sql_drop: aquí triggers y políticas sí traen schema_name; las reglas no.
CREATE OR REPLACE FUNCTION tf_ddl.anotar_borrado() RETURNS event_trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog AS $$
BEGIN
    IF current_setting('tf.ddl_silencio', true) = 'on' THEN RETURN; END IF;
    INSERT INTO tf_ddl.eventos (schema_name)
    SELECT DISTINCT s FROM (
        SELECT coalesce(o.schema_name,
                        CASE WHEN o.object_type IN ('schema', 'rule') THEN o.address_names[1] END,
                        '') AS s
        FROM pg_event_trigger_dropped_objects() o
    ) x
    WHERE s <> '' AND s !~ '^pg_' AND s NOT IN ('information_schema', 'tf_ddl');
END $$;

DO $$ BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_event_trigger WHERE evtname = 'tf_ddl_fin') THEN
        CREATE EVENT TRIGGER tf_ddl_fin ON ddl_command_end EXECUTE FUNCTION tf_ddl.anotar();
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_event_trigger WHERE evtname = 'tf_ddl_borrado') THEN
        CREATE EVENT TRIGGER tf_ddl_borrado ON sql_drop EXECUTE FUNCTION tf_ddl.anotar_borrado();
    END IF;
END $$;
-- ALWAYS: con session_replication_role = replica los ENABLE (origin) no disparan.
ALTER EVENT TRIGGER tf_ddl_fin ENABLE ALWAYS;
ALTER EVENT TRIGGER tf_ddl_borrado ENABLE ALWAYS;
"""


def _instala_vigilancia_ddl(conn) -> bool:
    """Instala (idempotente) la vigilancia de DDL. ``False`` si el rol no puede.

    Crear un event trigger exige superusuario; el Postgres de CI y el del hook
    de sesión remota lo son. Sin él, la huella se calcula tras cada test.
    """
    if not conn.execute("SELECT rolsuper FROM pg_roles WHERE rolname = current_user").fetchone()[0]:
        return False
    with conn.transaction():
        conn.execute("SELECT pg_advisory_xact_lock(hashtext('tf_ddl_vigilancia'))")
        conn.execute(_SQL_VIGILANCIA_DDL)
    return True


def _hubo_ddl(conn, estado: _SchemaSesion) -> str | None:
    """Motivo para mirar la huella del schema compartido, o ``None`` si no hace falta.

    ``"propio"`` si hay eventos de su schema (se consumen); ``"sin schema"`` si
    hay eventos sin schema desde la última vez (cuentan para todos, también los
    de otros workers; ver `_SQL_VIGILANCIA_DDL`); ``"periodica"`` si lleva
    `_HUELLA_CADA_N_TESTS` tests sin mirarla; y ``"sin vigilancia"`` si no hay
    event triggers, que es mirarla siempre. Solo con ``"propio"`` y ``"sin
    vigilancia"`` se sabe que una deriva es del test que acaba.
    """
    if not estado.vigilancia_ddl:
        return "sin vigilancia"
    propios, anonimo = conn.execute(
        "WITH propios AS ("
        " DELETE FROM tf_ddl.eventos WHERE schema_name = %s RETURNING 1) "
        "SELECT (SELECT count(*) FROM propios), "
        "(SELECT max(id) FROM tf_ddl.eventos WHERE schema_name IS NULL AND id > %s)",
        [estado.schema, estado.ultimo_anonimo],
    ).fetchone()
    if anonimo is not None:
        estado.ultimo_anonimo = anonimo
    estado.tests_sin_huella += 1
    if propios > 0 or anonimo is not None:
        estado.tests_sin_huella = 0
        return "propio" if propios > 0 else "sin schema"
    if estado.tests_sin_huella >= _HUELLA_CADA_N_TESTS:
        estado.tests_sin_huella = 0
        return "periodica"
    return None


def _puede_saltarse_triggers(conn) -> bool:
    """¿Puede esta conexión fijar ``session_replication_role = replica``?

    Hace falta superusuario (o ``GRANT SET ON PARAMETER``). El Postgres de CI
    (`POSTGRES_USER` de la imagen) y el de dev lo son; un rol sin ese permiso
    vacía con ``TRUNCATE``, más lento pero igual de limpio.
    """
    import psycopg

    try:
        with conn.transaction():
            conn.execute("SET LOCAL session_replication_role = replica")
    except psycopg.errors.InsufficientPrivilege:
        return False
    return True


def _limpia_schema(conn, estado: _SchemaSesion) -> None:
    """Deja el schema como recién migrado, sin volver a crearlo.

    Vacía con ``DELETE`` y no con ``TRUNCATE``: con un centenar de tablas casi
    vacías, ``TRUNCATE`` crea ficheros nuevos para cada tabla e índice y cuesta
    lo mismo que crear el schema entero (≈1 s por test medido el 2026-11-06),
    mientras que los ``DELETE`` cuestan ≈0,1 s (medido con todos en una
    transacción, con el cluster cargado por otras suites). Con
    ``session_replication_role = replica`` no saltan las FKs ni los triggers,
    así que el orden de las tablas da igual. Cada ``DELETE`` es su propia
    transacción (autocommit) enviada en un pipeline: una ida y vuelta, y sin
    retener a la vez los locks de cien tablas y sus índices, que en un cluster
    compartido agotaban ``max_locks_per_transaction``. Sin ese permiso,
    ``TRUNCATE … CASCADE``. Después, semillas y secuencias vuelven a su estado
    de recién migrado (`_snapshot_secuencias` explica por qué no basta
    reiniciarlas a 1).

    Solo se vacían las tablas que tienen filas y solo se refrescan las vistas
    materializadas que las tienen (`_relaciones_con_filas`): el resultado es el
    mismo —una tabla vacía no cambia con un ``DELETE`` y una vista vacía sobre
    tablas vacías es lo que daría refrescarla—. Con las secuencias en una sola
    sentencia, la limpieza pasó de ~41 a ~12 ms por test en un banco con el
    DDL real (2026-11-19). Las secuencias se restauran siempre: un test puede
    consumir un ``nextval`` sin dejar ninguna fila.
    """
    schema = estado.schema
    llenas = _relaciones_con_filas(conn, schema, estado.tablas + estado.vistas)
    tablas = [t for t in estado.tablas if t in llenas]
    if tablas:
        if estado.vaciar_con_delete:
            conn.execute("SET session_replication_role = replica")
            with conn.pipeline():
                for tabla in tablas:
                    if tabla not in estado.tablas_ann:
                        # Identificadores del catálogo, no entrada externa.
                        conn.execute(f'DELETE FROM "{schema}"."{tabla}"')  # noqa: S608
            conn.execute("RESET session_replication_role")
            # Ver `_tablas_con_indice_aproximado`: el DELETE ensuciaría su índice.
            truncar = [t for t in tablas if t in estado.tablas_ann]
            if truncar:
                lista = ", ".join(f'"{schema}"."{t}"' for t in truncar)
                conn.execute(f"TRUNCATE {lista} CASCADE")
        else:
            lista = ", ".join(f'"{schema}"."{t}"' for t in tablas)
            conn.execute(f"TRUNCATE {lista} RESTART IDENTITY CASCADE")
    _restaura_semillas(conn, schema, estado.semillas)
    _restaura_secuencias(conn, schema, estado.secuencias)
    for vista in estado.vistas:
        if vista in llenas:
            conn.execute(f'REFRESH MATERIALIZED VIEW "{schema}"."{vista}"')


class _SchemaSesion:
    """El schema compartido de la estrategia ``truncate`` y su foto de recién migrado.

    Es mutable a propósito: si un test lo envenena (altera el DDL), se
    reconstruye en sitio y los tests siguientes reciben el nuevo, sin que el
    fixture de sesión tenga que volver a producirse.
    """

    def __init__(self, base_url: str, ddl: str, schema: str) -> None:
        self.base_url = base_url
        self.ddl = ddl
        self.schema = schema
        self.tablas: list[str] = []
        self.vistas: list[str] = []
        self.semillas: dict[str, tuple[list[str], list[tuple]]] = {}
        self.secuencias: dict[str, tuple[int, bool]] = {}
        self.huella: tuple = ()
        self.vaciar_con_delete = False
        self.tablas_ann: set[str] = set()
        self.vigilancia_ddl = False
        self.ultimo_anonimo = 0
        self.tests_sin_huella = 0
        self._admin: Connection[Any] | None = None

    def admin(self) -> Connection[Any]:
        """La conexión de mantenimiento del worker, una para todos sus tests.

        Abrir una por limpieza y otra por comprobación costaba ~30 ms de conexión
        y otros ~30 de sondear cien tablas con la caché de catálogo fría.
        """
        import psycopg

        if self._admin is None or self._admin.closed:
            self._admin = psycopg.connect(self.base_url, autocommit=True)
        return self._admin

    def soltar_admin(self) -> None:
        """Cierra la conexión: tras un error puede quedar con un ``SET`` a medias."""
        if self._admin is not None:
            self._admin.close()
            self._admin = None

    def construir(self) -> None:
        """(Re)crea el schema. Hasta que acaba bien, ``huella`` queda vacía."""
        import psycopg

        self.huella = ()
        schema = self.schema
        with psycopg.connect(self.base_url, autocommit=True) as conn:
            self.vigilancia_ddl = _instala_vigilancia_ddl(conn)
            # El DDL de construir no cuenta: la huella se toma de nuevo abajo.
            conn.execute("SET tf.ddl_silencio = 'on'")
            conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')
            conn.execute(f'CREATE SCHEMA "{schema}"')
            conn.execute(f'SET search_path TO "{schema}", public')
            conn.execute(self.ddl)
            # Sin autovacuum en el schema que vive toda la sesión: su `VACUUM
            # ANALYZE` actualiza `pg_class` y chocaba (deadlock) con el DDL de
            # `rol_mcp` (`CREATE POLICY`), y su `ANALYZE` cambiaba `reltuples`,
            # y con ello lo que ven los tests de estimaciones, según el momento.
            for nombre, tipo in conn.execute(
                "SELECT c.relname, c.relkind FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE n.nspname = %s AND c.relkind IN ('r', 'm')",
                (schema,),
            ).fetchall():
                if tipo == "r":
                    conn.execute(
                        f'ALTER TABLE "{schema}"."{nombre}" SET '
                        "(autovacuum_enabled = false, toast.autovacuum_enabled = false)"
                    )
                else:
                    conn.execute(
                        f'ALTER MATERIALIZED VIEW "{schema}"."{nombre}" '
                        "SET (autovacuum_enabled = false)"
                    )
            self.tablas = _tablas_del_schema(conn, schema)
            self.tablas_ann = _tablas_con_indice_aproximado(conn, schema)
            self.vistas = _vistas_materializadas(conn, schema)
            for vista in self.vistas:
                conn.execute(f'REFRESH MATERIALIZED VIEW "{schema}"."{vista}"')
            self.semillas = _snapshot_semillas(conn, schema, self.tablas)
            self.secuencias = _snapshot_secuencias(conn, schema)
            self.huella = _huella_ddl(conn, schema)
            self.vaciar_con_delete = _puede_saltarse_triggers(conn)
            if self.vigilancia_ddl:
                # Marca de agua de los eventos sin schema, y fuera los propios
                # que quedaran de una sesión anterior con el mismo pid.
                conn.execute("DELETE FROM tf_ddl.eventos WHERE schema_name = %s", [schema])
                ultimo = conn.execute(
                    "SELECT max(id) FROM tf_ddl.eventos WHERE schema_name IS NULL"
                ).fetchone()[0]
                self.ultimo_anonimo = ultimo or 0

    def destruir(self) -> None:
        import psycopg

        self.soltar_admin()
        with psycopg.connect(self.base_url, autocommit=True) as conn:
            conn.execute("SET tf.ddl_silencio = 'on'")
            conn.execute(f'DROP SCHEMA IF EXISTS "{self.schema}" CASCADE')


@pytest.fixture(scope="session")
def _pg_schema_sesion(_pg_schema_ddl):
    """Un schema por sesión, reutilizado entre tests (estrategia ``truncate``).

    No se construye aquí sino en el primer test que lo usa
    (`_pg_schema_por_truncado`): un fallo al construirlo en un fixture de
    sesión quedaría cacheado y tumbaría todos los tests del worker, mientras
    que construido por test se reintenta en el siguiente.
    """
    base_url, ddl = _pg_schema_ddl
    estado = _SchemaSesion(base_url, ddl, f"tf_sesion_{os.getpid()}")
    yield estado
    estado.destruir()


def _url_con_schema(base_url: str, schema: str) -> str:
    sep = "&" if "?" in base_url else "?"
    return f"{base_url}{sep}options=-csearch_path%3D{schema}%2Cpublic"


@pytest.fixture()
def _pg_schema(request, _pg_schema_ddl):
    """Base de datos limpia para un test. La estrategia decide el cómo.

    ``@pytest.mark.schema_propio`` gana a la estrategia: un test que altera el
    DDL a propósito recibe siempre un schema de usar y tirar.
    """
    if ESTRATEGIA_SCHEMA == "truncate" and request.node.get_closest_marker("schema_propio") is None:
        yield from _pg_schema_por_truncado(request)
        return
    yield from _pg_schema_por_creacion(_pg_schema_ddl)


def _pg_schema_por_truncado(request):
    """Reutiliza el schema de sesión y lo vacía. Detecta si quedó envenenado.

    El riesgo de compartir schema es que un test que altere el DDL —crear una
    tabla, soltar un CHECK, cambiar un tipo— se lo deje al siguiente.
    `TRUNCATE` no lo arregla. Por eso, tras el test, se compara la huella del
    catálogo (`_huella_ddl`) con la del schema recién construido cuando
    `_hubo_ddl` dice que pudo cambiar: si cambió, el schema se **reconstruye**
    —el siguiente test recibe uno limpio— y el test falla señalándose (o, si lo
    detectó la comprobación periódica, señalando a los últimos del worker).
    """
    import psycopg

    estado: _SchemaSesion = request.getfixturevalue("_pg_schema_sesion")

    if not estado.huella:
        estado.construir()
    else:
        try:
            _limpia_schema(estado.admin(), estado)
        except psycopg.Error:
            estado.soltar_admin()
            # Un schema a medio reconstruir (la reconstrucción falló, p. ej. por
            # falta de locks en un cluster cargado) no se vacía: se rehace. Sin
            # esto, un solo fallo dejaba en error al resto de tests del worker.
            estado.construir()

    scoped_url = _url_con_schema(estado.base_url, estado.schema)

    import db.database as db_mod

    db_mod.close_pool()
    db_mod.set_pg_test_url(scoped_url)
    try:
        yield scoped_url
    finally:
        db_mod.close_pool()
        db_mod.set_pg_test_url(None)
        try:
            motivo = _hubo_ddl(estado.admin(), estado)
        except psycopg.OperationalError:
            # Postgres cortó la conexión compartida: no es culpa de este test.
            estado.soltar_admin()
            motivo = _hubo_ddl(estado.admin(), estado)
        conn = estado.admin()
        envenenado = motivo is not None and (_huella_ddl(conn, estado.schema) != estado.huella)
        if envenenado:
            estado.construir()
            if motivo in ("sin schema", "periodica"):
                # La comprobación no la disparó DDL de este schema (fue un GRANT,
                # REVOKE o DROP OWNED de este u otro worker, o el contador): la
                # deriva puede venir de cualquier test desde la última huella.
                raise AssertionError(
                    f"el DDL del schema compartido {estado.schema!r} cambió: lo alteró "
                    "este test o alguno de los anteriores de este worker desde la última "
                    f"comprobación (como mucho {_HUELLA_CADA_N_TESTS} tests). Ya está "
                    "reconstruido. Marcá el culpable con `@pytest.mark.schema_propio`."
                )
            raise AssertionError(
                f"el test alteró el DDL del schema compartido {estado.schema!r} "
                "(ya reconstruido para los siguientes). Marcalo con "
                "`@pytest.mark.schema_propio` o corré la suite con "
                "TF_TEST_SCHEMA_STRATEGY=schema."
            )


def _pg_schema_por_creacion(_pg_schema_ddl):
    """Schema Postgres limpio y aislado para un único test."""
    import psycopg

    base_url, ddl = _pg_schema_ddl
    schema = f"tf_test_{os.getpid()}_{next(_PG_SCHEMA_SEQ)}"

    with psycopg.connect(base_url, autocommit=True) as conn:
        # Schema de usar y tirar: su DDL no le importa a la vigilancia del compartido.
        conn.execute("SET tf.ddl_silencio = 'on'")
        conn.execute(f'CREATE SCHEMA "{schema}"')
        conn.execute(f'SET search_path TO "{schema}", public')
        conn.execute(ddl)

        # `pg_dump --schema-only` emite las vistas materializadas `WITH NO
        # DATA`: quedan creadas pero **sin poblar**, un estado que en
        # producción no existe —la migración que las crea lo hace `WITH DATA`—
        # y sobre el que Postgres rechaza tanto leerlas
        # (`ObjectNotInPrerequisiteState`) como refrescarlas `CONCURRENTLY`
        # (`FeatureNotSupported`). Sin este poblado el schema del test miente
        # sobre producción y arrastra a fallar a todo lo que toque la vista.
        # Están vacías, así que refrescarlas es instantáneo. Se descubren por
        # catálogo en vez de por nombre para que no haya que volver aquí cada
        # vez que se añada una.
        vistas = [
            r[0]
            for r in conn.execute(
                "SELECT c.relname FROM pg_class c "
                "JOIN pg_namespace n ON n.oid = c.relnamespace "
                "WHERE c.relkind = 'm' AND n.nspname = %s",
                [schema],
            ).fetchall()
        ]
        for vista in vistas:
            conn.execute(f'REFRESH MATERIALIZED VIEW "{schema}"."{vista}"')

    sep = "&" if "?" in base_url else "?"
    scoped_url = f"{base_url}{sep}options=-csearch_path%3D{schema}%2Cpublic"

    import db.database as db_mod

    db_mod.close_pool()
    db_mod.set_pg_test_url(scoped_url)
    yield scoped_url
    db_mod.close_pool()
    db_mod.set_pg_test_url(None)

    with psycopg.connect(base_url, autocommit=True) as conn:
        conn.execute("SET tf.ddl_silencio = 'on'")
        conn.execute(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE')


@pytest.fixture()
def tmp_db(tmp_path: Path, request: pytest.FixtureRequest) -> Iterator[tuple[ModuleType, Path]]:
    """Schema Postgres aislado por test, con las migraciones aplicadas.

    ``tmp_path`` se sigue devolviendo porque muchos tests lo usan para
    artefactos de fichero (modelos, exports), no para la BD.
    """
    import db.database as db_mod

    request.getfixturevalue("_pg_schema")
    db_mod.init_db()
    yield db_mod, tmp_path


@pytest.fixture()
def db(tmp_db: tuple[ModuleType, Path]) -> ModuleType:
    """El módulo ``db.database`` sobre el schema aislado de ``tmp_db``."""
    return tmp_db[0]


@pytest.fixture()
def anyio_backend() -> str:
    """Los tests ``anyio`` corren solo sobre asyncio, el bucle de producción."""
    return "asyncio"


@pytest.fixture()
def diccionario_semilla(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """El diccionario de tecnologías sale de la semilla, no de la tabla, y sin caché."""
    import services.tecnologias_diccionario as mod

    monkeypatch.setattr(mod, "_leer", lambda: (mod.semilla(), mod._hash_de(mod.semilla())))
    mod.invalidar()
    yield
    mod.invalidar()


# ── Fixtures compartidos para tests de la API REST ───────────────────────


@pytest.fixture()
def api_db(tmp_path: Path, request: pytest.FixtureRequest) -> Iterator[Path]:
    """Schema Postgres aislado por test, para tests de la API."""
    import db.database as db_mod

    request.getfixturevalue("_pg_schema")
    db_mod.init_db()
    yield tmp_path


@pytest.fixture()
def api_key(api_db: Path) -> str:
    """Crea una API key de pruebas con autorización explícita total.

    Los tests que verifican denegaciones por scope emiten sus propias claves
    restringidas.  La fixture genérica representa un cliente ya autorizado,
    para que las pruebas de validación, respuesta y dominio no dependan de la
    taxonomía concreta de scopes de cada ruta.
    """
    from tests.claves import clave_de_prueba

    return clave_de_prueba("test-key", scopes="*")


@pytest.fixture(autouse=True)
def _la_app_es_siempre_la_misma():
    """Guardarraíl: nadie puede dejar un ``api.app`` nuevo en ``sys.modules``.

    ``api/app.py`` crea el objeto ``app`` al importarse, y una veintena de
    ficheros de test hacen ``from api.app import app`` **en la colección**. Si
    un test recarga el módulo y deja el nuevo puesto, a partir de ahí conviven
    dos objetos ``app``: el que aquellos capturaron y el que resuelve el
    fixture ``client``. Sus ``dependency_overrides`` son diccionarios
    distintos, así que un test instala su sustitución de ``require_any_auth``
    en un ``app`` que ya no responde y su petición sale con **401**.

    Pasó de verdad: un test ya retirado descargaba ``api.app`` para medir qué
    arrastra su import y no reponía el original.
    ``test_webhooks_rotate_secret.py`` fallaba dos tests por tirada con
    ``-n 4``, nunca los mismos, y pasaba en solitario y con ``-p no:randomly``.
    Costó tres tiradas completas y un ``print(id(app))`` averiguarlo, porque el
    síntoma —un 401— señala a la autenticación y el fallo estaba en
    ``sys.modules``.

    Este fixture lo convierte en un fallo con nombre y en el test que lo causa,
    no en un 401 tres ficheros más allá. Compara identidades, así que no cuesta
    nada.
    """
    import sys

    def _vista() -> tuple[int, int] | None:
        """``(id del app en sys.modules, id del app vía atributo del paquete)``.

        Se miran las dos porque discrepan de formas distintas: ``from api.app
        import app`` resuelve por ``sys.modules`` y ``import api.app as m``
        por el atributo del paquete. Reponer sólo una deja el fallo vivo y más
        difícil de ver.

        ``None`` si ``api.app`` no está importado: este fixture es autouse y no
        va a forzar el import de la API en un test de scraper que no la toca.
        """
        modulo = sys.modules.get("api.app")
        paquete = sys.modules.get("api")
        if modulo is None:
            return None
        por_atributo = getattr(paquete, "app", modulo) if paquete is not None else modulo
        return id(modulo.app), id(getattr(por_atributo, "app", None))

    antes = _vista()
    yield
    despues = _vista()

    assert antes is None or despues == antes, (
        "Este test dejó un `api.app` recargado en `sys.modules`. El resto de la "
        "suite tiene referencias al objeto `app` anterior y sus "
        "`dependency_overrides` dejan de aplicarse (401 inexplicables en otros "
        "ficheros). Si hace falta recargarlo, hay que reponer al salir el "
        "módulo original, en `sys.modules` y como atributo `app` del paquete `api`."
    )


@pytest.fixture()
def client(api_db: Path) -> TestClient:
    """TestClient de FastAPI con DB temporal (raise_server_exceptions=True)."""
    from api.app import app
    from api.routes.publico import limpiar_cache_hubs
    from shared.cache import reset_cache

    # Los hubs de `/publico` se leen una vez por proceso y ventana: cada test
    # siembra su propio corpus, así que arranca sin la lectura del anterior.
    limpiar_cache_hubs()
    # Lo mismo con `@cache_response` de analytics: `/analytics/quality` cachea
    # 600 s sin `user_key`, y la respuesta de otro test del worker tapaba la de
    # este corpus (CU-20, `duplicados_pendientes` 0 en vez de 2).
    reset_cache("analytics")
    return TestClient(app, raise_server_exceptions=True)


@pytest.fixture()
def auth(api_key: str) -> dict[str, str]:
    """Headers de autenticación con la API key de test."""
    return {"X-API-Key": api_key}


@pytest.fixture()
def rol_mcp(tmp_db: tuple[ModuleType, Path], monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """Rol efímero con la política del MCP y ``MCP_DATABASE_URL`` apuntando a él.

    Aplica ``sentencias_rol`` + ``sentencias_grants`` (la política real del
    catálogo) a un rol con nombre único —los roles son globales al clúster y
    ``-n auto`` corre tests en paralelo— y deja el ejecutor de SQL libre
    conectando **como ese rol**, no como el dueño: así los tests prueban la
    frontera de seguridad de verdad. ``statement_timeout`` se baja a 1 s solo
    por velocidad (el valor de producción, 15 s, lo fija el test del catálogo).
    """
    import secrets
    from urllib.parse import quote, urlsplit, urlunsplit

    from db.consulta_libre import cerrar_pool_mcp
    from db.mcp_rol import rol_clientes
    from mcp_server.catalogo import sentencias_grants, sentencias_rol

    db_mod, _ = tmp_db
    rol = f"tf_mcp_probe_{os.getpid()}_{secrets.token_hex(4)}"
    clave = secrets.token_hex(16)
    with db_mod.connect() as c:
        schema = str(c.execute("SELECT current_schema()").fetchone()[0])
        c.execute(f"CREATE ROLE \"{rol}\" LOGIN PASSWORD '{clave}' NOBYPASSRLS")
        for sentencia in sentencias_rol(rol):
            c.execute(sentencia)
        for sentencia in sentencias_grants(rol, schema):
            c.execute(sentencia)
        c.execute(f"ALTER ROLE \"{rol}\" SET statement_timeout = '1s'")

    base = urlsplit(_pg_test_url())
    host = base.hostname or "localhost"
    if ":" in host:  # IPv6 literal
        host = f"[{host}]"
    netloc = f"{quote(rol, safe='')}:{clave}@{host}" + (f":{base.port}" if base.port else "")
    query = f"{base.query}&" if base.query else ""
    dsn = urlunsplit(
        (base.scheme, netloc, base.path, f"{query}options=-csearch_path%3D{schema}%2Cpublic", "")
    )
    cerrar_pool_mcp()
    monkeypatch.setenv("MCP_DATABASE_URL", dsn)
    try:
        yield rol
    finally:
        cerrar_pool_mcp()
        with db_mod.connect() as c:
            for r in (rol_clientes(rol), rol):
                c.execute(f'DROP OWNED BY "{r}"')
                c.execute(f'DROP ROLE IF EXISTS "{r}"')


@pytest.fixture()
def dns_de_example_com(monkeypatch):
    """`example.com` resuelve a una dirección pública sin preguntar a un DNS.

    Para tests de integración que entregan a un destino público: lo que prueban
    es la entrega, no que ese nombre exista hoy, y con el DNS real fallaban
    donde no hay salida a la red (sesiones remotas de agente). El resto de
    nombres sigue yendo al resolutor que hubiera.
    """
    real = socket.getaddrinfo

    def getaddrinfo(host, *args, **kwargs):
        if host == "example.com":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 0))]
        return real(host, *args, **kwargs)

    monkeypatch.setattr(socket, "getaddrinfo", getaddrinfo)


@pytest.fixture()
def kdf_barato(monkeypatch):
    """argon2 al coste mínimo (t=1, 8 KiB, 1 hilo) en vez de los ~70 ms por hash de producción.

    Opt-in, para los tests que dan de alta cuentas, entran o generan códigos de
    recuperación y no miran los parámetros del hash: cada flujo hashea o verifica
    varias veces y `generate_recovery_codes` diez. Un hash ya guardado se
    verifica con los parámetros que lleva dentro, así que los fixtures que
    guardan un hash de producción siguen valiendo. No usarlo en tests que
    comprueben el coste o `needs_rehash` (p. ej. `test_auth_core.py`).

    `_dummy_password_hash` se cachea por proceso: si el primer cálculo cae dentro
    de un test con este fixture, el hash ficticio se quedaría con el coste mínimo
    y `test_login_tiempo_sin_cuenta.py` (que exige el de una cuenta nueva)
    fallaría según el orden. Se invalida al entrar y al salir.
    """
    import argon2

    from shared import auth_core

    barato = functools.partial(argon2.PasswordHasher, time_cost=1, memory_cost=8, parallelism=1)
    monkeypatch.setattr(argon2, "PasswordHasher", barato)
    import db.totp

    monkeypatch.setattr(db.totp, "_ph", barato())
    auth_core._dummy_password_hash.cache_clear()
    try:
        yield
    finally:
        auth_core._dummy_password_hash.cache_clear()
