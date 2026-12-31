"""Admin — cuántas licitaciones nuevas entró cada fuente cada día.

La frescura por fuente (``/analytics/source-freshness``) dice si la pasada
terminó bien; aquí se ve si trajo lo de siempre. Solo administradores de la
plataforma: la ingesta es común a todas las organizaciones.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from api.concurrency import run_db
from api.routes.dual_auth import require_admin
from api.techo_analitica import techo_sentencia_analitica
from services.altas import AltasResumen, altas_por_fuente
from shared.identity import Principal

router = APIRouter(prefix="/admin/altas", tags=["admin"])


@router.get(
    "",
    response_model=AltasResumen,
    summary="Altas por fuente y día frente a lo normal de cada día de la semana",
    dependencies=[Depends(techo_sentencia_analitica)],
)
async def resumen_altas(_admin: Principal = Depends(require_admin)) -> AltasResumen:
    return await run_db(altas_por_fuente)
