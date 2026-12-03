"""Middlewares ASGI personalizados para la API REST.

* :class:`SecurityHeadersMiddleware` — Añade cabeceras de seguridad OWASP.
* :class:`ObservabilityMiddleware`   — ``X-Correlation-Id``, access log estructurado
  y coste estimado por request (Prometheus), en una sola capa.
* :class:`RateLimitMiddleware`       — Rate limiting por IP o API key; el almacén lo
  elige ``services.rate_limiting.get_rate_limiter`` (Redis o tabla ``rate_limits``)
  y la comprobación corre en un hilo, nunca en el event loop.
* :class:`ETagMiddleware`            — ETag/304 para respuestas GET JSON.
* :class:`_MaxBodyMiddleware`        — Rechaza bodies > 1 MB.
* :class:`_RejectNulMiddleware`      — Rechaza el byte NUL en path/query.

Todos diseñados para ser idempotentes y "fail-open" ante errores de infra, salvo
el rate limit, que ante un error de la BD deniega (``services.rate_limiting``).

Por qué todos son ASGI puro
---------------------------
Hasta 2026-09 cinco capas eran ``BaseHTTPMiddleware`` (rate limit, coste, access
log, ETag y correlation id). Cada una crea por petición un task group y un memory
stream y re-emite el cuerpo: todo lo que salía de la app atravesaba cinco relés,
los streams SSE incluidos. La API es **un solo proceso uvicorn** con un solo event
loop, así que ese coste lo paga cada petición de todas las demás.

Lo que ve el cliente no cambia, salvo en lo que era artefacto de esos relés:

* **Excepción antes de empezar a responder:** igual que antes. Sube intacta hasta
  el ``ServerErrorMiddleware`` de Starlette, que responde el 500 ``problem+json``
  por fuera de todo el stack (sin CORS ni correlation id, como siempre) y la
  relanza al servidor. El access log la registra como 500.
* **Excepción con la respuesta ya empezada** (un stream que revienta a medias):
  ``BaseHTTPMiddleware`` cerraba el cuerpo como si hubiera terminado bien y
  relanzaba después, así que el cliente recibía un cuerpo truncado con aspecto de
  completo. Ahora la excepción sube sin ese cierre y el servidor corta la
  conexión: el truncado se ve.
* **Troceado del cuerpo:** cada relé re-emitía la respuesta como stream
  (``more_body=True`` y un mensaje final vacío). La compresión, que va por fuera
  del ETag, trataba por eso *toda* respuesta como stream: comprimía también las
  menores que su ``minimum_size`` y quitaba ``Content-Length``. Ahora una
  respuesta de un solo mensaje le llega entera: las pequeñas salen sin comprimir
  y con ``Content-Length``, que es lo que dice su configuración.
* **contextvars:** ``call_next`` corría la app en otra task, con copia del
  contexto; ahora todo corre en la task de la petición. El correlation id se ve
  igual que antes en handlers, hilos del threadpool y logs.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import time as time
import uuid

from anyio import CapacityLimiter
from pydantic import SecretStr
from starlette.datastructures import MutableHeaders
from starlette.requests import HTTPConnection
from starlette.types import ASGIApp, Message, Receive, Scope, Send
from structlog.contextvars import bind_contextvars, clear_contextvars

from api._middleware_etag import (
    _NOT_MODIFIED_PRESERVED_HEADERS as _NOT_MODIFIED_PRESERVED_HEADERS,
)
from api._middleware_etag import _VARY as _VARY
from api._middleware_etag import ETagMiddleware as ETagMiddleware
from api._middleware_etag import _a_crudas as _a_crudas
from api._middleware_etag import _cabeceras_etiquetadas as _cabeceras_etiquetadas
from api._middleware_etag import _no_modificado as _no_modificado
from api._middleware_ratelimit import (
    _HEAVY_ENDPOINT_LIMITS as _HEAVY_ENDPOINT_LIMITS,
)
from api._middleware_ratelimit import (
    _HEAVY_ENDPOINT_PATTERNS as _HEAVY_ENDPOINT_PATTERNS,
)
from api._middleware_ratelimit import (
    _TIER_CACHE_TTL_S as _TIER_CACHE_TTL_S,
)
from api._middleware_ratelimit import (
    _TIER_FALLO_TTL_S as _TIER_FALLO_TTL_S,
)
from api._middleware_ratelimit import (
    PUBLIC_MAX_CALLS as PUBLIC_MAX_CALLS,
)
from api._middleware_ratelimit import (
    PUBLIC_PATH_PREFIX as PUBLIC_PATH_PREFIX,
)
from api._middleware_ratelimit import (
    SOLICITUDES_MAX_CALLS as SOLICITUDES_MAX_CALLS,
)
from api._middleware_ratelimit import (
    SOLICITUDES_PATH as SOLICITUDES_PATH,
)
from api._middleware_ratelimit import (
    RateLimitMiddleware as RateLimitMiddleware,
)
from api._middleware_ratelimit import (
    _effective_max_calls as _effective_max_calls,
)
from api._middleware_ratelimit import (
    _limitador_de_hilos_cuota as _limitador_de_hilos_cuota,
)
from api._middleware_ratelimit import (
    _rate_bucket as _rate_bucket,
)
from api._middleware_ratelimit import (
    _regla_pesada as _regla_pesada,
)
from api._middleware_ratelimit import (
    _tier_bucket as _tier_bucket,
)
from api._middleware_ratelimit import (
    _tier_cache as _tier_cache,
)
from api._middleware_ratelimit import (
    _tier_cache_lock as _tier_cache_lock,
)
from api._middleware_ratelimit import (
    _tier_de_clave as _tier_de_clave,
)
from api._middleware_ratelimit import (
    reset_tier_cache as reset_tier_cache,
)
from api._middleware_security import (
    SecurityHeadersMiddleware as SecurityHeadersMiddleware,
)
from api._middleware_security import (
    _BodyTooLargeError as _BodyTooLargeError,
)
from api._middleware_security import (
    _MaxBodyMiddleware as _MaxBodyMiddleware,
)
from api._middleware_security import (
    _RejectNulMiddleware as _RejectNulMiddleware,
)
from api.rutas import plantilla_de_ruta
from observability.logging import get_logger
from services.rate_limiting import get_rate_limiter as get_rate_limiter
from services.rate_limiting import ip_de_cuota
from shared.etag import etag_debil as etag_debil

log = get_logger(__name__)

#: Tope de entradas de la caché de tiers (monkeypatchable en tests).
_TIER_CACHE_MAX = 5_000

#: Hilos que la comprobación de cuota puede ocupar a la vez (ver
#: :class:`RateLimitMiddleware`). Con Redis cada comprobación dura ~1 ms, así
#: que cuatro sobran para lo que despacha un proceso de 1 vCPU. Con la BD de
#: respaldo son ~50 ms y cada hilo retiene una conexión del pool de escritura
#: (12 en producción): cuatro dejan el resto para las escrituras de los
#: handlers, y aun así cuadruplican lo que daba la comprobación serializada en
#: el event loop.
_HILOS_CUOTA = 4
_hilos_cuota: CapacityLimiter | None = None


# ───────────────────────────── IP de cliente y confianza ────────────────────


#: Cabecera con el secreto compartido que Vercel añade al reenviar ``/api/*``
#: (``web/vercel.json``) y que manda el prefetch SSR de Next
#: (``web/src/lib/server-prefetch.ts``). RFC 2026-10-24, opción B.
CABECERA_SECRETO_ORIGEN = "x-tf-origin-secret"  # pragma: allowlist secret -- nombre de cabecera


def _secretos_de_origen(settings: object) -> tuple[bytes, ...]:
    """Valores aceptados de :data:`CABECERA_SECRETO_ORIGEN`: el vigente y el anterior.

    Lee los ``SecretStr`` de settings sin asumir que existen: los tests que
    sustituyen ``config.settings`` por un doble no los declaran, y entonces no
    hay verificación (el comportamiento de antes de la opción B).
    """
    secretos: list[bytes] = []
    # Nombres literales a propósito: así los vigila el ratchet de
    # tests/test_unit_settings_getattr_guard.py si alguien renombra el campo.
    for campo in (
        getattr(settings, "API_ORIGIN_SECRET", None),
        getattr(settings, "API_ORIGIN_SECRET_PREVIOUS", None),
    ):
        if isinstance(campo, SecretStr):
            valor = campo.get_secret_value()
            if valor:
                secretos.append(valor.encode())
    return tuple(secretos)


def _origen_acreditado(request: HTTPConnection, secretos: tuple[bytes, ...]) -> bool:
    """True si la petición trae un secreto de origen aceptado.

    Compara en tiempo constante contra **todos** los valores aceptados, sin
    cortar al primer acierto: cuánto tarda no dice cuál casó ni cuánto se
    pareció el valor enviado.
    """
    if not secretos:
        return False
    recibido = request.headers.get(CABECERA_SECRETO_ORIGEN)
    if not isinstance(recibido, str) or not recibido:
        return False
    enviado = recibido.encode()
    acierto = False
    for secreto in secretos:
        acierto |= hmac.compare_digest(enviado, secreto)
    return acierto


def _ip_normalizada(valor: str | None) -> str | None:
    """La IP de ``valor`` (primer elemento si es una lista), o None si no es una IP."""
    if not valor:
        return None
    try:
        return str(ipaddress.ip_address(valor.split(",")[0].strip()))
    except ValueError:
        return None


def _ip_del_visitante(request: HTTPConnection) -> str | None:
    """IP del visitante en una petición que ya pasó la verificación del secreto.

    Vercel sobrescribe ``x-real-ip`` y ``x-forwarded-for`` con la IP pública
    del visitante antes de reenviar a un origen externo; el prefetch SSR copia
    el ``x-real-ip`` que recibió. Por detrás, Cloudflare y Render **añaden**
    saltos a ``X-Forwarded-For`` sin tocar el primero, así que ``x-real-ip`` es
    la fuente y el primer salto de ``X-Forwarded-For`` el respaldo.
    """
    return _ip_normalizada(request.headers.get("x-real-ip")) or _ip_normalizada(
        request.headers.get("x-forwarded-for")
    )


def _trusted_client_ip(request: HTTPConnection) -> str:
    """Extrae la IP real del cliente validando proxies de confianza.

    Primero, la opción B del RFC 2026-10-24: si la petición trae en
    :data:`CABECERA_SECRETO_ORIGEN` uno de los secretos aceptados
    (``API_ORIGIN_SECRET`` o ``API_ORIGIN_SECRET_PREVIOUS``), pasó por Vercel y
    la IP es la del visitante (:func:`_ip_del_visitante`). Sin secreto, con uno
    que no casa o sin una IP válida, se sigue como antes.

    Después, solo honra ``X-Forwarded-For`` si la conexión TCP directa viene de
    una IP en ``FORWARDED_ALLOW_IPS`` (configurado en settings). Esto evita que
    un cliente externo inyecte una IP falsa en la cabecera y eluda el
    rate-limit basado en IP.

    Returns:
        IP del cliente (string). Nunca lanza — devuelve "unknown" ante errores.
    """
    try:
        from config import settings

        if _origen_acreditado(request, _secretos_de_origen(settings)):
            visitante = _ip_del_visitante(request)
            if visitante:
                return visitante

        allowed_proxies: set[str] = {
            ip.strip()
            for ip in getattr(settings, "FORWARDED_ALLOW_IPS", "127.0.0.1").split(",")
            if ip.strip()
        }
        direct_ip = request.client.host if request.client else None

        def _is_trusted_proxy(ip: str) -> bool:
            if "*" in allowed_proxies:
                return False
            try:
                candidate = ipaddress.ip_address(ip)
                return any(
                    candidate in ipaddress.ip_network(value, strict=False)
                    for value in allowed_proxies
                )
            except ValueError:
                return ip in allowed_proxies

        if "*" in allowed_proxies:
            # Semántica "un salto de confianza" para PaaS (Render): el único
            # peer TCP posible es el proxy de la plataforma, que APPENDEA la IP
            # real del cliente al final de X-Forwarded-For. El último hop es
            # por tanto fiable; los de la izquierda los escribe el cliente.
            # Hasta 2026-08 este caso devolvía request.client.host — que
            # uvicorn, honrando el mismo FORWARDED_ALLOW_IPS="*", ya había
            # reescrito con el hop MÁS A LA IZQUIERDA (spoofeable): el
            # rate-limit por IP y el allowlist de /metrics se alimentaban de
            # una IP elegida por el cliente (RFC-051).
            forwarded = request.headers.get("X-Forwarded-For", "")
            if forwarded:
                last_hop = forwarded.split(",")[-1].strip()
                if last_hop:
                    return last_hop
            return direct_ip or "unknown"

        if direct_ip and _is_trusted_proxy(direct_ip):
            # Petición viene de un proxy de confianza — honrar XFF
            forwarded = request.headers.get("X-Forwarded-For", "")
            if forwarded:
                # Recorremos la cadena desde el proxy más cercano. Solo las
                # IPs de proxies configurados son fiables; la primera no
                # confiable es el cliente visto por nuestra infraestructura.
                for hop in reversed([part.strip() for part in forwarded.split(",")]):
                    if hop and not _is_trusted_proxy(hop):
                        return hop
        return direct_ip or "unknown"
    except Exception:
        return "unknown"


def _client_key(request: HTTPConnection) -> str:
    """Identifica al cliente por IP verificada; la API-Key solo cuenta si está viva.

    Un bucket por API-Key permitiría eludir el límite rotando claves, así que la
    cuota se ancla a la IP: el recurso caro de falsificar. Solo una clave que
    existe y está activa abre cubo propio (ver :func:`_tier_bucket`); una
    inventada se cuenta aquí, como si no trajera cabecera.
    La IP se obtiene a través de ``_trusted_client_ip``, que solo honra
    ``X-Forwarded-For`` si la petición viene de un proxy de confianza. Una IPv6
    se agrupa por su /64 (:func:`services.rate_limiting.ip_de_cuota`): quien
    tiene un prefijo elige 2^64 direcciones y cada una estrenaría cuota.
    """
    ip = ip_de_cuota(_trusted_client_ip(request))
    return f"ip:{ip}"


# ─────────────── Correlation-ID + access log + coste (E7) ────────────────


def _registrar_acceso(conexion: HTTPConnection, scope: Scope, status_code: int, dt: float) -> None:
    """Línea ``http_request`` del access log."""
    # Usar el path template de la ruta (e.g. "/licitaciones/{id}") en lugar
    # del path crudo ("/licitaciones/123") para evitar cardinalidad explosiva
    # en métricas Prometheus cuando los IDs forman parte de la URL. Con el
    # prefijo del include_router, que `scope["route"].path` ya no trae desde
    # fastapi 0.137 (api/rutas.py).
    path = plantilla_de_ruta(scope) or scope["path"]
    # Usar hash prefix en lugar de los primeros caracteres del API key
    # para evitar reducir el espacio de brute-force en los logs.
    raw_key = conexion.headers.get("x-api-key") or ""
    key_prefix = hashlib.sha256(raw_key.encode()).hexdigest()[:12] if raw_key else "-"
    client_ip = _trusted_client_ip(conexion)

    log.info(
        "http_request",
        method=scope["method"],
        path=path,
        status=status_code,
        duration_ms=round(dt * 1000, 1),
        key_prefix=key_prefix,
        client_ip=client_ip,
    )


class ObservabilityMiddleware:
    """Correlation-ID, access log y coste estimado de cada request, en una capa.

    Eran tres ``BaseHTTPMiddleware`` contiguos (``correlation_id_middleware`` →
    ``AccessLogMiddleware`` → ``CostTrackingMiddleware``), cada uno con su task
    group y su relé del cuerpo. Hacían tres cosas en el mismo instante de la
    misma petición; juntas ocupan el mismo sitio del stack y el orden efectivo
    no cambia (ver ``api.app.register_middlewares``).

    **Correlation-ID.** Toma ``X-Correlation-Id`` de la petición o genera un
    uuid4, limpia los contextvars de structlog y lo vincula: lo llevan los logs
    de toda la petición —los de los handlers y los de los hilos del threadpool,
    que heredan el contexto— y vuelve en la cabecera de la respuesta.

    **Access log** (``http_request``): método, path (la plantilla de la ruta, no
    el path crudo), status, duración en ms, prefijo del hash de la API key y la
    IP que decide :func:`_trusted_client_ip`. Las métricas RED las gestiona
    ``prometheus-fastapi-instrumentator`` (inicializado en ``api.app``).

    **Coste** (``api_cost_estimate_total{operation}``): un coste base de 0.0001
    USD más un factor proporcional a la duración, publicado en micros (USD *
    1e6) para evitar problemas de precisión float en el TSDB. Permite a Finance
    ver de un vistazo qué endpoints son los más caros.

    **Cuándo se mide.** Al salir ``http.response.start``, no al terminar el
    cuerpo: es lo que medía ``BaseHTTPMiddleware``, cuyo ``call_next`` vuelve en
    cuanto llegan las cabeceras. En un SSE es el tiempo hasta la primera
    respuesta; medir hasta el final daría duraciones de horas y retrasaría la
    línea de log hasta que el cliente cerrara.

    **Excepciones.** Si la app lanza antes de empezar a responder se registra un
    500 y la excepción sigue hacia arriba intacta (la convierte en respuesta el
    ``ServerErrorMiddleware`` de Starlette, como antes).
    """

    def __init__(
        self,
        app: ASGIApp,
        *,
        base_usd: float = 0.0001,
        per_second_usd: float = 0.001,
    ) -> None:
        self.app = app
        self._base = base_usd
        self._per_s = per_second_usd

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        conexion = HTTPConnection(scope)
        correlation_id = conexion.headers.get("x-correlation-id") or str(uuid.uuid4())
        # Limpiar y bindear variables de contexto structlog para esta request
        clear_contextvars()
        bind_contextvars(correlation_id=correlation_id)

        t0 = time.monotonic()
        registrada = False

        def registrar(status_code: int) -> None:
            nonlocal registrada
            if registrada:
                return
            registrada = True
            dt = time.monotonic() - t0
            self._registrar_coste(scope, dt)
            _registrar_acceso(conexion, scope, status_code, dt)

        async def enviar(message: Message) -> None:
            if message["type"] == "http.response.start":
                registrar(int(message["status"]))
                # Sobre una copia: la lista puede ser la `raw_headers` de un
                # objeto `Response` que alguien reutilice entre peticiones.
                cabeceras = MutableHeaders(raw=list(message.get("headers", [])))
                cabeceras["X-Correlation-Id"] = correlation_id
                message = {**message, "headers": cabeceras.raw}
            await send(message)

        try:
            await self.app(scope, receive, enviar)
        finally:
            # Solo cuenta si la app salió sin empezar a responder: lanzó, o
            # volvió sin respuesta. Es el status que registraba el access log.
            registrar(500)

    def _registrar_coste(self, scope: Scope, dt: float) -> None:
        usd = self._base + (dt * self._per_s)
        try:
            from observability.runtime_metrics import api_cost_estimate_total

            # Usar route template para evitar cardinalidad explosiva
            op = plantilla_de_ruta(scope) or "unmatched"
            api_cost_estimate_total.labels(operation=op).inc(int(usd * 1e6))
        except Exception:
            log.debug("api_cost_estimate_failed", exc_info=True)
