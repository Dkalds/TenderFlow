"""Política de retención de datos — módulo del scheduler.

Extrae la lógica de ``scripts/retention_cleanup.py`` como módulo propio del
paquete ``scheduler`` para evitar el hack ``sys.path.insert`` que era necesario
para importar desde ``scripts/``.

El script CLI en ``scripts/retention_cleanup.py`` sigue funcionando y llama
esta función directamente.

Aquí vive la **política** (qué tabla, qué columna, qué plazo y por qué). La
purga —el SQL, los savepoints por tabla— vive en :mod:`db.retention` desde el
2026-10-25 (ADR-022, ratchet TID251).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from config.settings import settings
from db import audit
from db.retention import purgar_por_fecha
from observability.logging import get_logger

log = get_logger(__name__)


#: Meses que se conservan las solicitudes de acceso.
#:
#: **Es un plazo publicado, no una preferencia operativa**: el aviso legal lo
#: anuncia al visitante en el momento de la recogida
#: (`web/src/lib/legal.ts::LEGAL_MESES_RETENCION_SOLICITUDES`), que es lo que
#: exige el RGPD. Antes no había ninguno y el aviso lo decía —«hoy no existe un
#: borrado automático por plazo»—, que es honesto y no es cumplir.
#:
#: Los dos números tienen que coincidir; lo comprueba
#: `tests/test_retention_solicitudes.py`, porque una divergencia aquí convierte
#: el aviso en una promesa falsa sin que falle nada.
SOLICITUDES_ACCESO_RETENTION_MESES = settings.RETENTION_SOLICITUDES_ACCESO_MESES

# Columna de fecha por la que se purga cada tabla. Vive fuera de
# ``run_retention`` para que un test la pueda cotejar contra el schema real,
# que es lo que faltaba: hasta 2026-09 ``licitaciones_history`` apuntaba a
# ``changed_at`` y la columna se llama ``captured_at``. La purga aísla cada
# tabla y anota ``-1`` si falla, y hasta 2026-11 nadie convertía ese ``-1`` en
# un fallo del paso (hoy lo hace :func:`exigir_completa`), así que el
# ``UndefinedColumn`` se tragaba pasada tras pasada: esa retención no purgó
# nunca y el error salía a diario sin que nadie lo leyera como un error.
#
# Hoy no hay daño acumulado —la ventana es de 365 días y la tabla arranca en
# mayo de 2026, así que no había nada que borrar— pero un error recurrente en
# el log es exactamente lo que hace invisible al siguiente.
COLUMNA_FECHA: dict[str, str] = {
    "extraction_runs": "started_at",
    "audit_log": "created_at",
    "mcp_audit_log": "created_at",
    "licitaciones_history": "captured_at",
    "access_log": "logged_in_at",
    "idempotency_keys": "created_at",
    "webhook_deliveries": "created_at",
    "solicitudes_acceso": "created_at",
    # pragma: allowlist secret -- nombre de tabla y de columna, no una credencial
    "password_reset_tokens": "created_at",  # pragma: allowlist secret
    "email_verification_tokens": "created_at",
    # C2.6: la huella se purga por su ÚLTIMA ocurrencia, no por la primera.
    # Un error que sigue pasando cada día no puede caducar por haber
    # empezado hace un mes.
    "client_errors": "ultima_vez",
    "csp_violations": "created_at",
    "asistente_feedback": "created_at",
    # Por fecha de caducidad y no de creación: una invitación vive hasta que
    # caduca y solo entonces empieza a contar el plazo.
    "organization_invitations": "expires_at",
    # Por el último rebote o queja, no por el primero.
    "email_supresiones": "updated_at",
    "email_eventos": "created_at",
    "domain_events": "created_at",
    "pending_digests": "matched_at",
    # Por la fecha en que el job terminó, no por la de encolado.
    "jobs": "updated_at",
    "diario_reparaciones": "registrado_at",
}


@dataclass(frozen=True, slots=True)
class ReglaRetencion:
    """Una fila de la política de retención publicada.

    Existe para que `docs/SECURITY.md` se genere en vez de escribirse: hasta
    2026-09 los plazos vivían solo como argumentos por defecto y no había
    ningún sitio donde un usuario —o el propio mantenedor— pudiera leer
    cuánto se conserva cada cosa ni por qué.
    """

    tabla: str
    #: Nombre del campo de `Settings` que fija el plazo. Nunca un literal: es
    #: justo lo que este ítem vino a quitar de este módulo.
    ajuste: str
    motivo: str
    #: Multiplicador para los ajustes expresados en meses.
    factor_dias: int = 1

    @property
    def dias(self) -> int:
        return int(getattr(settings, self.ajuste)) * self.factor_dias


#: La política de retención, en un solo sitio y con motivo.
#:
#: `scripts/gen_retention_doc.py` la publica en `docs/SECURITY.md` y CI verifica
#: con `--check` que el documento no se ha quedado atrás.
POLITICA_RETENCION: tuple[ReglaRetencion, ...] = (
    ReglaRetencion(
        "extraction_runs",
        "RETENTION_EXTRACTION_RUNS_DAYS",
        "Diagnóstico de la ingesta. Pasado un trimestre, un run concreto ya no "
        "explica nada que la serie agregada no cuente mejor.",
    ),
    ReglaRetencion(
        "audit_log",
        "RETENTION_AUDIT_LOG_DAYS",
        "Trazabilidad de acciones de usuario para investigar un incidente. "
        "Encadenado por HMAC-SHA-256: se purga por el extremo antiguo, nunca por el "
        "medio, y la purga firma un ancla para que la cadena siga verificando. En "
        "producción la hace la API, la única que tiene la clave (`scheduler/custodia.py`).",
    ),
    ReglaRetencion(
        "mcp_audit_log",
        "RETENTION_AUDIT_LOG_DAYS",
        "Quién consultó qué por el MCP, en una cadena propia. Misma finalidad, mismo "
        "plazo y misma purga anclada que `audit_log`.",
    ),
    ReglaRetencion(
        "failed_extractions",
        "RETENTION_DLQ_DAYS",
        "Cola de fallos. Solo se purgan los **resueltos**: un fallo abierto no caduca por tiempo.",
    ),
    ReglaRetencion(
        "licitaciones_history",
        "RETENTION_LICITACIONES_HISTORY_DAYS",
        "Histórico de cambios de un expediente. Un año cubre el ciclo completo "
        "de licitación y adjudicación.",
    ),
    ReglaRetencion(
        "access_log",
        "RETENTION_ACCESS_LOG_DAYS",
        "Accesos a la plataforma. Dato personal: se conserva lo mínimo para "
        "investigar abuso y no más.",
    ),
    ReglaRetencion(
        "idempotency_keys",
        "RETENTION_IDEMPOTENCY_KEYS_DAYS",
        "Solo tienen que sobrevivir al reintento que las justifica.",
    ),
    ReglaRetencion(
        "webhook_deliveries",
        "RETENTION_WEBHOOK_DELIVERIES_DAYS",
        "Historial de entregas para depurar un webhook que falla. "
        "El reintento vive en horas, no en meses.",
    ),
    ReglaRetencion(
        "solicitudes_acceso",
        "RETENTION_SOLICITUDES_ACCESO_MESES",
        "**Plazo publicado en el aviso legal.** Cambiarlo cambia una promesa "
        "hecha al visitante en el momento de la recogida (RGPD art. 13).",
        factor_dias=30,
    ),
    ReglaRetencion(
        "password_reset_tokens",  # pragma: allowlist secret
        "RETENTION_PASSWORD_RESET_DAYS",
        "Un token de recuperación caducado no sirve para nada y sí identifica a quien lo pidió.",
    ),
    ReglaRetencion(
        "email_verification_tokens",
        "RETENTION_PASSWORD_RESET_DAYS",
        "Enlace de activación del alta con contraseña: caducado no sirve para "
        "nada y sí identifica a quien se dio de alta.",
    ),
    ReglaRetencion(
        "users",
        "RETENTION_UNVERIFIED_SIGNUP_DAYS",
        "**Solo las altas con contraseña que nadie verificó**, sin OAuth ni "
        "sesiones: cuentas que nunca se usaron con el correo de una persona. "
        "Ninguna otra cuenta caduca por tiempo.",
    ),
    ReglaRetencion(
        "client_errors",
        "RETENTION_CLIENT_ERRORS_DAYS",
        "Huella sin PII de un fallo de JavaScript. No hace falta guardarla más de "
        "lo que dura investigar una regresión.",
    ),
    # Mismo ajuste que `client_errors`: es el otro informe del navegador que se
    # guarda al lado, sin PII, y sirve para lo mismo (ver qué rompió un cambio).
    ReglaRetencion(
        "csp_violations",
        "RETENTION_CLIENT_ERRORS_DAYS",
        "Informes de la política CSP del navegador: directiva, recurso bloqueado y "
        "página, sin identidad. Sirven para ajustar la política tras un cambio.",
    ),
    ReglaRetencion(
        "asistente_feedback",
        "RETENTION_ASISTENTE_FEEDBACK_DAYS",
        "Votos sobre las respuestas del asistente. La pregunta en texto solo existe "
        "con el opt-in de quien votó; el voto agregado deja de aportar pasado un año.",
    ),
    ReglaRetencion(
        "organization_invitations",
        "RETENTION_ORG_INVITATIONS_DAYS",
        "Invitaciones a una organización, desde que **caducan**. Guardan el correo de "
        "quien aún puede no tener cuenta; el hecho de la invitación queda en el audit log.",
    ),
    ReglaRetencion(
        "email_supresiones",
        "RETENTION_EMAIL_SUPRESIONES_DAYS",
        "Direcciones a las que no se escribe porque rebotaron o se quejaron, como hash. "
        "Al caducar se vuelve a probar.",
    ),
    ReglaRetencion(
        "email_eventos",
        "RETENTION_EMAIL_EVENTOS_DAYS",
        "Envíos, rebotes y quejas del correo, sin dirección. Hacen idempotente el "
        "webhook del proveedor y dan la tasa de rebote.",
    ),
    ReglaRetencion(
        "domain_events",
        "RETENTION_DOMAIN_EVENTS_DAYS",
        "Outbox de eventos. Solo los **ya despachados**: uno pendiente es trabajo por "
        "hacer. El payload puede nombrar a quien originó el evento.",
    ),
    ReglaRetencion(
        "pending_digests",
        "RETENTION_EMAIL_EVENTOS_DAYS",
        "Avisos por correo. Solo los **ya enviados**: llevan la dirección de quien "
        "los recibió, y hasta que caducan evitan repetir el mismo aviso.",
    ),
    # Mismo ajuste que `extraction_runs` y no uno propio: es la misma clase de
    # dato (diagnóstico de ejecuciones) y la vista Ejecuciones de Ops mira 90
    # días atrás (`api/routes/admin_ejecuciones.py::HORIZONTE_DIAS`).
    ReglaRetencion(
        "jobs",
        "RETENTION_EXTRACTION_RUNS_DAYS",
        "Cola de trabajo. Solo los **terminados** (`done`/`failed`), desde que "
        "terminaron: lo pendiente o en curso no caduca. El payload nombra el "
        "expediente y la organización que lo pidió.",
    ),
    ReglaRetencion(
        "diario_reparaciones",
        "RETENTION_DIARIO_REPARACIONES_DAYS",
        "Contenido previo de las filas que cambia una reparación masiva: el plazo para "
        "deshacerla. Nombra a adjudicatarios. Solo se conserva más tiempo lo **borrado** "
        "de tablas sin datos personales.",
    ),
    # Purga propia (`scheduler/jobs/retention_cleanup.py`): se borra en el
    # almacén de objetos y luego se olvida la clave en la fila, no un `DELETE`.
    ReglaRetencion(
        "documentos",
        "RETENTION_DOCUMENTO_BLOBS_MESES",
        "**Solo el binario** del pliego en el almacén de objetos, de expedientes "
        "**cerrados** sin novedades desde entonces; la fila y su texto por página se "
        "conservan. Sin el binario no se puede re-extraer, y pasado el horizonte de "
        "los cortes competitivos ya no hace falta.",
        factor_dias=30,
    ),
    ReglaRetencion(
        "rate_limits",
        "RETENTION_IDEMPOTENCY_KEYS_DAYS",
        "Ventanas de rate limit. Se purgan en cada pasada las de más de 24 h: la "
        "columna que manda es `ts`.",
    ),
)


class RetencionIncompleta(RuntimeError):
    """Alguna tabla no se pudo purgar: el paso de retención no terminó bien."""


def exigir_completa(resultado: Mapping[str, object]) -> None:
    """Lanza :class:`RetencionIncompleta` si alguna tabla anotó ``-1``.

    La purga aísla cada tabla para que un fallo no deje sin purgar a las
    demás, pero eso no puede convertir el fallo en éxito: hasta 2026-11 el
    paso devolvía el ``-1`` en su resultado, el cierre lo daba por bueno y
    ``_run_periodic`` se quedaba el lock de 24 h, así que nadie reintentaba ni
    avisaba. Así se vio pasada tras pasada el ``UndefinedColumn`` de
    ``licitaciones_history`` (ver :data:`COLUMNA_FECHA`).
    """
    # Un desglose anidado (los binarios del almacén) falla igual con un -1 dentro.
    fallidas = sorted(
        tabla
        for tabla, n in resultado.items()
        if n == -1 or (isinstance(n, Mapping) and -1 in n.values())
    )
    if fallidas:
        raise RetencionIncompleta(f"retención incompleta, tablas con error: {', '.join(fallidas)}")


def _plazo(tabla: str) -> int:
    """Plazo configurado para *tabla*, desde `POLITICA_RETENCION`."""
    for regla in POLITICA_RETENCION:
        if regla.tabla == tabla:
            return regla.dias
    raise KeyError(f"{tabla} no está en POLITICA_RETENCION")


def run_retention(
    *,
    runs_days: int | None = None,
    audit_days: int | None = None,
    dlq_days: int | None = None,
    history_days: int | None = None,
    access_days: int | None = None,
    idempotency_days: int | None = None,
    webhook_deliveries_days: int | None = None,
    solicitudes_acceso_days: int | None = None,
    apply: bool,
) -> dict[str, int]:
    """Purga registros históricos según la política de retención configurada.

    No toca las tablas ``licitaciones`` ni ``adjudicaciones``.

    Los plazos salen de `POLITICA_RETENCION` —y por tanto de `RETENTION_*` en
    `config/settings.py`— salvo que se pasen explícitamente. Ese override existe
    para el CLI (`scripts/retention_cleanup.py --audit-days 60`) y para los
    tests; el job programado **no** lo usa, porque un plazo que el job decide
    por su cuenta es un plazo que `docs/SECURITY.md` no puede publicar.

    Args:
        runs_days: Override de extraction_runs (días). `None` = política.
        audit_days: Override de audit_log y mcp_audit_log (días). `None` = política.
        dlq_days: Override de failed_extractions resueltos. `None` = política.
        history_days: Override de licitaciones_history. `None` = política.
        access_days: Override de access_log. `None` = política.
        idempotency_days: Override de idempotency_keys. `None` = política.
        webhook_deliveries_days: Override de webhook_deliveries. `None` = política.
        solicitudes_acceso_days: Override de solicitudes_acceso. `None` =
            política, que es el plazo publicado en el aviso legal.
        apply: Si False, modo dry-run (cuenta sin borrar).

    Returns:
        Dict tabla → número de registros afectados (-1 si error). No lanza por
        una tabla fallida: el job lo decide con :func:`exigir_completa`.
    """
    results: dict[str, int] = {}

    runs_days = _plazo("extraction_runs") if runs_days is None else runs_days
    audit_days = _plazo("audit_log") if audit_days is None else audit_days
    dlq_days = _plazo("failed_extractions") if dlq_days is None else dlq_days
    history_days = _plazo("licitaciones_history") if history_days is None else history_days
    access_days = _plazo("access_log") if access_days is None else access_days
    idempotency_days = _plazo("idempotency_keys") if idempotency_days is None else idempotency_days
    webhook_deliveries_days = (
        _plazo("webhook_deliveries") if webhook_deliveries_days is None else webhook_deliveries_days
    )
    solicitudes_acceso_days = (
        _plazo("solicitudes_acceso") if solicitudes_acceso_days is None else solicitudes_acceso_days
    )
    if apply and audit_days and not audit.puede_firmar():
        # Purgar la cadena exige firmar su ancla, y la clave solo la tiene la API:
        # la purga ella, a diario y tras verificarla (`scheduler/custodia.py`).
        # Intentarlo aquí pondría en rojo un paso bloqueante desde la primera
        # fila que cumpla el plazo (hacia el 2027-01-16).
        log.info("retention.audit_log_delegada_en_la_api", days=audit_days)
        audit_days = 0

    rules = [
        (tabla, COLUMNA_FECHA[tabla], dias)
        for tabla, dias in (
            ("extraction_runs", runs_days),
            ("audit_log", audit_days),
            ("mcp_audit_log", audit_days),
            ("licitaciones_history", history_days),
            ("access_log", access_days),
            ("idempotency_keys", idempotency_days),
            ("webhook_deliveries", webhook_deliveries_days),
            # Datos de contacto de personas que escribieron desde la página
            # pública. Se borran por plazo con independencia de su estado: una
            # solicitud de hace dos años está abandonada, atendida o
            # descartada, y en los tres casos ya no hay finalidad que
            # justifique conservarla.
            ("solicitudes_acceso", solicitudes_acceso_days),
            # Tokens usados o caducados no aportan valor operativo. La tabla
            # sólo contiene hashes, pero la minimización también aplica a
            # identificadores indirectos y a credenciales ya inválidas.
            ("password_reset_tokens", _plazo("password_reset_tokens")),  # pragma: allowlist secret
            # Mismo plazo y mismo motivo que los del reset: el enlace de
            # activación del alta (RFC 2026-10-21) caduca en 24 horas.
            (
                "email_verification_tokens",
                _plazo("password_reset_tokens"),
            ),  # pragma: allowlist secret
            ("client_errors", _plazo("client_errors")),
            ("csp_violations", _plazo("csp_violations")),
            ("asistente_feedback", _plazo("asistente_feedback")),
            ("organization_invitations", _plazo("organization_invitations")),
            ("email_supresiones", _plazo("email_supresiones")),
            ("email_eventos", _plazo("email_eventos")),
            ("domain_events", _plazo("domain_events")),
            ("pending_digests", _plazo("pending_digests")),
            ("jobs", _plazo("jobs")),
            ("diario_reparaciones", _plazo("diario_reparaciones")),
        )
    ]

    # Un plazo de 0 días no purga la tabla (lo decide `purgar_por_fecha`).
    results.update(purgar_por_fecha(rules, dlq_days=dlq_days, apply=apply))

    # `users`: solo las altas cerradas que nadie verificó, por camino propio
    # (`db.email_verification`). Fuera del `with` de arriba porque abre su
    # propia transacción; un fallo aquí se anota como -1, como el resto.
    dias_altas = _plazo("users")
    if dias_altas == 0:
        # Mismo criterio que `purgar_por_fecha`: 0 es «sin purga», no «todas».
        log.info("retention.table_disabled", table="users", apply=apply)
        results["users"] = 0
    else:
        try:
            from db.email_verification import delete_stale_unverified

            n_altas = delete_stale_unverified(dias_altas, apply=apply)
            results["users"] = n_altas
            log.info("retention.table", table="users", count=n_altas, days=dias_altas, apply=apply)
        except Exception:
            log.warning("retention.table_failed", table="users", exc_info=True)
            results["users"] = -1

    total = sum(v for v in results.values() if v >= 0)
    log.info("retention.done", total=total, apply=apply, tables=list(results.keys()))
    return results
