"""Admin endpoints — cola de solicitudes de acceso llegadas desde la landing.

Requiere autenticación dual (sesión o API key) + is_admin, como el resto de
``/admin``; dar acceso, además, una sesión reciente. Aquí llega lo que no concedió sola la regla del correo corporativo
(``services/concesion_automatica.py``), y desde aquí se revoca también lo que sí
concedió. El recorrido entero se hace desde aquí (RFC 242): ver la cola,
**conceder** el acceso —``conceder`` en el PATCH escribe una concesión en
``access_grants``, por email o por dominio—, avisar a la persona, revocar una
concesión y descartar. También sin solicitud (``POST /grants``), que es como se
da acceso a quien llega por conversación o a quien invitó una organización y la
regla no se lo dio (``GET /invitados``).
``OAUTH_ALLOWED_EMAILS``/``OAUTH_ALLOWED_DOMAINS`` siguen
siendo el arranque estático: no se editan para un alta normal y no se pueden
revocar desde aquí.

**El aviso a la persona** no es un efecto del cambio de estado a secas. Al
conceder, el correo sale después de persistir la concesión. Con ``notificar``
y sin ``conceder`` solo sale si esa dirección ya entra —lista estática o
concesión previa, con la misma comprobación que decide el login—: prometerle a
alguien un acceso que le daría ``email_not_allowed`` es peor que no escribirle.

La auditoría de conceder y revocar (``access_grant.granted``,
``access_grant.revoked`` y el ``solicitud_acceso.estado`` que acompaña a una
concesión) va en la misma transacción que la escritura (ADR-039, en
``db/access_grants.py``): si no se puede auditar, no se concede. Un cambio de
estado sin concesión y el reenvío de un aviso se auditan con ``log_event``,
best-effort: no cambian quién entra.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, Final, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from api.concurrency import run_db, run_io
from api.routes.auth.comun import _oauth_access_allowed
from api.routes.dual_auth import id_del_actor, require_admin, require_recent_session
from db.access_grants import (
    AccessGrantKind,
    ConcesionInvalida,
    DecisionPrevia,
    MotivoSinConceder,
    get_access_grant,
    grant_access,
    grant_access_request,
    list_access_grants,
    revoke_access,
)
from db.audit import log_event
from db.solicitudes_acceso import (
    ESTADOS,
    actualizar_estado,
    listar_solicitudes,
    obtener_solicitud,
)
from observability.logging import get_logger
from services.access_grants import invitados_sin_entrar
from services.rate_limiting import get_rate_limiter
from services.solicitudes_acceso import notificar_acceso_concedido
from shared.audit_events import (
    ACCESS_GRANT_NOTIFIED,
    SOLICITUD_ACCESO_ESTADO,
)
from shared.identity import Principal

log = get_logger(__name__)

router = APIRouter(prefix="/admin/solicitudes-acceso", tags=["admin"])

#: Intentos de reenvío por concesión y hora, para no llenarle el buzón a nadie.
#: Cuentan también los que no salieron.
_MAX_REENVIOS_POR_HORA = 3

#: Por qué no se da un acceso que se pide sin solicitud. La consola lo enseña tal cual.
_SIN_CONCEDER: Final[dict[MotivoSinConceder, str]] = {
    "ya_activa": "Ya tiene acceso.",
    "cuenta_desactivada": "Su cuenta está desactivada: reactívala antes en «Usuarios».",
    "acceso_retirado": (
        "Ya tuvo acceso y se le retiró. Si quieres devolvérselo, usa «Volver a conceder», "
        "en «Accesos revocados»."
    ),
}


class SolicitudAccesoOut(BaseModel):
    """Una solicitud de la cola, tal como la ve el panel."""

    id: int
    email: str
    empresa: str | None = None
    mensaje: str | None = None
    origen: str | None = None
    estado: str
    created_at: datetime | None = None


class EstadoBody(BaseModel):
    estado: str
    conceder: Literal["email", "domain"] | None = None
    #: Escribir a quien pidió el acceso diciéndole que ya puede entrar.
    #:
    #: ``conceder`` ya lo implica: una concesión avisa siempre. Este campo es
    #: para avisar **sin** conceder, y por sí solo no habilita a nadie: el
    #: correo sale solo si la dirección ya pasa la allowlist (estática o
    #: dinámica). Si no la pasa no se envía y la respuesta lleva
    #: ``notificado: false``, porque mandaría a la persona contra un
    #: ``email_not_allowed``. Se ignora si el estado no es ``atendida``.
    notificar: bool = False


class CambioEstadoOut(BaseModel):
    """Resultado del cambio de estado, de una concesión sin solicitud o de un reenvío.

    Conserva ``status`` para no romper a quien ya lo lea, y añade si el correo
    salió. Sin ese campo, un SMTP mal configurado dejaría al operador creyendo
    que ha avisado a alguien a quien nadie escribió — el mismo fallo silencioso
    que este endpoint viene a cerrar, una capa más arriba.

    ``notificado`` es ``None`` cuando no se pidió aviso: distinto de ``False``,
    que significa "se pidió y no salió".
    """

    status: str = "ok"
    notificado: bool | None = None
    grant_id: int | None = None


class AccessGrantOut(BaseModel):
    id: int
    kind: AccessGrantKind
    value: str
    active: bool
    granted_by: int | None = None
    #: Nombre (o correo) de quien concedió. Solo lo rellena el listado: las
    #: respuestas de revocar no lo resuelven.
    granted_by_name: str | None = None
    #: ``auto:<regla>`` si la concedió una regla y no una persona.
    granted_by_rule: str | None = None
    created_at: datetime
    updated_at: datetime
    revoked_at: datetime | None = None


class ConcesionBody(BaseModel):
    """Acceso para un correo o un dominio que no ha pasado por el formulario."""

    kind: AccessGrantKind
    value: str = Field(max_length=254)
    #: Devolver un acceso que se retiró. Sin esto responde 409 y lo dice.
    volver_a_conceder: bool = False


class InvitadoSinEntrarOut(BaseModel):
    """Alguien invitado a un equipo que no puede entrar con su enlace.

    Nunca lleva el token de la invitación ni su hash.
    """

    id: int
    email: str
    organization_id: int
    organization_name: str
    #: Nombre (o correo) de quien invitó; ``None`` si su cuenta ya no existe.
    invited_by_name: str | None = None
    created_at: datetime
    expires_at: datetime
    caducada: bool
    #: ``False``: el alta y el login la rechazarían hoy. Con ``True`` solo sale
    #: si la invitación caducó, y lo que falta es que la organización la reenvíe.
    tiene_acceso: bool
    #: Lo que hay que saber antes de darle acceso: ya se le retiró, o su cuenta está
    #: desactivada y hasta reactivarla no serviría.
    decision_previa: DecisionPrevia | None = None


async def _admin_que_da_acceso(admin: Principal = Depends(require_admin)) -> Principal:
    """Dar acceso pide haber entrado hace poco: no basta una sesión olvidada ni una clave."""
    return await require_recent_session()(admin)


async def _admin_del_cambio(
    body: EstadoBody, admin: Principal = Depends(require_admin)
) -> Principal:
    return await _admin_que_da_acceso(admin) if body.conceder is not None else admin


@router.get("", response_model=list[SolicitudAccesoOut])
async def listar(
    estado: str | None = Query(None, description="Filtra por estado de la cola"),
    limit: int = Query(100, ge=1, le=500),
    _admin: Principal = Depends(require_admin),
) -> list[SolicitudAccesoOut]:
    if estado is not None and estado not in ESTADOS:
        raise HTTPException(status_code=422, detail=f"estado no válido: {estado}")
    filas = await run_db(listar_solicitudes, estado=estado, limit=limit)
    return [SolicitudAccesoOut(**fila) for fila in filas]


@router.patch("/{solicitud_id}", response_model=CambioEstadoOut)
async def cambiar_estado(
    solicitud_id: int,
    body: EstadoBody,
    admin: Principal = Depends(_admin_del_cambio),
) -> CambioEstadoOut:
    if body.estado not in ESTADOS:
        raise HTTPException(status_code=422, detail=f"estado no válido: {body.estado}")

    if body.conceder is not None and body.estado != "atendida":
        raise HTTPException(status_code=422, detail="Solo se concede una solicitud atendida")
    avisar = (body.notificar or body.conceder is not None) and body.estado == "atendida"

    def _trabajo() -> tuple[bool, dict[str, Any] | None, int | None]:
        # El cambio de estado y su registro de auditoría son dos escrituras
        # síncronas: van juntas en un único salto al threadpool. Dejar el
        # `log_event` fuera bloqueaba el event loop —y con él, todos los demás
        # endpoints del proceso— mientras escribía.
        #
        # La lectura previa sólo ocurre si hay que avisar: hace falta la
        # dirección, y también el estado anterior para no reenviar el correo a
        # quien ya estaba atendido (pulsar dos veces no puede escribir dos veces
        # a la misma persona).
        grant_id: int | None = None
        previa: dict[str, Any] | None
        if body.conceder is not None:
            granted = grant_access_request(
                solicitud_id,
                body.conceder,
                granted_by=id_del_actor(admin),
            )
            if granted is None:
                return False, None, None
            previa = {
                "email": granted["email"],
                "empresa": granted["empresa"],
                "estado": granted["previous_state"],
            }
            actualizada = True
            grant_id = granted["grant"]["id"]
        else:
            previa = obtener_solicitud(solicitud_id) if avisar else None
            actualizada = actualizar_estado(solicitud_id, body.estado)
        if actualizada and body.conceder is None:
            # Con concesión, `grant_access_request` ya lo auditó en su transacción.
            log_event(
                event_type=SOLICITUD_ACCESO_ESTADO,
                actor=str(admin.get("user_id", "")),
                user_id=id_del_actor(admin),
                resource=f"solicitud_acceso:{solicitud_id}",
                detail=body.estado,
            )
        return actualizada, previa, grant_id

    try:
        actualizada, previa, grant_id = await run_db(_trabajo)
    except ConcesionInvalida as exc:
        # Solo la lanza `grant_access_request`, y antes de escribir: la
        # transacción se deshace, así que no hay concesión ni cambio de estado
        # que auditar. Su mensaje está escrito para el administrador («concede
        # el email»); sin esta traducción caía en el manejador global de
        # `ValueError`, que responde un 400 sin motivo.
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if not actualizada:
        raise HTTPException(status_code=404, detail="solicitud no encontrada")

    if not avisar:
        return CambioEstadoOut(status="ok", grant_id=grant_id)

    if previa is None or previa.get("estado") == "atendida":
        # Ya estaba atendida (o desapareció entre la lectura y la escritura): el
        # estado queda bien, pero no se reenvía nada.
        return CambioEstadoOut(status="ok", notificado=False, grant_id=grant_id)

    email = str(previa.get("email") or "")
    if body.conceder is None and not await _oauth_access_allowed(email):
        # `notificar` sin `conceder` no habilita a nadie. Se pregunta con la
        # misma función que decide el login, no con una copia: si el callback
        # rechazaría esta dirección, el correo «ya tienes acceso» sería
        # mentira. El estado ya quedó cambiado; lo que no sale es el aviso, y
        # la respuesta lo dice (`notificado: false`). Al conceder no hace falta
        # preguntar: la concesión se acaba de escribir en esta misma petición.
        log.info("solicitud_acceso_aviso_sin_acceso", solicitud_id=solicitud_id)
        return CambioEstadoOut(status="ok", notificado=False, grant_id=grant_id)

    # El correo va fuera del `run_db`: es I/O de red con su propio timeout, y
    # meterlo en el salto de base de datos retendría una conexión del pool
    # mientras habla un SMTP.
    empresa_valor = previa.get("empresa")
    empresa = str(empresa_valor) if empresa_valor else None
    notificado = await run_io(notificar_acceso_concedido, email=email, empresa=empresa)
    return CambioEstadoOut(status="ok", notificado=notificado, grant_id=grant_id)


@router.get("/grants", response_model=list[AccessGrantOut])
async def listar_grants(
    include_inactive: bool = Query(False),
    _admin: Principal = Depends(require_admin),
) -> list[AccessGrantOut]:
    rows = await run_db(list_access_grants, include_inactive=include_inactive)
    return [AccessGrantOut.model_validate(row) for row in rows]


@router.post("/grants", response_model=CambioEstadoOut, status_code=201)
async def conceder_sin_solicitud(
    body: ConcesionBody,
    admin: Principal = Depends(_admin_que_da_acceso),
) -> CambioEstadoOut:
    """Da acceso a un correo o a un dominio sin que haya una solicitud.

    A un correo se le escribe y la respuesta dice si salió; a un dominio no hay
    a quién escribir (``notificado: null``). 409 si ese acceso ya estaba activo, si
    se retiró y no se pide ``volver_a_conceder``, o si la cuenta está desactivada.
    """
    try:
        concedida = await run_db(
            grant_access,
            body.kind,
            body.value,
            granted_by=id_del_actor(admin),
            volver_a_conceder=body.volver_a_conceder,
        )
    except ConcesionInvalida as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    if isinstance(concedida, str):
        detalle = _SIN_CONCEDER[concedida]
        if concedida == "ya_activa" and body.kind == "email":
            detalle += " Si no le llegó el correo, usa «Reenviar aviso»."
        raise HTTPException(status_code=409, detail=detalle)
    grant = concedida["grant"]
    notificado = (
        await run_io(notificar_acceso_concedido, email=grant["value"], empresa=concedida["empresa"])
        if grant["kind"] == "email"
        else None
    )
    return CambioEstadoOut(notificado=notificado, grant_id=grant["id"])


@router.post("/grants/{grant_id}/aviso", response_model=CambioEstadoOut)
async def reenviar_aviso(
    grant_id: int,
    admin: Principal = Depends(require_admin),
) -> CambioEstadoOut:
    """Vuelve a escribir a una persona con acceso que ya puede entrar."""
    grant = await run_db(get_access_grant, grant_id)
    if grant is None:
        raise HTTPException(status_code=404, detail="concesión no encontrada")
    if grant["kind"] != "email" or not grant["active"]:
        raise HTTPException(
            status_code=409, detail="Solo se reenvía el aviso de un acceso activo por correo."
        )
    permitido = await run_db(
        lambda: get_rate_limiter().check(
            f"reenvio_acceso:{grant_id}", max_calls=_MAX_REENVIOS_POR_HORA, window_seconds=3600
        )
    )
    if not permitido:
        raise HTTPException(
            status_code=429,
            detail=f"Ya se ha intentado {_MAX_REENVIOS_POR_HORA} veces en la última hora. "
            "Espera antes de repetirlo.",
        )
    notificado = await run_io(notificar_acceso_concedido, email=grant["value"])
    await run_db(
        log_event,
        event_type=ACCESS_GRANT_NOTIFIED,
        user_id=id_del_actor(admin),
        outcome="success" if notificado else "failure",
        resource=f"access_grant:{grant_id}",
    )
    return CambioEstadoOut(notificado=notificado, grant_id=grant_id)


@router.get("/invitados", response_model=list[InvitadoSinEntrarOut])
async def listar_invitados(
    _admin: Principal = Depends(require_admin),
) -> list[InvitadoSinEntrarOut]:
    """Invitados de todas las organizaciones a los que su enlace no les sirve.

    Las invitaciones vivas cuya dirección no tiene acceso y las que caducaron sin
    aceptarse en los últimos 30 días.
    """
    invitados = await run_db(invitados_sin_entrar)
    return [InvitadoSinEntrarOut.model_validate(invitado) for invitado in invitados]


@router.delete("/grants/{grant_id}", response_model=AccessGrantOut)
async def revocar_grant(
    grant_id: int,
    admin: Principal = Depends(require_admin),
) -> AccessGrantOut:
    # Revocar y auditarlo van en una transacción (ADR-039).
    grant = await run_db(revoke_access, grant_id, revoked_by=id_del_actor(admin))
    if grant is None:
        raise HTTPException(status_code=404, detail="concesión no encontrada o ya revocada")
    return AccessGrantOut.model_validate(grant)
