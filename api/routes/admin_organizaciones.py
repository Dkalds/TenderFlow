"""Admin — quién usa el producto, quién se ha parado y cómo va el piloto.

Solo lectura y solo administradores de la plataforma: cruza todas las
organizaciones. Lleva recuentos, fechas y estados, nunca el contenido de una
oportunidad ni el texto de un descarte.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends

from api.concurrency import run_db
from api.routes.dual_auth import require_admin
from services.panel_clientes import PanelClientes, get_panel_clientes
from shared.identity import Principal

router = APIRouter(prefix="/admin/organizaciones", tags=["admin"])


@router.get(
    "",
    response_model=PanelClientes,
    summary="Organizaciones: en qué paso están, sus señales y el piloto",
    responses={403: {"description": "Requiere permisos de administrador"}},
)
async def panel_de_organizaciones(_admin: Principal = Depends(require_admin)) -> PanelClientes:
    return await run_db(get_panel_clientes)
