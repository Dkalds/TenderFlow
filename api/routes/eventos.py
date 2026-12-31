"""Rutas de eventos de contrato (Fase 4).

- ``GET /licitaciones/{id}/eventos`` — línea de tiempo completa de un
  contrato: publicación, adjudicaciones (con empresa canónica),
  formalizaciones, modificaciones de importe, prórrogas y anulaciones.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel

from api.concurrency import run_db
from api.identidad import resolver_licitacion_id
from api.routes.dual_auth import require_any_auth
from db.contrato_eventos import timeline
from db.repositories.licitaciones import LicitacionRepository
from shared.identity import Principal

router = APIRouter(tags=["eventos"])

_repo_licitaciones = LicitacionRepository()


class TimelineEvento(BaseModel):
    """Hito de la línea de tiempo (evento materializado o implícito)."""

    fecha: str | None
    tipo: str
    campo: str | None
    valor_antes: str | None
    valor_despues: str | None
    importe_delta: float | None
    detalle: str | None
    #: Solo en un cambio de `duracion_valor`: la unidad (UN/ECE) en que estaba cada valor.
    unidad_antes: str | None
    unidad_despues: str | None


class TimelineResult(BaseModel):
    licitacion_id: str
    items: list[TimelineEvento]


@router.get(
    "/licitaciones/{licitacion_id:path}/eventos",
    summary="Línea de tiempo de un contrato",
    responses={404: {"description": "Licitación no encontrada"}},
)
async def get_timeline(
    _ctx: Principal = Depends(require_any_auth),
    licitacion_id: str = Depends(resolver_licitacion_id),
) -> TimelineResult:
    """Hitos del ciclo de vida: publicación → adjudicación → formalización →
    modificaciones/prórrogas → anulación, ordenados cronológicamente."""
    if not await run_db(_repo_licitaciones.exists, licitacion_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Licitación no encontrada."
        )
    items = await run_db(timeline, licitacion_id)
    # Esta ruta se queda con `licitacion_id` en la URL y en el cuerpo, aunque
    # el resto de `/licitaciones/...` direccione por `id_externo`.
    #
    # El intento de unificarla renombrando el parámetro de ruta se revirtió: el
    # nombre de un parámetro de ruta **es** contrato. No cambia la URL que se
    # llama, pero sí el OpenAPI, y en un cliente generado de él el argumento pasa
    # a llamarse distinto y rompe a quien llame por keyword.
    # `check_api_breaking.py` lo ve como «la ruta desaparece», y tiene razón.
    #
    # Unificarla exige el ciclo de docs/api-design.md §«Qué exige retirar una
    # ruta»: sucesora sirviendo primero, `deprecate_route()` con `sunset` ≥ hoy
    # + 90 días, RFC de retirada enlazada, y la etiqueta `api-breaking` en la
    # PR que finalmente borre la vieja. Nada de eso cabe en una PR que sólo
    # quería nombres consistentes.
    return TimelineResult(
        licitacion_id=licitacion_id, items=[TimelineEvento(**item) for item in items]
    )
