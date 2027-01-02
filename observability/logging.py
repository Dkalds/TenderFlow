"""Logging estructurado con structlog + correlation IDs por run.

Uso típico::

    from observability import configure_logging, get_logger, bind_run_context

    configure_logging(json_logs=True)
    log = get_logger(__name__)
    bind_run_context(run_id="abc123", module="scraper")
    log.info("month_start", year=2026, month=4)

Cuando ``json_logs=False`` (interactivo), imprime en color para lectura humana.
"""

from __future__ import annotations

import logging
import re
import sys
import uuid
from collections.abc import MutableMapping
from types import TracebackType

import structlog
from structlog.contextvars import bind_contextvars, merge_contextvars

# ── Redacción de secretos ────────────────────────────────────────────────
_SENSITIVE_ENV_VARS = (
    "DATABASE_URL",  # DSN Postgres/Supabase con user:pass embebidos (ADR-016)
    "DASHBOARD_PASSWORD",
    "DASHBOARD_PASSWORD_HASH",
    "ALERT_SMTP_PASSWORD",
    "EMAIL_API_KEY",  # clave del ESP (Resend/Postmark) de observability/mailer.py
    "EMAIL_WEBHOOK_SECRET",  # firma de los webhooks de rebote del ESP
    "VAPID_PRIVATE_KEY",
    "GOOGLE_CLIENT_SECRET",
    "API_HMAC_SECRET",
    "SIGNING_KEY",
    "REDIS_PASSWORD",
    "GF_SECURITY_ADMIN_PASSWORD",
    "VIGIA_TURNOS_GITHUB_TOKEN",
    "VIGIA_TURNOS_APP_PRIVATE_KEY",
    "ROTACION_GITHUB_TOKEN",
    "SUPABASE_ACCESS_TOKEN",
    "VERCEL_TOKEN",
)

# Password embebida en un DSN Postgres/Supabase (el tramo entre el ':' del usuario
# y el '@' del host). Se redacta aunque el DSN no coincida con el valor cacheado en
# env (p.ej. reformateado por psycopg/SQLAlchemy dentro de un mensaje de error).
# Con o sin driver: SQLAlchemy construye `postgresql+psycopg://…`.
_DSN_PASSWORD_RE = re.compile(r"(postgres(?:ql)?(?:\+[\w.]+)?://[^:/?#@\s]+:)[^@/?#\s]+(@)")


def redact_dsn(text: str) -> str:
    """Redacta la password embebida en DSNs Postgres/Supabase.

    Reemplaza por ``***`` la password (el tramo entre el ':' del usuario y el '@'
    del host). Conserva user/host/db (no secretos) para preservar utilidad de
    debug. Seguro sobre texto sin DSN (no-op).
    """
    return _DSN_PASSWORD_RE.sub(r"\1***\2", text)


# Claves de event_dict cuyo valor SIEMPRE se redacta (independiente del contenido).
_SENSITIVE_KEYS = frozenset(
    {
        "password",
        "passwd",
        "secret",
        "token",
        "auth_token",
        "api_key",
        "apikey",
        "authorization",
        "cookie",
    }
)

# Authentication and operational logs are broadly accessible during an
# incident. They must not become a secondary database of personal data.
_PERSONAL_KEYS = frozenset({"email", "recipient", "recipients"})
# A quién se escribe, de qué, y a qué empresas vigila. En Render ayuda a diagnosticar un
# correo que no llega; en GitHub Actions, donde corre el cierre de la pasada, el log lo lee
# cualquiera porque el repositorio es público, y diría quién es cliente y en qué trabaja.
_CUSTOMER_KEYS = frozenset(
    {"to", "to_dominio", "recipient_dominio", "domain", "dominio", "subject", "nifs"}
)
_EMAIL_RE = re.compile(r"(?<![\w.+-])[\w.+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}(?![\w.-])")
# `#` además de `?` y `&`: el enlace de recuperación de contraseña lleva el
# token en el fragmento (`…/restablecer-contrasena#token=…`) para que el
# navegador no se lo mande al servidor, y con `EMAIL_BACKEND=console` el cuerpo
# del correo —enlace incluido— se escribe entero en el evento `mailer_console`.
_URL_QUERY_SECRET_RE = re.compile(
    r"([?&#](?:access_)?(?:token|api[_-]?key|secret|signature|sig|password|auth|[tku])=)[^&#\s]+",
    re.IGNORECASE,
)
# El enlace del dossier de comité lleva su token en la ruta, en la web
# (`/compartido/…`) y en la API (`/api/v1/pursuits/compartido/…`).
_RUTA_CON_TOKEN_RE = re.compile(r"(/compartido/)[^/?#\s\"]+")

_REDACTED = "***REDACTED***"

# Parámetros de query que llevan una credencial y que la línea de acceso de
# uvicorn imprimiría en claro, porque escribe la ruta con su query: la clave
# del feed Atom (`?token=`) y el `code`/`state` de un solo uso del callback
# OAuth (2026-10-17 → 10-21 quedaron en los logs de Render). Se redactan en
# cualquier ruta; el nombre se conserva para que la línea siga sirviendo.
# `u`/`t` son el usuario y la firma del calendario ICS (`/exports/calendario.ics`)
# y `t`/`k` la firma y la clave de los enlaces de baja (`/notifications/baja`,
# `/watchlist/rules/baja`): bearer sin caducidad, así que tampoco en los logs.
_ACCESS_LOG_SECRET_PARAMS = ("token", "code", "state", "id_token", "access_token", "u", "t", "k")
# Anclado a `?`/`&`: `postal_code=` o `estado=` no casan.
_ACCESS_LOG_QUERY_SECRET_RE = re.compile(
    r"([?&](?:" + "|".join(_ACCESS_LOG_SECRET_PARAMS) + r")=)[^&\s\"]*",
    re.IGNORECASE,
)

# Cache de valores sensibles — se actualiza una única vez en configure_logging().
# Evita leer os.environ en cada evento de log.
_cached_sensitive_values: set[str] = set()
_redacted_keys = _SENSITIVE_KEYS | _PERSONAL_KEYS


def _load_redacted_keys() -> frozenset[str]:
    """Las claves que se redactan aquí: en un workflow, también las de clientes."""
    import os

    propias = _SENSITIVE_KEYS | _PERSONAL_KEYS
    return propias | _CUSTOMER_KEYS if os.environ.get("GITHUB_ACTIONS") == "true" else propias


def _load_sensitive_values() -> set[str]:
    """Lee los valores actuales de las env vars sensibles. Vacíos se ignoran."""
    import os

    values: set[str] = set()
    for var in _SENSITIVE_ENV_VARS:
        v = os.environ.get(var, "").strip()
        if v and len(v) >= 4:  # evita redactar strings triviales
            values.add(v)
    return values


def _redact_secrets(
    _logger: object, _method: str, event_dict: MutableMapping[str, object]
) -> MutableMapping[str, object]:
    """Procesador structlog que redacta valores sensibles en cada evento.

    Usa el cache de valores sensibles calculado en configure_logging() para
    evitar llamadas repetidas a os.environ en cada evento de log.
    """
    for key, value in list(event_dict.items()):
        if key.lower() in _redacted_keys:
            event_dict[key] = _REDACTED
        elif isinstance(value, str):
            exacto = value in _cached_sensitive_values
            event_dict[key] = _REDACTED if exacto else redact_text(value)
    return event_dict


def redact_text(value: str) -> str:
    """Redacta un texto libre con las mismas reglas que los valores de un evento.

    Valores de las variables sensibles, contraseñas de DSN, correos y secretos
    en la query o el fragmento de una URL, o en la ruta si es la de un dossier
    compartido. Es lo que hace :func:`_redact_secrets` con cada cadena del evento,
    y lo que hace :class:`_RedactingFormatter` con las trazas que imprime `logging`.
    """
    # Sustituir cualquier ocurrencia incrustada de un valor sensible (e.g. URLs con token)
    redacted = value
    for sv in _cached_sensitive_values:
        if sv in redacted:
            redacted = redacted.replace(sv, _REDACTED)
    # Redacta passwords en DSNs Postgres aunque no coincidan con un valor cacheado.
    redacted = redact_dsn(redacted)
    # Errores de proveedores y URLs de callback pueden incluir tanto emails
    # como tokens en query string; el log conserva el contexto no sensible.
    redacted = _EMAIL_RE.sub("<email-redacted>", redacted)
    redacted = _RUTA_CON_TOKEN_RE.sub(r"\1" + _REDACTED, redacted)
    return _URL_QUERY_SECRET_RE.sub(r"\1" + _REDACTED, redacted)


class _RedactingFormatter(logging.Formatter):
    """``Formatter`` de la salida de `logging` que pasa todo por el redactor.

    Lo que emite structlog ya llega redactado como mensaje, pero no todo lo que
    imprime este handler pasa por structlog:

    - ``log.exception(...)`` de structlog le entrega además ``exc_info`` a
      `logging`, que imprimía la traza debajo de la línea JSON **sin
      redactar**: el mensaje de la excepción salía con el correo y el token en
      claro en esa segunda copia (medido el 2026-10-09; backlog, recuperación
      de contraseña punto 8). El arreglo es aquí y no en cada llamada: había
      18 y vendrán más.
    - Las dependencias (uvicorn, httpx, psycopg…) escriben sus trazas con
      `logging` directamente.

    ``formatException`` y ``formatStack`` redactan lo que devuelven, y así la
    traza que `logging` cachea en ``record.exc_text`` ya queda limpia para
    cualquier otro handler. El **mensaje** no se toca: el de structlog ya es la
    línea JSON redactada, y pasarle otra vez las reglas de URL la rompería (el
    patrón de ``#token=`` se come hasta el siguiente espacio, y en JSON los
    saltos de línea van escapados). El mensaje propio de una dependencia queda
    como estaba.
    """

    def formatException(
        self,
        ei: tuple[type[BaseException], BaseException, TracebackType | None]
        | tuple[None, None, None],
    ) -> str:
        return redact_text(super().formatException(ei))

    def formatStack(self, stack_info: str) -> str:
        return redact_text(super().formatStack(stack_info))


def redact_query_credentials(text: str) -> str:
    """Sustituye el valor de los parámetros credenciales de una URL por ``[REDACTED]``.

    ``/callback?state=abc&code=xyz&scope=email`` →
    ``/callback?state=[REDACTED]&code=[REDACTED]&scope=email``. También el token
    que el dossier compartido lleva en la ruta.
    """
    text = _RUTA_CON_TOKEN_RE.sub(r"\1[REDACTED]", text)
    return _ACCESS_LOG_QUERY_SECRET_RE.sub(r"\1[REDACTED]", text)


class AccessLogQueryRedactor(logging.Filter):
    """Quita las credenciales de la query en la línea de acceso de uvicorn.

    uvicorn la emite con ``args = (cliente, método, ruta_con_query, versión,
    estado)``: se reescriben los argumentos, no el formato, para no depender de
    él. Un registro sin argumentos se redacta en el mensaje. Nunca descarta.
    """

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple) and record.args:
            record.args = tuple(
                redact_query_credentials(arg) if isinstance(arg, str) else arg
                for arg in record.args
            )
        elif not record.args and isinstance(record.msg, str):
            record.msg = redact_query_credentials(record.msg)
        return True


def install_access_log_redactor() -> None:
    """Instala :class:`AccessLogQueryRedactor` en ``uvicorn.access``. Idempotente.

    Es un filtro de logger, no de handler: vale con la configuración de logging
    de uvicorn, que aplica antes de importar la app y no quita filtros.
    """
    acceso = logging.getLogger("uvicorn.access")
    if not any(isinstance(f, AccessLogQueryRedactor) for f in acceso.filters):
        acceso.addFilter(AccessLogQueryRedactor())


def _detect_json_default() -> bool:
    """Por defecto JSON en entornos no-TTY (CI, Docker, systemd)."""
    from config import settings

    fmt = settings.LOG_FORMAT.lower()
    if fmt == "json":
        return True
    if fmt == "console":
        return False
    return not sys.stderr.isatty()


def configure_logging(
    *,
    level: str | int = "INFO",
    json_logs: bool | None = None,
) -> None:
    """Configura structlog + logging stdlib para toda la app.

    Idempotente: llamar múltiples veces es seguro.
    Actualiza el cache de valores sensibles para el processor de redacción.
    """
    global _cached_sensitive_values, _redacted_keys
    _cached_sensitive_values = _load_sensitive_values()
    _redacted_keys = _load_redacted_keys()
    if json_logs is None:
        json_logs = _detect_json_default()

    shared_processors: list[structlog.types.Processor] = [
        # Primero: un evento por debajo del nivel del logger se descarta antes
        # de sellarlo, redactarlo y renderizarlo. Sin esto, cada `log.debug`
        # suprimido costaba ~18 µs (medido 2026-10) —y los conectores emiten
        # uno por fila descartada, cientos de miles por pasada— para que luego
        # el logger de stdlib lo tirara igual.
        structlog.stdlib.filter_by_level,
        merge_contextvars,
        structlog.stdlib.add_log_level,
        structlog.stdlib.add_logger_name,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
        _redact_secrets,
    ]

    if json_logs:
        renderer: structlog.types.Processor = structlog.processors.JSONRenderer()
    else:
        renderer = structlog.dev.ConsoleRenderer(colors=sys.stderr.isatty())

    structlog.configure(
        processors=[*shared_processors, renderer],
        wrapper_class=structlog.stdlib.BoundLogger,
        logger_factory=structlog.stdlib.LoggerFactory(),
        cache_logger_on_first_use=True,
    )

    # Redirigir logs stdlib al formato estructurado
    handler = logging.StreamHandler(sys.stderr)
    handler.setFormatter(_RedactingFormatter("%(message)s"))
    root = logging.getLogger()
    root.handlers.clear()
    root.addHandler(handler)
    root.setLevel(level)

    install_access_log_redactor()


def get_logger(name: str | None = None) -> structlog.stdlib.BoundLogger:
    import typing

    return typing.cast(structlog.stdlib.BoundLogger, structlog.get_logger(name))


def bind_run_context(*, run_id: str | None = None, **kwargs: object) -> str:
    """Asocia un correlation_id y otros campos al contexto del thread.

    Si no se pasa ``run_id``, se genera uno nuevo (uuid4). Devuelve el run_id.
    """
    run_id = run_id or uuid.uuid4().hex[:12]
    bind_contextvars(run_id=run_id, **kwargs)
    return run_id
