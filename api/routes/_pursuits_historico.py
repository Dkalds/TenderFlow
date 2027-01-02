"""Importar el histórico de ofertas de la empresa, bajo ``/pursuits/historico`` (CU-59)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query, Request

from api.concurrency import run_db, run_pdf
from api.routes.dual_auth import require_any_auth
from api.tenancy import resolve_organization_ctx
from services.historico_ofertas import importar_historico, leer_historico
from shared.cache import ainvalidate_organization_scoped
from shared.dto import HistoricoIn, HojaHistorico, RevisionHistorico
from shared.identity import Principal

router = APIRouter()


@router.post(
    "/pursuits/historico/lectura",
    responses={
        403: {"description": "No perteneces a esa organización o eres viewer"},
        413: {"description": "El fichero pasa de 5 MB o la hoja, de 2.000 filas"},
        422: {"description": "No es una hoja de cálculo que se pueda leer"},
    },
)
async def post_historico_lectura(
    request: Request,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> HojaHistorico:
    """Lee un .xlsx o un .csv y dice qué columna parece ser cada dato. **No guarda nada.**

    El fichero viaja como cuerpo de la petición. Las filas vuelven tal como están
    escritas: qué significan se decide en `POST /pursuits/historico`. De un Excel con varias
    pestañas se juntan las que tienen las mismas cabeceras, hasta diez; `pestanas_sin_leer`
    nombra las demás.
    """
    await resolve_organization_ctx(ctx, organization_id, write=True)
    return await run_pdf(leer_historico, await request.body())


@router.post(
    "/pursuits/historico",
    responses={403: {"description": "No perteneces a esa organización o eres viewer"}},
)
async def post_historico(
    body: HistoricoIn,
    ctx: Principal = Depends(require_any_auth),
) -> RevisionHistorico:
    """Dice qué pasaría con cada oferta y, con `confirmar`, la importa.

    Cada fila se empareja con un expediente publicado, por su enlace o por su número
    junto con el órgano. Si casan varios vuelven en `candidatos`, y el elegido se manda
    en `licitacion_id`. Lo que no casa con ninguno no se importa.

    Repetirla no duplica ni cambia lo que el equipo ya tenga. No manda avisos, correos
    ni webhooks, y queda en el registro de cambios de la organización.
    """
    revision = await run_db(importar_historico, int(ctx["user_id"]), body)
    if any(fila.situacion == "creada" for fila in revision.filas):
        await ainvalidate_organization_scoped("analytics", "scoring", revision.organization_id)
    return revision
