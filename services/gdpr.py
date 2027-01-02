"""Servicio GDPR — exportación, anonimización y gestión de datos de usuario.

Centraliza las queries que usa ``api/routes/me.py`` para cumplir con el
derecho de portabilidad y el derecho al olvido (RGPD Art. 17/20).

Identidad (F13·C3.2, plan Pliegos+RAG): las funciones ``export_watchlist*``/
``anonymize_user_data`` reciben ``user_key`` — la misma clave opaca
``sha256(email o key_hash)[:16]`` que ya usan ``watchlist_rules``/
``watchlist_items``/``competitive``/``user_profiles`` (ver ``_user_key`` en
``api/routes/me.py``), NO el ``key_hash`` crudo de la API key. Antes de este
cambio, ``me.py`` pasaba el ``key_hash`` crudo a estas mismas funciones —
como las filas de esas tablas se escriben con el hash derivado, la
exportación/borrado de watchlist nunca encontraba nada para usuarios
autenticados por API key (bug preexistente, ver test histórico
``test_export_watchlist_returns_empty_gracefully``).

Desde v129 (ADR-030 fase 2) cada función acepta además ``user_id``: el export
y el borrado cubren las filas por **id o por clave**, de modo que lo guardado
bajo el correo anterior de la persona no se queda fuera del export ni
sobrevive al borrado. Sin ``user_id`` se comportan como antes.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import TYPE_CHECKING, Any

from db import radar_dismissals, watchlist_empresas
from db.repositories.api_keys import ApiKeyRepository
from db.repositories.audit import AuditRepository
from db.repositories.feedback import FeedbackRepository
from db.repositories.organizations import OrganizationRepository
from db.repositories.pursuit_comments import PursuitCommentRepository
from db.repositories.pursuit_tasks import PursuitTasksRepository
from db.repositories.pursuits import PursuitRepository
from db.repositories.user_profiles import delete_user_profile, list_own_user_profiles
from db.repositories.watchlist import WatchlistRepository
from db.totp import delete_totp

if TYPE_CHECKING:
    # Solo para la anotación: `export_follows` importa el módulo dentro de la función.
    from db.repositories.follows import FollowRow

_api_key_repo = ApiKeyRepository()
_watchlist_repo = WatchlistRepository()
_feedback_repo = FeedbackRepository()
_audit_repo = AuditRepository()
_organization_repo = OrganizationRepository()
_pursuit_repo = PursuitRepository()
_pursuit_comment_repo = PursuitCommentRepository()
_pursuit_task_repo = PursuitTasksRepository()

#: Filas máximas por sección del export (el ``LIMIT`` de cada consulta). Una
#: sección que llega al tope puede estar truncada: ``GET /me/data`` lo declara en
#: ``metadata.json`` en vez de entregar un export que parece completo y no lo es.
EXPORT_TOPES: dict[str, int] = {
    "watchlist": 5000,
    "watchlist_items": 5000,
    "feedback": 10_000,
    "audit": 1000,
    "auditoria_mcp": 5000,
    "follows": 5000,
    "notificaciones": 5000,
    "pursuits": 5000,
    "pursuit_events": 5000,
    "pursuit_comments": 5000,
    "pursuit_tasks": 5000,
    "accesos": 5000,
    "asistente_feedback": 5000,
    "vigilancia_empresas": 5000,
    "avisos_por_correo": 5000,
    "descartes_radar": 5000,
}


export_watchlist = _watchlist_repo.export_cpv
export_watchlist_items = _watchlist_repo.export_items
export_audit_log = _audit_repo.export_by_user_key
organizaciones_con_unico_owner = _organization_repo.organizaciones_con_unico_owner
revoke_all_api_keys_for_user = _api_key_repo.deactivate_all_for_user
set_key_expiry = _api_key_repo.set_expiry


def export_follows(user_id: int) -> list[FollowRow]:
    """Exporta los seguimientos unificados (``follows``) del usuario."""
    from db.repositories import follows

    return follows.exportar_de_usuario(user_id=user_id)


def export_watchlist_rules(user_id: int) -> list[dict[str, Any]]:
    """Exporta las reglas de watchlist por criterio (mi-watchlist) del usuario."""
    from services.watchlist_rules import list_rules

    # `mode="json"`: la ventana de cierre son fechas, y esto va a un JSON.
    return [r.model_dump(mode="json") for r in list_rules(user_id)]


def export_saved_filters(user_id: int) -> list[dict[str, Any]]:
    """Exporta las vistas guardadas del usuario (todas, sin ámbito de equipo)."""
    from db.saved_filters import list_own_saved_filters

    return list_own_saved_filters(user_id=user_id)


def export_user_profiles(user_id: int) -> list[dict[str, Any]]:
    """Exporta los perfiles de scoring del usuario, uno por organización."""
    # Export GDPR: la pregunta es qué guarda el sistema sobre esta persona,
    # no qué ve un equipo. Camino sin ámbito, pedido por su nombre.
    return list_own_user_profiles(user_id=user_id)


def export_user_notifications(user_id: int) -> list[dict[str, Any]]:
    """Exporta las alertas in-app (user_notifications) del usuario."""
    from db.notifications import exportar_alertas_de_usuario

    return exportar_alertas_de_usuario(user_id, limit=EXPORT_TOPES["notificaciones"])


def export_feedback(user_id: int) -> list[dict[str, object]]:
    """Exporta todo el ML feedback (anónimo, sin FK a usuario)."""
    return _feedback_repo.export_for_user(user_id, limit=EXPORT_TOPES["feedback"])


def export_collaboration_data(user_id: int) -> dict[str, list[dict[str, object]]]:
    """Exporta membresías y filas corporativas vinculadas personalmente.

    No vuelca oportunidades de compañeros sin relación personal con el
    solicitante: la portabilidad GDPR no debe convertirse en una exportación
    indiscriminada de información corporativa.
    """
    from db.repositories.watchlist_rules import exportar_participaciones

    data = _pursuit_repo.export_personal_data(user_id)
    return {
        "organization_memberships": _organization_repo.export_memberships_for_user(user_id),
        "watchlist_rule_members": exportar_participaciones(user_id),
        **data,
        # Solo lo que escribió el solicitante: los comentarios de sus compañeros
        # en el mismo hilo son datos de ellos, no suyos.
        "pursuit_comments": _pursuit_comment_repo.export_for_user(user_id),
    }


def secciones_truncadas(secciones: Mapping[str, Sequence[object]]) -> dict[str, int]:
    """Secciones del export que alcanzaron su tope (:data:`EXPORT_TOPES`), con el tope."""
    return {
        nombre: EXPORT_TOPES[nombre]
        for nombre, filas in secciones.items()
        if nombre in EXPORT_TOPES and len(filas) >= EXPORT_TOPES[nombre]
    }


def export_account_data(user_id: int) -> dict[str, list[dict[str, object]]]:
    """Lo que se guarda de la cuenta y no cubre ningún otro export (RGPD Art. 15/20).

    La fila de ``users`` (sin credenciales), los accesos, las sesiones, cerradas
    incluidas (con el id público, nunca el hash), las preferencias de notificación, los
    descartes del Radar con su motivo y su puntuación (y las decisiones de equipo que
    restauró, sin su contenido), los votos del asistente, las tareas asignadas,
    las empresas que vigila (con su correo de aviso), los avisos por correo
    encolados o enviados, las consultas recientes del Investigador, sus llamadas
    al MCP, los dispositivos en los que recibe avisos (sin la dirección ni las claves,
    que dejarían escribir en ellos), la concesión de acceso a su correo, los ajustes, los NIF y el informe
    programado de su organización personal y las fichas de la biblioteca de esta
    (sin los ficheros, que se descargan desde ella): todo lo que el borrado alcanza.
    Las claves son nombres de fichero del ZIP.
    """
    from db import access_grants, sessions, users
    from db.repositories import (
        asistente_feedback,
        consultas_recientes,
        notification_preferences,
        notification_settings,
        push_subscriptions,
    )
    from services import biblioteca

    return {
        "biblioteca_personal": biblioteca.exportar_personal(user_id),
        "organizacion_personal": _organization_repo.exportar_personal(user_id),
        "concesion_acceso": access_grants.exportar_de_usuario(user_id),
        "cuenta": users.export_account(user_id),
        "accesos": users.export_access_log(user_id),
        "sesiones": [
            {
                "id": sessions.session_public_id(str(fila["token_hash"])),
                **{k: v for k, v in fila.items() if k != "token_hash"},
            }
            for fila in sessions.exportar_de_usuario(user_id)
        ],
        "preferencias_notificacion": notification_preferences.listar(user_id),
        "entrega_avisos": notification_settings.exportar_de_usuario(user_id),
        "dispositivos_con_avisos": push_subscriptions.exportar_de_usuario(user_id),
        "descartes_radar": radar_dismissals.exportar_de_usuario(
            user_id, limit=EXPORT_TOPES["descartes_radar"]
        ),
        "asistente_feedback": asistente_feedback.exportar_de_usuario(user_id),
        "pursuit_tasks": _pursuit_task_repo.export_for_user(user_id),
        "vigilancia_empresas": watchlist_empresas.exportar_de_usuario(user_id),
        "avisos_por_correo": _watchlist_repo.exportar_digests(
            user_id, limit=EXPORT_TOPES["avisos_por_correo"]
        ),
        "consultas_recientes": [
            {"consulta": consulta} for consulta in consultas_recientes.listar(user_id)
        ],
        "auditoria_mcp": _audit_repo.export_mcp(user_id, limit=EXPORT_TOPES["auditoria_mcp"]),
    }


def anonymize_account(user_id: int, email: str | None) -> None:
    """Derecho al olvido de una cuenta ejecutado por un administrador (RGPD Art. 17).

    La misma cadena que ``DELETE /me`` (``api.routes.me.delete_my_data``): primero
    los datos personales, las membresías y las invitaciones —que se localizan por
    el correo— y solo después ``users``, cuya anonimización borra ese correo y la
    clave que se deriva de él. Antes la acción del panel solo llamaba a
    ``anonymize_user`` y dejaba watchlist, reglas, perfil, vistas, alertas,
    seguimientos, membresías, invitaciones y credenciales.

    No revoca sesiones ni API keys, ni borra los ficheros de su biblioteca
    personal: eso lo hace quien llama, en ese orden.
    """
    from db.users import anonymize_user
    from shared.identity import user_key_from_email

    anonymize_user_data(user_key_from_email(email, user_id), user_id=user_id)
    anonymize_user(user_id)


def anonymize_user_data(
    user_key: str, key_id: int | None = None, *, user_id: int | None = None
) -> None:
    """Anonimiza/borra los datos personales del usuario (RGPD Art. 17).

    Cubre watchlist CPV, empresas vigiladas (``watchlist_empresas``), favoritos,
    avisos por correo (``pending_digests``), las listas de destinatarios de los
    informes programados, reglas de watchlist por criterio, perfil de scoring,
    alertas in-app y sus marcas de lectura, descartes del Radar, seguimientos
    (``follows``), votos del asistente, consultas recientes del Investigador,
    preferencias de notificación, de entrega y de correo, el segundo factor (TOTP), las
    tareas asignadas y el nombre, los ajustes, la identidad fiscal y el informe
    programado de la organización personal — todo lo persistido bajo
    ``user_key`` **o** ``user_id`` (v129: un borrado que sólo mirase la clave del
    correo actual dejaría vivo lo guardado con el anterior). Si se pasa ``key_id``
    (autenticación por API key), además revoca esa key.

    La biblioteca de su organización personal no va aquí: ``biblioteca.purgar_personal``
    espera a un almacén externo y se llama cuando la cuenta ya está cerrada.
    """
    from db.notifications import borrar_alertas_de_usuario, borrar_preferencias_email
    from db.repositories import (
        asistente_feedback,
        consultas_recientes,
        follows,
        notification_preferences,
        notification_settings,
        push_subscriptions,
        report_schedules,
    )
    from db.saved_filters import delete_all_for_user as delete_all_saved_filters
    from services.watchlist_rules import delete_all_for_user

    delete_user_profile(user_key, user_id=user_id)
    borrar_alertas_de_usuario(user_key, user_id=user_id)
    borrar_preferencias_email(user_key, user_id=user_id)
    radar_dismissals.delete_all_for_user(user_key, user_id=user_id)
    if user_id is not None:
        # watchlist_*, reglas, follows y vistas guardadas se identifican por id
        # desde v181: lo guardado bajo un correo anterior lleva ese mismo id.
        delete_all_saved_filters(user_id=user_id)
        _watchlist_repo.anonymize_cpv(user_id)
        _watchlist_repo.anonymize_items(user_id)
        _watchlist_repo.borrar_digests(user_id)
        report_schedules.quitar_destinatario(user_id)
        watchlist_empresas.borrar_de_usuario(user_id)
        delete_all_for_user(user_id)
        follows.borrar_de_usuario(user_id=user_id)
        _feedback_repo.delete_for_user(user_id)
        asistente_feedback.borrar_de_usuario(user_id)
        consultas_recientes.borrar_de_usuario(user_id)
        notification_preferences.borrar_de_usuario(user_id)
        notification_settings.borrar_de_usuario(user_id)
        push_subscriptions.borrar_de_usuario(user_id)
        _pursuit_repo.anonymize_user_references(user_id)
        _pursuit_comment_repo.anonymize_author(user_id)
        _pursuit_task_repo.anonymize_user_references(user_id)
        delete_totp(user_id)
        _organization_repo.remove_memberships_for_user(user_id)
    if key_id is not None:
        _api_key_repo.deactivate_by_id(key_id)
