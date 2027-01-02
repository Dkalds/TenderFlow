"""Sub-rutas de mis avisos: cuándo se entregan, qué habría llegado, las pruebas y este dispositivo.

Por qué canal sale cada tipo sigue en ``/me/notification-preferences`` (``me.py``).
"""

from __future__ import annotations

from datetime import date
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from api.concurrency import run_cpu, run_db, run_io
from api.routes.dual_auth import require_any_auth
from api.techo_analitica import techo_sentencia_analitica
from api.tenancy import require_organization
from db.repositories import notification_settings, push_subscriptions
from db.repositories.notification_settings import TODOS_LOS_DIAS, Entrega
from db.sessions import _hash_token
from observability.logging import get_logger
from services import avisos_push, entrega_avisos
from services.rate_limiting import get_rate_limiter
from services.repaso_avisos import RepasoAvisos, enviar_prueba, repasar
from shared.dates import hoy_peninsular
from shared.identity import Principal

log = get_logger(__name__)
router = APIRouter()

#: Pruebas por persona y hora, de correo y de push: para verlo, no para mandar.
_PRUEBAS_POR_HORA = 5

DiaIso = Annotated[int, Field(ge=1, le=7)]


class EntregaDeAvisos(BaseModel):
    """Cuándo me llegan los avisos."""

    pausa_hasta: date | None = Field(
        default=None, description="Primer día en que vuelven; `null` si no están en pausa"
    )
    relevo_user_id: int | None = Field(
        default=None, description="Quién del equipo recibe mis plazos mientras dura la pausa"
    )
    resumen_dias: list[DiaIso] = Field(
        default_factory=lambda: list(TODOS_LOS_DIAS),
        max_length=7,
        description="Días ISO del resumen por correo (lunes = 1). Vacío: ninguno",
    )
    resumen_hora: int | None = Field(
        default=None,
        ge=0,
        le=23,
        description="Hora peninsular del resumen; `null` si no se ha elegido: sale por la mañana",
    )


class EntregaDeAvisosUpdate(EntregaDeAvisos):
    """Los ajustes de entrega completos: lo que no viaja vuelve a su defecto."""

    resumen_hora: int = Field(default=8, ge=0, le=23, description="Hora peninsular del resumen")


class DispositivoPush(BaseModel):
    """Lo que da ``PushManager.subscribe`` en el navegador."""

    endpoint: str = Field(max_length=2048, description="Dirección de su servicio push")
    p256dh: str = Field(max_length=100, description="Clave pública del navegador, en base64url")
    auth: str = Field(max_length=50, description="Secreto del navegador, en base64url")


class PruebaDeResumen(BaseModel):
    """Si el correo de prueba salió."""

    enviado: bool = Field(description="`false` si el servidor de correo no lo aceptó")


class PruebaDePush(BaseModel):
    """Si el aviso de prueba salió."""

    enviado: bool = Field(description="`false` si el servicio push del navegador no lo aceptó")


def leer_entrega(user_id: int) -> EntregaDeAvisos:
    """Los ajustes de la persona, sin una pausa ya terminada ni un relevo que se fue del equipo."""
    entrega = notification_settings.leer(user_id)
    if entrega is None:
        return EntregaDeAvisos()
    en_pausa = entrega.en_pausa(hoy_peninsular())
    relevo = entrega.relevo_user_id if en_pausa else None
    if relevo is not None and not entrega_avisos.relevo_valido(relevo, user_id):
        relevo = None
    return EntregaDeAvisos(
        pausa_hasta=entrega.pausa_hasta if en_pausa else None,
        relevo_user_id=relevo,
        resumen_dias=list(entrega.resumen_dias),
        resumen_hora=entrega.resumen_hora,
    )


@router.put(
    "/me/notification-preferences/entrega",
    summary="Fijar la pausa, el relevo y el día y la hora del resumen",
)
async def put_entrega_de_avisos(
    body: EntregaDeAvisosUpdate,
    ctx: Principal = Depends(require_any_auth),
) -> EntregaDeAvisos:
    """Guarda cuándo se entregan los avisos y devuelve cómo quedan.

    En pausa no sale ningún correo y lo pendiente espera en un solo resumen. Los
    plazos no se pausan: le llegan a quien releva, o a la persona si no hay nadie.
    """
    user_id = int(ctx["user_id"])

    def _guardar() -> EntregaDeAvisos:
        entrega_avisos.guardar(
            Entrega(
                user_id=user_id,
                pausa_hasta=body.pausa_hasta,
                relevo_user_id=body.relevo_user_id if body.pausa_hasta else None,
                resumen_dias=tuple(sorted(set(body.resumen_dias))),
                resumen_hora=body.resumen_hora,
            )
        )
        return leer_entrega(user_id)

    try:
        guardada = await run_db(_guardar)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    log.info("entrega_de_avisos_updated", user_id=user_id, en_pausa=body.pausa_hasta is not None)
    return guardada


@router.get(
    "/me/notification-preferences/repaso",
    summary="Qué me habría llegado en dos semanas y qué plazos vienen",
    dependencies=[Depends(techo_sentencia_analitica)],
)
async def get_repaso_de_avisos(
    ctx: Principal = Depends(require_organization()),
) -> RepasoAvisos:
    """Lo nuevo que era para mí en catorce días, por dónde salía, y los plazos por venir."""
    user_id, organization_id = int(ctx["user_id"]), int(ctx["organization_id"])
    return await run_cpu(lambda: repasar(user_id, organization_id))


@router.post(
    "/me/notification-preferences/prueba",
    summary="Enviarme un resumen de prueba",
    dependencies=[Depends(techo_sentencia_analitica)],
    responses={
        409: {"description": "En dos semanas no le habría llegado ningún aviso"},
        429: {"description": "Demasiadas pruebas en la última hora"},
    },
)
async def post_resumen_de_prueba(
    ctx: Principal = Depends(require_organization()),
) -> PruebaDeResumen:
    """Manda al correo de la cuenta un resumen con lo último que era para ella."""
    user_id, organization_id = int(ctx["user_id"]), int(ctx["organization_id"])
    permitido = await run_db(
        lambda: get_rate_limiter().check(
            f"resumen_prueba:{user_id}", max_calls=_PRUEBAS_POR_HORA, window_seconds=3600
        )
    )
    if not permitido:
        raise HTTPException(status_code=429, detail="Ya te has enviado varios. Prueba en una hora.")
    repaso = await run_cpu(lambda: repasar(user_id, organization_id))
    enviado = await run_io(enviar_prueba, user_id, organization_id, repaso.avisos)
    if enviado is None:
        raise HTTPException(
            status_code=409,
            detail="Con tus ajustes no te habría llegado nada en dos semanas: no hay qué enviarte.",
        )
    return PruebaDeResumen(enviado=enviado)


def _sesion(ctx: Principal) -> tuple[int, str]:
    """La persona y el hash de su sesión: un dispositivo es una sesión."""
    return int(ctx["user_id"]), _hash_token(str(ctx["session_token"]))


@router.put(
    "/me/notification-preferences/push",
    summary="Recibir los avisos en este dispositivo",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        404: {"description": "Esta instalación no tiene avisos push"},
        422: {"description": "El servicio push del navegador no es de los admitidos"},
    },
)
async def put_dispositivo_push(
    body: DispositivoPush, ctx: Principal = Depends(require_any_auth)
) -> None:
    """Da de alta el navegador de esta sesión. Idempotente; cerrar la sesión lo da de baja."""
    user_id, sesion = _sesion(ctx)

    def _work() -> bool:
        if avisos_push.clave_publica() is None:
            return False
        avisos_push.activar(user_id, sesion, **body.model_dump())
        return True

    try:
        disponibles = await run_io(_work)
    except ValueError as exc:
        raise HTTPException(
            status_code=422, detail="No podemos mandar avisos a este navegador."
        ) from exc
    if not disponibles:
        raise HTTPException(status_code=404, detail="Los avisos push no están disponibles.")


@router.delete(
    "/me/notification-preferences/push",
    summary="Dejar de recibir los avisos en este dispositivo",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_dispositivo_push(ctx: Principal = Depends(require_any_auth)) -> None:
    """Da de baja el navegador de esta sesión; los demás siguen igual."""
    user_id, sesion = _sesion(ctx)
    await run_db(push_subscriptions.borrar_de_sesion, user_id, sesion)


@router.post(
    "/me/notification-preferences/push/prueba",
    summary="Enviarme un aviso de prueba a este dispositivo",
    responses={
        409: {"description": "Este dispositivo no tiene los avisos activados, o han caducado"},
        429: {"description": "Demasiadas pruebas en la última hora"},
    },
)
async def post_push_de_prueba(ctx: Principal = Depends(require_any_auth)) -> PruebaDePush:
    """Manda un aviso a este dispositivo, sin nada de la cuenta ni del mercado."""
    user_id, sesion = _sesion(ctx)
    permitido = await run_db(
        lambda: get_rate_limiter().check(
            f"push_prueba:{user_id}", max_calls=_PRUEBAS_POR_HORA, window_seconds=3600
        )
    )
    if not permitido:
        raise HTTPException(status_code=429, detail="Ya te has enviado varios. Prueba en una hora.")
    estado = await run_io(avisos_push.probar, user_id, sesion)
    if estado is None or estado in avisos_push.CADUCADO:
        raise HTTPException(
            status_code=409,
            detail="Los avisos de este dispositivo han caducado. Desactívalos y vuelve a activarlos.",
        )
    return PruebaDePush(enviado=200 <= estado < 300)
