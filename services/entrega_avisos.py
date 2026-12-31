"""Cuándo y a quién se entrega el correo de avisos: pausa, relevo, días y hora (v243).

Quien no ha tocado nada recibe el resumen en la ventana de siempre
(``scheduler/pipeline_pasos_impl.py``). Quien eligió su hora lo recibe a esa hora por
la cola (``TIPO_RESUMEN_A_SU_HORA``): el reloj sigue siendo el cierre de la pasada, que
encola la siguiente entrega de cada hora elegida (ADR-012).

En pausa no sale ningún correo: lo que toque espera en ``pending_digests`` y va en un
solo resumen al volver. La campana lo sigue anotando todo. Los plazos no esperan, y
si la persona dejó un relevo le llegan a él (``scheduler/jobs/event_dispatch.py``).
"""

from __future__ import annotations

from collections.abc import Collection, Iterable
from dataclasses import replace
from datetime import date, datetime, timedelta

from db.repositories import notification_settings
from db.repositories.notification_settings import Entrega
from db.repositories.organizations import OrganizationRepository
from db.repositories.watchlist import WatchlistRepository
from services.jobs import TIPO_RESUMEN_A_SU_HORA, enqueue
from shared.dates import ahora_peninsular, hoy_peninsular, instante_utc
from shared.events import CATALOGO
from shared.types import JsonDict

#: Más allá, una pausa olvidada es una cuenta que ya no avisa de nada.
MAX_DIAS_DE_PAUSA = 90


def en_pausa(user_ids: Collection[int], hoy: date | None = None) -> dict[int, Entrega]:
    """De esas personas, las que hoy tienen los avisos en pausa, con sus ajustes."""
    dia = hoy or hoy_peninsular()
    return {
        user_id: entrega
        for user_id, entrega in notification_settings.leer_varias(user_ids).items()
        if entrega.en_pausa(dia)
    }


def relevo_valido(relevo_user_id: int, user_id: int) -> bool:
    """¿Es de su equipo quien le releva? Comparten una organización y siguen los dos en ella."""
    organizaciones: dict[int, set[int]] = {}
    for organizacion, persona in OrganizationRepository().membresias_con_cuenta_activa():
        organizaciones.setdefault(persona, set()).add(organizacion)
    de_ambos = organizaciones.get(relevo_user_id, set()) & organizaciones.get(user_id, set())
    return relevo_user_id != user_id and bool(de_ambos)


def guardar(entrega: Entrega, ahora: datetime | None = None) -> None:
    """Guarda los ajustes y deja encolada la próxima entrega de su hora.

    Raises:
        ValueError: si la pausa no acaba después de hoy, dura demasiado, o quien
            releva no es de su equipo.
    """
    local = ahora_peninsular(ahora)
    if entrega.pausa_hasta is not None:
        dias = (entrega.pausa_hasta - local.date()).days
        if not 0 < dias <= MAX_DIAS_DE_PAUSA:
            raise ValueError(f"La pausa acaba entre mañana y dentro de {MAX_DIAS_DE_PAUSA} días.")
    if entrega.relevo_user_id is not None and not relevo_valido(
        entrega.relevo_user_id, entrega.user_id
    ):
        raise ValueError("Quien recibe tus plazos tiene que ser de tu equipo.")
    pausa_hasta = entrega.pausa_hasta
    if pausa_hasta is None and (antes := notification_settings.leer(entrega.user_id)):
        # Quien vuelve antes de tiempo vuelve hoy, y quien ya volvió conserva su día: dice
        # hasta cuándo llegaba lo que esperaba (`_de_su_pausa`).
        pausa_hasta = local.date() if antes.en_pausa(local.date()) else antes.pausa_hasta
    # Quien estrena ajustes con la hora ya pasada empieza mañana: el resumen de hoy
    # le habrá llegado en la ventana de siempre.
    ya_paso = local.hour >= entrega.resumen_hora
    notification_settings.guardar(
        replace(
            entrega,
            pausa_hasta=pausa_hasta,
            resumen_enviado_el=local.date() if ya_paso else None,
        )
    )
    if entrega.resumen_dias:
        programar_resumenes([entrega.resumen_hora], ahora)


def programar_resumenes(
    horas: Iterable[int] | None = None, ahora: datetime | None = None
) -> list[datetime]:
    """Encola la próxima entrega de cada hora elegida; una ya encolada no se repite."""
    local = ahora_peninsular(ahora)
    turnos: list[datetime] = []
    for hora in notification_settings.horas_elegidas() if horas is None else horas:
        turno = local.replace(hour=hora, minute=0, second=0, microsecond=0)
        if turno <= local:
            turno += timedelta(days=1)
        enqueue(TIPO_RESUMEN_A_SU_HORA, {"turno": turno.isoformat()}, run_after=turno)
        turnos.append(turno)
    return turnos


def _es_plazo(fila: JsonDict) -> bool:
    spec = CATALOGO.get(str(fila.get("evento_tipo")))
    return spec is not None and spec.es_plazo


def _de_su_pausa(fila: JsonDict, entrega: Entrega) -> bool:
    encolada = instante_utc(fila.get("matched_at"))
    if entrega.pausa_hasta is None or encolada is None:
        return False
    dia = ahora_peninsular(encolada).date()
    # Ese día ya no hay pausa, salvo que volviera antes de tiempo: duró hasta que lo guardó.
    hasta_que_volvio = entrega.pausa_cambiada is not None and encolada <= entrega.pausa_cambiada
    return dia < entrega.pausa_hasta or (dia == entrega.pausa_hasta and hasta_que_volvio)


def repartir_cola(
    filas: list[JsonDict],
    frecuencia: str,
    a_su_hora: Collection[int] | None = None,
) -> list[JsonDict]:
    """Las filas de la cola que toca enviar ahora, con los ajustes de cada persona.

    ``a_su_hora`` son las personas cuyo resumen se está enviando a la hora que
    eligieron. Sin ella es la pasada general, que deja a un lado el resumen diario de
    todo el que eligió una. El de quien no quiere ninguno se da por enviado, menos lo
    que juntó su pausa, que le llega una vez. Los plazos no esperan a que nadie vuelva.
    """
    entregas = notification_settings.leer_varias(
        {int(fila["user_id"]) for fila in filas if fila.get("user_id") is not None}
    )
    hoy = hoy_peninsular()
    cola = WatchlistRepository()
    enviar: list[JsonDict] = []
    esperan: dict[int, list[int]] = {}
    sin_resumen: list[int] = []
    for fila in filas:
        entrega = None if fila.get("user_id") is None else entregas.get(int(fila["user_id"]))
        # Lo que no tiene hora sale solo en la pasada general: la de una hora puede
        # coincidir con ella y mandarlo dos veces.
        if entrega is None or (entrega.en_pausa(hoy) and _es_plazo(fila)):
            if a_su_hora is None:
                enviar.append(fila)
        elif entrega.en_pausa(hoy):
            esperan.setdefault(entrega.user_id, []).append(int(fila["id"]))
        elif frecuencia != "daily" or (a_su_hora is not None and entrega.user_id in a_su_hora):
            enviar.append(fila)
        elif not entrega.resumen_dias:
            if not _de_su_pausa(fila, entrega):
                sin_resumen.append(int(fila["id"]))
            elif a_su_hora is None:
                enviar.append(fila)
    if frecuencia != "daily":
        for user_id, ids in esperan.items():
            cola.dejar_para_el_resumen(user_id, ids)
    if sin_resumen:
        cola.mark_digests_sent(sin_resumen)
    return enviar
