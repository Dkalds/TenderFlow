"""Catálogo de eventos de dominio y plantillas de salida (plan 2026-09 v2, S4).

Hasta aquí el sistema tenía **siete** almacenes con forma de evento
(``pursuit_events``, ``contrato_eventos``, ``licitaciones_history``,
``user_notifications``, ``pending_digests``, ``webhook_deliveries`` y
``domain_events``) y ninguno era el backbone: cada productor escribía a mano en
el almacén que le venía bien, así que «¿qué pasó con esta oportunidad?» no
tenía una sola respuesta y añadir un canal de salida obligaba a tocar todos los
productores.

Este módulo es la **mitad declarativa** del outbox: qué eventos existen, qué
lleva cada uno, por qué canales sale y cómo se serializa a cada formato de
webhook. No toca la base de datos a propósito —eso vive en ``db/events.py``
(ADR-022)— y por eso lo pueden importar tanto la API como el scheduler sin
arrastrar persistencia.

Dos reglas que conviene no perder de vista:

- **El catálogo es cerrado.** ``validar_tipo`` rechaza cualquier tipo que no
  esté aquí: un evento con el nombre mal escrito no se pierde en silencio en
  una tabla append-only, falla en el sitio donde se escribe.
- **Las plantillas son puras.** ``renderizar`` recibe el evento ya cargado y
  devuelve el cuerpo; así se prueban contra el esquema de Adaptive Cards y la
  forma de Block Kit sin red ni base de datos (D13: plantillas sobre el webhook
  genérico, no integraciones OAuth por plataforma).
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Literal, TypedDict

# ── Vocabulario ──────────────────────────────────────────────────────────────

#: Canales a los que el despachador abanica un evento.
#:
#: ``in_app``  → ``user_notifications`` (la campana de la consola).
#: ``digest``  → ``pending_digests`` (el correo agrupado).
#: ``webhook`` → ``webhook_deliveries`` (las integraciones de la organización).
#: ``cache``   → la señal de invalidación compartida entre procesos.
Canal = Literal["in_app", "digest", "webhook", "cache"]

#: Cuándo sale el correo de un evento personal.
FrecuenciaEmail = Literal["immediate", "daily", "off"]

#: Formato del cuerpo que recibe un webhook. D13 del plan: se resuelve con
#: plantillas sobre el webhook genérico que ya existía, no con una integración
#: OAuth por plataforma (que habría añadido dos proveedores de identidad para
#: entregar el mismo JSON).
Formato = Literal["json", "slack_blocks", "teams_adaptive_card"]

FORMATOS: tuple[Formato, ...] = ("json", "slack_blocks", "teams_adaptive_card")

FORMATO_POR_DEFECTO: Formato = "json"

#: Familias del catálogo. Un webhook puede suscribirse a la familia entera con
#: el comodín ``pursuit.*`` en vez de enumerar sus tipos uno a uno.
FAMILIAS: tuple[str, ...] = (
    "pursuit",
    "licitacion",
    "adjudicacion",
    "renovacion",
    "ficha",
    "watchlist_rule",
    "solicitud_acceso",
    "competidor",
    "cuenta",
    "organizacion",
    "plazo",
    "perfil",
)


class TipoDeEventoDesconocido(ValueError):
    """El tipo de evento no está en el catálogo."""


class PayloadIncompleto(ValueError):
    """El payload no trae los campos que el catálogo declara obligatorios."""


@dataclass(frozen=True)
class EspecificacionEvento:
    """Qué es un evento, qué lleva y por dónde sale.

    Attributes:
        tipo: Nombre canónico, ``familia.hecho``.
        titulo: Etiqueta legible; encabeza la notificación y la tarjeta.
        campos: Claves que el payload **debe** traer. No es validación de
            tipos: es el contrato mínimo para que los consumidores (plantilla,
            notificación in-app, digest) no tengan que adivinar.
        canales: Salidas a las que el despachador abanica este evento.
        tipo_notificacion: Valor de ``user_notifications.type`` cuando el
            evento sale por ``in_app``; ``None`` si no sale por ahí.
        preferencia_email: El usuario decide por preferencia
            (``immediate``/``daily``/``off``) si este evento le llega por
            correo. Solo lo tienen los eventos personales (S4.6).
        clave_ajustes: Tipo de ``notification_preferences`` (C2.7) que
            gobierna este evento. La lleva todo evento que sale por ``in_app``
            salvo ``watchlist_rule.*``, que se configura en cada regla:
            Ajustes pinta exactamente los que la llevan. Con clave, el
            despachador lee ahí la frecuencia de ``in_app`` y ``email``: un aviso
            que el usuario apagó en Ajustes no puede seguir llegando porque el
            despachador mire otra tabla.
        grupo_ajustes: Epígrafe bajo el que lo pintan los Avisos de «Mi perfil».
        etiqueta_ajustes: Cómo se llama ahí, desde quien lo recibe.
        email_por_defecto: Frecuencia del correo de quien no ha elegido nada.
        webhook_en_ajustes: El canal ``webhook`` también lee ``clave_ajustes``,
            con otra regla porque el destino es de la organización: deja de
            recibir el aviso solo si **todos** sus destinatarios lo apagaron
            (``scheduler.jobs.event_dispatch._canal_webhook``). Lo tienen los
            cuatro avisos que nacieron así (R7.2) y ninguno más: muchos avisos
            tienen un solo destinatario, y su preferencia no puede cortar la
            integración del equipo.
        es_plazo: Una fecha que se pasa: no espera a que su destinatario vuelva de
            una pausa y, si ha dejado relevo, le llega a quien releva
            (``services/entrega_avisos.py``).
        push: Qué dicen de este aviso los dispositivos de quien lo recibe en la
            campana; ``None`` si no salen de ella. Es texto fijo, sin nada del
            evento, porque se lee con la pantalla bloqueada.
    """

    tipo: str
    titulo: str
    campos: tuple[str, ...]
    canales: tuple[Canal, ...]
    tipo_notificacion: str | None = None
    preferencia_email: bool = False
    clave_ajustes: str | None = None
    grupo_ajustes: str = ""
    etiqueta_ajustes: str = ""
    email_por_defecto: FrecuenciaEmail = "daily"
    webhook_en_ajustes: bool = False
    es_plazo: bool = False
    push: str | None = None


# Epígrafes de la pestaña Avisos de Mi perfil, en el orden en que se pintan.
_PERFIL = "Lo nuevo que es para ti"
_OPORTUNIDADES = "Tus oportunidades"
_SEGUIDOS = "Expedientes que sigues"
_MERCADO = "Órganos y competidores"
_ORGANIZACION = "Tu organización"
GRUPOS_AJUSTES: tuple[str, ...] = (_PERFIL, _OPORTUNIDADES, _SEGUIDOS, _MERCADO, _ORGANIZACION)


#: El catálogo. Añadir un tipo aquí es lo único que hace falta para que el
#: despachador lo reparta y para que un webhook pueda suscribirse a él.
CATALOGO: dict[str, EspecificacionEvento] = {
    e.tipo: e
    for e in (
        # Sin canal `cache`: la señal es global, y cada cambio de una
        # oportunidad privada invalidaría la caché de todas las organizaciones.
        EspecificacionEvento(
            "pursuit.created",
            "Nueva oportunidad",
            ("pursuit_id", "licitacion_id", "organization_id"),
            ("webhook",),
        ),
        EspecificacionEvento(
            "pursuit.state_changed",
            "Cambio de estado de una oportunidad",
            ("pursuit_id", "licitacion_id", "estado_anterior", "estado_nuevo"),
            ("webhook",),
        ),
        EspecificacionEvento(
            "pursuit.decided",
            "Decisión sobre una oportunidad",
            ("pursuit_id", "licitacion_id", "decision"),
            ("webhook",),
        ),
        EspecificacionEvento(
            "pursuit.assigned",
            "Te han asignado una oportunidad",
            ("pursuit_id", "licitacion_id", "responsible_user_id", "actor_user_id"),
            ("in_app", "digest", "webhook"),
            tipo_notificacion="pursuit_asignada",
            preferencia_email=True,
            clave_ajustes="pursuit.assigned",
            grupo_ajustes=_OPORTUNIDADES,
            etiqueta_ajustes="Te asignan una oportunidad",
            # Una acción pendiente con fecha límite; el resto es contexto y
            # espera al resumen. Un correo al instante por cada comentario es
            # lo que hace que la gente apague todos los avisos.
            email_por_defecto="immediate",
            push="Te han asignado una oportunidad",
        ),
        EspecificacionEvento(
            "pursuit.commented",
            "Comentario en una oportunidad",
            ("pursuit_id", "licitacion_id", "actor_user_id", "destinatarios"),
            ("in_app", "digest", "webhook"),
            tipo_notificacion="pursuit_comentada",
            preferencia_email=True,
            clave_ajustes="pursuit.commented",
            grupo_ajustes=_OPORTUNIDADES,
            etiqueta_ajustes="Comentan en una oportunidad tuya",
        ),
        # C6.1. Lo emite `services/pursuit_tasks.emitir_tareas_que_vencen` el
        # día del vencimiento, una vez por `(tarea, fecha)`. El destinatario es
        # el responsable de la **tarea**, no el de la oportunidad.
        EspecificacionEvento(
            "pursuit.task_due",
            "Vence hoy una tarea",
            ("pursuit_id", "licitacion_id", "task_id", "vence", "destinatarios"),
            ("in_app", "digest", "webhook"),
            tipo_notificacion="pursuit_tarea_vence",
            clave_ajustes="pursuit.task_due",
            grupo_ajustes=_OPORTUNIDADES,
            etiqueta_ajustes="Vence una tarea tuya",
            es_plazo=True,
            webhook_en_ajustes=True,
            push="Vence una tarea",
        ),
        # C6.2. Lo emite `services/pursuit_comments.add_comment` con los ids
        # que resolvió contra los miembros activos de la organización: nadie de
        # fuera puede estar en `destinatarios`. La clave de Ajustes se llama
        # `pursuit.mention` desde que existe la pantalla y no se renombra: puede
        # haber preferencias guardadas con ella.
        EspecificacionEvento(
            "pursuit.mentioned",
            "Te han mencionado en un comentario",
            ("pursuit_id", "licitacion_id", "comment_id", "actor_user_id", "destinatarios"),
            ("in_app", "digest", "webhook"),
            tipo_notificacion="pursuit_mencion",
            clave_ajustes="pursuit.mention",
            grupo_ajustes=_OPORTUNIDADES,
            etiqueta_ajustes="Te mencionan en un comentario",
            webhook_en_ajustes=True,
            push="Te han mencionado en un comentario",
        ),
        # F5.3: el productor (`services/contract_events`) añade al payload el
        # `subtipo` y el texto del aviso (`aviso_titulo`, `aviso_detalle`) que
        # calcula `services.avisos.clasificar_cambio`. La campana los usa como
        # titular y el digest agrupa por `subtipo`. Sale por `digest` desde
        # F5.3 con preferencia propia (por defecto `daily`): el cambio de un
        # expediente seguido es contexto, no una acción inmediata.
        EspecificacionEvento(
            "licitacion.cambiada",
            "Cambio en un expediente que sigues",
            ("id_externo", "changed_fields"),
            ("in_app", "digest", "webhook"),
            tipo_notificacion="licitacion_cambiada",
            preferencia_email=True,
            clave_ajustes="licitacion.cambiada",
            grupo_ajustes=_SEGUIDOS,
            etiqueta_ajustes="Cambian el plazo, el importe u otro dato",
        ),
        # F5.1. Lo emite `services/avisos_outbox.emitir_documentos_nuevos` con
        # el cursor de `documentos.id`; `tipo` es el del adjunto (`legal`,
        # `technical`, `additional`).
        EspecificacionEvento(
            "licitacion.documento_nuevo",
            "Documento nuevo en un expediente que sigues",
            ("id_externo", "tipo", "documento_id"),
            ("in_app", "digest", "webhook"),
            tipo_notificacion="licitacion_documento_nuevo",
            preferencia_email=True,
            clave_ajustes="licitacion.documento_nuevo",
            grupo_ajustes=_SEGUIDOS,
            etiqueta_ajustes="Publican un documento nuevo",
        ),
        # Lo emite `services/avisos_outbox.emitir_relanzadas` a quien seguía el expediente
        # que no se adjudicó (`anterior_id`); `id_externo` es el nuevo, que es donde se
        # puede ofertar. El enlace entre los dos lo deducimos: el texto dice «parece».
        EspecificacionEvento(
            "licitacion.relanzada",
            "Parece que vuelve a salir un concurso que seguías",
            ("id_externo", "anterior_id", "motivo"),
            ("in_app", "digest", "webhook"),
            tipo_notificacion="licitacion_relanzada",
            preferencia_email=True,
            clave_ajustes="licitacion.relanzada",
            grupo_ajustes=_SEGUIDOS,
            etiqueta_ajustes="Parece que vuelve a salir uno que quedó desierto o se anuló",
        ),
        # Lo emite `services/reportes_dato.cerrar` cuando un «este dato está mal»
        # se cierra. Solo la campana de quien lo envió: ni al equipo ni a sus
        # integraciones les sirve.
        EspecificacionEvento(
            "licitacion.reporte_resuelto",
            "Revisado el dato que reportaste",
            ("id_externo", "reporte_id", "estado"),
            ("in_app",),
            tipo_notificacion="reporte_resuelto",
            clave_ajustes="licitacion.reporte_resuelto",
            grupo_ajustes=_SEGUIDOS,
            etiqueta_ajustes="Se revisa un dato que reportaste",
        ),
        EspecificacionEvento(
            "adjudicacion.detectada",
            "Adjudicación detectada",
            ("id_externo",),
            ("in_app", "webhook"),
            tipo_notificacion="adjudicacion_detectada",
            clave_ajustes="adjudicacion.detectada",
            grupo_ajustes=_OPORTUNIDADES,
            etiqueta_ajustes="Se publica la adjudicación de una oportunidad abierta",
            push="Adjudicación publicada en una oportunidad tuya",
        ),
        # Los emite `services/deadline_reminders` a 30, 7 y 1 día del fin de un
        # contrato en favoritos. `aviso` es el `type` de la campana
        # (`renovacion_<n>`): la ventana entra en la identidad de la alerta.
        EspecificacionEvento(
            "renovacion.en_ventana",
            "Renovación en ventana",
            ("id_externo", "fecha_fin", "aviso"),
            ("in_app", "webhook"),
            tipo_notificacion="renovacion_en_ventana",
            clave_ajustes="renovacion.en_ventana",
            grupo_ajustes=_SEGUIDOS,
            etiqueta_ajustes="Se acerca el fin de un contrato en favoritos",
            es_plazo=True,
        ),
        # Lo emite `services/avisos_renovacion_segmento` una vez por regla de
        # seguimiento con todos los contratos de su segmento que cruzan los 12,
        # 6 o 3 meses. Nace como los demás de Ajustes, campana encendida y correo
        # diario: agrupado son pocos avisos por regla, no uno por contrato. El
        # único seguidor es el dueño de la regla.
        EspecificacionEvento(
            "renovacion.en_segmento",
            "Contratos de tu segmento que vencen",
            ("rule_id", "organization_id", "total", "contratos", "avisados"),
            ("in_app", "digest", "webhook"),
            tipo_notificacion="renovacion_segmento",
            clave_ajustes="renovacion.en_segmento",
            grupo_ajustes=_MERCADO,
            etiqueta_ajustes="Vencen contratos del segmento de una de tus reglas",
        ),
        # Los emite `services/deadline_reminders`: plazo de presentación de un
        # favorito o de una oportunidad (`deadline_<n>`), próxima acción de una
        # oportunidad (`accion_<n>`), los demás plazos que fija su pliego
        # (`hito_<tipo>-<fecha>_<n>`), plazo para recurrir los pliegos de un
        # expediente con indicios (`recurso_<n>`) y aplazamiento del Radar que
        # vence (`radar_recordatorio_<fecha>`). `aviso` es el `type` de la campana.
        EspecificacionEvento(
            "plazo.recordatorio",
            "Recordatorio de plazo",
            ("id_externo", "aviso"),
            ("in_app", "webhook"),
            tipo_notificacion="plazo_recordatorio",
            clave_ajustes="plazo.recordatorio",
            grupo_ajustes=_OPORTUNIDADES,
            etiqueta_ajustes="Recordatorios de plazos y próximas acciones",
            es_plazo=True,
            push="Se acerca un plazo",
        ),
        EspecificacionEvento(
            "ficha.extraida",
            "Ficha del pliego extraída",
            ("id_externo",),
            ("webhook", "cache"),
        ),
        # `user_key` sigue en el payload a propósito: retirarlo rompe a los
        # receptores externos y va con ventana de deprecación
        # (docs/rfc/2026-09-18-rfc-retirar-user-key-payload-watchlist-rule-matched.md).
        # Lo emite `scheduler/watchlist_rules_alerts`. La campana (una fila por
        # licitación, con `rule_id`) y el digest los escribe el despachador con
        # el dueño, el correo y la frecuencia **de la regla**, leídos al
        # despachar: en el payload, el correo llegaría al webhook.
        EspecificacionEvento(
            "watchlist_rule.matched",
            "Coincidencias de una regla de seguimiento",
            ("rule_id", "user_key", "total_matches", "licitaciones"),
            ("in_app", "digest", "webhook"),
            tipo_notificacion="rule_match",
            push="Licitación nueva de tus alertas",
        ),
        EspecificacionEvento(
            "watchlist_rule.sin_revision",
            "Alerta de equipo sin revisar tras 24 horas",
            ("rule_id", "aviso"),
            ("in_app",),
            tipo_notificacion="rule_sin_revision",
        ),
        # La watchlist de instancia por prefijo CPV (`watchlist_cpv`), que emite
        # `scheduler/watchlist_alerts`. El nombre, sin familia, es el del
        # webhook publicado desde v15: renombrarlo rompería a sus receptores.
        # `entries` lleva `entry_id`; el correo y la frecuencia de cada entrada
        # los lee el despachador, y el `recipient` del cuerpo lo añade al
        # entregar (solo a los webhooks globales: el evento no tiene
        # organización), para que el correo no quede en `domain_events`.
        EspecificacionEvento(
            "watchlist_match",
            "Coincidencias de la watchlist",
            ("total_matches", "entries"),
            ("digest", "webhook"),
        ),
        # Ya existía como suscripción de webhook antes de S4 (la emite
        # `api/routes/publico_solicitudes.py`). Entra al catálogo para que el
        # vocabulario sea uno solo y no dos listas que se contradicen. Exige solo
        # `id`: el aviso sale del sistema por webhook y no lleva el email.
        EspecificacionEvento(
            "solicitud_acceso.creada",
            "Nueva solicitud de acceso",
            ("id",),
            ("webhook",),
        ),
        # F3.4. Lo emite `scheduler/competitor_alerts.check_and_notify` cuando
        # una empresa vigilada gana en un órgano que la organización sigue
        # (`motivo=cuenta`) o en un CPV donde tiene oportunidades abiertas
        # (`motivo=oportunidad_abierta`). Uno por (organización, empresa,
        # expediente); los `seguidores` son quienes vigilan la empresa en esa
        # organización. El correo agrupado de competidores sigue saliendo por
        # su camino de siempre: esto añade la campana y el webhook.
        EspecificacionEvento(
            "competidor.adjudicacion_en_mi_segmento",
            "Un competidor vigilado gana en tu terreno",
            ("id_externo", "empresa_id", "motivo"),
            ("in_app", "webhook"),
            tipo_notificacion="competidor_en_mi_segmento",
            clave_ajustes="competidor.adjudicacion_en_mi_segmento",
            grupo_ajustes=_MERCADO,
            etiqueta_ajustes="Un competidor vigilado gana en tu terreno",
        ),
        # F1.5. Los emite `services/avisos_outbox.emitir_avisos_de_cuentas`
        # para cada órgano de `cuentas_objetivo`; los `seguidores` son los
        # miembros activos de la organización que sigue la cuenta.
        EspecificacionEvento(
            "cuenta.publicacion_nueva",
            "Publicación nueva de un órgano que sigues",
            ("id_externo", "organo", "cuenta_id"),
            ("in_app", "webhook"),
            tipo_notificacion="cuenta_publicacion_nueva",
            clave_ajustes="cuenta.publicacion_nueva",
            grupo_ajustes=_MERCADO,
            etiqueta_ajustes="Un órgano que sigues publica una licitación",
        ),
        EspecificacionEvento(
            "cuenta.vencimiento_proximo",
            "Contrato de un órgano que sigues vence en seis meses",
            ("id_externo", "organo", "cuenta_id", "fecha_fin"),
            ("in_app", "webhook"),
            tipo_notificacion="cuenta_vencimiento_proximo",
            clave_ajustes="cuenta.vencimiento_proximo",
            grupo_ajustes=_MERCADO,
            etiqueta_ajustes="Un contrato de un órgano que sigues vence en seis meses",
        ),
        # F4.3. Lo emite `services/cartera.emitir_avisos_de_fin` a seis, tres
        # y un mes del fin efectivo de un contrato ganado, una vez por
        # `(contrato, ventana, fecha de fin)`. Va al responsable de la
        # oportunidad ganada; el opt-out es la preferencia de Ajustes.
        EspecificacionEvento(
            "pursuit.cartera_vence",
            "Se acerca el fin de un contrato en cartera",
            ("pursuit_id", "licitacion_id", "cartera_id", "meses", "fecha_fin", "destinatarios"),
            ("in_app", "digest", "webhook"),
            tipo_notificacion="cartera_vence",
            clave_ajustes="pursuit.cartera_vence",
            grupo_ajustes=_OPORTUNIDADES,
            etiqueta_ajustes="Se acerca el fin de un contrato ganado",
            es_plazo=True,
            webhook_en_ajustes=True,
        ),
        # Lo emite `services/documentacion_caducidad.emitir_avisos_de_caducidad`
        # desde el paso `documentacion_avisos` del cierre: 60, 30 y 7 días antes
        # de que caduque un documento del perfil de capacidad, y al caducar
        # (`umbral=0`), una vez por umbral y por documento y vigencia. Va a
        # quien puede renovarlo: owner y admin de la organización. El opt-out
        # es la preferencia de Ajustes, para la campana y para el correo.
        EspecificacionEvento(
            "organizacion.documento_caduca",
            "Caduca un documento acreditativo de tu organización",
            ("organization_id", "documento_id", "tipo", "vigente_hasta", "umbral"),
            ("in_app", "digest", "webhook"),
            tipo_notificacion="documentacion_caduca",
            clave_ajustes="organizacion.documento_caduca",
            grupo_ajustes=_ORGANIZACION,
            etiqueta_ajustes="Caduca un documento acreditativo",
            es_plazo=True,
            webhook_en_ajustes=True,
        ),
        # Los emite `services/avisos_perfil.emitir_nuevas_para_ti` con lo recién
        # publicado que encaja con el perfil de cada persona, separado por la banda
        # del Radar: solo lo caliente sale al momento si nadie elige otra cosa. Sin
        # webhook: es la bandeja de una persona, no un hecho del equipo.
        EspecificacionEvento(
            "perfil.caliente",
            "Caliente para ti",
            ("id_externo", "organization_id", "score"),
            ("in_app", "digest"),
            tipo_notificacion="perfil_caliente",
            clave_ajustes="perfil.caliente",
            grupo_ajustes=_PERFIL,
            etiqueta_ajustes="Sale una caliente que es para ti",
            email_por_defecto="immediate",
        ),
        EspecificacionEvento(
            "perfil.nueva",
            "Nueva para ti",
            ("id_externo", "organization_id", "score"),
            ("in_app", "digest"),
            tipo_notificacion="perfil_nueva",
            clave_ajustes="perfil.nueva",
            grupo_ajustes=_PERFIL,
            etiqueta_ajustes="Sale otra que es para ti",
        ),
    )
}

TIPOS: frozenset[str] = frozenset(CATALOGO)

#: Tipos cuya campana y correo se entregan aunque superen la antigüedad máxima.
#: Sus productores mueven la ventana de la regla o de la entrada al escribir el
#: evento, así que caducarlo perdería las coincidencias para siempre: son un
#: digest, no un aviso que se quede viejo. ``renovacion.en_segmento`` igual: el
#: evento es también el registro de lo ya avisado.
TIPOS_SIN_CADUCIDAD: frozenset[str] = frozenset(
    {"watchlist_rule.matched", "watchlist_match", "renovacion.en_segmento"}
)

#: Claves del payload que son del despachador o del productor y no salen por
#: webhook: a quién va el aviso, si es solo suyo, si se compartió la regla y la
#: contabilidad de lo ya avisado.
CLAVES_INTERNAS: frozenset[str] = frozenset(
    {"seguidores", "avisados", "personal", "regla_compartida"}
)


def validar_tipo(tipo: str) -> str:
    """Devuelve ``tipo`` si está en el catálogo; si no, lanza.

    Es el punto donde un evento mal escrito deja de ser una fila huérfana en
    una tabla append-only y pasa a ser un error en el sitio que lo escribe.
    """
    if tipo not in CATALOGO:
        raise TipoDeEventoDesconocido(
            f"Tipo de evento fuera del catálogo: {tipo!r}. Permitidos: {', '.join(sorted(TIPOS))}"
        )
    return tipo


def especificacion(tipo: str) -> EspecificacionEvento:
    """Especificación de un tipo del catálogo."""
    validar_tipo(tipo)
    return CATALOGO[tipo]


def validar_payload(tipo: str, payload: Mapping[str, object]) -> None:
    """Comprueba que el payload trae los campos obligatorios del tipo."""
    faltan = [campo for campo in especificacion(tipo).campos if campo not in payload]
    if faltan:
        raise PayloadIncompleto(f"El evento {tipo!r} exige {faltan} en su payload.")


#: Quién firma el aviso de asignación cuando el actor no tiene nombre visible.
ACTOR_ANONIMO_ASIGNACION = "Alguien de tu equipo"


def payload_asignacion(
    *,
    pursuit_id: int,
    licitacion_id: str,
    organization_id: int,
    responsible_user_id: int,
    actor_user_id: int,
    titulo: str | None,
    actor_nombre: str | None,
) -> dict[str, object]:
    """Payload de ``pursuit.assigned`` con el texto que ya enseñaba la campana.

    Hasta 2026-10 el aviso de asignación lo escribía ``services/pursuits.py``
    directamente en ``user_notifications`` («Te han asignado: <título>» y «<quién>
    te asignó esta oportunidad…»). Ahora sale del outbox, y para que la campana
    no cambie de texto el payload lleva el titular (``aviso_titulo``) y el
    cuerpo (``detalle``) que el despachador ya sabe pintar.

    El actor viaja **por nombre visible y nunca por email**: el evento se guarda
    para siempre en una tabla append-only y el correo es dato personal
    (ADR-030). Sin nombre visible, firma «Alguien de tu equipo».
    """
    quien = (actor_nombre or "").strip() or ACTOR_ANONIMO_ASIGNACION
    return {
        "pursuit_id": int(pursuit_id),
        "licitacion_id": str(licitacion_id),
        "organization_id": int(organization_id),
        "responsible_user_id": int(responsible_user_id),
        "actor_user_id": int(actor_user_id),
        "titulo": str(titulo or licitacion_id)[:80],
        "aviso_titulo": "Te han asignado",
        "detalle": (
            f"{quien} te asignó esta oportunidad. Ábrela para ver la decisión pendiente "
            "y la próxima acción."
        ),
    }


class OportunidadEvento(TypedDict):
    """Las columnas de la oportunidad que leen sus eventos de ciclo de vida.

    Es un subconjunto de ``db.repositories.pursuits.PursuitRow`` (que ``shared``
    no puede importar): cualquier ``PursuitRow`` encaja aquí tal cual.
    """

    id: int
    organization_id: int
    licitacion_id: str
    lote_numero: str | None
    tender_title: str
    status: str
    decision: str


def _identidad_pursuit(pursuit: OportunidadEvento) -> dict[str, object]:
    """Lo que todo ``pursuit.*`` de ciclo de vida lleva para enrutarse y pintarse.

    ``titulo`` es el del expediente (dato público), recortado como en
    :func:`payload_asignacion`; es lo que Slack y Teams ponen en la cabecera.
    """
    licitacion_id = str(pursuit["licitacion_id"])
    return {
        "pursuit_id": int(pursuit["id"]),
        "licitacion_id": licitacion_id,
        "organization_id": int(pursuit["organization_id"]),
        "lote_numero": pursuit["lote_numero"],
        "titulo": str(pursuit["tender_title"] or licitacion_id)[:80],
    }


def payload_creacion_pursuit(pursuit: OportunidadEvento) -> dict[str, object]:
    """Payload de ``pursuit.created`` a partir de la oportunidad recién insertada."""
    return {**_identidad_pursuit(pursuit), "estado": str(pursuit["status"])}


def tipos_de_cambio_pursuit(
    anterior: Mapping[str, object], changes: Mapping[str, object]
) -> list[str]:
    """Qué ``pursuit.*`` de ciclo de vida publica un cambio; solo mira ``status`` y ``decision``.

    - ``pursuit.state_changed`` solo si ``status`` cambia de valor.
    - ``pursuit.decided`` solo si ``decision`` pasa a un valor distinto de
      ``pending``: volver a «pendiente» no es una decisión.
    """
    tipos: list[str] = []
    if "status" in changes and changes["status"] != anterior.get("status"):
        tipos.append("pursuit.state_changed")
    decision = changes.get("decision")
    if decision not in (None, "pending") and decision != anterior.get("decision"):
        tipos.append("pursuit.decided")
    return tipos


def eventos_de_cambio_pursuit(
    anterior: OportunidadEvento, changes: Mapping[str, object]
) -> list[tuple[str, dict[str, object]]]:
    """``(tipo, payload)`` de lo que un cambio de oportunidad publica en el outbox.

    Los tipos los decide :func:`tipos_de_cambio_pursuit`. ``decision_reason`` no
    viaja a propósito: es texto libre que la persona escribe para su equipo, y
    el evento sale por webhook a sistemas de terceros.
    """
    identidad = _identidad_pursuit(anterior)
    detalle: dict[str, dict[str, object]] = {
        "pursuit.state_changed": {
            "estado_anterior": str(anterior["status"]),
            "estado_nuevo": str(changes.get("status")),
        },
        "pursuit.decided": {"decision": str(changes.get("decision"))},
    }
    return [
        (tipo, {**identidad, **detalle[tipo]})
        for tipo in tipos_de_cambio_pursuit(anterior, changes)
    ]


def suscripciones_validas() -> list[str]:
    """Vocabulario que acepta un webhook: comodines + tipos del catálogo.

    Es la lista que sirve ``GET /webhooks/event-types``: la UI no la duplica,
    así que no puede divergir de lo que valida el alta.
    """
    return sorted({"*", *(f"{familia}.*" for familia in FAMILIAS), *TIPOS})


def suscripcion_cubre(suscripciones: set[str] | frozenset[str], tipo: str) -> bool:
    """¿Alguna de las suscripciones del webhook cubre este tipo?

    Cubre el comodín global (``*``), el de familia (``pursuit.*``) y el tipo
    exacto. Se compara contra el catálogo y no contra una lista propia para que
    ampliar el catálogo no obligue a tocar el enrutado.
    """
    if "*" in suscripciones or tipo in suscripciones:
        return True
    familia = tipo.split(".", 1)[0]
    return f"{familia}.*" in suscripciones


# ── Plantillas de salida (D13) ───────────────────────────────────────────────
#
# Un renderer por familia, no por tipo: lo que cambia entre `pursuit.created` y
# `pursuit.decided` es el texto, no la estructura de la tarjeta. `renderizar`
# cae al formato `json` para cualquier evento sin plantilla específica, que es
# el criterio de aceptación del plan y además la degradación correcta: un
# receptor que espera JSON firmado lo sigue recibiendo.


def _resumen(tipo: str, payload: Mapping[str, object]) -> str:
    """Una línea legible del evento, común a Slack y Teams."""
    spec = CATALOGO.get(tipo)
    titulo = spec.titulo if spec else tipo
    referencia = str(
        payload.get("titulo")
        or payload.get("licitacion_id")
        or payload.get("id_externo")
        or payload.get("rule_id")
        or ""
    )
    return f"{titulo}: {referencia}".strip().rstrip(":")


def _hechos(payload: Mapping[str, object], *, maximo: int = 8) -> list[tuple[str, str]]:
    """Pares (clave, valor) presentables del payload, en orden estable.

    Se aplanan a texto porque las dos plantillas los pintan como una lista de
    hechos, y ni Block Kit ni Adaptive Cards admiten un objeto anidado ahí.
    """
    hechos: list[tuple[str, str]] = []
    for clave in sorted(payload):
        valor = payload[clave]
        if valor is None or valor == "" or valor == [] or valor == {}:
            continue
        if isinstance(valor, list | tuple):
            texto = ", ".join(
                str(v.get("titulo") or v) if isinstance(v, dict) else str(v) for v in valor
            )
        elif isinstance(valor, dict):
            texto = ", ".join(f"{k}={v}" for k, v in sorted(valor.items()))
        else:
            texto = str(valor)
        hechos.append((clave, texto[:300]))
        if len(hechos) >= maximo:
            break
    return hechos


def _cuerpo_json(tipo: str, payload: dict[str, object], timestamp: str) -> dict[str, object]:
    """Formato histórico del webhook. Se conserva byte a byte: hay receptores
    en producción que ya parsean ``{event, data, timestamp}``."""
    return {"event": tipo, "data": payload, "timestamp": timestamp}


def _mrkdwn_slack(texto: str) -> str:
    """Escapa lo que Slack interpreta en un campo ``mrkdwn``.

    Los valores del payload no son de fiar: ``empresa`` y ``origen`` los escribe
    un visitante anónimo en el formulario público, y ``titulo`` viene de una
    fuente externa. Sin escapar, ``<https://phish.example|Inicia sesión>`` sale
    como un enlace con texto a elección y ``<!channel>`` como una mención, en un
    mensaje firmado con el secreto legítimo. Slack pide escapar exactamente
    ``&``, ``<`` y ``>``.
    """
    return texto.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")


_MARKDOWN_TEAMS = re.compile(r"([\\`*~\[\]])")


def _markdown_teams(texto: str) -> str:
    r"""Escapa con ``\`` lo que el Markdown de una Adaptive Card convertiría en formato o enlace.

    Mismo motivo que :func:`_mrkdwn_slack`: ``[texto](https://destino)`` en un
    ``TextBlock`` o un ``Fact`` se pinta como un enlace con texto a elección.
    """
    return _MARKDOWN_TEAMS.sub(r"\\\1", texto)


def _cuerpo_slack(tipo: str, payload: Mapping[str, object], timestamp: str) -> dict[str, object]:
    """Block Kit: ``text`` de respaldo + bloques de sección.

    ``text`` no es decorativo — es lo que Slack usa en la notificación push y
    en los clientes que no renderizan bloques; un mensaje sin él llega vacío al
    móvil. Es mrkdwn igual que los campos, así que va escapado igual; el
    ``header`` es ``plain_text`` y no se interpreta.
    """
    campos = [
        {"type": "mrkdwn", "text": f"*{_mrkdwn_slack(clave)}*\n{_mrkdwn_slack(valor)}"}
        for clave, valor in _hechos(payload)
    ]
    bloques: list[dict[str, object]] = [
        {
            "type": "header",
            "text": {"type": "plain_text", "text": _resumen(tipo, payload)[:150]},
        }
    ]
    # Block Kit admite como mucho 10 campos por sección.
    for inicio in range(0, len(campos), 10):
        bloques.append({"type": "section", "fields": campos[inicio : inicio + 10]})
    bloques.append(
        {
            "type": "context",
            "elements": [{"type": "mrkdwn", "text": f"Outvey · {tipo} · {timestamp}"}],
        }
    )
    return {"text": _mrkdwn_slack(_resumen(tipo, payload)), "blocks": bloques}


def _cuerpo_teams(tipo: str, payload: Mapping[str, object], timestamp: str) -> dict[str, object]:
    """Adaptive Card 1.5 envuelta en el sobre de adjunto que espera Teams."""
    tarjeta: dict[str, object] = {
        "type": "AdaptiveCard",
        "$schema": "http://adaptivecards.io/schemas/adaptive-card.json",
        "version": "1.5",
        "body": [
            {
                "type": "TextBlock",
                "text": _markdown_teams(_resumen(tipo, payload)),
                "weight": "Bolder",
                "size": "Medium",
                "wrap": True,
            },
            {
                "type": "FactSet",
                "facts": [
                    {"title": clave, "value": _markdown_teams(valor)}
                    for clave, valor in _hechos(payload)
                ],
            },
            {
                "type": "TextBlock",
                "text": f"Outvey · {tipo} · {timestamp}",
                "isSubtle": True,
                "spacing": "Small",
                "wrap": True,
            },
        ],
    }
    return {
        "type": "message",
        "attachments": [
            {
                "contentType": "application/vnd.microsoft.card.adaptive",
                "contentUrl": None,
                "content": tarjeta,
            }
        ],
    }


def renderizar(
    tipo: str,
    payload: dict[str, object],
    *,
    formato: str | None,
    timestamp: str,
) -> dict[str, object]:
    """Cuerpo del webhook para este evento en el formato pedido.

    Un formato desconocido —o ausente, que es lo que traen los webhooks
    anteriores a la revisión ``v108``— cae a ``json``: la entrega no se pierde
    por no reconocer una plantilla.
    """
    if formato == "slack_blocks":
        return _cuerpo_slack(tipo, payload, timestamp)
    if formato == "teams_adaptive_card":
        return _cuerpo_teams(tipo, payload, timestamp)
    return _cuerpo_json(tipo, payload, timestamp)


def normalizar_formato(valor: str | None) -> Formato:
    """Formato válido a partir de lo que traiga la columna (o ``json``).

    Se comparan literales uno a uno en vez de ``valor in FORMATOS`` porque la
    pertenencia a una tupla no estrecha el tipo para mypy, y estrecharlo a mano
    con un ``cast`` sería afirmar lo que aquí se está comprobando.
    """
    if valor == "slack_blocks":
        return "slack_blocks"
    if valor == "teams_adaptive_card":
        return "teams_adaptive_card"
    return FORMATO_POR_DEFECTO
