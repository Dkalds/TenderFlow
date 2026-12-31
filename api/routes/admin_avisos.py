"""Admin — qué falla ahora y qué se avisó por correo esta semana.

El healthcheck corre en GitHub Actions y hasta aquí solo hablaba por correo: para saber
si algo seguía roto había que tener el correo delante. Solo administradores de la
plataforma, y nunca el cuerpo de un aviso.
"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from pydantic import BaseModel, ConfigDict

from api.concurrency import run_db
from api.routes.dual_auth import require_admin
from services import avisos_operador as servicio
from shared.identity import Principal

router = APIRouter(prefix="/admin/avisos", tags=["admin"])


class _DesdeServicio(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class AvisoVivo(_DesdeServicio):
    codigo: str
    titulo: str
    #: ``None`` si el código aún no tiene explicación: el título es el propio código.
    que_hacer: str | None
    gravedad: servicio.Gravedad
    #: Ruta interna de la consola donde se ve o se arregla.
    enlace: str | None
    #: El primer chequeo guardado que lo vio: el fallo pudo empezar antes.
    desde: datetime


class ChequeoGuardado(_DesdeServicio):
    comprobado_at: datetime
    estado: servicio.Estado
    #: El chequeo debería haberse repetido ya: lo que dice puede no ser lo de ahora.
    viejo: bool
    #: Parte de las comprobaciones no pudo hacerse.
    parcial: bool
    #: Los más graves primero y, a igual gravedad, los más antiguos.
    avisos: list[AvisoVivo]


class AvisoEnviado(_DesdeServicio):
    """Los avisos con el mismo título, cambien o no sus cifras."""

    titulo: str
    nivel: str
    primera: datetime
    ultima: datetime
    #: Veces que saltó, también las que no mandaron otro correo por ser repetidas.
    veces: int
    correo: servicio.Correo


class AvisosOperador(BaseModel):
    #: ``None`` = el chequeo aún no ha corrido, que no es «todo bien».
    chequeo: ChequeoGuardado | None
    enviados: list[AvisoEnviado]
    ventana_dias: int


@router.get(
    "",
    response_model=AvisosOperador,
    summary="Avisos vivos del último chequeo y lo avisado por correo en siete días",
)
async def leer_avisos(_admin: Principal = Depends(require_admin)) -> AvisosOperador:
    ahora = datetime.now(UTC)

    def _leer() -> AvisosOperador:
        chequeo = servicio.ultimo_chequeo(ahora)
        return AvisosOperador(
            chequeo=ChequeoGuardado.model_validate(chequeo) if chequeo else None,
            enviados=[AvisoEnviado.model_validate(a) for a in servicio.avisos_enviados(ahora)],
            ventana_dias=servicio.VENTANA_ENVIADOS_DIAS,
        )

    return await run_db(_leer)
