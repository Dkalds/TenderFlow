"""Despachador del outbox: reparte ``domain_events`` a sus canales de salida.

Plan de arquitectura 2026-09 v2, S4.1. La mutación escribe **un** evento en su
propia transacción (``db.events.append_domain_event``) y este job lo abanica
después hacia los cuatro sitios donde el producto se entera de algo:

    domain_events ──┬─→ user_notifications   (la campana de la consola y, con
                    │                         ella, el aviso a los dispositivos)
                    ├─→ pending_digests      (el correo agrupado)
                    ├─→ webhook_deliveries   (Slack, Teams, integraciones)
                    └─→ señal de caché       (invalidación entre procesos)

Por qué un despachador y no cuatro escrituras en el productor: hasta aquí cada
productor escribía directo en el almacén que le convenía, así que añadir un
canal obligaba a tocarlos todos, una entrega fallida no dejaba rastro de qué la
había originado, y no había forma de contestar «¿qué pasó con esta
oportunidad?» sin unir siete tablas.

**Idempotencia.** Antes de entregar por un canal, el despachador *reclama* el
par ``(event_id, canal)`` en ``domain_event_dispatches``, que tiene un único.
Si el proceso muere a mitad —o Render lo reinicia durante un despliegue— el
reintento vuelve a coger el evento entero y solo salen los canales que aún no
estaban reclamados. Un canal que falla libera su reclamo, así que el fallo se
reintenta en la pasada siguiente en vez de perderse: la idempotencia no se
paga con mensajes perdidos. Dentro de un canal con varios destinatarios, los
que ya lo recibieron quedan anotados y el reintento solo sale a los que faltan.

**Plano ``pipeline``** (ADR-012): corre dentro del cierre canónico, así que no
necesita workflow propio y funciona igual en Actions y en APScheduler. El
worker de S5 puede invocarlo a demanda con el mismo ``run()``.
"""

from __future__ import annotations

import json
import time
from collections.abc import Iterable, Mapping
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import date, timedelta

from db.database import now_utc, now_utc_iso
from db.events import (
    EventoPendiente,
    claim_channel,
    complete_channel,
    entregas_registradas,
    mark_dispatched,
    pending_events,
    registrar_entrega,
    release_channel,
)
from db.repositories.notification_settings import Entrega
from observability.logging import get_logger
from scheduler.pipeline_pasos import EnvioDeCorreoFallido
from shared.cache import invalidate_organization_scoped
from shared.events import (
    CATALOGO,
    CLAVES_INTERNAS,
    TIPOS_SIN_CADUCIDAD,
    Canal,
    EspecificacionEvento,
    renderizar,
    suscripcion_cubre,
)
from shared.types import JsonDict

log = get_logger(__name__)

#: Cuántos eventos lee :func:`dispatch_pending` de una vez. La pasada a demanda
#: hace un lote; la del cierre (:func:`run`) encadena los que hagan falta.
LOTE_POR_PASADA = 200

#: Cuánto encadena lotes una pasada del cierre. La cola en régimen permanente
#: son decenas de filas; el techo protege del backfill (una re-ingesta grande
#: puede dejar miles de ``licitacion.cambiada`` de golpe) para que una pasada no
#: se coma la ventana del cierre entero. Va por tiempo y no por número: con un
#: solo lote cada 4 h, una cola grande caducaba (48 h) sin haberse entregado.
PRESUPUESTO_PASADA_S = 300

#: Cuántas horas espera un evento al que no le ha llegado el turno. Es más que
#: ``EVENT_DISPATCH_MAX_AGE_HOURS`` porque el retraso es de la cola, no suyo, y tiene
#: fin para que una parada larga no acabe en avisos de hace semanas. No vale para lo que
#: vence mañana o antes (:func:`caducar_viejos`).
ANTIGUEDAD_SIN_INTENTO_H = 7 * 24


@dataclass(frozen=True)
class Destinatario:
    """Persona a la que va una salida personal del evento."""

    user_key: str
    organization_id: int
    user_id: int | None = None
    email: str | None = None


@dataclass
class ResultadoDespacho:
    """Qué hizo una pasada. Se loguea entero: es el diagnóstico del backbone."""

    procesados: int = 0
    ignorados: int = 0
    in_app: int = 0
    digest: int = 0
    correos: int = 0
    correos_fallidos: int = 0
    webhooks: int = 0
    fallidos: int = 0
    #: Pendientes que superaron su antigüedad máxima: se dieron por despachados
    #: sin entregarse (ver :func:`caducar_viejos`).
    caducados: int = 0
    #: Los eventos ya intentados y si el último lote vino lleno: es lo que necesita
    #: ``dispatch_pending(continuar=…)`` para pedir el siguiente.
    intentados: set[int] = field(default_factory=set)
    quedan: bool = False


# ── Resolución de destinatarios ──────────────────────────────────────────────


@dataclass
class _CachePasada:
    """Caché acotada a una pasada de :func:`dispatch_pending`.

    Evita repetir ``get_user_by_id`` entre eventos y evita recalcular
    :func:`_destinatarios` para cada canal (``in_app``, ``digest``, ``webhook``)
    del mismo evento.
    """

    usuarios: dict[int, Mapping[str, object] | None] = field(default_factory=dict)
    destinatarios_por_evento: dict[int, list[Destinatario]] = field(default_factory=dict)
    en_pausa: dict[int, Entrega | None] = field(default_factory=dict)


_CACHE_PASADA: ContextVar[_CachePasada | None] = ContextVar("_CACHE_PASADA", default=None)


def _a_int(valor: object) -> int | None:
    if isinstance(valor, bool) or not isinstance(valor, int | str):
        return None
    try:
        return int(valor)
    except ValueError:
        return None


def _obtener_usuario(user_id: int) -> Mapping[str, object] | None:
    """Lee ``users`` por id, reutilizando la lectura dentro de la misma pasada."""
    cache = _CACHE_PASADA.get()
    if cache is not None and user_id in cache.usuarios:
        return cache.usuarios[user_id]
    from db.users import get_user_by_id

    usuario = get_user_by_id(user_id)
    if cache is not None:
        cache.usuarios[user_id] = usuario
    return usuario


def _usuario_a_destinatario(user_id: int, organization_id: int) -> Destinatario | None:
    """Convierte un id de usuario en destinatario, o ``None`` si no sirve.

    Los eventos de ``pursuit.*`` viajan con ids de usuario porque es lo que
    tiene a mano quien los emite. La traducción a ``user_key`` (la clave opaca
    con la que se indexan las notificaciones) y al email de entrega se hace
    aquí, en un solo sitio, y no en cada productor.
    """
    from shared.identity import user_key_from_email

    usuario = _obtener_usuario(int(user_id))
    if usuario is None:
        return None
    raw_email = usuario.get("email")
    email = str(raw_email) if raw_email else None
    return Destinatario(
        user_key=user_key_from_email(email, int(user_id)),
        organization_id=organization_id,
        user_id=int(user_id),
        email=email,
    )


def _ids_de_pursuit(payload: Mapping[str, object]) -> list[int]:
    candidatos = payload.get("destinatarios")
    if not isinstance(candidatos, Iterable) or isinstance(candidatos, str | bytes):
        candidatos = ()
    ids = (_a_int(v) for v in (payload.get("responsible_user_id"), *candidatos))
    return [uid for uid in ids if uid is not None]


def _destinatarios_pursuit(
    evento: Mapping[str, object],
    payload: Mapping[str, object],
    organization_id: int,
    actor_id: int | None,
) -> list[Destinatario]:
    if not organization_id:
        log.warning(
            "event_dispatch_sin_organizacion",
            event_id=evento.get("id"),
            tipo=str(evento.get("event_type") or ""),
        )
        return []
    return [
        resuelto
        for user_id in dict.fromkeys(_ids_de_pursuit(payload))
        if user_id != actor_id
        and (resuelto := _usuario_a_destinatario(user_id, organization_id)) is not None
    ]


def _destinatario_desde_seguidor(
    fila: object, organization_id: int, actor_id: int | None
) -> Destinatario | None:
    if not isinstance(fila, dict):
        return None
    user_key = str(fila.get("user_key") or "")
    # Clave solo en eventos escritos antes de 2026-11-23 (los productores
    # ya mandan solo el id); los anteriores a v129 ni siquiera traen el id,
    # y su alerta sale sólo con clave.
    bruto = _a_int(fila.get("user_id"))
    if not user_key:
        # Los productores nuevos (F1.5, F3.4, F5.1) mandan sólo el
        # ``user_id`` (ADR-030): la traducción a la clave de la bandeja
        # vive aquí, en el único sitio que ya la hacía para ``pursuit.*``.
        if bruto is None:
            return None
        org_fila = _a_int(fila.get("organization_id")) or organization_id or 0
        if not org_fila:
            return None
        resuelto = _usuario_a_destinatario(bruto, org_fila)
        if resuelto is not None and resuelto.user_id != actor_id:
            return resuelto
        return None
    return Destinatario(
        user_key=user_key,
        organization_id=_a_int(fila.get("organization_id")) or organization_id or 0,
        user_id=bruto,
        email=str(fila["email"]) if fila.get("email") else None,
    )


def _deduplicar_destinatarios(candidatos: Iterable[Destinatario]) -> list[Destinatario]:
    # La misma persona puede llegar dos veces —favorito y responsable de la
    # oportunidad sobre el mismo expediente—; un solo aviso y una sola línea
    # de digest por persona y organización.
    unicos: dict[tuple[str, int], Destinatario] = {}
    for destinatario in candidatos:
        unicos.setdefault((destinatario.user_key, destinatario.organization_id), destinatario)
    return list(unicos.values())


def _destinatarios_seguidores(
    payload: Mapping[str, object], organization_id: int, actor_id: int | None
) -> list[Destinatario]:
    filas = payload.get("seguidores")
    if not isinstance(filas, Iterable) or isinstance(filas, str | bytes):
        return []
    resueltos = (
        dest
        for fila in filas
        if (dest := _destinatario_desde_seguidor(fila, organization_id, actor_id)) is not None
    )
    return _deduplicar_destinatarios(resueltos)


def _destinatarios(evento: EventoPendiente) -> list[Destinatario]:
    """A quién va la salida personal de este evento.

    Dos formas, según la familia, y las dos deliberadas:

    - ``pursuit.*`` trae ids de usuario (``responsible_user_id``,
      ``destinatarios``): quien emite el evento está dentro de una organización
      y conoce a las personas por su id.
    - El resto (``licitacion.cambiada``, ``adjudicacion.detectada``,
      ``renovacion.en_ventana``) trae ``seguidores``: pares
      ``(user_id, organization_id)`` que el productor ya resolvió en SQL,
      porque «quién sigue este expediente» es una consulta y no un dato del
      cambio. Los eventos escritos antes de 2026-11-23 pueden traer además, o
      en vez del id, la ``user_key``; siguen en cola y se aceptan igual.

    **Quien origina el evento nunca es destinatario**: asignarse a uno mismo o
    comentar en la propia oportunidad no genera aviso ni correo.
    """
    raw_payload = evento.get("payload")
    payload: Mapping[str, object] = raw_payload if isinstance(raw_payload, Mapping) else {}
    tipo = str(evento.get("event_type") or "")
    organization_id = (
        _a_int(evento.get("organization_id")) or _a_int(payload.get("organization_id")) or 0
    )
    actor_id = _a_int(payload.get("actor_user_id"))

    if tipo.startswith("pursuit."):
        return _destinatarios_pursuit(evento, payload, organization_id, actor_id)
    return _destinatarios_seguidores(payload, organization_id, actor_id)


def _destinatarios_de_evento(evento: EventoPendiente) -> list[Destinatario]:
    """Resuelve destinatarios una sola vez por evento dentro de ``dispatch_pending``."""
    cache = _CACHE_PASADA.get()
    event_id = _a_int(evento.get("id"))
    if cache is None or event_id is None:
        return _los_que_siguen(_destinatarios(evento))
    if event_id not in cache.destinatarios_por_evento:
        cache.destinatarios_por_evento[event_id] = _los_que_siguen(_destinatarios(evento))
    return cache.destinatarios_por_evento[event_id]


def _los_que_siguen(destinatarios: list[Destinatario]) -> list[Destinatario]:
    """Quita a quien ya no es miembro activo de la organización del aviso.

    Se mira al entregar y no en cada productor: el favorito, la oportunidad o el
    contrato siguen a su nombre después de irse. Las filas antiguas sin id o sin
    organización se quedan: no hay membresía que mirar.
    """
    from db.repositories.organizations import OrganizationRepository

    con_id = {d.organization_id for d in destinatarios if d.organization_id and d.user_id}
    activas = OrganizationRepository().membresias_activas(con_id)
    return [
        d
        for d in destinatarios
        if not (d.organization_id and d.user_id) or (d.organization_id, d.user_id) in activas
    ]


def _en_pausa(user_id: int | None) -> Entrega | None:
    """Los ajustes de quien tiene hoy los avisos en pausa; ``None`` si no los tiene.

    Si no se pueden leer, no hay pausa: un correo de más se ve, uno de menos no.
    """
    if user_id is None:
        return None
    cache = _CACHE_PASADA.get()
    if cache is not None and user_id in cache.en_pausa:
        return cache.en_pausa[user_id]
    from services.entrega_avisos import en_pausa

    try:
        entrega = en_pausa([user_id]).get(user_id)
    except Exception:
        log.warning("event_dispatch_entrega_ilegible", exc_info=True)
        return None
    if cache is not None:
        cache.en_pausa[user_id] = entrega
    return entrega


def _relevo_de(persona: Destinatario) -> Destinatario | None:
    """Quién recibe hoy los plazos de esa persona, si está en pausa y su relevo vale.

    No vale quien está fuera de la organización del aviso o también en pausa.
    """
    entrega = _en_pausa(persona.user_id)
    if entrega is None or entrega.relevo_user_id is None or _en_pausa(entrega.relevo_user_id):
        return None
    relevo = _usuario_a_destinatario(entrega.relevo_user_id, persona.organization_id)
    return relevo if relevo is not None and _los_que_siguen([relevo]) else None


def _relevos(
    evento: EventoPendiente, spec: EspecificacionEvento
) -> dict[Destinatario, Destinatario]:
    """Quién recibe el plazo de cada persona en pausa. Falta quien se lo queda."""
    if not spec.es_plazo:
        return {}
    return {
        persona: relevo
        for persona in _destinatarios_de_evento(evento)
        if (relevo := _relevo_de(persona)) is not None
    }


def _modo_de_correo(persona: Destinatario, spec: EspecificacionEvento) -> str:
    from services.notifications import modo_email_de

    if spec.preferencia_email:
        # Con su propio respaldo (`user_event_prefs` y el defecto del
        # evento): la asignación sale al momento aunque nadie lo haya elegido.
        return _frecuencia_explicita_en_ajustes(persona, spec, "email") or modo_email_de(
            spec.tipo, user_id=persona.user_id
        )
    return _frecuencia_en_ajustes(persona, spec, "email") or spec.email_por_defecto


def _correo_que_llega(persona: Destinatario) -> str | None:
    """Su dirección, o ``None`` si no la tiene o está suprimida."""
    from db.email_supresion import esta_suprimida

    email = persona.email or _email_de(persona)
    return email if email and not esta_suprimida(email) else None


def _le_puede_llegar(relevo: Destinatario, spec: EspecificacionEvento) -> bool:
    """Si no, el plazo se queda con la persona: a alguien le tiene que llegar."""
    return _modo_de_correo(relevo, spec) != "off" and _correo_que_llega(relevo) is not None


def _plazo_de_la_fila(fila: JsonDict) -> tuple[EspecificacionEvento, int, int] | None:
    """Su tipo, el evento y la organización, si la fila del resumen es un plazo."""
    spec = CATALOGO.get(str(fila.get("evento_tipo")))
    organizacion = _a_int(fila.get("evento_organization_id"))
    if spec is None or not spec.es_plazo or not organizacion:
        return None
    return spec, -int(fila["entry_id"]) // DIGEST_HUECOS_POR_EVENTO, organizacion


def _en_resumen(organization_id: int | None, user_id: int | None) -> str:
    """Con qué clave se anota un plazo que llegó en un resumen y no al momento."""
    return f"{organization_id}:{user_id}:resumen"


def anotar_plazos_del_resumen(filas: list[JsonDict]) -> None:
    """Deja escrito a quién le han llegado los plazos de un resumen que ya ha salido.

    Que la fila de la cola conste como enviada no lo dice: también se cierran así las que
    se descartan, las que se dan por perdidas y las que recibió otra persona.
    """
    for fila in filas:
        if (plazo := _plazo_de_la_fila(fila)) is not None:
            _, evento_id, organizacion = plazo
            registrar_entrega(evento_id, "digest", _en_resumen(organizacion, fila["user_id"]))


def pasar_plazos_al_relevo(filas: list[JsonDict]) -> list[JsonDict]:
    """Las filas del resumen, con los plazos de quien está en pausa a nombre de su relevo.

    Son los que se encolaron antes de la pausa: con ella ya salen al momento. En la cola
    siguen siendo de la persona, y cada pasada vuelve a mirar quién los recibe.

    Quien releva lo recibe una vez aunque también fuera suyo o de otra persona a la que
    releva. ``en_cola`` lleva todas las filas que cubre cada una, con su ``user_key``.
    """
    from db.repositories.watchlist import WatchlistRepository

    cola = WatchlistRepository()
    pasadas: list[JsonDict] = []
    cubren: dict[tuple[int, int], dict[int, str]] = {}
    cubiertas: set[int] = set()
    for fila in filas:
        en_cola = {int(fila["id"]): str(fila.get("user_key") or "")}
        plazo = _plazo_de_la_fila(fila)
        relevo = (
            _relevo_de(Destinatario(str(fila["user_key"]), plazo[2], _a_int(fila["user_id"])))
            if plazo is not None
            else None
        )
        if (
            plazo is None
            or relevo is None
            or relevo.user_id is None
            or not _le_puede_llegar(relevo, plazo[0])
        ):
            pasadas.append({**fila, "en_cola": en_cola})
            continue
        evento_id, organizacion = plazo[1:]
        if ya := cubren.get((evento_id, relevo.user_id)):
            ya.update(en_cola)
            continue
        claves = {f"{organizacion}:{relevo.user_id}", _en_resumen(organizacion, relevo.user_id)}
        if claves & entregas_registradas(evento_id, "digest"):
            cola.mark_digests_sent(list(en_cola))
            continue
        esperan = cola.digests_de_un_evento(evento_id, relevo.user_id)
        cubiertas |= esperan.keys()
        en_cola.update(esperan)
        cubren[evento_id, relevo.user_id] = en_cola
        suya = {
            "user_id": relevo.user_id,
            "user_key": relevo.user_key,
            "recipient_email": relevo.email,
        }
        pasadas.append({**fila, **suya, "en_cola": en_cola})
    return [fila for fila in pasadas if fila["id"] not in cubiertas]


# ── Canales ──────────────────────────────────────────────────────────────────


def _titulo_y_cuerpo(evento: EventoPendiente, spec: EspecificacionEvento) -> tuple[str, str]:
    """Texto de la notificación in-app: el título del catálogo y el detalle."""
    payload = evento.get("payload") or {}
    referencia = str(
        payload.get("titulo") or payload.get("licitacion_id") or payload.get("id_externo") or ""
    )
    # F5.3: el aviso con nombre («Plazo ampliado al 12/10») sustituye al
    # título genérico de la familia. Los eventos anteriores a F5.3 que sigan en
    # cola no lo traen y salen con el título del catálogo, como siempre.
    encabezado = str(payload.get("aviso_titulo") or spec.titulo)
    titulo = f"{encabezado}: {referencia}".strip().rstrip(":")[:200]
    partes: list[str] = []
    if payload.get("aviso_detalle"):
        partes.append(str(payload["aviso_detalle"]))
    cambios = payload.get("valores")
    if isinstance(cambios, dict) and cambios:
        partes.append(
            " · ".join(
                f"{campo}: {(valor or {}).get('antes', '—')} → {(valor or {}).get('despues', '—')}"
                for campo, valor in sorted(cambios.items())
                if isinstance(valor, dict)
            )
        )
    elif payload.get("detalle"):
        partes.append(str(payload["detalle"]))
    cuerpo = " — ".join(p for p in partes if p) or referencia
    return titulo, cuerpo[:1000]


#: Claves del payload que distinguen dos avisos del mismo tipo sobre el mismo
#: expediente. Es el hecho y no el evento: el mismo hecho reemitido no debe
#: duplicar la bandeja, y otro hecho (otra fecha, otro umbral) sí es otro aviso.
_DISCRIMINANTES: dict[str, tuple[str, ...]] = {
    "pursuit.task_due": ("task_id", "vence"),
    "pursuit.mentioned": ("comment_id",),
    "pursuit.cartera_vence": ("cartera_id", "meses", "fecha_fin"),
    "licitacion.documento_nuevo": ("documento_id",),
    # Con el estado: si una persona corrige lo que cerró la regla, es otro aviso.
    "licitacion.reporte_resuelto": ("reporte_id", "estado"),
    "competidor.adjudicacion_en_mi_segmento": ("empresa_id",),
    "cuenta.vencimiento_proximo": ("fecha_fin",),
    # Sin expediente, el único de la tabla no deduplica (`licitacion_id` es
    # NULL): lo hace el productor.
    "organizacion.documento_caduca": ("documento_id", "umbral"),
}


def _tipo_notificacion(evento: EventoPendiente, spec: EspecificacionEvento) -> str:
    """Valor de ``user_notifications.type`` para este evento concreto.

    El único de ``user_notifications`` es ``(user_id, licitacion_id, type)``
    (v162; por ``user_key`` en las filas sin id), así que un ``type`` fijo por familia haría que el **segundo** cambio del
    mismo expediente no llegara nunca: la fila ya existiría. Añadir el id del
    evento hace que cada cambio real sea una alerta distinta y que reintentar
    el mismo evento siga siendo un no-op, que es justo la idempotencia que se
    quiere.
    """
    base = spec.tipo_notificacion or spec.tipo
    payload = evento.get("payload") or {}
    if spec.tipo == "licitacion.cambiada":
        # El discriminante es la fila de historial y no el id del evento: un
        # backfill que vuelva a derivar el historial escribe eventos nuevos
        # para cambios viejos, y con el id del evento cada backfill repetiría
        # todas las alertas de la bandeja.
        return f"{base}:{payload.get('history_id') or evento.get('id')}"
    if spec.tipo in ("plazo.recordatorio", "renovacion.en_ventana"):
        # El productor ya calcula el `type` con la ventana o la fecha
        # (`deadline_7`, `accion_0`…): son los mismos valores que escribía
        # antes de pasar al outbox, así que lo ya avisado no se repite.
        return str(payload.get("aviso") or base)
    if spec.tipo == "renovacion.en_segmento":
        # Una regla avisa varias veces, cada una de contratos distintos. El id
        # del evento es además de donde la campana saca el enlace
        # (`db.notifications._DESTINO_DE_LA_ALERTA`).
        return f"{base}:{evento.get('id')}"
    return ":".join([base, *(str(payload.get(c)) for c in _DISCRIMINANTES.get(spec.tipo, ()))])


def _frecuencia_en_ajustes(
    destinatario: Destinatario, spec: EspecificacionEvento, canal: str
) -> str | None:
    """Frecuencia del canal en Ajustes (``notification_preferences``), o ``None``.

    Solo para los eventos cuyo interruptor vive en Ajustes (``clave_ajustes``)
    y destinatarios con ``user_id``: esa tabla se indexa por id. ``None``
    significa «este evento no se gobierna desde Ajustes» y deja la decisión al
    camino de siempre.

    Fail-safe hacia el defecto del canal y no hacia ``off``, por lo mismo que
    ``services.notifications.modo_email_de``: silenciar por un fallo de lectura
    es el modo de fallo que nadie detecta.

    Es la lectura de los canales **personales** (``in_app``, ``email``). El
    destino del ``webhook`` es de la organización y ahí solo cuenta lo que cada
    persona fijó: usa :func:`_frecuencia_explicita_en_ajustes`.
    """
    if spec.clave_ajustes is None or destinatario.user_id is None:
        return None
    from db.repositories import notification_preferences as prefs

    try:
        return prefs.resolver(
            destinatario.user_id,
            tipo=spec.clave_ajustes,
            canal=canal,
            organization_id=destinatario.organization_id or None,
        )
    except Exception:
        log.warning("event_dispatch_prefs_ilegibles", tipo=spec.tipo, canal=canal, exc_info=True)
        return prefs.frecuencia_por_defecto(canal, spec.clave_ajustes)


def _frecuencia_explicita_en_ajustes(
    destinatario: Destinatario, spec: EspecificacionEvento, canal: str
) -> str | None:
    """Frecuencia que el destinatario **fijó** en Ajustes, o ``None`` si no dijo nada.

    Mismas condiciones que :func:`_frecuencia_en_ajustes` (evento con
    ``clave_ajustes`` y destinatario con ``user_id``), pero sin rellenar con el
    defecto del canal: ``None`` es «sin opinión» y el llamador decide qué hacer
    con ello.

    El fail-safe también es «sin opinión»: un fallo de lectura no puede
    convertirse en un ``off`` que silencie el webhook de toda la organización.
    """
    if spec.clave_ajustes is None or destinatario.user_id is None:
        return None
    from db.repositories import notification_preferences as prefs

    try:
        return prefs.resolver_explicita(
            destinatario.user_id,
            tipo=spec.clave_ajustes,
            canal=canal,
            organization_id=destinatario.organization_id or None,
        )
    except Exception:
        log.warning("event_dispatch_prefs_ilegibles", tipo=spec.tipo, canal=canal, exc_info=True)
        return None


def _webhook_apagado_por_todos(evento: EventoPendiente, spec: EspecificacionEvento) -> bool:
    """¿Todos los destinatarios apagaron el canal ``webhook`` de este aviso en Ajustes?

    Es la regla con la que la preferencia personal gobierna una suscripción de
    organización (ver :func:`_canal_webhook`). Devuelve ``False`` —el webhook
    sale— cuando el evento no se gobierna desde Ajustes, cuando no tiene
    destinatarios a quienes preguntar, o cuando al menos uno no lo apagó
    explícitamente (fila ``immediate``/``daily`` o ninguna fila).
    """
    if not spec.webhook_en_ajustes:
        return False
    destinatarios = _destinatarios_de_evento(evento)
    if not destinatarios:
        return False
    return all(
        _frecuencia_explicita_en_ajustes(destinatario, spec, "webhook") == "off"
        for destinatario in destinatarios
    )


def _titulo_push(evento: EventoPendiente, spec: EspecificacionEvento) -> str | None:
    """Lo que dirán los dispositivos, o ``None`` si este aviso se queda en la campana.

    De un plazo, solo cuando queda una semana o menos, y con su fecha: de noche espera a
    la mañana, y un «mañana» ya no sería verdad.
    """
    from services.email_digest import DIAS_CIERRE_PROXIMO
    from shared.dates import hoy_peninsular

    if spec.push is None or not spec.es_plazo:
        return spec.push
    vence = (evento.get("payload") or {}).get("vence")
    if not vence:
        return None
    dia = date.fromisoformat(str(vence))
    if (dia - hoy_peninsular()).days > DIAS_CIERRE_PROXIMO:
        return None
    return f"{spec.push} · {dia:%d/%m}"


def _canal_in_app(evento: EventoPendiente, spec: EspecificacionEvento) -> int:
    from db.notifications import insert_user_notification

    payload = evento.get("payload") or {}
    licitacion_id = payload.get("licitacion_id") or payload.get("id_externo")
    titulo, cuerpo = _titulo_y_cuerpo(evento, spec)
    tipo = _tipo_notificacion(evento, spec)
    escritas = 0
    # A la persona en pausa también: la campana lo anota todo.
    siguen = _destinatarios_de_evento(evento)
    con_aviso = {d.user_id for d in siguen}
    relevados = _relevos(evento, spec)
    relevos = {r.user_id: r for r in relevados.values() if r.user_id not in con_aviso}
    push = _titulo_push(evento, spec)
    for destinatario in [*siguen, *relevos.values()]:
        if not destinatario.organization_id:
            continue
        if _frecuencia_en_ajustes(destinatario, spec, "in_app") == "off":
            continue
        # En pausa no suena nada, salvo un plazo que nadie releva: como el correo.
        callado = push is not None and (
            destinatario in relevados
            or (not spec.es_plazo and _en_pausa(destinatario.user_id) is not None)
        )
        if insert_user_notification(
            push_titulo=None if callado else push,
            user_key=destinatario.user_key,
            user_id=destinatario.user_id,
            type_=tipo,
            title=titulo,
            body=cuerpo,
            licitacion_id=str(licitacion_id) if licitacion_id else None,
            organization_id=destinatario.organization_id,
            # Con la regla, la campana ofrece pausarla.
            rule_id=_a_int(payload.get("rule_id")),
        ):
            escritas += 1
    return escritas


class _DigestIncompleto(RuntimeError):
    """Algún destinatario del canal ``digest`` falló; lleva lo que sí salió."""

    def __init__(self, *, enviados: int, correos_fallidos: int) -> None:
        super().__init__("digest_delivery_failed")
        self.enviados = enviados
        self.correos_fallidos = correos_fallidos


def _canal_digest(evento: EventoPendiente, spec: EspecificacionEvento) -> tuple[int, int]:
    """Correo del evento según la preferencia de cada destinatario (S4.6).

    Devuelve ``(filas_encoladas, correos_enviados)``.

    - ``immediate`` sale en esta misma pasada.
    - ``daily`` se encola en ``pending_digests`` y lo agrupa el digest diario.
    - ``off`` no escribe nada: es la única forma de que «desactivado» signifique
      lo que dice, porque una fila encolada acaba entregándose.

    A quien está en pausa todo se le encola, y el resumen lo espera hasta que vuelve
    (``services/entrega_avisos.py``). Los plazos no: salen al momento, para su relevo si
    lo dejó y le puede llegar, y para ella si no.

    El modo es el del canal ``email`` de Ajustes. Los eventos con
    ``preferencia_email`` (S4.6), si nadie lo fijó ahí, caen a
    ``services.notifications.modo_email_de``.

    Un destinatario que falla no frena a los demás: el canal se da por fallido
    al final y el reintento salta a quien ya lo recibió (``entregas_registradas``;
    encolar en ``pending_digests`` ya es idempotente).
    """
    if not spec.preferencia_email and spec.clave_ajustes is None:
        return 0, 0

    from db.repositories import uso_diario
    from services.app_urls import frontend_base_url
    from services.email_digest import (
        asunto_evento,
        marca_de_correo,
        render_evento,
        url_de_baja_de_tipo,
    )

    payload = evento.get("payload") or {}
    licitacion_id = str(payload.get("licitacion_id") or payload.get("id_externo") or "")
    encoladas = 0
    enviados = 0
    fallos = 0
    correos_fallidos = 0
    ya_recibido: set[str] | None = None
    siguen = _destinatarios_de_evento(evento)
    relevos = {p: r for p, r in _relevos(evento, spec).items() if _le_puede_llegar(r, spec)}
    relevan = {r.user_id for r in relevos.values()}
    atendidos: set[str] = set()

    # La posición es la de la lista entera: si dependiera de quién sigue, una baja
    # entre dos intentos le daría a uno la línea que ya ocupa otro. Quien releva
    # ocupa la de la persona a la que releva.
    for posicion, persona in enumerate(_destinatarios(evento)):
        if persona not in siguen:
            continue
        destinatario = relevos.get(persona, persona)
        # Sin `user_id` (evento anterior a v181) solo queda la posición, que es
        # estable: sale del payload del evento.
        clave = f"{destinatario.organization_id}:{destinatario.user_id or f'p{posicion}'}"
        if clave in atendidos:
            # Quien releva a dos personas, o ya lo recibía, lo recibe una vez.
            continue
        atendidos.add(clave)
        modo = _modo_de_correo(destinatario, spec)
        if modo == "off":
            continue
        if destinatario.user_id in relevan:
            # Su propio resumen puede tardar días o no salir nunca.
            modo = "immediate"
        elif _en_pausa(destinatario.user_id):
            # Un plazo no puede ir al resumen, que espera a que vuelva.
            modo = "immediate" if spec.es_plazo else "daily"
        email = _correo_que_llega(destinatario)
        # Una dirección suprimida se salta: tratarla como un envío fallido
        # reintentaría el evento entero hasta agotar su cupo.
        if email is None:
            continue
        if modo == "daily":
            from services.watchlist import store_pending_digest

            entry_id = entry_id_de_digest(int(evento["id"]), posicion)
            if entry_id is None:
                continue
            ok = store_pending_digest(
                destinatario.user_key,
                email,
                entry_id,
                licitacion_id,
                "daily",
                now_utc_iso(),
                user_id=destinatario.user_id,
            )
            # Comprobación explícita `is False`: en producción devuelve bool;
            # así se libera el reclamo en error real sin romper dobles de test
            # que no devuelven valor (None).
            if ok is False:
                fallos += 1
                continue
            encoladas += 1
            continue
        if ya_recibido is None:
            ya_recibido = entregas_registradas(int(evento["id"]), "digest")
        en_resumen = _en_resumen(destinatario.organization_id, destinatario.user_id)
        if clave in ya_recibido or en_resumen in ya_recibido:
            continue
        titulo, cuerpo = _titulo_y_cuerpo(evento, spec)
        base_url = frontend_base_url()
        url_baja = url_de_baja_de_tipo(
            destinatario.user_id, spec.clave_ajustes or spec.tipo, base_url
        )
        texto, html = render_evento(
            titulo=titulo,
            cuerpo=cuerpo,
            licitacion_id=licitacion_id,
            base_url=base_url,
            url_baja=url_baja,
            ruta=str(payload["enlace"]) if payload.get("enlace") else None,
            # Dos cifras del id: separan los avisos de una pasada sin señalar cuál es.
            marca=marca_de_correo("aviso", str(int(evento["id"]) % 100)),
        )
        from observability.alerts import enviar_email_transaccional

        enviado = enviar_email_transaccional(
            to_addr=email,
            subject=asunto_evento(str(payload.get("aviso_titulo") or spec.titulo), licitacion_id),
            texto=texto,
            html=html,
            unsubscribe_url=url_baja,
            tipo="aviso",
        )
        if enviado is False:
            fallos += 1
            correos_fallidos += 1
            continue
        if enviado:
            registrar_entrega(int(evento["id"]), "digest", clave)
            uso_diario.sumar("aviso_enviado")
            enviados += 1
    if fallos:
        raise _DigestIncompleto(enviados=enviados, correos_fallidos=correos_fallidos)
    return encoladas, enviados


#: Huecos por evento en el ``entry_id`` negativo de ``pending_digests``.
DIGEST_HUECOS_POR_EVENTO = 100


def entry_id_de_digest(event_id: int, posicion: int) -> int | None:
    """``entry_id`` con el que un evento se encola en ``pending_digests``.

    Negativo, y codifica el evento y la posición del destinatario:
    ``-(event_id * 100 + posicion)``. Dos restricciones de la tabla obligan a
    esta forma, y las dos se resolverían con una columna que hoy no existe:

    - ``entry_id`` apuntaba a una regla (``watchlist_rules``) o a una entrada
      legada (``watchlist_cpv``) sin discriminador. Con el id del evento en
      positivo, un evento cuyo id coincidiera con el de una regla del mismo
      usuario salía en el digest con los criterios de esa regla. El signo
      negativo es el discriminador: ninguna secuencia de esas tablas es
      negativa, y ``load_pending_digests`` sólo cruza con ``domain_events`` las
      filas con ``entry_id < 0``.
    - El único es ``(entry_id, licitacion_id)``, sin destinatario. Con un
      ``entry_id`` por evento, el segundo seguidor del mismo expediente chocaba
      con el primero y su fila se descartaba en silencio (``DO NOTHING``).

    La posición es la del destinatario en :func:`_destinatarios`, que es
    determinista: reintentar el mismo evento reproduce los mismos ``entry_id``
    y el ``ON CONFLICT`` lo hace idempotente.

    Devuelve ``None`` cuando no hay hueco —más de 99 destinatarios para un
    evento, o un ``event_id`` por encima de ~21 millones, donde el producto ya
    no cabe en el ``integer`` de la columna—: ese destinatario se queda sin la
    línea del digest (la campana sí le llega) y el log lo dice. Una columna
    propia para el evento en ``pending_digests`` retiraría este límite; hasta
    entonces, la cola lleva miles de eventos, no millones.
    """
    maximo_int4 = 2**31 - 1
    codificado = event_id * DIGEST_HUECOS_POR_EVENTO + posicion
    if posicion >= DIGEST_HUECOS_POR_EVENTO or codificado > maximo_int4:
        log.warning("event_dispatch_digest_sin_hueco", event_id=event_id, posicion=posicion)
        return None
    return -codificado


def _email_de(destinatario: Destinatario) -> str | None:
    """Correo del destinatario cuando el productor no lo trajo en el payload.

    Los seguidores de un expediente viajan con clave e id, no con correo: el
    correo es dato personal y el evento se guarda para siempre en una tabla
    append-only. Se resuelve aquí, en el momento de entregar, y sólo para el
    canal que lo necesita.
    """
    if destinatario.user_id is None:
        return None
    usuario = _obtener_usuario(int(destinatario.user_id))
    email = usuario.get("email") if usuario else None
    return str(email) if email else None


def _ambitos_del_webhook(organization_id: object, seguidores: object) -> list[int | None]:
    """Organizaciones cuyos webhooks reciben el evento; ``None`` = solo los globales.

    Un evento con organización sale por los webhooks de esa organización (y los
    globales). Un evento sin ella es de instancia y sale solo por los globales,
    con una excepción de transición: los ``licitacion.cambiada`` que
    ``services/contract_events`` escribía antes de 2026-11 no llevaban
    organización pero sí los seguidores de todas. Si siguen en cola se reparten
    por las organizaciones que aparecen en esos seguidores, no por todas.
    Retirable cuando haya pasado ``EVENT_DISPATCH_MAX_AGE_HOURS`` del despliegue.
    """
    if organization_id is not None:
        return [int(str(organization_id))]
    if not isinstance(seguidores, list):
        return [None]
    de_los_seguidores = {
        int(fila["organization_id"])
        for fila in seguidores
        if isinstance(fila, dict) and fila.get("organization_id")
    }
    ambitos: list[int | None] = [*sorted(de_los_seguidores)]
    return ambitos or [None]


def _canal_webhook(
    evento: EventoPendiente,
    spec: EspecificacionEvento,
    *,
    webhook_objetivo: int | None = None,
    con_globales: bool = True,
) -> int:
    """Entrega el evento a los webhooks suscritos. Devuelve entregas con 2xx.

    La salida es :func:`db.webhooks.entregar_firmado`: firmas HMAC v1 y v2,
    allowlist SSRF, pinning de DNS,
    ``X-Webhook-Delivery`` estable y, si el primer intento falla, reintento con
    backoff por ``webhook_reintentos`` (C2.4). Hasta 2026-10 el despachador
    tenía su propia copia sin reintento, así que un receptor caído perdía el
    evento del outbox. Lo propio de este canal es de dónde sale el cuerpo (la
    plantilla del formato del webhook, sin ``seguidores``) y qué filas se
    consultan (las de la organización del evento, más las globales sin dueño;
    un evento sin organización solo sale por las globales, ver
    :func:`_ambitos_del_webhook`). Sin ``con_globales``, solo las de la organización:
    es lo que toca con lo de una sola persona.

    **Preferencia personal sobre una suscripción de organización (R7.2).** El
    webhook es de la organización (``webhooks`` no tiene ``user_id``) y la
    preferencia de Ajustes es de cada persona, así que el canal no puede
    filtrar destinatario a destinatario como ``in_app`` o ``email``: el aviso
    sale entero o no sale. La regla es la del opt-out unánime: para los
    eventos con ``webhook_en_ajustes``, el webhook **no** recibe el aviso solo
    si **todos** sus destinatarios lo apagaron explícitamente para el canal
    ``webhook``; basta uno que lo tenga en ``immediate``/``daily`` o que no
    haya dicho nada para que salga. Los demás eventos no lo consultan.

    Por qué «sin fila» cuenta como «que salga»: tratarla como apagado habría cortado de golpe los ``pursuit.*`` de
    todos los webhooks ya dados de alta (Slack, Teams) hasta que cada
    destinatario entrara en Ajustes a encenderlo, y ninguno de ellos habría
    pedido silencio. Lo que la persona no dijo lo decide la suscripción de la
    organización, que sí lo pidió. ``daily`` equivale a ``immediate``: un
    webhook no tiene digest.

    Un aviso bloqueado no deja fila en ``webhook_deliveries``: no hubo intento
    de entrega que registrar. Documentado en ``docs/integraciones/webhooks.md``.
    """
    from db.repositories.webhooks import WebhookRepository
    from db.webhooks import entregar_firmado

    repo = WebhookRepository()
    organization_id = evento.get("organization_id")
    payload = dict(evento.get("payload") or {})
    # Los seguidores son dato interno del despachador (quién recibe la campana):
    # llevan `user_key` —sha256 del correo sin sal— e ids de usuario, y un
    # webhook sale del sistema. Nunca viajan en el cuerpo.
    seguidores = payload.get("seguidores")
    payload.pop("webhook_id", None)
    for clave in CLAVES_INTERNAS:
        payload.pop(clave, None)
    if spec.tipo == "pursuit.mentioned":
        # El comentario es texto libre para el equipo: lo leen la campana y el correo.
        payload.pop("detalle", None)
    # Por id: un webhook global sale en la consulta de cada organización.
    suscriptores = {
        int(fila["id"]): fila
        for ambito in _ambitos_del_webhook(organization_id, seguidores)
        for fila in repo.list_active_subscribers(organization_id=ambito)
        if con_globales or fila.get("organization_id") is not None
    }
    if isinstance(webhook_objetivo, int) and spec.tipo == "watchlist_rule.matched":
        elegido = suscriptores.get(webhook_objetivo)
        candidatos = (
            [elegido]
            if elegido is not None
            and (
                elegido.get("organization_id") == organization_id
                or elegido.get("organization_id") is None
            )
            else []
        )
    else:
        candidatos = [
            fila
            for fila in suscriptores.values()
            if suscripcion_cubre(frozenset(fila.get("event_types") or []), spec.tipo)
        ]
    if not candidatos:
        return 0
    # Las preferencias se leen solo cuando hay a quién entregar: la mayoría de
    # las organizaciones no tiene webhooks y no hay por qué pagar la consulta.
    if _webhook_apagado_por_todos(evento, spec):
        log.info(
            "event_dispatch_webhook_apagado_en_ajustes",
            tipo=spec.tipo,
            organization_id=organization_id,
            webhooks=len(candidatos),
        )
        return 0
    formato_fijo: str | None = None
    if spec.tipo == "watchlist_match":
        # Contrato publicado desde v15 (antes lo emitía `trigger_event`, ya
        # retirado): sale solo con las
        # entradas inmediatas, siempre en JSON y con el correo del destinatario
        # en `recipient`. El evento no lo guarda: se lee de la entrada, y el
        # evento sin organización solo sale por los webhooks globales.
        inmediatas = [
            e
            for e in _entradas_de_watchlist(payload).values()
            if e.get("frequency") == "immediate" and e.get("email")
        ]
        if not inmediatas:
            return 0
        payload = {"recipient": str(inmediatas[0]["email"]), **payload}
        formato_fijo = "json"

    marca = str(evento.get("created_at") or now_utc_iso())
    entregados = 0
    fallos = 0
    ya_recibido = entregas_registradas(int(evento["id"]), "webhook")
    for fila in candidatos:
        if str(fila["id"]) in ya_recibido:
            continue
        cuerpo = json.dumps(
            renderizar(
                spec.tipo,
                payload,
                formato=formato_fijo or str(fila.get("formato") or ""),
                timestamp=marca,
            ),
            ensure_ascii=False,
            separators=(",", ":"),
        ).encode("utf-8")
        # Única salida a webhooks: firma v1 y v2, allowlist SSRF,
        # pinning de DNS, fila en `webhook_deliveries` con el cuerpo y, si el
        # primer intento falla, reintento por `webhook_reintentos` (C2.4). El
        # fallo HTTP no lanza: el canal queda resuelto y lo que falta es del
        # reintento, no de otra pasada del despachador —que duplicaría la
        # entrega con otro `X-Webhook-Delivery`—. Lanza si no puede dejar la fila:
        # ese webhook es el único que repite la pasada siguiente.
        try:
            entregado = entregar_firmado(
                webhook_id=int(fila["id"]),
                url=str(fila["url"]),
                stored_secret=str(fila["secret"]),
                event_type=spec.tipo,
                body=cuerpo,
                momento_iso=marca,
            )
        except Exception:
            log.warning("event_dispatch_webhook_failed", webhook_id=fila["id"], exc_info=True)
            fallos += 1
            continue
        registrar_entrega(int(evento["id"]), "webhook", str(fila["id"]))
        entregados += int(entregado)
    if fallos:
        raise RuntimeError("webhook_delivery_failed")
    return entregados


# ── Alertas de watchlist: el destinatario se lee del origen, no del evento ──
#
# `watchlist_rule.matched` y `watchlist_match` no traen seguidores: la persona,
# su correo y la frecuencia son de la regla o de la entrada, y se leen al
# despachar. En el payload, el correo llegaría a los webhooks y quedaría para
# siempre en `domain_events` (ADR-030).


def _ids(valores: object) -> list[str]:
    return [str(v) for v in valores if v] if isinstance(valores, list) else []


def _licitaciones(ids: list[str]) -> dict[str, JsonDict]:
    """Título, órgano, importe… de las licitaciones, por ``id_externo``."""
    from db.repositories.licitaciones import LicitacionRepository

    repo = LicitacionRepository()
    filas: dict[str, JsonDict] = {}
    # `get_by_ids` admite como mucho 100 ids por llamada.
    for inicio in range(0, len(ids), 100):
        for fila in repo.get_by_ids(ids[inicio : inicio + 100]):
            filas[fila["id_externo"]] = dict(fila)
    return filas


def _titulo_de_regla(regla: JsonDict, n: int) -> str:
    """Título de la campana de una regla, el mismo que escribía el job de reglas."""
    nombre = (
        regla.get("nombre")
        or regla.get("keyword")
        or (f"CPV {regla['cpv']}" if regla.get("cpv") else None)
        or "tu regla"
    )
    cuantas = "1 licitación nueva" if n == 1 else f"{n} licitaciones nuevas"
    return f"{cuantas} para «{nombre}»"


def _campana_de_regla(
    regla: JsonDict, licitaciones: list[str], created_at: str, evento: int | None = None
) -> int:
    """Una fila de campana por licitación, con ``rule_id``. Devuelve las nuevas.

    Idempotente: la puerta hace ``ON CONFLICT DO NOTHING`` sobre la identidad
    de la alerta, que es también la del anti-join de ``matches_since``.
    Tolerante a la ausencia de la tabla (BDs sin migración v48); cualquier otro
    fallo sube y libera el canal para la pasada siguiente.
    """
    from psycopg import errors as pg_errors

    from db.notifications import insert_user_notifications, insertar_avisos_equipo
    from services.email_digest import cierra_pronto

    rule_id = int(regla["id"])
    organization_id = regla.get("organization_id")
    if organization_id is None:
        # Una alerta sin ámbito no aparece en ninguna campana (misma regla que
        # `services/deadline_reminders`).
        log.warning(
            "user_notifications_sin_organizacion", rule_id=rule_id, matches=len(licitaciones)
        )
        return 0
    textos = _licitaciones(licitaciones)
    filas = []
    for lic_id in licitaciones:
        lic = textos.get(lic_id, {})
        filas.append(
            (lic_id, f"{lic.get('titulo') or '?'} | {lic.get('organo_contratacion') or '?'}")
        )
    raw_user_id = regla.get("user_id")
    urgentes = [i for i in licitaciones if cierra_pronto(textos.get(i, {}))]
    push = CATALOGO["watchlist_rule.matched"].push
    # De una regla semanal, al dispositivo solo lo que no llega a su resumen.
    push_solo = urgentes if regla.get("frequency") == "weekly" else None
    try:
        nuevas = insert_user_notifications(
            push_titulo=push,
            push_solo=push_solo,
            type_="rule_match",
            title=_titulo_de_regla(regla, len(licitaciones)),
            filas=filas,
            organization_id=int(organization_id),
            user_id=int(raw_user_id) if raw_user_id is not None else None,
            user_key=str(regla["user_key"]),
            rule_id=rule_id,
            created_at=created_at,
        )
    except pg_errors.UndefinedTable as exc:
        log.warning("user_notifications_write_skip", error=str(exc)[:100])
        return 0
    if regla.get("visibility") == "organization" and raw_user_id is not None and evento is not None:
        nuevas += insertar_avisos_equipo(
            rule_id=rule_id,
            organization_id=int(organization_id),
            titular=int(raw_user_id),
            evento=evento,
            created_at=created_at,
            titulo=f"Alerta de equipo · {regla.get('nombre') or regla.get('keyword') or rule_id}",
            filas=filas,
            urgentes=urgentes,
            push_titulo=push,
            push_solo=push_solo,
        )
    return nuevas


def _encolar_digest(entrada: JsonDict, licitaciones: list[str]) -> int:
    """Encola las coincidencias de una regla o entrada con su correo y frecuencia.

    ``entry_id`` positivo es el id del origen, que es como ``load_pending_digests``
    recupera sus criterios. Idempotente por ``(entry_id, licitacion_id)``. La
    puerta no lanza: si no encola, se lanza aquí para que el canal se reintente.

    De un resumen semanal, lo que cierra pronto sale en el diario: esperando al
    semanal llegaría con el plazo vencido.
    """
    from services.email_digest import cierra_pronto
    from services.watchlist import store_pending_digests

    raw_user_id = entrada.get("user_id")
    frecuencia = str(entrada.get("frequency") or "daily")
    lotes = {frecuencia: licitaciones}
    if frecuencia == "weekly":
        filas = _licitaciones(licitaciones)
        urgentes = [i for i in licitaciones if cierra_pronto(filas.get(i, {}))]
        lotes = {
            "daily": urgentes,
            "weekly": [i for i in licitaciones if i not in urgentes],
        }
    for destino, ids in lotes.items():
        if ids and not store_pending_digests(
            str(entrada["user_key"]),
            str(entrada["email"]),
            int(entrada["id"]),
            ids,
            destino,
            now_utc_iso(),
            user_id=int(raw_user_id) if raw_user_id is not None else None,
        ):
            raise RuntimeError(f"pending_digests no aceptó las coincidencias de {entrada['id']}")
    return len(licitaciones)


def _es_del_equipo(regla: JsonDict | None, evento: EventoPendiente) -> bool:
    """Una regla que era privada al evaluar o lo es ahora no sale al equipo."""
    return bool(
        regla
        and regla.get("active", True)
        and regla.get("organization_id") == evento.get("organization_id")
        and regla.get("visibility") == "organization"
        and (evento.get("payload") or {}).get("regla_compartida")
    )


def _sale_al_equipo(evento: EventoPendiente, spec: EspecificacionEvento) -> bool:
    """Un webhook lo lee toda la organización: lo que es de una sola persona no sale."""
    payload = evento.get("payload") or {}
    if payload.get("personal"):
        return False
    if spec.tipo != "renovacion.en_segmento":
        return True
    from db.repositories.watchlist_rules import fila_de_regla

    return _es_del_equipo(fila_de_regla(int(payload["rule_id"])), evento)


def _sale_a_su_dueno(evento: EventoPendiente, spec: EspecificacionEvento) -> bool:
    """Lo que no sale al equipo sí sale en la organización personal, donde no hay nadie más."""
    from db.repositories.organizations import OrganizationRepository
    from db.repositories.watchlist_rules import fila_de_regla

    organizacion = evento.get("organization_id")
    if organizacion is None or not OrganizationRepository().es_personal(organizacion):
        return False
    if spec.tipo != "renovacion.en_segmento":
        return True
    regla = fila_de_regla(int((evento.get("payload") or {})["rule_id"]))
    return bool(
        regla and regla.get("active", True) and regla.get("organization_id") == organizacion
    )


def _canal_regla(
    canal: Canal, evento: EventoPendiente, spec: EspecificacionEvento, resultado: ResultadoDespacho
) -> None:
    """Reparte las alertas de equipo con la regla leída ahora."""
    from db.repositories.watchlist_rules import fila_de_regla

    payload = evento.get("payload") or {}
    regla = fila_de_regla(int(payload["rule_id"]))
    if regla is None:
        log.info("event_dispatch_regla_borrada", event_id=evento.get("id"))
        return
    mismo_equipo = regla.get("organization_id") == evento.get("organization_id")
    if not regla.get("active", True) or not mismo_equipo:
        return
    if spec.tipo == "watchlist_rule.sin_revision":
        from db.notifications import insertar_escalado

        if canal == "in_app" and regla.get("user_id") and evento["organization_id"] is not None:
            resultado.in_app += insertar_escalado(
                int(regla["id"]),
                evento["organization_id"],
                int(regla["user_id"]),
                int(payload["aviso"]),
            )
        return
    compartida = _es_del_equipo(regla, evento)
    licitaciones = _ids(payload.get("licitaciones"))
    if canal == "in_app":
        created_at = str(evento.get("created_at") or now_utc_iso())
        resultado.in_app += _campana_de_regla(
            regla, licitaciones, created_at, evento["id"] if compartida else None
        )
        if regla.get("organization_id") is not None:
            # El aviso lleva al Radar filtrado: que no abra el ranking de antes.
            invalidate_organization_scoped("analytics", "scoring", int(regla["organization_id"]))
    elif canal == "digest" and regla.get("email") and licitaciones:
        resultado.digest += _encolar_digest(regla, licitaciones)
    elif canal == "webhook" and (compartida or _sale_a_su_dueno(evento, spec)):
        raw_wh = regla.get("webhook_id")
        objetivo = int(raw_wh) if isinstance(raw_wh, int) else None
        resultado.webhooks += _canal_webhook(
            evento, spec, webhook_objetivo=objetivo, con_globales=compartida
        )


def _entradas_de_watchlist(payload: JsonDict) -> dict[int, JsonDict]:
    from db.watchlist import entradas_por_id

    ids = [
        int(item["entry_id"])
        for item in payload.get("entries") or []
        if isinstance(item, dict) and item.get("entry_id") is not None
    ]
    return {int(e["id"]): e for e in entradas_por_id(ids)}


def _digest_de_watchlist(evento: EventoPendiente, resultado: ResultadoDespacho) -> None:
    """Correo de ``watchlist_match`` según la frecuencia de cada entrada.

    ``daily``/``weekly`` se encolan; ``immediate`` sale en esta pasada, un
    correo por destinatario, como antes de pasar al outbox. Si alguno falla, el
    canal se da por fallido al final y el reintento salta las entradas que ya
    salieron, como en :func:`_canal_digest`.
    """
    from collections import defaultdict

    from db.email_supresion import esta_suprimida
    from scheduler.watchlist_alerts import avisar_al_momento

    payload = evento.get("payload") or {}
    entradas = _entradas_de_watchlist(payload)
    ya_enviadas = entregas_registradas(int(evento["id"]), "digest")
    fallos = 0
    inmediatas: dict[str, list[tuple[JsonDict, list[str]]]] = defaultdict(list)
    for item in payload.get("entries") or []:
        if not isinstance(item, dict) or item.get("entry_id") is None:
            continue
        entrada = entradas.get(int(item["entry_id"]))
        licitaciones = _ids(item.get("matches"))
        if entrada is None or not entrada.get("email") or not licitaciones:
            continue
        if str(entrada["id"]) in ya_enviadas:
            continue
        if entrada.get("frequency") == "immediate" and not _en_pausa(
            _a_int(entrada.get("user_id"))
        ):
            inmediatas[str(entrada["email"])].append((entrada, licitaciones))
        else:
            resultado.digest += _encolar_digest(entrada, licitaciones)
    for recipient, grupo in inmediatas.items():
        # Este evento no caduca: a una dirección suprimida se le reintentaría siempre.
        if esta_suprimida(recipient):
            continue
        lics = _licitaciones([lic_id for _, ids in grupo for lic_id in ids])
        estado = avisar_al_momento(
            recipient,
            [(entrada, [lics[i] for i in ids if i in lics]) for entrada, ids in grupo],
        )
        # Lo que calla ``ALERT_MIN_LEVEL`` no es ni un envío ni un fallo que reintentar.
        if estado == "fallida":
            fallos += 1
        elif estado == "enviada":
            for entrada, _ in grupo:
                registrar_entrega(int(evento["id"]), "digest", str(entrada["id"]))
            resultado.correos += 1
    if fallos:
        resultado.correos_fallidos += fallos
        raise RuntimeError("digest_delivery_failed")


def _canal_cache() -> None:
    """Invalida la caché compartida entre el scraper y la API.

    No mira el evento: la señal es global (un timestamp que todos los procesos
    comparan), así que el «qué» cambió no la afina. Es el mismo mecanismo que
    ya usaba el scraper, no uno nuevo.
    """
    from db.cache_signal import signal_cache_invalidation

    signal_cache_invalidation()


# ── Pasada ───────────────────────────────────────────────────────────────────


def _despachar_canal(
    canal: Canal, evento: EventoPendiente, spec: EspecificacionEvento, resultado: ResultadoDespacho
) -> None:
    if spec.tipo in ("watchlist_rule.matched", "watchlist_rule.sin_revision"):
        _canal_regla(canal, evento, spec, resultado)
    elif spec.tipo == "watchlist_match" and canal == "digest":
        _digest_de_watchlist(evento, resultado)
    elif canal == "in_app":
        resultado.in_app += _canal_in_app(evento, spec)
    elif canal == "digest":
        try:
            encoladas, enviados = _canal_digest(evento, spec)
        except _DigestIncompleto as exc:
            resultado.correos += exc.enviados
            resultado.correos_fallidos += exc.correos_fallidos
            raise
        resultado.digest += encoladas
        resultado.correos += enviados
    elif canal == "webhook":
        if _sale_al_equipo(evento, spec):
            resultado.webhooks += _canal_webhook(evento, spec)
        elif _sale_a_su_dueno(evento, spec):
            resultado.webhooks += _canal_webhook(evento, spec, con_globales=False)
    elif canal == "cache":
        _canal_cache()


def _limite_de_entrega(max_age_hours: int | None) -> str:
    """La marca ISO antes de la cual un evento supera la antigüedad máxima."""
    from config.settings import event_dispatch_max_age_hours

    horas = max_age_hours if max_age_hours is not None else event_dispatch_max_age_hours()
    return (now_utc() - timedelta(hours=max(1, int(horas)))).isoformat()


def _webhook_fuera_de_plazo(canal: Canal, evento: EventoPendiente, limite: str) -> bool:
    """La campana y el correo de un tipo sin caducidad salen tarde; su webhook, no.

    Sin este tope, un receptor caído o un proceso sin destinos dejaría el evento
    pendiente para siempre.
    """
    if (
        canal != "webhook"
        or evento["event_type"] not in TIPOS_SIN_CADUCIDAD
        or str(evento["created_at"]) >= limite
    ):
        return False
    log.warning("event_dispatch_webhook_caducado", event_id=evento["id"], tipo=evento["event_type"])
    return True


def caducar_viejos(max_age_hours: int | None = None) -> int:
    """Da por despachados, sin entregarlos, los pendientes más viejos que el tope.

    **Decisión sobre la cola acumulada** (2026-09-19, S4.1): el despachador
    estuvo escrito y sin cablear, así que al enchufarlo la cola trae semanas de
    eventos. No se entregan: un «te han asignado» de hace diez días, o un
    webhook que anuncia un cambio de plazo ya vencido, es ruido que enseña a
    ignorar el canal. Lo que supera ``EVENT_DISPATCH_MAX_AGE_HOURS`` (48 h por
    defecto) sale de la cola marcado como despachado, con el conteo por tipo en
    el log (``event_dispatch_caducados``) y en ``ops_events``
    (``domain_events_caducados``), que es la métrica que sobrevive a los
    runners efímeros de Actions.

    La misma regla vale después del arranque para un evento que se queda atascado
    con algún canal ya reclamado. El que no tiene ninguno no llegó tarde: no le
    tocó, así que espera hasta ``ANTIGUEDAD_SIN_INTENTO_H``; salvo que avise de algo
    que vence mañana o antes (``vence`` en su payload), porque lo que dice del plazo ya
    no es verdad. Con más margen sale tarde. El evento no se borra: sigue en
    ``domain_events`` para la cronología y la auditoría, sólo deja de estar pendiente.

    Excepción: ``shared.events.TIPOS_SIN_CADUCIDAD`` (alertas de watchlist),
    cuyo productor ya movió la ventana al escribir el evento. Caducarlos
    perdería las coincidencias; salen tarde, salvo por webhook
    (:func:`_webhook_fuera_de_plazo`).
    """
    from db.events import caducar_pendientes
    from shared.dates import hoy_peninsular

    ahora = now_utc()
    limite = _limite_de_entrega(max_age_hours)
    sin_intento = (ahora - timedelta(hours=ANTIGUEDAD_SIN_INTENTO_H)).isoformat()
    conteo = caducar_pendientes(
        limite,
        salvo=TIPOS_SIN_CADUCIDAD,
        sin_intento_antes_de=min(limite, sin_intento),
        vencen_hasta=(hoy_peninsular(ahora) + timedelta(days=1)).isoformat(),
    )
    total = sum(conteo.values())
    if total:
        log.warning("event_dispatch_caducados", total=total, limite=limite, por_tipo=conteo)
        try:
            from observability.ops_events import record_event

            record_event(
                "domain_events_caducados",
                value=float(total),
                detail=json.dumps(conteo, ensure_ascii=False, sort_keys=True)[:500],
            )
        except Exception:  # pragma: no cover - la métrica nunca tumba el reparto
            log.debug("event_dispatch_caducados_sin_ops_event", exc_info=True)
    return total


def dispatch_pending(
    limit: int = LOTE_POR_PASADA,
    *,
    max_age_hours: int | None = None,
    continuar: ResultadoDespacho | None = None,
) -> ResultadoDespacho:
    """Reparte un lote de eventos pendientes. Devuelve el desglose de la pasada.

    Antes de repartir caduca lo que supera la antigüedad máxima
    (:func:`caducar_viejos`): así el lote de la pasada nunca se gasta en
    eventos que no se van a entregar.

    Con ``continuar`` reparte el lote que sigue al que dejó ese resultado, y
    suma en él. Los que fallaron quedan atrás: no se reintentan hasta la pasada
    siguiente, así que ni la alargan sin fin ni tapan a los de detrás.
    """
    if continuar is None:
        resultado = ResultadoDespacho()
        resultado.caducados = caducar_viejos(max_age_hours)
    else:
        resultado = continuar
    limite = _limite_de_entrega(max_age_hours)
    cache = _CachePasada()
    token = _CACHE_PASADA.set(cache)
    try:
        lote = pending_events(limit, salvo=resultado.intentados)
        resultado.quedan = len(lote) >= limit
        for evento in lote:
            event_id = int(evento["id"])
            resultado.intentados.add(event_id)
            spec = CATALOGO.get(str(evento.get("event_type") or ""))
            if spec is None:
                # Eventos de log (``cache.invalidated``, la señal de tecnología, lo
                # que escriban los tests): no tienen canal, así que se marcan y
                # salen de la cola. Sin esto, `domain_events_pending` crecería para
                # siempre por filas que nadie va a repartir nunca.
                mark_dispatched(event_id)
                resultado.ignorados += 1
                continue

            fallo = False
            try:
                for canal in spec.canales:
                    if not claim_channel(event_id, canal):
                        continue
                    try:
                        if not _webhook_fuera_de_plazo(canal, evento, limite):
                            _despachar_canal(canal, evento, spec, resultado)
                    except Exception:
                        # El reclamo se libera para que la pasada siguiente reintente
                        # SOLO este canal: los que ya salieron siguen reclamados.
                        release_channel(event_id, canal)
                        fallo = True
                        log.warning(
                            "event_dispatch_canal_failed",
                            event_id=event_id,
                            canal=canal,
                            tipo=spec.tipo,
                            exc_info=True,
                        )
                    else:
                        complete_channel(event_id, canal)
            finally:
                cache.destinatarios_por_evento.pop(event_id, None)
            if fallo:
                resultado.fallidos += 1
                continue
            if mark_dispatched(event_id, expected_channels=spec.canales) is not False:
                resultado.procesados += 1
    finally:
        _CACHE_PASADA.reset(token)
    return resultado


def pedir_envio_push() -> None:
    """Encola el envío a los dispositivos de lo que acaba de entrar en la campana.

    Lo hace la API, la única con la clave (``services/avisos_push.py``). De noche espera a
    la franja en que salen los resúmenes por correo. Si no se puede encolar, lo recoge la
    pasada siguiente: la campana ya está escrita.
    """
    from db.notifications import hay_push_pendiente
    from scheduler.pipeline_pasos_impl import _es_ventana_de_entrega, _segundos_hasta_la_entrega
    from services.jobs import TIPO_AVISOS_PUSH, enqueue

    try:
        if not hay_push_pendiente():
            return
        turno = now_utc()
        if not _es_ventana_de_entrega(turno):
            hoy, manana = (_segundos_hasta_la_entrega(dias, turno) for dias in (0, 1))
            turno += timedelta(seconds=hoy if hoy > 0 else manana)
        enqueue(TIPO_AVISOS_PUSH, {"turno": turno.isoformat(timespec="minutes")}, run_after=turno)
    except Exception:
        log.warning("avisos_push_sin_encolar", exc_info=True)


def run() -> int:
    """Entry point del scheduler. Devuelve cuántos eventos quedaron despachados.

    Antes de vaciar la cola, escribe los ``pursuit.task_due`` del día (C6.1):
    el vencimiento no es una mutación que alguien haga, así que no tiene un
    productor en el camino de escritura y su sitio natural es la pasada que ya
    corre periódicamente. Es idempotente por ``(tarea, fecha)``, así que da
    igual cuántas pasadas haya en un día. Un fallo aquí no puede impedir el
    despacho del resto de la cola.

    Raises:
        EnvioDeCorreoFallido: con la cola ya repartida, si había avisos que enviar
            por correo y no salió ninguno.
    """
    from config.settings import event_dispatch_enabled

    if not event_dispatch_enabled():
        # Los eventos se siguen escribiendo; esperan en la cola y, al volver a
        # encenderlo, lo que supere la antigüedad máxima caduca sin salir.
        log.info("event_dispatch_desactivado")
        return 0

    from services.avisos_outbox import emitir_avisos
    from services.pursuit_tasks import emitir_tareas_que_vencen

    try:
        emitidos = emitir_tareas_que_vencen()
        if emitidos:
            log.info("event_dispatch_tareas_que_vencen", emitidos=emitidos)
    except Exception:
        log.warning("event_dispatch_tareas_que_vencen_failed", exc_info=True)
    # F1.5 y F5.1: tampoco son mutaciones de nadie —un documento nuevo
    # lo trae la ingesta, un contrato entra solo en su ventana de vencimiento—
    # así que se derivan aquí, con cursor, igual que las tareas que vencen.
    # `emitir_avisos` aísla cada productor: uno roto no para a los demás.
    emitir_avisos()
    limite = time.monotonic() + PRESUPUESTO_PASADA_S
    resultado = dispatch_pending()
    while resultado.quedan and time.monotonic() < limite:
        dispatch_pending(continuar=resultado)
    pedir_envio_push()
    if resultado.procesados or resultado.fallidos or resultado.ignorados or resultado.caducados:
        log.info(
            "event_dispatch_done",
            procesados=resultado.procesados,
            ignorados=resultado.ignorados,
            caducados=resultado.caducados,
            in_app=resultado.in_app,
            digest=resultado.digest,
            correos=resultado.correos,
            correos_fallidos=resultado.correos_fallidos,
            webhooks=resultado.webhooks,
            fallidos=resultado.fallidos,
            quedan=resultado.quedan,
        )
    if resultado.correos_fallidos and not resultado.correos:
        raise EnvioDeCorreoFallido(resultado.correos_fallidos, "avisos")
    return resultado.procesados
