"""Reglas, caché de tiers y middleware ASGI de rate limiting."""

from __future__ import annotations

import re
import threading
from collections import OrderedDict

from anyio import CapacityLimiter, to_thread
from starlette import status
from starlette.requests import HTTPConnection
from starlette.responses import RedirectResponse, Response
from starlette.types import ASGIApp, Receive, Scope, Send

# Endpoints que consumen más CPU/IO reciben un rate limit más bajo.
# Paths no listados usan el default del middleware.
#
# Esta tabla solo cubre rutas *sin* path params: se compara por igualdad exacta,
# así que "/api/v1/exports" no arrastra a "/api/v1/exports/{job_id}".
_HEAVY_ENDPOINT_LIMITS: dict[str, int] = {
    "/api/v1/exports": 20,
    # Descarga síncrona: hasta 50.000 filas y, con format=pdf, render en el
    # propio worker. Es el camino recomendado de export, no el job asíncrono.
    "/api/v1/exports/download": 10,
    "/api/v1/feedback/queue": 30,
    "/api/v1/search/semantic": 30,
    "/api/v1/investigador/preguntar": 30,
    # El dibujo de cada respuesta, con hasta 13 consultas sobre el corpus.
    "/api/v1/investigador/criba": 30,
    # Como `/exports/download`: hasta 10.000 filas de una vez.
    "/api/v1/investigador/exportar": 10,
    "/api/v1/ask": 10,
    "/api/v1/ask/models": 30,
    # Preview de una regla de watchlist: cuenta y puntúa sobre el corpus con
    # los filtros que manda el cliente (y, con banda_min, pasa por pandas).
    "/api/v1/watchlist/rules/preview": 30,
    # La web pide todos los trozos del sitemap seguidos al regenerarlo: el tope
    # deja sitio a varias regeneraciones por minuto.
    "/api/v1/publico/sitemap/entradas": 60,
    # Quien abre la documentación pide el esquema una vez.
    "/api/openapi.json": 10,
}

# Rutas pesadas **con** path params. El middleware corre antes del
# routing, así que aquí solo se ve el path crudo y nunca el template: indexar
# por literal exacto hacía que estas dos entradas no matchearan jamás y
# corrieran al límite por defecto. Los patrones van anclados a ambos extremos
# para no capturar rutas vecinas.
_HEAVY_ENDPOINT_PATTERNS: tuple[tuple[re.Pattern[str], int], ...] = (
    # /licitaciones/{id}/ficha-pliego/extract-async encola lo más caro de la
    # API: descarga contra PLACSP los pliegos pendientes, extrae el PDF y pide
    # al LLM una ficha de hasta 3.500 tokens. El guion de la oferta llama al LLM
    # reteniendo un hilo. Mismo tope que /ask porque el coste es de la misma
    # naturaleza: una llamada a proveedor por petición. El comodín admite barras
    # porque el id externo puede llevarlas (p.ej. "PA-S 2026/000058").
    (re.compile(r"^/api/v1/licitaciones/.+/ficha-pliego/extract-async$"), 10),
    (re.compile(r"^/api/v1/licitaciones/.+/guion$"), 10),
    # /licitaciones/{id}/resumen — abre un SSE, arma contexto RAG con lecturas
    # de BD y streamea tokens del LLM. Es /ask con otro nombre y otra pregunta,
    # así que comparte su tope en vez del default: dejarlo en 120/min convertía
    # el límite de /ask en decorativo (misma capacidad, ruta distinta).
    (re.compile(r"^/api/v1/licitaciones/.+/resumen$"), 10),
    # El alcance contrasta hasta 400 pliegos con todo lo declarado, en uno de los dos
    # hilos de CPU que comparten todas las organizaciones.
    (re.compile(r"^/api/v1/organizations/[^/]+/alcance$"), 10),
    # /models/{name}/activate/{version}
    (re.compile(r"^/api/v1/models/[^/]+/activate/[^/]+$"), 10),
)


# La superficie pública indexable vive bajo este prefijo y necesita su propio
# bucket. Con la clave global `api:{ip}` compartida, dos cosas iban mal a la vez:
# los rastreadores consumían la cuota del usuario autenticado que estuviera
# detrás del mismo NAT, y —lo grave— si Next renderiza en servidor desde una IP
# de egreso única, TODAS las páginas públicas se contaban contra un solo bucket
# de 120/min y la superficie SEO se estrangulaba sola con 429.
#
# El límite es más alto porque el tráfico es cualitativamente distinto:
# lecturas anónimas, cacheables y sin estado, servidas a rastreadores que
# hacen ráfagas por diseño. Sigue siendo una cuota por IP, así que un abusivo
# concreto se corta igual, pero ya no arrastra al resto de la API.
PUBLIC_PATH_PREFIX = "/api/v1/publico/"
PUBLIC_MAX_CALLS = 600

# El único endpoint público de **escritura** (la cola de solicitudes de acceso
# que alimenta el formulario de la landing) necesita bucket propio, no una
# entrada en `_HEAVY_ENDPOINT_LIMITS`.
#
# El motivo es que esa tabla ajusta el tope pero **no** la clave: el contador
# seguiría siendo `publico:{ip}`, compartido con todas las lecturas anónimas.
# Un tope de 5 sobre ese contador significaría que cinco peticiones de un
# rastreador dejan el formulario inservible, y que cada envío consume cuota de
# la superficie SEO. Con clave propia, las dos cosas se limitan por separado.
#
# Cinco por minuto y por IP: un humano rellena el formulario una vez, y lo que
# hay detrás es una cola que revisa una persona.
#
# Al agotarse la cuota este path **no** responde `problem+json` como el resto de
# la API: quien lo consume es un navegador siguiendo un `<form method="post">`,
# así que se le redirige a la página de gracias con el estado de límite. Ver el
# caso propio en `RateLimitMiddleware._respuesta_429`.
SOLICITUDES_PATH = "/api/v1/publico/solicitudes-acceso"
SOLICITUDES_MAX_CALLS = 5

# Cliente de una petición que la web acredita con el secreto de origen y en la que
# no hay IP que contar (``_client_key``). Es la web entera, así que su tope pasa de
# lo que suman los nodos del proxy de Render: con menos, acreditarse le quitaría cuota.
CLIENTE_ORIGEN = "origen"
ORIGEN_MAX_CALLS = 6_000


#: Cuánto se cachea el tier de una API key, en segundos (C2.3).
#:
#: El middleware corre **antes del routing**, en cada request. Consultar
#: `api_keys` + `api_key_tiers` en cada una convertiría el rate limiter en el
#: componente más caro del camino. Sesenta segundos es la ventana del propio
#: límite: un cambio de tier tarda como mucho un minuto en aplicarse, y esa
#: latencia es aceptable para una operación que hace un administrador a mano.
_TIER_CACHE_TTL_S = 60.0

#: Cuánto se recuerda un fallo del lookup, para **todas** las claves: lo que falla
#: es la BD. Es corto: al recuperarse, la clave vuelve a tener su tier en segundos.
_TIER_FALLO_TTL_S = 5.0
_tier_fallo_hasta = 0.0

#: Consultas de tier a la vez: la mitad de los hilos de la cuota. Una clave que no
#: está en caché y no encuentra hueco se cuenta por IP esa vez.
_consultas_de_tier = threading.BoundedSemaphore(2)

#: `{key_hash: (viva, limite_o_None, expira_epoch)}`.
_tier_cache: OrderedDict[str, tuple[bool, int | None, float]] = OrderedDict()
_tier_cache_lock = threading.Lock()


def _tier_de_clave(key_hash: str) -> tuple[bool, int | None]:
    """``(viva, límite por minuto)`` de la clave, cacheado. Límite `None` = sin tope propio.

    ``viva=False`` cubre la clave que no existe, la revocada, la caducada y la que
    no se pudo comprobar nunca: en todos los casos el cubo es el de la IP. La que ya se
    comprobó conserva su última respuesta mientras no se pueda volver a preguntar: el
    tier solo elige el cubo, no autentica.
    """
    global _tier_fallo_hasta
    import api.middleware as _mw

    ahora = _mw.time.time()
    with _tier_cache_lock:
        entrada = _tier_cache.get(key_hash)
        if entrada and entrada[2] > ahora:
            return entrada[0], entrada[1]
        ultima = (entrada[0], entrada[1]) if entrada else (False, None)
        if _tier_fallo_hasta > ahora:
            return ultima

    if not _consultas_de_tier.acquire(blocking=False):
        return ultima
    try:
        from db.repositories.api_keys import tier_de_clave_por_hash

        viva, limite = tier_de_clave_por_hash(key_hash)
    except Exception:
        # Un fallo de BD aquí no puede tumbar el rate limiter. Tampoco puede
        # dar un cubo propio a una clave sin comprobar: se cuenta por IP. El
        # plazo corre desde el fallo, que puede llegar tras esperar al pool.
        _mw.log.debug("rate_limit_tier_lookup_fallo", exc_info=True)
        _tier_fallo_hasta = _mw.time.time() + _TIER_FALLO_TTL_S
        return ultima
    finally:
        _consultas_de_tier.release()

    with _tier_cache_lock:
        _tier_cache.pop(key_hash, None)
        _tier_cache[key_hash] = (viva, limite, ahora + _TIER_CACHE_TTL_S)
        while len(_tier_cache) > _mw._TIER_CACHE_MAX:
            _tier_cache.popitem(last=False)
    return viva, limite


def reset_tier_cache() -> None:
    """Vacía la caché de tiers. Para tests que cambian el tier de una clave."""
    global _tier_fallo_hasta
    with _tier_cache_lock:
        _tier_cache.clear()
        _tier_fallo_hasta = 0.0


def _tier_bucket(request: HTTPConnection) -> tuple[str, int | None] | None:
    """Bucket y tope de una request con una API key **viva**, o `None`.

    El bucket va por **clave**, no por IP: dos claves detrás del mismo NAT no
    tienen por qué compartir cuota, y una clave que rota de IP no debería
    estrenar cuota por eso. Es además lo que hace que el tier signifique algo —
    un límite por IP no se puede atribuir a un cliente.

    Solo si la clave existe y está activa. Con cualquier valor de la cabecera
    el cubo propio anulaba el de la IP (el docstring de :func:`_client_key`
    decía lo contrario): rotar cadenas inventadas estrenaba cuota en cada
    petición y esquivaba el tope global, los de los endpoints pesados y el del
    formulario público. Una clave desconocida cuenta como una petición sin
    clave.
    """
    raw = request.headers.get("x-api-key") or ""
    if not raw:
        return None
    import api.middleware as _mw
    from api.auth import hash_api_key

    key_hash = hash_api_key(raw)
    viva, limite = _mw._tier_de_clave(key_hash)
    if not viva:
        return None
    # Los primeros 16 caracteres del hash como identificador del bucket: ni el
    # token ni el hash entero salen a una clave de Redis que alguien pueda leer.
    return f"apikey:{key_hash[:16]}", limite


def _rate_bucket(path: str, client: str) -> tuple[str, int | None]:
    """Clave de cuota y tope propio para ``path``.

    Devuelve ``(clave, tope)``. Un tope ``None`` significa "usa el default del
    middleware", que es como se comporta todo lo que no es superficie pública.
    """
    if path == SOLICITUDES_PATH:
        return f"solicitudes:{client}", SOLICITUDES_MAX_CALLS
    if client == CLIENTE_ORIGEN:
        return client, ORIGEN_MAX_CALLS
    if path.startswith(PUBLIC_PATH_PREFIX):
        return f"publico:{client}", PUBLIC_MAX_CALLS
    return f"api:{client}", None


def _regla_pesada(path: str) -> tuple[str, int] | None:
    """Regla de endpoint pesado aplicable a ``path``: ``(etiqueta, límite)``.

    Si varias matchean gana la **más restrictiva** (el mínimo): pasarse de
    estricto cuesta un 429 recuperable, quedarse corto deja el endpoint caro sin
    la protección que se le quiso poner.

    La **etiqueta** identifica la regla, no la petición: es el path exacto de la
    tabla o el patrón que casó. Sirve para que cada regla tenga su propio cubo
    (ver `RateLimitMiddleware._consultar_cuota`) sin reintroducir el bypass por
    path params que el cubo por cliente evita — dos ids distintos de `/resumen`
    casan el mismo patrón y por tanto comparten cubo.
    """
    reglas: list[tuple[str, int]] = [
        (pattern.pattern, limit)
        for pattern, limit in _HEAVY_ENDPOINT_PATTERNS
        if pattern.match(path)
    ]
    exact = _HEAVY_ENDPOINT_LIMITS.get(path)
    if exact is not None:
        reglas.append((path, exact))
    return min(reglas, key=lambda r: r[1]) if reglas else None


def _limitador_de_hilos_cuota() -> CapacityLimiter:
    """``CapacityLimiter`` propio de la comprobación de cuota (lazy singleton)."""
    import api.middleware as _mw

    if _mw._hilos_cuota is None:
        _mw._hilos_cuota = CapacityLimiter(_mw._HILOS_CUOTA)
    return _mw._hilos_cuota


class RateLimitMiddleware:
    """Rate limiting global por IP (o por API key) sobre la API REST.

    Usa :func:`services.rate_limiting.get_rate_limiter` como backend (Redis o
    la tabla ``rate_limits``, según configuración).
    Devuelve ``429 Too Many Requests`` con cabeceras estándar cuando se excede.

    Excluye la raíz y las dos sondas que sondea la plataforma: no hacen trabajo y
    contarlas podría darla por caída. La documentación sí cuenta.

    Los endpoints pesados (inferencia ML, exports) tienen un límite inferior;
    ver :func:`_regla_pesada`.

    **La comprobación corre en un hilo, nunca en el event loop.** ``check()`` es
    síncrono: con Redis es un viaje de red; con la BD, un checkout del pool de
    escritura y cinco viajes (BEGIN, DELETE, SELECT COUNT, INSERT, COMMIT).
    Hasta 2026-09 se llamaba directamente desde el ``dispatch`` async, así que
    en **cada** petición el único event loop del proceso se quedaba parado unos
    50 ms, y todas las peticiones se contaban en serie. Lo mismo el tier de la
    API key, que en un fallo de caché consulta la BD.

    Se despacha con ``anyio.to_thread.run_sync`` y no con un cliente Redis
    asíncrono porque: el backend de BD es síncrono (psycopg) y habría que
    llevarlo a un hilo igualmente, así que sería un segundo camino; el
    protocolo ``RateLimiter`` es síncrono y lo usan otros consumidores que ya lo
    despachan con ``run_db``; un cliente ``redis.asyncio`` queda atado al loop
    que lo creó y exigiría abrir y cerrar su pool en el lifespan; y el salto a un
    hilo cuesta décimas de milisegundo, frente al milisegundo de Redis o los
    ~50 ms de la BD. Lo que había que evitar era parar el loop, no el hilo.

    El hilo sale de un ``CapacityLimiter`` propio (:data:`_HILOS_CUOTA`), no del
    threadpool general: con este lleno de handlers lentos, una petición trivial
    no debe esperar un hilo solo para contarse, y con la BD de respaldo acota las
    conexiones de escritura que el limitador puede retener a la vez.

    Args:
        app: Aplicación ASGI a envolver.
        max_calls: Máximo de requests permitidas en la ventana (endpoints estándar).
        window_seconds: Tamaño de la ventana en segundos.
        exclude_paths: Iterable de paths exactos a excluir.
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        max_calls: int = 120,
        window_seconds: float = 60.0,
        exclude_paths: tuple[str, ...] = ("/", "/api/v1/health", "/api/v1/health/live"),
    ) -> None:
        self.app = app
        self._max = max_calls
        self._window = window_seconds
        self._exclude = frozenset(exclude_paths)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        # `scope["path"]` y no `request.url.path`: es lo que enruta Starlette.
        # La URL reconstruida corta en un `?` que llegue codificado en el path
        # (`/licitaciones/X%3F/resumen`), y con ella el patrón de `/resumen` no
        # casaba y la petición corría con el tope por defecto.
        path: str = scope["path"]
        if path in self._exclude:
            await self.app(scope, receive, send)
            return

        import api.middleware as _mw

        conexion = HTTPConnection(scope)
        client = _mw._client_key(conexion)
        allowed, effective_max = await to_thread.run_sync(
            self._consultar_cuota,
            conexion,
            path,
            client,
            limiter=_limitador_de_hilos_cuota(),
        )
        if allowed:
            await self.app(scope, receive, send)
            return

        _mw.log.warning("rate_limit_exceeded", client=client, path=path)
        respuesta = self._respuesta_429(path, effective_max)
        await respuesta(scope, receive, send)

    def _consultar_cuota(
        self, conexion: HTTPConnection, path: str, client: str
    ) -> tuple[bool, int]:
        """Decide si la petición cabe en su cuota. Corre en un hilo: hace E/S.

        Devuelve ``(permitida, tope_aplicado)``.
        """
        import api.middleware as _mw

        # El middleware se ejecuta antes del routing: un bucket por
        # cliente evita el bypass por path params variables. La superficie
        # pública lleva el suyo aparte (ver `_rate_bucket`).
        # C2.3 — una request con una API key viva se limita por SU clave y por
        # el tier que declara `api_key_tiers`, no por la IP compartida. Una
        # clave que no existe no cuenta (ver `_tier_bucket`): va por la IP.
        # El formulario público no: es anónimo, y una clave viva le cambiaba
        # los 5/min por IP por el tope de su tier.
        por_clave = None if path == SOLICITUDES_PATH else _tier_bucket(conexion)
        rate_key, tope_propio = por_clave or _rate_bucket(path, client)
        # Endpoints pesados (ML inference, exports): límite inferior **y cubo
        # propio**.
        #
        # El cubo propio no es un detalle. Hasta 2026-09-08 el tope bajo se
        # aplicaba sobre el cubo compartido `api:{cliente}`, que cuenta **todo**
        # el tráfico de ese cliente: cargar el dashboard son decenas de
        # llamadas, así que al pulsar «Exportar CSV» el contador ya iba muy por
        # encima de 10 y la descarga respondía 429. Lo destapó el E2E de
        # exportación (el log de la API del job: tres intentos, tres 429), y en
        # producción rompía el export para cualquiera que hubiera mirado la
        # pantalla antes de pedirlo.
        #
        # La etiqueta viene de la regla y no del path, así que el bypass por
        # path params que motivó el cubo por cliente sigue cerrado.
        regla = _regla_pesada(path)
        if regla is None:
            effective_max = tope_propio or self._max
        else:
            etiqueta, limite = regla
            rate_key = f"pesado:{etiqueta}:{rate_key}"
            effective_max = min(limite, tope_propio or self._max)
        allowed = _mw.get_rate_limiter().check(
            rate_key,
            max_calls=effective_max,
            window_seconds=self._window,
        )
        return allowed, effective_max

    def _respuesta_429(self, path: str, effective_max: int) -> Response:
        """Respuesta de cuota agotada: ``problem+json``, o la redirección del formulario."""
        # El formulario de la landing lo rellena una persona en un
        # navegador, no un cliente de API: aquí un `problem+json` es JSON
        # crudo en pantalla, y `api/routes/publico_solicitudes.py` está
        # escrito entero para que eso no pase en ningún camino de error.
        # El corte por cuota ocurre antes del router, así que la excepción
        # tiene que vivir aquí. Import perezoso por el mismo motivo que el
        # de `problem_429`: no arrastrar el árbol de rutas al importar el
        # middleware.
        if path == SOLICITUDES_PATH:
            from api.routes.publico_solicitudes import ESTADO_LIMITE, destino_error

            return RedirectResponse(
                destino_error(ESTADO_LIMITE),
                status_code=status.HTTP_303_SEE_OTHER,
                headers={"Retry-After": str(int(self._window))},
            )

        # `application/problem+json` como el resto de la API (RFC 7807). El
        # 429 cortocircuita antes del router, así que se construye aquí en
        # vez de en un exception handler; `problem_429` ya existía sin uso.
        from api.errors import problem_429, respuesta_problema

        return respuesta_problema(
            problem_429(effective_max, int(self._window)),
            **{
                "Retry-After": str(int(self._window)),
                "X-RateLimit-Limit": str(effective_max),
                "X-RateLimit-Window": str(int(self._window)),
            },
        )
