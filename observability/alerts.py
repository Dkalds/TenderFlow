"""Envío de alertas por email o al log estructurado.

El transporte vive en :mod:`observability.mailer` (``EMAIL_BACKEND``: ``smtp``,
``resend``, ``postmark`` o ``console``; ver
``docs/runbooks/correo-transaccional.md``). Este módulo conserva la API que
usan los llamantes —:func:`notify`, :func:`enviar_email_transaccional`,
:func:`_send_smtp`— y el contrato de fallo, el log y la métrica de entrega.
:func:`notify` admite además deduplicación opcional por clave con ventana de
cooldown (``dedup_key``/``cooldown_s``), apoyada en ``db.job_locks``.

Variables de entorno necesarias para el backend ``smtp`` (el default):

- ``ALERT_EMAIL_TO``       : destinatario, p.ej. avisos@example.com
- ``ALERT_SMTP_USER``      : cuenta remitente, p.ej. avisos@example.com
- ``ALERT_SMTP_PASSWORD``  : contraseña de aplicación de Google (16 chars)
- ``ALERT_SMTP_HOST``      : servidor SMTP  (default: smtp.gmail.com)
- ``ALERT_SMTP_PORT``      : puerto STARTTLS (default: 587)
- ``ALERT_MIN_LEVEL``      : ``info`` | ``warn`` | ``error`` (default: ``warn``)

Si las variables no están definidas las alertas solo se escriben al log.

Cómo obtener la contraseña de aplicación de Gmail
--------------------------------------------------
1. Activa la verificación en 2 pasos en tu cuenta Google.
2. Ve a https://myaccount.google.com/apppasswords
3. Crea una nueva contraseña para "Correo" / "Otro (nombre personalizado)".
4. Copia los 16 caracteres y ponlos en ALERT_SMTP_PASSWORD.
"""

from __future__ import annotations

import json
import textwrap
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from enum import IntEnum
from html import escape as _escape_html
from typing import TYPE_CHECKING, Final, Literal, Protocol

from observability.logging import get_logger
from observability.ops_events import record_event

if TYPE_CHECKING:
    from observability.mailer import RespetoSupresion, TipoCorreo

log = get_logger(__name__)


class _AcquireLock(Protocol):
    def __call__(self, name: str, *, ttl_seconds: int = ..., holder: str = ...) -> bool: ...


class _ReleaseLock(Protocol):
    def __call__(self, name: str, *, holder: str = ...) -> bool: ...


class _ReleaseManyLocks(Protocol):
    def __call__(self, names: Sequence[str], *, holder: str = ...) -> int: ...


@dataclass(frozen=True)
class _CooldownLocks:
    acquire: _AcquireLock
    release: _ReleaseLock
    release_many: _ReleaseManyLocks


_cooldown_locks: _CooldownLocks | None = None


def register_cooldown_locks(
    *,
    acquire: _AcquireLock | None = None,
    release: _ReleaseLock | None = None,
    release_many: _ReleaseManyLocks | None = None,
) -> _CooldownLocks | None:
    """Registra los locks de cooldown para :func:`notify` (inversión de capa).

    Invierte ``observability/alerts.py -> db.job_locks``: ``db/job_locks.py``
    registra sus wrappers al importarse. Llamarla sin colaboradores (todos
    ``None``) limpia el registro. Devuelve el registro anterior.
    """
    global _cooldown_locks
    anterior = _cooldown_locks
    if acquire is None and release is None and release_many is None:
        _cooldown_locks = None
        return anterior
    if acquire is None or release is None or release_many is None:
        raise ValueError(
            "register_cooldown_locks requiere los tres colaboradores "
            "(acquire, release, release_many) o ninguno"
        )
    _cooldown_locks = _CooldownLocks(
        acquire=acquire,
        release=release,
        release_many=release_many,
    )
    return anterior


#: Qué pasó con una llamada a :func:`notify`. ``"fallida"`` es que pasó los filtros y
#: el correo no salió, también cuando no hay buzón configurado; el porqué lo cuentan el
#: log de :func:`_entregar_email` y ``alert_delivery_failed_total``.
ResultadoAlerta = Literal["enviada", "fallida", "suprimida_nivel", "suprimida_cooldown"]

#: Evento de ``ops_events`` de cada aviso al operador; su ``detail`` es
#: ``{nivel, titulo, clave, resultado}``. Lo lee ``services/avisos_operador.py``.
AVISO_OPERADOR: Final = "aviso_operador"

# Deduplicación de ``notify(dedup_key=..., cooldown_s=...)`` sin tabla nueva:
# reutiliza ``db.job_locks`` con el truco de
# ``scheduler/pipeline_pasos_impl.py::_run_periodic`` —un lock que no se libera es
# una ventana temporal—. Un solo holder para todas las claves basta porque
# ``acquire`` no mira el holder mientras el lock está vigente: su ``ON CONFLICT
# … WHERE expires_at <= now`` solo cede un lock caducado, así que el mismo
# holder reintentando dentro del TTL recibe ``False``, que es la supresión. El
# prefijo separa estas ventanas de los locks de jobs en el listado de
# ``scheduler/healthcheck.py``.
_COOLDOWN_HOLDER = "observability.alerts"
_COOLDOWN_PREFIJO = "alert:"

#: Ventana de silencio de un monitor diario cuya condición persiste. El de
#: drift del modelo de baja mandaba el mismo correo ERROR cada día (run de
#: ``ml-scoring.yml`` del 2026-09-24) y el de calibración un WARN diario: el
#: mismo aviso cada mañana enseña a no leerlo, y el día que diga algo nuevo
#: tampoco se lee. Siete días lo dejan en recordatorio semanal mientras dure;
#: las claves de esos monitores llevan la severidad, así que una escalada
#: warn→crit sale al momento.
COOLDOWN_MONITOR_DIARIO_S: Final = 7 * 24 * 60 * 60

#: Ventana de un aviso de operación que se reevalúa en cada pasada (un paso del
#: cierre que falla, un healthcheck degradado): sale la primera vez y, mientras
#: siga igual, un recordatorio al día. Del 2026-09-29 al 2026-10-03 ``ml_scoring``
#: falló en catorce pasadas seguidas y cada una mandó su correo, más el del
#: healthcheck: una docena al día diciendo lo mismo, y nadie abrió el que
#: importaba.
#:
#: 22 h y no 24: la pasada cae cada día a la misma hora con minutos de holgura,
#: y con 24 h justas la del día siguiente llegaría antes de que caduque la
#: ventana — el recordatorio «diario» se iría a la pasada de cuatro horas después.
COOLDOWN_RECORDATORIO_DIARIO_S: Final = 22 * 60 * 60


class AlertLevel(IntEnum):
    INFO = 10
    WARN = 20
    ERROR = 30
    CRITICAL = 40


_LEVEL_NAMES = {
    "info": AlertLevel.INFO,
    "warn": AlertLevel.WARN,
    "warning": AlertLevel.WARN,
    "error": AlertLevel.ERROR,
    # "crit" lo emite scheduler/drift_monitor.py; sin esta entrada caía al
    # default WARN y un drift crítico se degradaba a aviso en silencio.
    "crit": AlertLevel.CRITICAL,
    "critical": AlertLevel.CRITICAL,
}

_LEVEL_COLORS = {
    AlertLevel.INFO: "#36a64f",
    AlertLevel.WARN: "#e6a817",
    AlertLevel.ERROR: "#e04e4e",
    AlertLevel.CRITICAL: "#8b0000",
}

_LEVEL_EMOJI = {
    AlertLevel.INFO: "\u2139\ufe0f",
    AlertLevel.WARN: "\u26a0\ufe0f",
    AlertLevel.ERROR: "\u274c",
    AlertLevel.CRITICAL: "\U0001f6a8",
}


def _min_level() -> AlertLevel:
    from config import settings

    raw = settings.ALERT_MIN_LEVEL.lower()
    return _LEVEL_NAMES.get(raw, AlertLevel.WARN)


def _contar_fallo_entrega(motivo: str) -> None:
    """Suma uno a ``alert_delivery_failed_total`` sin poder fallar.

    Va envuelto en su propio ``try`` porque este módulo no puede propagar nada
    (ver :func:`_entregar_email`): sería absurdo que el contador que existe para
    hacer visible un canal roto fuese, él mismo, capaz de romper al llamante.
    """
    try:
        from observability.runtime_metrics import alert_delivery_failed_total

        alert_delivery_failed_total.labels(canal="email", motivo=motivo).inc()
    except Exception:  # pragma: no cover — métrica best-effort
        log.debug("alert_delivery_metric_unavailable", motivo=motivo)


def _build_html(level: AlertLevel, title: str, body: str, context: dict[str, object]) -> str:
    color = _LEVEL_COLORS[level]
    emoji = _LEVEL_EMOJI[level]
    # Todo lo que llega de fuera se escapa: el título, el cuerpo y el contexto
    # llevan texto de terceros (el formulario público de acceso, títulos y
    # empresas del feed de licitaciones, mensajes de `client-error`) y el correo
    # sale con el remitente legítimo, así que un `<a href>` inyectado sería un
    # enlace de phishing con la firma de Outvey.
    title = _escape_html(title)
    body = _escape_html(body)
    ctx_rows = "".join(
        f"<tr><td style='padding:4px 12px 4px 0;color:#555;font-weight:bold'>"
        f"{_escape_html(str(k))}</td>"
        f"<td style='padding:4px 0'>{_escape_html(str(v))}</td></tr>"
        for k, v in context.items()
    )
    ctx_table = (
        f"<table style='margin-top:12px;border-collapse:collapse'>{ctx_rows}</table>"
        if ctx_rows
        else ""
    )
    return textwrap.dedent(f"""\
        <!DOCTYPE html>
        <html><body style="font-family:Arial,sans-serif;max-width:600px;margin:0 auto">
          <div style="border-left:4px solid {color};padding:12px 16px;
                      background:#fafafa;border-radius:4px">
            <h2 style="margin:0 0 8px;color:{color}">{emoji} {title}</h2>
            <p style="margin:0;color:#333;white-space:pre-wrap">{body}</p>
            {ctx_table}
          </div>
          <p style="font-size:11px;color:#aaa;margin-top:16px">
            Outvey · alerta automática · nivel {level.name}
          </p>
        </body></html>
    """)


def _entregar_email(
    *,
    recipient: str,
    subject: str,
    texto: str,
    html: str,
    evento: str = "alert_email",
    etiqueta_destino: str = "ALERT_EMAIL_TO",
    destino_log: str | None = None,
    unsubscribe_url: str | None = None,
    tags: Sequence[str] = (),
    supresion: RespetoSupresion = "nada",
    tipo: TipoCorreo = "otro",
) -> bool:
    """Entrega un email por el backend configurado. Devuelve si salió de aquí.

    Punto único de entrada al correo del proyecto: lo comparten las alertas de
    operación (:func:`_send_smtp`) y los emails de producto
    (:func:`enviar_email_transaccional`). El transporte —SMTP, Resend, Postmark
    o consola, según ``EMAIL_BACKEND``— vive en :mod:`observability.mailer`;
    aquí quedan el contrato de fallo, el log y la métrica, que es lo que los
    llamantes y sus tests conocen. ``unsubscribe_url`` pone los encabezados
    ``List-Unsubscribe`` (RFC 8058) y ``tags`` etiqueta el envío en el ESP.

    **Nunca propaga.** Un buzón mal configurado o un SMTP caído no pueden
    tumbar a quien llama: los dos usos son efectos secundarios de una operación
    que ya salió bien (una alerta que describe algo ya ocurrido, o un correo que
    acompaña a un cambio de estado ya escrito en la base). El valor de retorno
    existe para que el llamante lo registre, no para que reintente aquí.

    Lo que cambia con S6.3: no propagar no puede significar *no dejar rastro
    agregable*. Cada camino de fallo incrementa ``alert_delivery_failed_total``
    antes de devolver ``False``. Sin ese contador, un ``ALERT_SMTP_PASSWORD``
    caducado dejaba de enviar alertas en silencio — los llamantes descartan el
    booleano, así que el único rastro era un ``log.warning`` que nadie agrega. El
    canal que avisa de todo lo demás era el único del que no avisaba nadie.

    ``evento`` prefija los eventos de log —``alert_email`` mantiene los nombres
    que ya existían (``alert_email_sent``…) para no romper lo que los busque— y
    ``etiqueta_destino`` nombra de dónde salió el destinatario, que no es el
    mismo sitio en los dos usos.

    ``destino_log`` es **lo que se escribe en el log** en lugar de la dirección.
    Existe porque los dos usos tienen destinatarios de naturaleza distinta: el de
    las alertas es ``ALERT_EMAIL_TO``, una constante de configuración que sí
    puede registrarse entera, mientras que el del correo de producto es una
    persona física y su dirección es un dato personal. Sin este parámetro, este
    ``log.info`` contradecía en el log del transporte la promesa que
    ``services/solicitudes_acceso.py::notificar_acceso_concedido`` cumple en el
    suyo ("se registra si salió y a qué dominio, NUNCA la dirección completa"),
    y ningún test lo veía porque el del servicio mockea el transporte entero.

    ``supresion`` es la parte de la lista de supresión que corta el correo
    (:data:`observability.mailer.RespetoSupresion`). Las alertas no la miran:
    callar el único canal de operación por un rebote sería perderlas todas.
    """
    from observability.mailer import Mensaje, enviar

    destino = recipient.strip()
    if not destino:
        log.debug("alert_smtp_not_configured", missing=[etiqueta_destino])
        _contar_fallo_entrega("not_configured")
        return False

    resultado = enviar(
        Mensaje(
            to=destino,
            subject=subject,
            text=texto,
            html=html,
            tags=list(tags),
            unsubscribe_url=unsubscribe_url,
            supresion=supresion,
            tipo=tipo,
        )
    )
    if resultado.motivo == "suppressed":
        # No es un fallo de entrega: el mailer ya dejó `mailer_suppressed`.
        return False
    if resultado.ok:
        log.info(
            f"{evento}_sent",
            to=destino if destino_log is None else destino_log,
            subject=subject,
            backend=resultado.backend,
            provider_id=resultado.provider_id,
        )
        return True

    # Los nombres de evento (`*_failed`, `*_network_error`) y las etiquetas de
    # la métrica (`smtp`, `network`, `not_configured`) son los que ya existían;
    # `provider` e `invalid` son nuevos y solo aparecen con los backends HTTP.
    motivo = resultado.motivo or "unknown"
    if motivo == "not_configured":
        log.debug("alert_smtp_not_configured", backend=resultado.backend, error=resultado.error)
    elif motivo == "network":
        log.warning(f"{evento}_network_error", backend=resultado.backend, error=resultado.error)
    else:
        log.warning(
            f"{evento}_failed", backend=resultado.backend, motivo=motivo, error=resultado.error
        )
    _contar_fallo_entrega(motivo)
    return False


def enviar_email_transaccional(
    *,
    to_addr: str,
    subject: str,
    texto: str,
    html: str,
    unsubscribe_url: str | None = None,
    tags: Sequence[str] = (),
    supresion: RespetoSupresion = "todo",
    tipo: TipoCorreo = "otro",
) -> bool:
    """Envía un email **de producto** a una persona, no una alerta de operación.

    ``tipo`` dice qué correo es: es lo único que queda escrito si no sale.

    Por defecto lo corta toda la lista de supresión. Quien manda algo que la
    persona acaba de pedir pasa ``supresion="rebote"``, y el correo que verifica
    el buzón, ``"nada"`` (ver :data:`observability.mailer.RespetoSupresion`).

    ``unsubscribe_url`` es la URL de baja del correo (la del pie del digest):
    cuando viene, el mensaje sale con ``List-Unsubscribe`` y
    ``List-Unsubscribe-Post`` para que el cliente de correo ofrezca «Cancelar
    suscripción» en vez de «Marcar como spam». ``tags`` etiqueta el envío en
    el proveedor cuando ``EMAIL_BACKEND`` es un ESP.

    Existe porque :func:`notify` no sirve para esto por tres motivos, y los tres
    se notan en el buzón de quien lo recibe: el asunto sale como
    ``[Outvey] [WARN] …``, el cuerpo va envuelto en la plantilla de alerta
    con su franja de color y su pie de "alerta automática", y el envío está
    sujeto a ``ALERT_MIN_LEVEL`` —o sea que un correo dirigido a una persona
    podría no salir según cómo esté configurado el umbral de las alertas de
    infraestructura, que no tiene nada que ver.

    Comparte backend y remitente con las alertas a propósito: el proyecto tiene
    un solo remitente (``EMAIL_FROM``, o la cuenta SMTP si está vacío) y un
    segundo juego de variables sería configuración nueva para un beneficio que
    hoy no existe. Si algún día el correo de producto necesita su propio
    remitente, este es el punto donde cambiarlo.

    Al log va **el dominio y no la dirección**: aquí el destinatario es una
    persona, no un buzón de operación, y el dominio basta para diagnosticar un
    correo corporativo que rebota. En GitHub Actions no va ni eso ni el asunto:
    ese log es público (:mod:`observability.logging`).
    """
    return _entregar_email(
        recipient=to_addr,
        subject=subject,
        texto=texto,
        html=html,
        evento="email_producto",
        etiqueta_destino="destinatario",
        destino_log=to_addr.rpartition("@")[2] or "desconocido",
        unsubscribe_url=unsubscribe_url,
        tags=tags,
        supresion=supresion,
        tipo=tipo,
    )


def _send_smtp(
    level: AlertLevel,
    title: str,
    body: str,
    context: dict[str, object],
    *,
    to_addr: str | None = None,
) -> bool:
    """Envía la alerta por el backend de correo configurado (``EMAIL_BACKEND``).

    Conserva el nombre histórico: es lo que parchean los tests y lo que buscan
    los llamantes, y con ``EMAIL_BACKEND=smtp`` (el default) sigue siendo
    literalmente cierto.

    ``to_addr`` sobreescribe la variable de entorno ``ALERT_EMAIL_TO``
    cuando se especifica (útil para notificaciones por destinatario).

    Devuelve si el correo salió (el booleano de :func:`_entregar_email`):
    :func:`notify` lo usa para no gastar una ventana de cooldown en un envío
    que no llegó a salir.
    """
    from config import settings

    return _entregar_email(
        recipient=(to_addr or settings.ALERT_EMAIL_TO or ""),
        subject=f"[Outvey] [{level.name}] {title}",
        texto=body,
        html=_build_html(level, title, body, context),
        # Con destinatario propio es un aviso a una persona (la watchlist inmediata).
        tipo="aviso" if to_addr else "operacion",
    )


def _abrir_ventanas(locks: _CooldownLocks, nombres: Sequence[str], cooldown_s: int) -> list[str]:
    """Las ventanas que quedan abiertas a nombre de esta alerta; vacía si se calla."""

    def abrir(nombre: str) -> bool:
        return locks.acquire(nombre, ttl_seconds=cooldown_s, holder=_COOLDOWN_HOLDER)

    en_ventana = [n for n in nombres if not abrir(n)]
    if len(en_ventana) == len(nombres):
        return []
    if en_ventana:
        locks.release_many(en_ventana, holder=_COOLDOWN_HOLDER)
        for nombre in en_ventana:
            abrir(nombre)
    return list(nombres)


def _soltar_ventana(nombre: str) -> None:
    """Devuelve la ventana de cooldown de una alerta cuyo correo no salió.

    Mismo motivo por el que ``_run_periodic`` suelta su lock cuando el paso
    falla: un SMTP caído un día no puede callar la alerta el resto de la semana.
    Nunca propaga, como todo lo que cuelga de :func:`notify`.
    """
    locks = _cooldown_locks
    if locks is None:
        log.debug("alert_cooldown_locks_not_registered", lock=nombre)
        return
    try:
        locks.release(nombre, holder=_COOLDOWN_HOLDER)
    except Exception as exc:
        log.warning("alert_cooldown_release_failed", lock=nombre, error=str(exc))


def cerrar_ventanas(dedup_keys: Iterable[str]) -> None:
    """Cierra las ventanas de cooldown de avisos cuya condición ya no se da.

    Es la otra mitad de ``notify(dedup_key=…)`` para lo que se **recupera**: sin
    esto, un paso que falla, se arregla y vuelve a romperse dentro de la misma
    ventana se quedaría callado hasta que caducara, y un incidente nuevo
    pasaría por repetición del anterior. Los monitores diarios no lo necesitan
    —su clave lleva la severidad y su ventana es un recordatorio—; el cierre de
    la pasada sí, porque sabe qué pasos acaban de terminar bien.

    Un solo viaje a la BD para todas las claves, y nunca propaga: que no se
    pueda cerrar una ventana cuesta, como mucho, un aviso que llega tarde.
    """
    nombres = [f"{_COOLDOWN_PREFIJO}{clave}" for clave in dedup_keys]
    if not nombres:
        return
    locks = _cooldown_locks
    if locks is None:
        log.debug("alert_cooldown_locks_not_registered", locks=len(nombres))
        return
    try:
        locks.release_many(nombres, holder=_COOLDOWN_HOLDER)
    except Exception as exc:
        log.warning("alert_cooldown_release_failed", locks=len(nombres), error=str(exc))


def _guardar_aviso(
    level: AlertLevel, title: str, claves: Sequence[str], resultado: ResultadoAlerta
) -> None:
    """Deja el aviso en ``ops_events``, sin su cuerpo ni su contexto."""
    record_event(
        AVISO_OPERADOR,
        detail=json.dumps(
            {
                "nivel": level.name.lower(),
                "titulo": title,
                "clave": ",".join(claves) or None,
                "resultado": resultado,
            },
            ensure_ascii=False,
        ),
    )


def notify(
    level: AlertLevel | str,
    title: str,
    body: str = "",
    *,
    to_addr: str | None = None,
    dedup_key: str | Sequence[str] | None = None,
    cooldown_s: int | None = None,
    cuerpo_en_log: bool = True,
    **context: object,
) -> ResultadoAlerta:
    """Envía una alerta. Seguro de llamar sin configuración (solo loguea).

    ``level`` puede ser un enum ``AlertLevel`` o cadena (``info``/``warn``/
    ``error``/``critical``).

    ``cuerpo_en_log=False`` deja el cuerpo solo en el correo: los logs de Actions
    son públicos.

    ``to_addr`` sobreescribe el destinatario de ``ALERT_EMAIL_TO`` del entorno. Ese
    correo es de una persona, así que su cuerpo nunca va al log.

    ``dedup_key`` y ``cooldown_s``, **los dos**, callan las repeticiones: la
    primera alerta con esa clave sale y abre una ventana de ``cooldown_s``
    segundos en ``db.job_locks``; las siguientes con la misma clave se
    descartan hasta que caduque (log ``alert_suppressed_cooldown``). Es para
    monitores que evalúan a diario una condición que persiste. La clave tiene
    que cambiar cuando cambia lo que la alerta dice —p. ej. llevar la
    severidad, para que una escalada salga al momento— y no incluye el
    destinatario: si ``to_addr`` varía, va en la clave. Sin alguno de los dos,
    el comportamiento de siempre.

    Con **varias** claves —un correo que resume varios asuntos— sale si alguno no
    está en ventana, y al salir las renueva todas: que la lista encoja no es noticia.

    La ventana se abre **después** del filtro de ``ALERT_MIN_LEVEL``: una
    alerta que no iba a salir no puede gastar la ventana de la que sí. Se
    suelta si el correo no llega a salir (:func:`_soltar_ventana`); sin correo
    configurado eso es siempre, y está bien: sin buzón no hay nada que saturar.
    Y si la tabla de locks no responde, la alerta sale igual y lo deja en un
    warning (fail-open): un aviso repetido es un fastidio, uno perdido es el
    fallo que este módulo existe para evitar.

    Devuelve lo que pasó (:data:`ResultadoAlerta`). Los llamantes de siempre lo
    ignoran; los monitores lo publican en su resultado.

    Lo que pasa el filtro de nivel queda además en ``ops_events``
    (:data:`AVISO_OPERADOR`), salga o no el correo. Con ``to_addr`` no: ese correo es
    de una persona y su título habla de sus reglas.
    """
    if isinstance(level, str):
        level = _LEVEL_NAMES.get(level.lower(), AlertLevel.WARN)

    if level < _min_level():
        return "suprimida_nivel"

    cuerpo_en_log = cuerpo_en_log and to_addr is None
    claves = [dedup_key] if isinstance(dedup_key, str) else list(dedup_key or ())
    # Con ``cuerpo_en_log=False`` la clave nombra lo mismo que el cuerpo calla.
    claves_visibles = claves if cuerpo_en_log else []
    ventanas: list[str] = []
    if claves and cooldown_s:
        locks = _cooldown_locks
        if locks is None:
            log.warning(
                "alert_cooldown_unavailable",
                dedup_key=dedup_key,
                error="cooldown locks not registered",
            )
        else:
            nombres = [f"{_COOLDOWN_PREFIJO}{clave}" for clave in claves]
            try:
                ventanas = _abrir_ventanas(locks, nombres, cooldown_s)
            except Exception as exc:
                log.warning("alert_cooldown_unavailable", dedup_key=dedup_key, error=str(exc))
            else:
                if not ventanas:
                    log.info(
                        "alert_suppressed_cooldown",
                        dedup_key=dedup_key,
                        cooldown_s=cooldown_s,
                        alert_title=title,
                    )
                    if to_addr is None:
                        _guardar_aviso(level, title, claves_visibles, "suprimida_cooldown")
                    return "suprimida_cooldown"

    log.log(
        {
            AlertLevel.INFO: 20,
            AlertLevel.WARN: 30,
            AlertLevel.ERROR: 40,
            AlertLevel.CRITICAL: 50,
        }[level],
        "alert",
        alert_title=title,
        alert_body=body if cuerpo_en_log else "(solo en el correo)",
        **context,
    )

    entregada = _send_smtp(level, title, body, context, to_addr=to_addr)
    if not entregada:
        for ventana in ventanas:
            _soltar_ventana(ventana)
    resultado: ResultadoAlerta = "enviada" if entregada else "fallida"
    if to_addr is None:
        _guardar_aviso(level, title, claves_visibles, resultado)
    return resultado
