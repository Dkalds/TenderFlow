"""Cuándo se entregan los avisos de una persona: pausa, relevo, días y hora (v243).

``notification_preferences`` dice por qué canal sale cada tipo; esta tabla dice
cuándo. Sin fila, los valores por defecto: el resumen sale en la ventana de
siempre (``scheduler.pipeline_pasos_impl._VENTANA_ENTREGA_HORAS``).
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import date, datetime

from psycopg.rows import TupleRow

from db.database import connect, connect_read
from db.repositories.base import rows_to_dicts

TODOS_LOS_DIAS: tuple[int, ...] = (1, 2, 3, 4, 5, 6, 7)

_COLS = (
    "SELECT user_id, pausa_hasta, relevo_user_id, resumen_dias, resumen_hora, "
    "resumen_enviado_el, updated_at FROM user_notification_settings "
)


@dataclass(frozen=True)
class Entrega:
    """Los ajustes de entrega de una persona que los ha tocado."""

    user_id: int
    #: Primer día en que vuelven los avisos. En pausa mientras sea posterior a hoy.
    pausa_hasta: date | None = None
    relevo_user_id: int | None = None
    #: Días ISO (lunes = 1) en que sale el resumen. Vacío: no sale ninguno.
    resumen_dias: tuple[int, ...] = TODOS_LOS_DIAS
    #: Hora peninsular del resumen.
    resumen_hora: int = 8
    resumen_enviado_el: date | None = None
    #: Cuándo cambió su pausa por última vez. La pone la base al guardar.
    pausa_cambiada: datetime | None = field(default=None, compare=False)

    def en_pausa(self, hoy: date) -> bool:
        return self.pausa_hasta is not None and self.pausa_hasta > hoy


def _entrega(fila: TupleRow) -> Entrega:
    return Entrega(
        user_id=int(fila[0]),
        pausa_hasta=fila[1],
        relevo_user_id=None if fila[2] is None else int(fila[2]),
        resumen_dias=tuple(int(d) for d in fila[3]),
        resumen_hora=int(fila[4]),
        resumen_enviado_el=fila[5],
        pausa_cambiada=fila[6],
    )


def leer(user_id: int) -> Entrega | None:
    return leer_varias([user_id]).get(user_id)


def leer_varias(user_ids: Collection[int]) -> dict[int, Entrega]:
    """Las filas que existen; quien no está en el resultado no ha tocado nada."""
    if not user_ids:
        return {}
    with connect_read() as c:
        filas = c.execute(_COLS + "WHERE user_id = ANY(%s)", (list(user_ids),)).fetchall()
    return {entrega.user_id: entrega for entrega in map(_entrega, filas)}


def guardar(entrega: Entrega) -> None:
    """Escribe lo que la persona elige.

    ``resumen_enviado_el`` solo se usa al crear la fila: después lo lleva
    :func:`reclamar_resumenes`. ``updated_at`` solo se mueve si cambia la pausa: es
    ``Entrega.pausa_cambiada``.
    """
    with connect() as c:
        c.execute(
            "INSERT INTO user_notification_settings AS s "
            "(user_id, pausa_hasta, relevo_user_id, resumen_dias, resumen_hora, "
            " resumen_enviado_el) VALUES (%s, %s, %s, %s, %s, %s) "
            "ON CONFLICT (user_id) DO UPDATE SET pausa_hasta = excluded.pausa_hasta, "
            "relevo_user_id = excluded.relevo_user_id, resumen_dias = excluded.resumen_dias, "
            "resumen_hora = excluded.resumen_hora, updated_at = CASE "
            "  WHEN excluded.pausa_hasta IS NOT DISTINCT FROM s.pausa_hasta THEN s.updated_at "
            "  ELSE now() END",
            (
                entrega.user_id,
                entrega.pausa_hasta,
                entrega.relevo_user_id,
                list(entrega.resumen_dias),
                entrega.resumen_hora,
                entrega.resumen_enviado_el,
            ),
        )


def reclamar_resumenes(dia: date, hora: int) -> list[int]:
    """A quién le toca el resumen de ``dia`` a las ``hora``, ya anotado como enviado.

    Una sola sentencia: si coinciden dos procesos, cada persona sale en uno.
    """
    with connect() as c:
        filas = c.execute(
            "UPDATE user_notification_settings SET resumen_enviado_el = %(dia)s "
            "WHERE resumen_hora <= %(hora)s AND %(dia_iso)s = ANY(resumen_dias) "
            "  AND (pausa_hasta IS NULL OR pausa_hasta <= %(dia)s) "
            "  AND resumen_enviado_el IS DISTINCT FROM %(dia)s "
            "RETURNING user_id",
            {"dia": dia, "hora": hora, "dia_iso": dia.isoweekday()},
        ).fetchall()
    return [int(fila[0]) for fila in filas]


def horas_elegidas() -> list[int]:
    """Las horas de resumen que alguien tiene puestas, para saber a cuáles pasar."""
    with connect_read() as c:
        filas = c.execute(
            "SELECT DISTINCT resumen_hora FROM user_notification_settings "
            "WHERE cardinality(resumen_dias) > 0 ORDER BY resumen_hora"
        ).fetchall()
    return [int(fila[0]) for fila in filas]


def exportar_de_usuario(user_id: int) -> list[dict[str, object]]:
    """La fila tal cual, para el export RGPD."""
    with connect_read() as c:
        return rows_to_dicts(c.execute(_COLS + "WHERE user_id = %s", (user_id,)))


def borrar_de_usuario(user_id: int) -> None:
    """Borra sus ajustes y lo quita de relevo de otros. Lo llama el borrado GDPR.

    La cuenta se anonimiza, no se borra, así que el ``ON DELETE`` no llega a correr.
    """
    with connect() as c:
        c.execute("DELETE FROM user_notification_settings WHERE user_id = %s", (user_id,))
        c.execute(
            "UPDATE user_notification_settings SET relevo_user_id = NULL WHERE relevo_user_id = %s",
            (user_id,),
        )
