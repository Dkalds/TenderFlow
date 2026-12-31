"""Lista de supresión del correo: a quién no se le escribe y por qué (v215).

La alimentan el webhook del proveedor (``api/routes/webhooks_correo.py``) y el
rechazo permanente de un envío por SMTP; la consulta el mailer antes de cada
envío. Al importarse registra sus tres funciones en ``observability.mailer``,
que no puede importar de ``db/`` (inversión de capa, como ``db/job_locks.py``).

Se guarda SHA-256 de la dirección normalizada. Sin sal secreta a propósito: la
escriben y la leen procesos con secretos distintos (la API y los jobs de GitHub
Actions), y el hash basta para que una lectura de la tabla no sea una lista de
correos. No impide comprobar una dirección concreta: sigue siendo dato personal
y por eso caduca y no la ve el rol del MCP.
"""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from datetime import date, datetime, timedelta
from typing import Literal, TypeAlias, cast

from psycopg import Connection

from db.audit import log_event
from db.database import connect, connect_read, now_utc
from observability.logging import get_logger
from observability.mailer import EVENTO_CORREO_FALLIDO, MotivoSupresion, register_supresion
from observability.runtime_metrics import email_bounces_total
from shared.audit_events import EMAIL_SUPPRESSED
from shared.tenant_context import tenant_scope

log = get_logger(__name__)

_Conexion: TypeAlias = Connection[tuple[object, ...]]

#: ``rebote`` es el permanente. El blando solo se cuenta.
TipoIncidencia = Literal["rebote", "rebote_blando", "queja"]

#: Proveedor con el que se apunta el rechazo síncrono del backend SMTP.
PROVEEDOR_SMTP = "smtp"


def normalizar(email: str) -> str:
    return email.strip().lower()


def hash_de_email(email: str) -> str:
    """Clave de la lista. La misma cuenta la hace en SQL ``db/users.list_users``."""
    return hashlib.sha256(normalizar(email).encode("utf-8")).hexdigest()


def motivo_de_supresion(email: str) -> MotivoSupresion | None:
    """Por qué no se escribe a esa dirección, o ``None`` si no está en la lista."""
    with connect_read() as connection:
        fila = connection.execute(
            "SELECT motivo FROM email_supresiones WHERE email_hash = %s",
            (hash_de_email(email),),
        ).fetchone()
    if fila is None:
        return None
    return "queja" if fila[0] == "queja" else "rebote"


def esta_suprimida(email: str) -> bool:
    """``True`` si la lista corta el correo de avisos a esa dirección.

    Para quien trata un envío fallido como algo que reintentar: una dirección
    suprimida se salta, no se reintenta. Si la lista no se puede leer contesta
    ``False``, que es lo que hace también el mailer.
    """
    try:
        return motivo_de_supresion(email) is not None
    except Exception:
        log.warning("email_supresion_no_consultada", exc_info=True)
        return False


def registrar_incidencia(
    *,
    proveedor: str,
    tipo: TipoIncidencia,
    emails: Sequence[str],
    evento_id: str | None = None,
    conservar_motivo: bool = False,
) -> bool:
    """Apunta un rebote o una queja. ``False`` si ese evento ya estaba procesado.

    Con ``conservar_motivo``, a quien ya está en la lista no se le cambia el
    motivo: es para el envío que el proveedor omite por una incidencia anterior.
    Sin eso, el reset que se pide después de una queja la volvía rebote, y desde
    ahí la contraseña y el acceso concedido ya no salían.

    En una transacción: el evento (idempotencia), la supresión y la pausa de
    los avisos de la persona. Si algo falla no queda el evento, y el reintento
    del proveedor lo vuelve a aplicar entero.

    Se pausa por dirección y no con ``pausar_reglas_de_usuario``, que va por la
    clave firmada del enlace de baja: aquí lo que se conoce es el buzón, sea el
    destino de la regla o el de la cuenta que la creó.

    La auditoría va después y es *best-effort*: no es control de acceso
    (ADR-039), y los procesos que solo ingieren envían correo sin tener
    ``AUDIT_HMAC_KEY``; dentro de la transacción su falta desharía la supresión.
    """
    afectados: list[tuple[int | None, int]] = []
    # Sin ámbito de organización: un envío rechazado dentro de una petición
    # acotada solo pausaría las reglas de esa organización (RLS, ADR-034).
    with tenant_scope(None), connect() as connection:
        if (
            connection.execute(
                "INSERT INTO email_eventos (proveedor, evento_id, tipo) VALUES (%s, %s, %s) "
                "ON CONFLICT (proveedor, evento_id) DO NOTHING RETURNING id",
                (proveedor, evento_id, tipo),
            ).fetchone()
            is None
        ):
            return False
        if tipo != "rebote_blando":
            afectados = [
                _suprimir(connection, proveedor, tipo, e, conservar_motivo=conservar_motivo)
                for e in emails
            ]
    email_bounces_total.labels(proveedor=proveedor, tipo=tipo).inc()
    for user_id, pausadas in afectados:
        log_event(
            event_type=EMAIL_SUPPRESSED,
            actor=f"auto:correo_{proveedor}",
            resource=None if user_id is None else f"user:{user_id}",
            detail={"motivo": tipo, "proveedor": proveedor, "reglas_pausadas": pausadas},
        )
    return True


def _suprimir(
    connection: _Conexion,
    proveedor: str,
    motivo: TipoIncidencia,
    email: str,
    *,
    conservar_motivo: bool,
) -> tuple[int | None, int]:
    """Suprime la dirección y pausa sus reglas: ``(user_id, reglas pausadas)``."""
    # Un rebote gana a una queja y no al revés: corta más correos.
    connection.execute(
        "INSERT INTO email_supresiones (email_hash, motivo, proveedor) VALUES (%s, %s, %s) "
        "ON CONFLICT (email_hash) DO UPDATE SET "
        "motivo = CASE WHEN %s OR email_supresiones.motivo = 'rebote' "
        "THEN email_supresiones.motivo ELSE excluded.motivo END, "
        "proveedor = excluded.proveedor, updated_at = NOW()",
        (hash_de_email(email), motivo, proveedor, conservar_motivo),
    )
    correo = normalizar(email)
    pausadas = connection.execute(
        "UPDATE watchlist_rules SET active = 0 WHERE active = 1 AND (lower(email) = %s "
        "OR user_id IN (SELECT id FROM users WHERE lower(email) = %s))",
        (correo, correo),
    ).rowcount
    fila = connection.execute(
        "SELECT id FROM users WHERE lower(email) = %s ORDER BY id LIMIT 1", (correo,)
    ).fetchone()
    return (None if fila is None else int(str(fila[0]))), int(pausadas)


def registrar_envio(proveedor: str) -> None:
    """Cuenta un envío aceptado: el denominador de la tasa de rebote."""
    with connect() as connection:
        connection.execute(
            "INSERT INTO email_eventos (proveedor, tipo) VALUES (%s, 'enviado')", (proveedor,)
        )


def registrar_rechazo_smtp(email: str) -> None:
    """El servidor SMTP rechazó al destinatario en firme: es un rebote."""
    registrar_incidencia(proveedor=PROVEEDOR_SMTP, tipo="rebote", emails=[email])


def levantar_supresion(
    connection: _Conexion, email: str, *, motivo: MotivoSupresion | None = None
) -> bool:
    """Saca la dirección de la lista; ``True`` si estaba.

    Con ``motivo`` solo la saca si está por ese motivo. No reactiva las reglas
    pausadas: eso lo decide la persona desde Mi Watchlist.
    """
    return bool(
        connection.execute(
            "DELETE FROM email_supresiones WHERE email_hash = %s "
            "AND (%s::text IS NULL OR motivo = %s)",
            (hash_de_email(email), motivo, motivo),
        ).rowcount
    )


def levantar(email: str, *, motivo: MotivoSupresion | None = None) -> bool:
    """:func:`levantar_supresion` en su propia transacción."""
    with connect() as connection:
        return levantar_supresion(connection, email, motivo=motivo)


def enviados_desde(momento: datetime) -> int:
    """Correos aceptados desde ``momento``. No dice a quién: la tabla no lo guarda."""
    with connect_read() as connection:
        fila = connection.execute(
            "SELECT count(*) FROM email_eventos WHERE tipo = 'enviado' AND created_at >= %s",
            (momento,),
        ).fetchone()
    return 0 if fila is None else int(str(fila[0]))


def recuento_de_eventos(horas: int) -> dict[str, int]:
    """Envíos, rebotes y quejas de las últimas ``horas``, por tipo."""
    with connect_read() as connection:
        filas = connection.execute(
            "SELECT tipo, count(*) FROM email_eventos WHERE created_at >= %s GROUP BY tipo",
            (now_utc() - timedelta(hours=horas),),
        ).fetchall()
    return {str(tipo): int(str(n)) for tipo, n in filas}


def eventos_por_dia(desde: date) -> tuple[date | None, dict[tuple[date, str], int]]:
    """``(primer día con envíos apuntados, {(día de Madrid, tipo): n})`` desde ``desde``."""
    dia = "(created_at AT TIME ZONE 'Europe/Madrid')::date"
    with connect_read() as connection:
        primero = connection.execute(
            f"SELECT min({dia}) FROM email_eventos WHERE tipo = 'enviado'"
        ).fetchone()
        filas = connection.execute(
            f"SELECT {dia}, tipo, count(*) FROM email_eventos "
            "WHERE created_at >= %s::date - 1 GROUP BY 1, 2",
            (desde,),
        ).fetchall()
    return (
        None if primero is None else cast("date | None", primero[0]),
        {(cast(date, d), str(tipo)): int(str(n)) for d, tipo, n in filas},
    )


def fallos_por_dia(desde: date) -> list[tuple[date, str, str, int]]:
    """``(día de Madrid, tipo de correo, motivo, intentos)`` fallidos, lo último primero.

    Lo deja el mailer en ``ops_events`` como ``<tipo>:<motivo>``, uno por intento: un
    correo que falla y se reintenta suma cada vez.
    """
    with connect_read() as connection:
        filas = connection.execute(
            "SELECT (ts::timestamptz AT TIME ZONE 'Europe/Madrid')::date AS dia, "
            "  split_part(detail, ':', 1), split_part(detail, ':', 2), count(*) "
            "FROM ops_events WHERE event_type = %s AND ts >= %s "
            "GROUP BY 1, 2, 3 ORDER BY 1 DESC, 4 DESC, 2, 3",
            (EVENTO_CORREO_FALLIDO, (desde - timedelta(days=1)).isoformat()),
        ).fetchall()
    return [
        (cast(date, dia), str(tipo), str(motivo), int(str(n)))
        for dia, tipo, motivo, n in filas
        if cast(date, dia) >= desde
    ]


register_supresion(
    motivo=motivo_de_supresion,
    rechazo=registrar_rechazo_smtp,
    envio=registrar_envio,
)
