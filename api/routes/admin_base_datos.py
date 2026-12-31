"""Admin — cuánto ocupa la base de datos y qué tablas la hacen crecer."""

from __future__ import annotations

from datetime import UTC, date, datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict

from api.concurrency import run_db
from api.routes.dual_auth import require_admin
from services import tamano_base as servicio
from shared.identity import Principal

router = APIRouter(prefix="/admin/base-datos", tags=["admin"])


class TablaBaseDatos(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    nombre: str
    #: Con sus índices.
    bytes: int
    #: Estimación de Postgres; ``None`` si nunca ha analizado la tabla.
    filas: int | None
    #: Bytes ganados (o perdidos) desde la foto; ``None`` = no hay con qué comparar.
    crece_7d: int | None
    crece_30d: int | None


class BaseDatos(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    total: int
    #: Fecha de la foto contra la que se mide cada crecimiento.
    foto_7d: date | None
    foto_30d: date | None
    crece_7d: int | None
    crece_30d: int | None
    #: Las mayores, de más a menos.
    tablas: list[TablaBaseDatos]


@router.get(
    "",
    response_model=BaseDatos,
    summary="Tamaño de la base, sus tablas mayores y cuánto han crecido",
)
async def leer_base_datos(_admin: Principal = Depends(require_admin)) -> BaseDatos:
    hoy = datetime.now(UTC).date()
    return BaseDatos.model_validate(await run_db(servicio.tamano_base, hoy))
