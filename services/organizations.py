"""Autorización de organizaciones independiente del frontend."""

from __future__ import annotations

import hashlib
import secrets
from collections.abc import Iterator, Mapping
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
from typing import Any
from urllib.parse import quote

from pydantic import ValidationError

from config.settings import jobs_consumidor_en_api, settings
from db.repositories.organization_nifs import OrganizationNifRepository
from db.repositories.organizations import Invitacion, OrganizationRepository
from db.repositories.pursuits import Relevo
from db.users import get_active_user_by_email_ci
from observability.logging import get_logger
from services.email_html import documento_de_cuenta, nombre_en_correo
from services.jobs import TIPO_ACCESO_INVITADO, enqueue, solicitar_despacho_de_eventos
from shared.dates import hoy_peninsular
from shared.dto import (
    OrganizationInvitationOut,
    OrganizationMembershipOut,
    OrganizationMembershipUpsert,
    OrganizationSettings,
    OrganizationSettingsOut,
    OrganizationSummary,
)
from shared.signing import sign, verify
from shared.tenant_context import organizacion_de_la_credencial, tenant_scope

log = get_logger(__name__)

_repo = OrganizationRepository()
_nif_repo = OrganizationNifRepository()

#: Vida del enlace de invitación. Siete días es lo que el plan fija y lo que
#: aguanta un fin de semana largo sin obligar a reenviar.
INVITATION_TTL_DAYS = 7

#: Topes por persona. Sin ellos, cualquier cuenta autenticada podía crear
#: organizaciones sin fin y mandar correo masivo desde el único remitente del
#: producto (invitaciones con texto propio, a direcciones ajenas).
#: shortcut: topes fijos en código; pasarlos a settings si un cliente legítimo
#: los alcanza.
MAX_ORGANIZACIONES_CREADAS = 10
MAX_INVITACIONES_POR_DIA = 100


log = get_logger(__name__)


class OrganizationAccessError(PermissionError):
    """El usuario no es miembro activo de la organización."""


class OrganizationPermissionError(PermissionError):
    """La membresía existe, pero su rol no permite la operación."""


class OrganizationMemberNotFoundError(LookupError):
    """No existe la cuenta indicada (por correo activo o por ``user_id``)."""


class OrganizationInvitationNotFoundError(LookupError):
    """El token no corresponde a ninguna invitación viva: usado, caducado o falso."""


class OrganizationQuotaError(ValueError):
    """La persona ha alcanzado el tope de organizaciones o de invitaciones."""


def resolve_organization(
    user_id: int,
    organization_id: int | None,
    *,
    write: bool = False,
) -> tuple[int, str]:
    """Resuelve organización explícita o personal y valida el rol.

    **No fija el ámbito de tenencia.** Se intentó —parecía la forma de que el
    respaldo RLS cubriera todo sin depender de que el llamante se acordara— y
    está mal: ``set_organization`` no tiene final. Dentro de ``run_db`` muere
    con la copia del contexto del hilo, pero un llamante síncrono (un script,
    un job, la propia suite) deja el ámbito clavado para todo lo que venga
    después en ese hilo, incluido trabajo de otra organización o de ninguna.
    Un ámbito sin final no es un ámbito.

    Quien necesite el respaldo lo abre con :func:`alcance_resuelto`, que es un
    context manager y por tanto lo cierra.

    Con una clave de organización, la única que se resuelve es la suya: por
    defecto si no se pide ninguna, y cualquier otra se rechaza aunque el
    responsable de la clave pertenezca a ella. Y su rol es siempre ``member``.
    """
    de_la_clave = organizacion_de_la_credencial()
    if de_la_clave is not None:
        if organization_id not in (None, de_la_clave):
            raise OrganizationAccessError("Esta clave de API es de otra organización.")
        organization_id = de_la_clave
    if organization_id is None:
        # Camino rápido de solo lectura dentro del repositorio: un viaje si la
        # personal ya existe, que es casi siempre (ver
        # `OrganizationRepository.ensure_personal_organization`).
        personal = _repo.ensure_personal_organization(user_id)
        return int(personal["id"]), str(personal["role"])

    membership = _repo.get_active_membership(organization_id, user_id)
    if membership is None:
        raise OrganizationAccessError("No perteneces a esta organización.")
    role = str(membership["role"])
    if write and role == "viewer":
        raise OrganizationPermissionError("El rol viewer es de solo lectura.")
    if de_la_clave is not None:
        # La clave no hereda el rol de su responsable: trabaja como un miembro.
        role = "member"
    return organization_id, role


@contextmanager
def alcance_resuelto(
    user_id: int,
    organization_id: int | None,
    *,
    write: bool = False,
) -> Iterator[tuple[int, str]]:
    """Resuelve la organización y deja el bloque **acotado** a ella (ADR-034).

    Es :func:`resolve_organization` con el respaldo RLS puesto y, sobre todo,
    quitado al salir: dentro del bloque cada transacción que abra
    ``db/connection.py`` emite ``SET LOCAL app.organization_id``, y al salir el
    ámbito vuelve a lo que hubiera, también si el cuerpo lanza.

    Lo usan las verticales que resuelven desde ``services/`` en vez de pasar
    por ``api/tenancy.py``. La de pursuits es la grande, y estuvo sin respaldo:
    como el predicado de ``v128`` deja pasar todo con el GUC vacío, sus
    peticiones corrían sin RLS y nada fallaba. Ver
    ``tests/test_rls_tenant_scope_integration.py``.

    El ámbito se abre **después** de validar la membresía, nunca antes: si se
    abriera antes, un 403 dejaría el bloque mirando datos de otro equipo.
    """
    resuelta, rol = resolve_organization(user_id, organization_id, write=write)
    with tenant_scope(resuelta):
        yield resuelta, rol


def require_active_member(organization_id: int, user_id: int) -> None:
    """Valida que un responsable pertenezca activamente al equipo."""
    if _repo.get_active_membership(organization_id, user_id) is None:
        raise OrganizationAccessError(
            "La persona responsable debe ser miembro activo de la organización."
        )


def list_organizations(user_id: int) -> list[OrganizationSummary]:
    """Lista scopes activos; garantiza que el personal exista.

    Una sola lectura en el caso normal: el listado dice además si la personal
    del usuario ya está entre sus organizaciones activas, y solo si falta se
    pasa por la escritura (y se vuelve a listar). Antes cada llamada abría la
    transacción de escritura de ``ensure_personal_organization`` y luego
    listaba.
    """
    filas, tiene_personal = _repo.list_for_user_con_personal(user_id)
    if not tiene_personal:
        _repo.ensure_personal_organization(user_id)
        filas, _ = _repo.list_for_user_con_personal(user_id)
    de_la_clave = organizacion_de_la_credencial()
    if de_la_clave is not None:
        filas = [fila for fila in filas if fila["id"] == de_la_clave]
    return [OrganizationSummary.model_validate(row) for row in filas]


def es_miembro_activo(user_id: int, organization_id: int) -> bool:
    """¿Tiene ahora mismo una membresía activa? Falso también si la organización ya no existe."""
    return _repo.get_active_membership(organization_id, user_id) is not None


def create_organization(user_id: int, name: str) -> OrganizationSummary:
    if _repo.contar_organizaciones_creadas(user_id) >= MAX_ORGANIZACIONES_CREADAS:
        raise OrganizationQuotaError(
            f"Has alcanzado el máximo de {MAX_ORGANIZACIONES_CREADAS} organizaciones creadas."
        )
    return OrganizationSummary.model_validate(_repo.create_organization(name.strip(), user_id))


def list_members(user_id: int, organization_id: int) -> list[OrganizationMembershipOut]:
    resolve_organization(user_id, organization_id)
    return [
        OrganizationMembershipOut.model_validate(row) for row in _repo.list_members(organization_id)
    ]


_OWNER_INTOCABLE = "El owner no puede degradarse ni revocarse desde este flujo."


def _guard_owner_row(organization_id: int, target_user_id: int) -> None:
    """Impide degradar o revocar una fila owner desde este flujo.

    La transferencia de propiedad queda fuera de alcance a propósito; el
    único camino para dejar de ser owner sigue siendo uno no expuesto aquí.
    """
    existing = _repo.get_active_membership(organization_id, target_user_id)
    if existing is not None and str(existing["role"]) == "owner":
        raise OrganizationPermissionError(_OWNER_INTOCABLE)


def upsert_membership(
    user_id: int,
    organization_id: int,
    body: OrganizationMembershipUpsert,
) -> OrganizationMembershipOut:
    role = _require_manager(user_id, organization_id)
    if body.role == "owner" and role != "owner":
        raise OrganizationPermissionError("Solo un owner puede asignar otro owner.")
    # Solo cambia a quien ya tiene una fila de membresía en ESTA organización
    # (activa, invitada, suspendida o retirada). Antes añadía a cualquier
    # ``user_id``, y la respuesta traía su correo y su nombre: con ids
    # secuenciales, una enumeración de todas las cuentas. Alta de una persona
    # nueva: por correo (``POST /members``). Cubre además el ``user_id`` que no
    # existe (el fuzzing de contrato lo encontró: llegaba al INSERT como
    # ``ForeignKeyViolation``, 500), con la misma respuesta que una cuenta ajena.
    rol_actual = _repo.get_membership_role(organization_id, body.user_id)
    if rol_actual is None:
        raise OrganizationMemberNotFoundError(
            "Esa persona no tiene membresía en esta organización. Añádela por correo."
        )
    # La matriz de /equipo reserva el cambio de rol a quien posee la
    # organización: un admin no asciende a nadie a admin ni degrada, retira o
    # reactiva a otro admin (repetir el rol que ya tiene no cambia nada).
    if rol_actual != "admin":
        _solo_owner_asigna_admin(role, body.role)
    if role != "owner" and rol_actual == "admin" and body.user_id != user_id:
        raise OrganizationPermissionError("Solo un owner puede cambiar a otro admin.")
    _guard_owner_row(organization_id, body.user_id)
    row = _repo.add_membership(
        organization_id,
        body.user_id,
        body.role,
        invited_by_user_id=user_id,
        status=body.status,
        relevos=_relevos(organization_id, body),
    )
    if row is None:
        raise OrganizationPermissionError(_OWNER_INTOCABLE)
    if body.relevos:
        # Con el commit hecho: adelanta el aviso a quien recibe las ofertas.
        solicitar_despacho_de_eventos("pursuit.assigned")
    return OrganizationMembershipOut.model_validate(row)


def _relevos(organization_id: int, body: OrganizationMembershipUpsert) -> list[Relevo]:
    """De la baja a quien sigue, o de vuelta a quien se reincorpora.

    Quien recibe tiene que poder llevar una oferta: miembro activo y con un rol
    que escriba. Si no, la oferta acabaría en manos de nadie.
    """
    vuelve = body.status == "active"
    if any(relevo.con_user_id == body.user_id for relevo in body.relevos):
        raise OrganizationAccessError("Quien se va no puede seguir con sus propias ofertas.")
    reciben = {body.user_id} if vuelve else {relevo.con_user_id for relevo in body.relevos}
    for otro in reciben if body.relevos else ():
        activa = _repo.get_active_membership(organization_id, otro)
        rol = body.role if vuelve else activa and activa["role"]
        if rol in {None, "viewer"}:
            raise OrganizationAccessError(
                "Quien siga con la oferta tiene que estar en el equipo y poder llevar ofertas."
            )
    return [
        {
            "pursuit_id": relevo.pursuit_id,
            "de_user_id": relevo.con_user_id if vuelve else body.user_id,
            "a_user_id": body.user_id if vuelve else relevo.con_user_id,
            "responsable": relevo.responsable,
            "tarea_ids": relevo.tarea_ids,
        }
        for relevo in body.relevos
    ]


def _solo_owner_asigna_admin(acting_role: str, role: str) -> None:
    """Dar el rol ``admin`` es cambiar el rol de otro: solo lo hace un owner."""
    if role == "admin" and acting_role != "owner":
        raise OrganizationPermissionError("Solo un owner puede asignar el rol admin.")


def _require_manager(user_id: int, organization_id: int) -> str:
    """Solo owner o admin gestionan invitaciones; un ``member`` recibe 403. Devuelve el rol."""
    _, role = resolve_organization(user_id, organization_id)
    if role not in {"owner", "admin"}:
        raise OrganizationPermissionError("Solo owner o admin puede gestionar miembros.")
    return role


def _rechazar_personal(organization_id: int) -> None:
    """A la organización personal de alguien no se añade ni se invita a nadie.

    Quien entrara no podría salir (``salir_de_organizacion`` la rechaza), y el
    dato de la personal es de su dueño, no corporativo.
    """
    if _repo.es_personal(organization_id):
        raise OrganizationPermissionError("No se puede añadir a nadie a una organización personal.")


def _comprobar_cuota_invitaciones(user_id: int) -> None:
    """Altas directas e invitaciones comparten el tope diario de quien las emite."""
    ayer = datetime.now(UTC) - timedelta(days=1)
    if _repo.contar_invitaciones_desde(user_id, ayer) >= MAX_INVITACIONES_POR_DIA:
        raise OrganizationQuotaError(
            f"Has alcanzado el máximo de {MAX_INVITACIONES_POR_DIA} invitaciones al día."
        )


def add_member_by_email(
    user_id: int,
    organization_id: int,
    email: str,
    role: str,
) -> OrganizationMembershipOut:
    """Incorpora a un usuario ya registrado a una organización compartida.

    Solo admite ``admin``, ``member`` o ``viewer`` (ver
    :class:`shared.dto.OrganizationMemberInvite`): asignar ``owner`` por este
    camino queda fuera de alcance a propósito.

    Una cuenta **sin verificar** cuenta como inexistente: su contraseña pudo
    fijarla un tercero en el alta cerrada, y la membresía activa se la
    quedaría quien la fijó. Esa persona pasa por la invitación, que se canjea
    al demostrar el buzón.
    """
    acting_role = _require_manager(user_id, organization_id)
    _solo_owner_asigna_admin(acting_role, role)
    _rechazar_personal(organization_id)
    target = get_active_user_by_email_ci(email, solo_verificadas=True)
    if target is None:
        raise OrganizationMemberNotFoundError(
            "No existe una cuenta activa con ese correo. La persona debe registrarse primero."
        )
    target_id = int(target["id"])
    _guard_owner_row(organization_id, target_id)
    # La misma guarda que ``upsert_membership``: el alta es un upsert, y sin
    # ella un admin degradaba o reactivaba a otro admin repitiendo su correo.
    rol_actual = _repo.get_membership_role(organization_id, target_id)
    if acting_role != "owner" and rol_actual == "admin" and target_id != user_id:
        raise OrganizationPermissionError("Solo un owner puede cambiar a otro admin.")
    _comprobar_cuota_invitaciones(user_id)
    row = _repo.add_membership(
        organization_id,
        target_id,
        role,
        invited_by_user_id=user_id,
        status="active",
    )
    if row is None:
        raise OrganizationPermissionError(_OWNER_INTOCABLE)
    return OrganizationMembershipOut.model_validate(row)


def claim_legacy_scope(user_id: int) -> None:
    """Adjudica al espacio personal las filas del usuario que aún no tienen organización.

    Corre **sin ámbito** a propósito (ADR-034): las rutas lo invocan dentro de
    una petición ya acotada a la organización activa, y el destino de esas
    filas es la organización *personal*, que puede ser otra. Con el ámbito
    puesto, el ``WITH CHECK`` de las políticas de ``v128`` rechazaría el
    ``UPDATE`` en cuanto la activa fuera una compartida. Es un backfill de
    propiedad por usuario, no una escritura de la organización activa; la
    lista de tablas y el predicado viven en
    ``OrganizationRepository.claim_legacy_rows``.
    """
    with tenant_scope(None):
        _repo.claim_legacy_rows(user_id)


# ── Invitaciones a correos sin cuenta (S1.1) ───────────────────────────────


def _invitation_token_hash(raw: str) -> str:
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def _issue_invitation_token() -> tuple[str, str]:
    """Genera ``(token_bruto, hash)``. El bruto solo viaja en el correo.

    Formato ``{nonce}.{kid}.{sig}``: la firma de :mod:`shared.signing` lleva el
    ``kid``, así que rotar ``SIGNING_KEY`` no invalida los enlaces ya enviados
    mientras la clave anterior siga registrada. La firma **no** es lo que hace
    el token de un solo uso —eso es la fila de ``organization_invitations``—:
    es lo que permite descartar basura sin ir a la BD y lo que impide que
    alguien fabrique un token con un nonce inventado.
    """
    nonce = secrets.token_urlsafe(32)
    raw = f"{nonce}.{sign(nonce.encode('utf-8'))}"
    return raw, _invitation_token_hash(raw)


def _invitation_signature_valid(raw: str) -> bool:
    nonce, separador, firma = raw.partition(".")
    if not separador or not nonce:
        return False
    return verify(nonce.encode("utf-8"), firma)


def _invitation_status(row: Invitacion) -> str:
    """Estado derivado de las tres marcas de tiempo de la fila.

    También sale ``expired`` la de quien ya no gestiona el equipo: no se puede
    canjear, y lo que toca es lo mismo, que otro gestor la reenvíe.
    """
    if row.get("accepted_at") is not None:
        return "accepted"
    if row.get("revoked_at") is not None:
        return "revoked"
    expires_at = row.get("expires_at")
    caducada = isinstance(expires_at, datetime) and expires_at <= datetime.now(UTC)
    return "expired" if caducada or not row.get("emisor_gestiona", True) else "invited"


def _to_invitation_dto(row: Invitacion) -> OrganizationInvitationOut:
    """Proyección explícita, campo a campo.

    Antes volcaba la fila entera (``{**row, ...}``) y eso fallaba con
    ``extra_forbidden``: ``organization_invitations`` guarda además
    ``accepted_user_id`` y ``revoked_at``, contabilidad interna que el estado
    derivado ya resume y que el contrato no publica. El ``extra="forbid"`` del
    DTO hizo su trabajo —falló en vez de publicar de más—, pero la red no es el
    sitio donde se arregla esto: se enumera lo que sale.

    Enumerar también protege del caso que importa. ``db/repositories``
    proyecta con ``_INVITATION_COLUMNS`` y no con ``SELECT *`` precisamente
    para que ``token_hash`` no salga de ``db/``; si algún día esa proyección
    creciera, aquí no se colaría por arrastre.
    """
    return OrganizationInvitationOut.model_validate(
        {
            "id": row["id"],
            "organization_id": row["organization_id"],
            "email": row["email"],
            "role": row["role"],
            "status": _invitation_status(row),
            "invited_by_user_id": row.get("invited_by_user_id"),
            "created_at": row["created_at"],
            "expires_at": row["expires_at"],
            "accepted_at": row.get("accepted_at"),
        }
    )


def _send_invitation_email(email: str, organization_name: str, token: str) -> bool:
    """Entrega el enlace sin escribir el token en logs ni en ningún otro sitio.

    Va en la misma llamada que crea la fila (y por tanto en el hilo de
    ``run_db``, con el techo de 15 s del SMTP) y no en un ``BackgroundTask``
    como el correo de recuperación de contraseña. La diferencia es el volumen:
    invitar es una acción puntual de un administrador, mientras que la
    recuperación la dispara cualquiera desde una pantalla anónima y sí puede
    llegar en ráfagas. Si el envío falla, la invitación queda creada y
    «Reenviar» en ``/equipo`` es el reintento.
    """
    from observability.alerts import enviar_email_transaccional
    from services.solicitudes_acceso import url_de_login

    login_url = url_de_login()
    if not login_url:
        log.error("organization_invite_frontend_url_unavailable")
        return False
    invite_url = f"{login_url}?invitacion={quote(token)}"

    nombre = nombre_en_correo(organization_name)
    equipo = f"«{nombre}»" if nombre else "una organización"
    motivo = f"Te han invitado a unirte a {equipo} en Outvey."
    caducidad = f"El enlace caduca en {INVITATION_TTL_DAYS} días y solo puede usarse una vez."
    nota = "Si no esperabas esta invitación, ignora este correo."
    enviado = enviar_email_transaccional(
        to_addr=email,
        subject=f"Te han invitado a {nombre or equipo} en Outvey",
        texto=f"{motivo}\n\n{caducidad}\n\n{invite_url}\n\n{nota}",
        html=documento_de_cuenta(
            "Te han invitado a un equipo",
            [motivo],
            accion=("Aceptar la invitación", invite_url),
            despues=caducidad,
            nota=nota,
        ),
        tipo="invitacion",
    )
    # Dominio y no dirección: basta para diagnosticar entregas y no deja PII
    # en los logs, igual que en `services/password_reset.py`.
    log.info("organization_invite_email", sent=enviado, domain=email.rpartition("@")[2] or "?")
    return enviado


def invite_member_by_email(
    user_id: int,
    organization_id: int,
    email: str,
    role: str,
) -> OrganizationMembershipOut | OrganizationInvitationOut:
    """Incorpora a alguien al equipo: en el acto si tiene cuenta, invitado si no.

    Es la composición que sirve ``POST /organizations/{id}/members``, y por eso
    no está dentro de :func:`add_member_by_email`: esa función sigue siendo el
    camino «esta persona ya existe», con su contrato intacto para quien lo
    llame directamente.
    """
    try:
        return add_member_by_email(user_id, organization_id, email, role)
    except OrganizationMemberNotFoundError:
        return create_invitation(user_id, organization_id, email, role)


def create_invitation(
    user_id: int,
    organization_id: int,
    email: str,
    role: str,
) -> OrganizationInvitationOut:
    """Crea (o renueva) la invitación pendiente de un correo sin cuenta."""
    acting_role = _require_manager(user_id, organization_id)
    if role not in {"admin", "member", "viewer"}:
        raise ValueError("Rol de invitación no admitido.")
    _solo_owner_asigna_admin(acting_role, role)
    organization = _repo.get_for_user(organization_id, user_id)
    if organization is None:
        raise OrganizationAccessError("No perteneces a esta organización.")
    _rechazar_personal(organization_id)
    _comprobar_cuota_invitaciones(user_id)

    token, token_hash = _issue_invitation_token()
    row = _repo.create_invitation(
        organization_id,
        email,
        role,
        token_hash=token_hash,
        invited_by_user_id=user_id,
        expires_at=datetime.now(UTC) + timedelta(days=INVITATION_TTL_DAYS),
    )
    # Antes que el correo, para que al abrirlo el acceso ya esté.
    _pedir_acceso_del_invitado(int(row["id"]), organization_id)
    enviado = _send_invitation_email(email, str(organization["name"]), token)
    return _to_invitation_dto(row).model_copy(update={"email_sent": enviado})


def _pedir_acceso_del_invitado(invitacion_id: int, organization_id: int) -> None:
    """Encola la concesión automática para el invitado; si no se puede, decide Ops.

    Se encola siempre, sin mirar la dirección: a quien invita **no se le dice** si
    ese correo tiene acceso o se le va a dar, porque dejaría sondear qué dominios
    lo tienen. Por eso el job tampoco lleva su organización en la fila.
    """
    if not settings.ACCESO_AUTO_INVITACION or not jobs_consumidor_en_api(settings.ENV):
        return
    try:
        enqueue(
            TIPO_ACCESO_INVITADO,
            {"invitacion_id": invitacion_id, "organization_id": organization_id},
        )
    except Exception:
        log.warning("acceso_invitado_no_encolado", invitacion_id=invitacion_id, exc_info=True)


def list_invitations(user_id: int, organization_id: int) -> list[OrganizationInvitationOut]:
    """Invitaciones pendientes del equipo. Solo owner/admin: son correos ajenos."""
    _require_manager(user_id, organization_id)
    return [_to_invitation_dto(row) for row in _repo.list_invitations(organization_id)]


def resend_invitation(
    user_id: int, organization_id: int, invitation_id: int
) -> OrganizationInvitationOut:
    """Emite un token nuevo para la misma persona y vuelve a mandar el correo.

    El token anterior deja de valer: reenviar es «este enlace no le llegó», y
    dejar vivos los dos multiplicaría las ventanas de uso sin ninguna ventaja.
    """
    _require_manager(user_id, organization_id)
    existente = _repo.get_invitation(organization_id, invitation_id)
    if existente is None or _invitation_status(existente) not in {"invited", "expired"}:
        raise OrganizationInvitationNotFoundError("La invitación ya no está pendiente.")
    return create_invitation(
        user_id, organization_id, str(existente["email"]), str(existente["role"])
    )


def revoke_invitation(user_id: int, organization_id: int, invitation_id: int) -> None:
    _require_manager(user_id, organization_id)
    if not _repo.revoke_invitation(organization_id, invitation_id, user_id):
        raise OrganizationInvitationNotFoundError("La invitación ya no está pendiente.")


def accept_invitations_for_email(user_id: int, email: str | None) -> int:
    """Activa las invitaciones vivas del correo con el que alguien acaba de entrar.

    Se llama desde el alta local y desde el callback OAuth. Nunca propaga: una
    invitación que no se pudo canjear no puede dejar a nadie sin poder entrar en
    su propia cuenta, y el siguiente inicio de sesión lo reintenta.
    """
    if not email:
        return 0
    try:
        aceptadas = _repo.accept_invitations_for_email(email, user_id)
    except Exception:
        log.exception("organization_invite_autoaccept_failed", user_id=user_id)
        return 0
    if aceptadas:
        log.info("organization_invite_accepted", user_id=user_id, count=len(aceptadas))
    return len(aceptadas)


def accept_invitation_token(user_id: int, email: str | None, token: str) -> OrganizationSummary:
    """Canjea el enlace del correo desde una sesión ya iniciada.

    El token solo vale para la persona a la que se invitó: sin esa comprobación
    un enlace reenviado por error metería a un tercero en el equipo.
    """
    if not _invitation_signature_valid(token):
        raise OrganizationInvitationNotFoundError("El enlace no es válido o ha caducado.")
    row = _repo.get_pending_invitation_by_token(_invitation_token_hash(token))
    if row is None:
        raise OrganizationInvitationNotFoundError("El enlace no es válido o ha caducado.")
    if not email or str(row["email"]).lower() != email.strip().lower():
        raise OrganizationPermissionError(
            "Esta invitación es para otra dirección de correo. Inicia sesión con ella."
        )
    _repo.accept_invitation_by_id(int(row["id"]), user_id)
    organization = _repo.get_for_user(int(row["organization_id"]), user_id)
    if organization is None:
        raise OrganizationInvitationNotFoundError("La invitación ya no está pendiente.")
    return OrganizationSummary.model_validate(organization)


# ── Configuración de producto de la organización ───────────────────────────


def _tecnologias_disponibles() -> list[str]:
    from config.keywords import TECHNOLOGY_KEYWORDS

    return sorted(TECHNOLOGY_KEYWORDS.keys())


def ajustes_guardados(raw: dict[str, Any], organization_id: int) -> OrganizationSettings:
    """Los ajustes persistidos, sin dejar que una clave rara tire el resto.

    ``settings_json`` es JSON libre y ``OrganizationSettings`` declara
    ``extra="forbid"``: validar el blob entero haría que una clave de otra
    versión —o de una que se retire— tirase la configuración completa,
    tecnologías incluidas. Se validan las claves que este build conoce y las
    demás se ignoran **al leer**; siguen guardadas, porque el repositorio
    fusiona en vez de reemplazar.
    """
    # Un `null` guardado se trata como «no está»: la clave existía con valor
    # nulo en filas viejas, y validarla tiraría toda la configuración por un
    # campo que sólo significaba «sin definir».
    conocidas = {
        k: v for k, v in raw.items() if k in OrganizationSettings.model_fields and v is not None
    }
    try:
        return OrganizationSettings.model_validate(conocidas)
    except ValidationError:
        log.warning(
            "organization_settings_invalidos", organization_id=organization_id, exc_info=True
        )
        return OrganizationSettings()


#: Dónde vive, dentro de ``settings_json``, el objetivo que regía cada año natural:
#: ``{"2026": 2500000.0, "2027": None}``. El vigente sigue siendo ``objetivo_anual_eur``.
_CLAVE_OBJETIVOS = "objetivos_por_anio"


def objetivo_del_anio(raw: Mapping[str, object], anio: int) -> float | None:
    """El objetivo que regía en ``anio``: el último que se fijó hasta entonces.

    Sin historial, nadie lo ha cambiado desde que se guarda por año, y el vigente
    vale para cualquiera.
    """
    historial = raw.get(_CLAVE_OBJETIVOS)
    if isinstance(historial, dict):
        hasta_entonces = [a for a in historial if a.isdecimal() and int(a) <= anio]
        valor = historial[max(hasta_entonces, key=int)] if hasta_entonces else None
    else:
        valor = raw.get("objetivo_anual_eur")
    return float(valor) if isinstance(valor, int | float) and valor > 0 else None


def _objetivos_con(raw: Mapping[str, object], anio: int, nuevo: float | None) -> dict[str, object]:
    """El historial con el objetivo de ``anio``. El primero guarda el que había como del anterior."""
    historial = raw.get(_CLAVE_OBJETIVOS)
    if not isinstance(historial, dict):
        anterior = objetivo_del_anio(raw, anio - 1)
        historial = {str(anio - 1): anterior} if anterior else {}
    return {**historial, str(anio): nuevo}


def _nifs_declarados(organization_id: int) -> list[dict[str, Any]]:
    # ``resolve_organization`` no fija ámbito, y ``organization_nifs`` sí va con RLS (ADR-034).
    with tenant_scope(organization_id):
        return _nif_repo.list_for_organization(organization_id)


def _ajustes_out(
    organization_id: int, ajustes: OrganizationSettings, nifs: list[dict[str, Any]]
) -> OrganizationSettingsOut:
    return OrganizationSettingsOut(
        organization_id=organization_id,
        **ajustes.model_dump(),
        tecnologias_disponibles=_tecnologias_disponibles(),
        empresas_propias=sorted({n["empresa_id"] for n in nifs if n["empresa_id"] is not None}),
        sin_nif_propio=not nifs,
    )


def get_settings(user_id: int, organization_id: int) -> OrganizationSettingsOut:
    """Configuración de la organización; cualquier miembro activo puede leerla."""
    resolve_organization(user_id, organization_id)
    parsed = ajustes_guardados(_repo.get_settings(organization_id), organization_id)
    return _ajustes_out(organization_id, parsed, _nifs_declarados(organization_id))


def _alerta_por_defecto(organization_id: int, user_id: int, ajustes: OrganizationSettings) -> None:
    """Primera alerta de la organización al guardar su ámbito (D53, B1).

    Va después de escribir y **no puede tumbar el guardado**: los ajustes ya
    están confirmados, y responder 500 por la alerta haría creer al
    administrador que no se guardaron. Si falla queda en el log, y
    ``scripts/crear_alertas_por_defecto.py`` la crea después. El a nombre de
    quién y la idempotencia están en
    ``services.watchlist_rules.asegurar_alerta_por_defecto``.
    """
    from services.watchlist_rules import asegurar_alerta_por_defecto

    try:
        asegurar_alerta_por_defecto(organization_id, user_id, ajustes)
    except Exception:
        log.warning("alerta_por_defecto_fallida", organization_id=organization_id, exc_info=True)


def _exigir_rango_coherente(ajustes: dict[str, object]) -> None:
    """El rango de importe, ya fusionado: ``ValueError`` si está al revés.

    El DTO solo compara los dos extremos cuando vienen juntos. Uno suelto que se
    cruzara con el guardado dejaría una configuración que no valida, y
    :func:`ajustes_guardados` la leería entera como vacía.
    """
    minimo, maximo = ajustes.get("importe_min"), ajustes.get("importe_max")
    if isinstance(minimo, int | float) and isinstance(maximo, int | float) and maximo < minimo:
        raise ValueError("importe_max no puede ser menor que importe_min.")


def update_settings(
    user_id: int,
    organization_id: int,
    body: OrganizationSettings,
    *,
    objetivo_anio: int | None = None,
) -> OrganizationSettingsOut:
    """Escribe la configuración. Sólo owner/admin: es la estrategia del equipo.

    Se guarda solo lo que viene en ``body``: una clave omitida se queda como
    estaba y para vaciarla se manda vacía. Si no, un administrador con la
    pantalla abierta desde antes borraba lo que otro acababa de guardar.

    El objetivo es del año en curso: el de los años anteriores se conserva
    (:func:`objetivo_del_anio`) para poder decir si se cumplió. Con
    ``objetivo_anio`` se corrige el del año pasado y el vigente no se toca.

    Las familias se validan contra el diccionario (``config/keywords.py``): una
    familia que no existe no filtraría nada y dejaría el Radar vacío sin que
    nadie supiera por qué.

    Si la organización no tiene ninguna regla de vigilancia, guardar su ámbito
    le crea la alerta diaria por defecto (D53; ver :func:`_alerta_por_defecto`).
    """
    _, role = resolve_organization(user_id, organization_id, write=True)
    if role not in {"owner", "admin"}:
        raise OrganizationPermissionError(
            "Solo owner o admin pueden cambiar la configuración de la organización."
        )
    disponibles = set(_tecnologias_disponibles())
    desconocidas = sorted(set(body.tecnologias) - disponibles)
    if desconocidas:
        raise ValueError(f"Tecnologías desconocidas: {', '.join(desconocidas)}.")
    # Antes de escribir: si fallara después, daría error con los ajustes ya guardados.
    nifs = _nifs_declarados(organization_id)
    cambios = body.model_dump(mode="json", exclude_unset=True)
    este_anio = hoy_peninsular().year
    anio = objetivo_anio or este_anio
    if anio not in (este_anio - 1, este_anio):
        raise ValueError("Solo se puede cambiar el objetivo de este año o el del pasado.")

    def con_historial(guardado: dict[str, object]) -> dict[str, object]:
        historial = _objetivos_con(guardado, anio, cambios["objetivo_anual_eur"])
        nuevos = {**cambios, _CLAVE_OBJETIVOS: historial}
        if anio < este_anio:
            # El vigente no cambia, y se apunta: sin su propia entrada, este año
            # heredaría el que se acaba de corregir.
            del nuevos["objetivo_anual_eur"]
            historial.setdefault(str(este_anio), objetivo_del_anio(guardado, este_anio))
        return nuevos

    merged = _repo.update_settings(
        organization_id,
        # Con la fila bloqueada: dos personas cambiando dos años no se pisan el historial.
        con_historial if "objetivo_anual_eur" in cambios else cambios,
        validar=_exigir_rango_coherente,
    )
    guardados = ajustes_guardados(merged, organization_id)
    _alerta_por_defecto(organization_id, user_id, guardados)
    return _ajustes_out(organization_id, guardados, nifs)


# ── Ciclo de vida de la organización (C2.2, ADR-030 §D) ─────────────────────
#
# Hasta 2026-09 no había traspaso de owner ni borrado de organización: cero
# coincidencias de `transfer` y `delete_organization` (hecho 8 del plan), y el
# propio `_guard_owner_row` lo reconocía en su docstring — «la transferencia de
# propiedad queda fuera de alcance a propósito».
#
# La consecuencia práctica: una organización cuyo owner se va queda sin nadie
# que pueda administrarla, y una que ya no se usa no se puede cerrar. Las dos
# son situaciones que ocurren solas con el tiempo.

#: Texto que la API exige para borrar una organización: una palabra fija, para
#: que ni un script ni una llamada repetida por error borren sin querer.
#:
#: Este comentario decía que era «el nombre de la propia organización», y el
#: código siempre pidió `BORRAR`. Lo de mirar cuál se borra —con dos pestañas
#: abiertas y dos organizaciones parecidas, una palabra fija no distingue
#: nada— lo resuelve la consola: la pestaña Organización de Equipo pide teclear
#: el nombre antes de mandar esta palabra.
CONFIRMACION_BORRADO = "BORRAR"


class OrganizationLifecycleError(ValueError):
    """Una transición del ciclo de vida que no se puede hacer."""


def transferir_propiedad(
    *, organization_id: int, actor_user_id: int, nuevo_owner_user_id: int
) -> None:
    """Traspasa la propiedad a otro miembro activo (C2.2).

    Reglas, y cada una responde a un modo de fallo concreto:

    - **Solo el owner traspasa.** Un admin que pudiera hacerlo se autoascendería.
    - **El destino tiene que ser miembro activo.** Invitar y traspasar son cosas
      distintas: hacerlas de una convertiría un error de tipeo en el email en
      una organización cuyo owner no existe.
    - **La personal no se traspasa.** Es el contenedor por defecto de una
      cuenta; regalarla dejaría al usuario sin sitio donde escribir.
    - El owner saliente queda como `admin`, no fuera: quien monta un equipo no
      debería perder el acceso al traspasarlo.
    """
    # Antes de ir a la base, y con un texto que vale para cualquier rol: decía
    # «el owner ya eres tú», falso para un admin que intentara traspasársela a
    # sí mismo, que es justo el autoascenso que la regla de abajo impide.
    if actor_user_id == nuevo_owner_user_id:
        raise OrganizationLifecycleError("No puedes traspasarte la propiedad a ti mismo.")

    membresia = _repo.get_active_membership(organization_id, actor_user_id)
    if membresia is None or str(membresia["role"]) != "owner":
        raise OrganizationPermissionError("Solo el propietario puede traspasar la propiedad.")

    if _repo.es_personal(organization_id):
        raise OrganizationLifecycleError(
            "La organización personal no se puede traspasar: es el contenedor "
            "por defecto de tu cuenta."
        )

    if not _repo.traspasar_propiedad(
        organization_id, de_user_id=actor_user_id, a_user_id=nuevo_owner_user_id
    ):
        # `False` también es «dejaste de ser owner entre la comprobación de
        # arriba y la transacción» (otro traspaso en paralelo): ese caso es un
        # 403, no un destinatario que falta.
        ahora = _repo.get_active_membership(organization_id, actor_user_id)
        if ahora is None or str(ahora["role"]) != "owner":
            raise OrganizationPermissionError("Solo el propietario puede traspasar la propiedad.")
        raise OrganizationMemberNotFoundError(
            "Esa persona no es miembro activo de esta organización. Invítalo primero."
        )
    log.info(
        "organization_ownership_transferred",
        organization_id=organization_id,
        de=actor_user_id,
        a=nuevo_owner_user_id,
    )


_OWNER_NO_SALE = (
    "Eres el propietario: traspasa la propiedad a otro miembro antes de "
    "salir, o borra la organización."
)


def salir_de_organizacion(*, organization_id: int, user_id: int) -> None:
    """Salida voluntaria de un miembro (C2.2).

    El owner **no puede irse sin traspasar**: dejar una organización sin owner la
    deja sin nadie que pueda administrarla, y el estado no tiene salida desde el
    producto. El mensaje lo dice en vez de devolver un 403 mudo.

    Los mensajes de este bloque llegan tal cual a la consola (la pestaña
    Organización de Equipo enseña el ``detail``), así que hablan como ella: de
    tú, en castellano peninsular, y «propietario» en vez de «owner».
    """
    membresia = _repo.get_active_membership(organization_id, user_id)
    if membresia is None:
        raise OrganizationMemberNotFoundError("No eres miembro de esta organización.")

    if str(membresia["role"]) == "owner":
        raise OrganizationLifecycleError(_OWNER_NO_SALE)

    if _repo.es_personal(organization_id):
        raise OrganizationLifecycleError("No puedes salir de tu organización personal.")

    if not _repo.salir(organization_id, user_id):
        # Cambió desde la lectura de arriba: o le acaban de traspasar la
        # propiedad (sigue dentro) o ya estaba fuera (otra pestaña).
        if _repo.get_active_membership(organization_id, user_id) is not None:
            raise OrganizationLifecycleError(_OWNER_NO_SALE)
        raise OrganizationMemberNotFoundError("No eres miembro de esta organización.")
    log.info("organization_member_left", organization_id=organization_id, user_id=user_id)


def resumen_de_borrado(*, organization_id: int, actor_user_id: int) -> dict[str, int]:
    """Qué se llevaría por delante el borrado. Lo enseña la confirmación.

    «Vas a borrar 14 oportunidades y 37 comentarios» es una advertencia;
    «¿seguro?» no es nada.
    """
    try:
        _, rol = resolve_organization(actor_user_id, organization_id)
    except OrganizationAccessError:
        rol = ""
    if rol != "owner":
        raise OrganizationPermissionError("Solo el propietario puede borrar la organización.")
    # Con ámbito: sin él la RLS estricta de la biblioteca la contaría como vacía.
    with tenant_scope(organization_id):
        return _repo.contar_dato_corporativo(organization_id)


def borrar_organizacion(
    *, organization_id: int, actor_user_id: int, confirmacion: str
) -> dict[str, int]:
    """Borra la organización y su dato corporativo (C2.2, ADR-030 §D).

    Exige que el owner escriba :data:`CONFIRMACION_BORRADO`. Una confirmación
    literal y no un botón porque la acción no tiene deshacer y se lleva trabajo
    de otras personas.

    **Qué se borra y qué no** lo fija ADR-030 §D: el dato corporativo
    —oportunidades, comentarios, capacidades, claves de organización— muere con
    ella, porque sin la organización no tiene dueño. También cae lo que cada
    miembro guardó en ella —perfil de scoring, favoritos, reglas, descartes—. Lo
    de sus otras organizaciones no se toca.

    Devuelve el recuento de lo borrado, para el registro de auditoría.
    """
    if confirmacion.strip() != CONFIRMACION_BORRADO:
        raise OrganizationLifecycleError(f"Para borrar hay que escribir «{CONFIRMACION_BORRADO}».")

    conteos = resumen_de_borrado(organization_id=organization_id, actor_user_id=actor_user_id)

    if _repo.es_personal(organization_id):
        raise OrganizationLifecycleError(
            "La organización personal no se borra: si lo que quieres es irte, "
            "borra tu cuenta desde Mi perfil, en Mi cuenta."
        )

    # Los binarios del bucket, ANTES de borrar la fila: el `ON DELETE CASCADE`
    # se lleva los adjuntos y la biblioteca, y sin esas filas ya no habría forma de
    # saber qué objetos quedaron huérfanos en el almacén. Un fallo del bucket no
    # bloquea el borrado —el derecho de supresión no puede depender de que S3
    # responda— pero queda en el log con las claves que hay que repasar.
    try:
        from services.pursuit_attachments import purgar_organizacion

        conteos["adjuntos_purgados"] = purgar_organizacion(organization_id)
    except Exception as exc:  # degradar: la supresión no depende de que S3 responda
        log.error(
            "organization_delete_adjuntos_failed",
            organization_id=organization_id,
            error=str(exc)[:200],
        )
        conteos["adjuntos_purgados"] = -1

    if not _repo.borrar(organization_id):
        raise OrganizationMemberNotFoundError("La organización no existe.")

    log.info("organization_deleted", organization_id=organization_id, **conteos)
    return conteos
