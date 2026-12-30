"""Sub-rutas de cartera de contratos ganados bajo ``/pursuits/cartera``."""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query, Response

from api.identidad import id_vigente
from api.routes.dual_auth import require_any_auth
from services.cartera import (
    CarteraNoEncontradaError,
    CarteraResumen,
    ContratoCartera,
    ContratoEvento,
    FechaFinInvalidaError,
    FechaFinManualIn,
    PrepararRenovacionIn,
    RenovacionInvalidaError,
    RenovacionPreparada,
)
from services.obligaciones_contrato import ObligacionInvalidaError, ObligacionNoEncontradaError
from services.organizations import OrganizationAccessError, OrganizationPermissionError
from services.pursuits import PursuitValidationError
from shared.dto import ObligacionCambio, ObligacionesContrato, ObligacionNueva, RevisionNueva
from shared.identity import Principal

router = APIRouter()


@router.get(
    "/pursuits/cartera",
    summary="Contratos ganados que siguen en ejecución (F4.3)",
    responses={403: {"description": "No perteneces a esa organización"}},
)
async def get_cartera(
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> list[ContratoCartera]:
    """La cartera, con la ventana de relicitación de cada contrato.

    Se declara siempre de dónde sale la fecha de fin (`fecha_fin_origen`): una
    publicada por la fuente y una derivada de la duración no valen lo mismo en
    la pantalla donde se decide cuándo preparar una renovación.
    """
    from api.routes import pursuits as _facade

    try:
        return await _facade.run_db(
            _facade.cartera_de_usuario,
            int(ctx["user_id"]),
            organization_id=organization_id,
        )
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get(
    "/pursuits/cartera/resumen",
    response_model=CarteraResumen,
    summary="Agregados de la cartera: vivos, importe en ejecución y vencimientos a seis meses",
    responses={403: {"description": "No perteneces a esa organización"}},
)
async def get_cartera_resumen(
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> CarteraResumen:
    """Los totales de la cartera, calculados en backend (ADR-014).

    Mismo ámbito y permisos que `GET /pursuits/cartera`: quien puede leer la
    cartera puede leer sus totales. Un contrato cuenta como vivo si no tiene
    fecha de fin o si ésta no ha pasado; `sin_renovacion_preparada` es, de los
    que vencen en seis meses, cuántos no tienen todavía oportunidad de
    renovación.
    """
    from api.routes import pursuits as _facade

    try:
        return await _facade.run_db(
            _facade.resumen_de_usuario,
            int(ctx["user_id"]),
            organization_id=organization_id,
        )
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@router.get(
    "/pursuits/cartera/{cartera_id}/eventos",
    response_model=list[ContratoEvento],
    summary="Eventos del contrato vigente de una entrada de cartera",
    responses={
        403: {"description": "No perteneces a esa organización"},
        404: {"description": "El contrato no está en la cartera de la organización"},
    },
)
async def get_cartera_eventos(
    cartera_id: int,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> list[ContratoEvento]:
    """Qué le pasó al contrato después de ganarlo, del más antiguo al más nuevo.

    Son los eventos de `contrato_eventos` (los mismos de los que la cartera
    cuenta las prórrogas): adjudicación, formalización, modificaciones de
    importe, prórrogas, anulación. `importe_delta_eur` sólo viene en las
    modificaciones de importe.
    """
    from api.routes import pursuits as _facade

    try:
        return await _facade.run_db(
            _facade.eventos_de_contrato,
            int(ctx["user_id"]),
            cartera_id,
            organization_id=organization_id,
        )
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except CarteraNoEncontradaError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


_RESPUESTAS_OBLIGACION: dict[int | str, dict[str, str]] = {
    403: {"description": "No perteneces a esa organización o no puedes escribir"},
    404: {"description": "El contrato o la obligación no están en la cartera de la organización"},
    422: {"description": "El cambio no se puede aplicar a esa obligación"},
}


@router.get(
    "/pursuits/cartera/{cartera_id}/obligaciones",
    summary="Obligaciones de un contrato en cartera, con sus revisiones",
    responses={
        403: {"description": "No perteneces a esa organización"},
        404: {"description": "El contrato no está en la cartera de la organización"},
    },
)
async def get_cartera_obligaciones(
    cartera_id: int,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> ObligacionesContrato:
    """A qué obliga el contrato: lo que propone el pliego, con su cita, y lo que sigue el equipo.

    `propuestas` sale de la ficha del pliego (niveles de servicio, penalidades y
    garantías) y nadie la ha aceptado todavía. Sin ficha, `estado_ficha` lo
    dice: una lista vacía no significa que el contrato no obligue a nada.
    """
    from api.routes import pursuits as _facade

    try:
        return await _facade.run_db(
            _facade.obligaciones_de_contrato,
            int(ctx["user_id"]),
            cartera_id,
            organization_id=organization_id,
        )
    except OrganizationAccessError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except CarteraNoEncontradaError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post(
    "/pursuits/cartera/{cartera_id}/obligaciones",
    summary="Añadir a mano una obligación a un contrato en cartera",
    responses=_RESPUESTAS_OBLIGACION,
)
async def post_cartera_obligacion(
    cartera_id: int,
    body: ObligacionNueva,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> ObligacionesContrato:
    """Añade una obligación que la ficha del pliego no leyó, con origen `manual`."""
    from api.routes import pursuits as _facade

    try:
        return await _facade.run_db(
            _facade.anadir_obligacion,
            int(ctx["user_id"]),
            cartera_id,
            body,
            organization_id=organization_id,
        )
    except (OrganizationAccessError, OrganizationPermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except CarteraNoEncontradaError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ObligacionInvalidaError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.patch(
    "/pursuits/cartera/{cartera_id}/obligaciones/{clave}",
    summary="Aceptar, descartar o fechar la próxima revisión de una obligación",
    responses=_RESPUESTAS_OBLIGACION,
)
async def patch_cartera_obligacion(
    cartera_id: int,
    clave: str,
    body: ObligacionCambio,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> ObligacionesContrato:
    """Cambia el estado de una obligación y, si trae fecha, su próxima revisión.

    La fecha crea o mueve una tarea de la oportunidad, que es la que aparece en
    la agenda. Descartar borra esa tarea; las revisiones ya hechas se conservan.
    """
    from api.routes import pursuits as _facade

    try:
        return await _facade.run_db(
            _facade.cambiar_obligacion,
            int(ctx["user_id"]),
            cartera_id,
            clave,
            body,
            organization_id=organization_id,
        )
    except (OrganizationAccessError, OrganizationPermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (CarteraNoEncontradaError, ObligacionNoEncontradaError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ObligacionInvalidaError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post(
    "/pursuits/cartera/{cartera_id}/obligaciones/{clave}/revisiones",
    summary="Registrar una revisión de una obligación, o corregir otra",
    responses=_RESPUESTAS_OBLIGACION,
)
async def post_cartera_revision(
    cartera_id: int,
    clave: str,
    body: RevisionNueva,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> ObligacionesContrato:
    """Registra si se cumplió, cuándo, con qué nota y qué penalización hubo.

    Las revisiones no se editan: `corrige` escribe otra que ocupa su sitio, y la
    primera queda en el historial de la oportunidad.
    """
    from api.routes import pursuits as _facade

    try:
        return await _facade.run_db(
            _facade.registrar_revision,
            int(ctx["user_id"]),
            cartera_id,
            clave,
            body,
            organization_id=organization_id,
        )
    except (OrganizationAccessError, OrganizationPermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except (CarteraNoEncontradaError, ObligacionNoEncontradaError) as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ObligacionInvalidaError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.patch(
    "/pursuits/cartera/{cartera_id}",
    response_model=ContratoCartera,
    summary="Poner a mano la fecha de fin de un contrato en cartera",
    responses={
        403: {"description": "No perteneces a esa organización o no puedes escribir"},
        404: {"description": "El contrato no está en la cartera de la organización"},
        422: {"description": "La fecha no puede ser el fin de ese contrato"},
    },
)
async def patch_cartera_fecha_fin(
    cartera_id: int,
    body: FechaFinManualIn,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> ContratoCartera:
    """Fija la fecha de fin que la fuente no publicó, con origen `manual`.

    Devuelve el contrato como queda, con su ventana de relicitación ya
    calculada sobre la fecha nueva. La resincronización diaria no pisa una
    fecha puesta por aquí: quien la corrige a mano sabe algo que la fuente no
    dijo.
    """
    from api.routes import pursuits as _facade

    try:
        return await _facade.run_db(
            _facade.fijar_fecha_fin,
            int(ctx["user_id"]),
            cartera_id,
            body.fecha_fin,
            organization_id=organization_id,
        )
    except (OrganizationAccessError, OrganizationPermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except CarteraNoEncontradaError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except FechaFinInvalidaError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post(
    "/pursuits/cartera/{cartera_id}/renovacion",
    response_model=RenovacionPreparada,
    summary="Preparar la renovación de un contrato en cartera (F4.3)",
    responses={
        403: {"description": "No perteneces a esa organización o no puedes escribir"},
        404: {"description": "El contrato no está en la cartera de la organización"},
        422: {"description": "El expediente no sirve como relicitación"},
    },
)
async def post_cartera_renovacion(
    cartera_id: int,
    body: PrepararRenovacionIn,
    response: Response,
    organization_id: int | None = Query(default=None, ge=1),
    ctx: Principal = Depends(require_any_auth),
) -> RenovacionPreparada:
    """Crea la oportunidad de la relicitación, enlazada al contrato.

    Idempotente: si el contrato ya tenía oportunidad de renovación, devuelve
    esa con ``creada=false`` y no crea otra.
    """
    from api.routes import pursuits as _facade

    licitacion_id = await id_vigente(body.licitacion_id, response)
    try:
        # `run_cpu`: crear la oportunidad puntúa el expediente (pandas).
        return await _facade.run_cpu(
            _facade.preparar_renovacion,
            int(ctx["user_id"]),
            cartera_id,
            licitacion_id,
            organization_id=organization_id,
        )
    except (OrganizationAccessError, OrganizationPermissionError) as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except CarteraNoEncontradaError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except (RenovacionInvalidaError, PursuitValidationError) as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
