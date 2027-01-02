"""Rutas de predicciones ML (Fase 6, RFC 20260611-2).

- ``GET /licitaciones/{id}/prediccion-baja`` — intervalo p10-p90 de la baja
  estimada, materializado por el batch nocturno; ``p50`` solo vale como cifra
  si ``p50_fiable``. Toda predicción expone
  ``model_version`` y ``computed_at`` (trazabilidad anti-"número mágico");
  ``model_version`` NULL = baseline histórico, no modelo. Si la licitación
  ya está adjudicada, además incluye ``baja_real``/``importe_adjudicado``
  para comparar la estimación (si la hubo) contra el resultado real.

Las dos operaciones sobre una licitación —``prediccion-baja`` y
``escenarios-precio``— aceptan ``lote_id`` (S3.1), porque un expediente
dividido en lotes no se puja entero: se puja un lote, con su presupuesto.
``lote_id`` ausente = expediente completo, con exactamente el mismo cálculo y
los mismos valores de siempre (``prediccion-baja`` ni siquiera cambia el
payload, porque serializa con ``exclude_unset``; ``escenarios-precio`` le suma
los dos campos nuevos a ``null``, que es el precio de mantener el esquema
OpenAPI intacto — ver el comentario de ``PriceScenariosResult.lote_id``).
``lote_id`` de otro expediente = 404. No confundir con el ``incluir_lote`` de
``/predicciones/calibracion``, que es otra cosa: un bloque de diagnóstico
agregado, no un cambio de unidad.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field, field_validator

from api.cache_http import cache_response
from api.concurrency import run_db
from api.identidad import resolver_licitacion_id
from api.routes.dual_auth import require_any_auth
from services.ml.calibration import CalibracionBajaDTO, calibracion_baja_dto
from services.ml.pricing_scenarios import PriceScenariosResult, get_price_scenarios
from services.ml.scoring import LoteDesconocidoError, prediccion_baja
from shared.identity import Principal

router = APIRouter(tags=["predicciones"])

# 15 min: la calibración depende de predicciones_baja + adjudicaciones, que
# solo cambian con el batch nocturno de scoring — no hace falta recomputar
# la agregación en cada request de la página calidad-datos.
_CALIBRACION_CACHE_TTL_S = 900


class PrediccionBajaLote(BaseModel):
    """Predicción **propia** de un lote, materializada por el batch por lote (v140).

    Solo existe para lotes con fila en ``predicciones_baja``: el desglose no se
    rellena con la cifra del expediente (ver
    ``PrediccionesRepository.predicciones_por_lote``).
    """

    lote_id: int
    lote_numero: str
    p10: float
    p50: float
    p90: float
    #: NULL = baseline histórico por lote, no modelo.
    model_version: int | None = None
    computed_at: str | None = None
    serving: str
    #: P(adjudicar sin baja) del lote, ADITIVO (v173). Ver ``PrediccionBajaResult``.
    prob_sin_baja: float | None = None
    #: ADITIVO. Ver ``PrediccionBajaResult``.
    p50_fiable: bool = False


class PrediccionBajaResult(BaseModel):
    """Predicción materializada y/o baja real de una licitación.

    Los bloques son condicionales por diseño (defaults legítimos): una
    licitación abierta solo trae la estimación p10/p50/p90; una adjudicada
    sin estimación previa solo trae la baja real; scoreada y adjudicada trae
    ambos para comparar.
    """

    licitacion_id: str
    p10: float | None = None
    p50: float | None = None
    p90: float | None = None
    #: La columna es ``INTEGER`` pero el contrato publicado dice ``string``, y
    #: Pydantic v2 no convierte ``int`` → ``str``: en cuanto el batch sirviera un
    #: modelo activo (hoy sirve el baseline, NULL), esta ruta habría respondido
    #: 500. Se convierte en el validador en vez de cambiar el tipo, porque
    #: cambiarlo rompe el contrato (``scripts/check_api_breaking.py``).
    model_version: str | None = None
    computed_at: str | None = None
    serving: str | None = None
    baja_real: float | None = None
    importe_adjudicado: float | None = None
    #: Campos ADITIVOS (S3.1), presentes solo cuando se pidió un lote. Como la
    #: ruta serializa con ``exclude_unset``, en el camino sin lote no aparecen:
    #: la respuesta del expediente completo es exactamente la de siempre.
    lote_id: int | None = None
    #: ``lotes.numero``, la identidad estable del lote (``lotes.id`` se
    #: renumera en cada re-ingesta; ver la cabecera de la revisión ``v110``).
    lote_numero: str | None = None
    #: Granularidad **de la estimación**, que no siempre es la que se pidió:
    #: ``lote`` si el batch materializó una fila de ese lote, ``expediente`` si
    #: se sirve la del expediente entero a falta de modelo por lote (v86 dejó
    #: la columna, el switch sigue pendiente de medir su ``mae_p50``).
    #: ``baja_real``/``importe_adjudicado`` sí son siempre del lote pedido.
    prediccion_ambito: str | None = None
    #: Desglose por lote, ADITIVO (v140): solo en la respuesta del expediente
    #: completo y solo si el batch por lote (``ML_BAJA_POR_LOTE``) materializó
    #: alguna fila. Los campos de primer nivel siguen siendo la cifra agregada,
    #: que es la que se sirve por defecto mientras la comparación de
    #: ``mae_p50`` no diga otra cosa.
    lotes: list[PrediccionBajaLote] | None = None
    #: Probabilidad de que se adjudique sin baja (al presupuesto), ADITIVA
    #: (v173). No es la de que solo se presente un licitador, que va en
    #: ``escenarios-precio`` (``probabilidad_competencia``). Solo aparece si la sirvió un modelo cuyo clasificador batió a la prevalencia;
    #: el baseline no la da. Es independiente del intervalo: p10..p90 describen
    #: la baja contando también los casos sin baja.
    prob_sin_baja: float | None = None
    #: ADITIVO. Lo decide ``services.ml.vigilancia.version_con_cifra``.
    p50_fiable: bool = Field(
        default=False,
        description=(
            "true si la mediana de esta versión falla al menos un 10 % menos que la de su "
            "segmento. Si falta o es false, usa el intervalo p10-p90 y no p50 como cifra suelta."
        ),
    )

    @field_validator("model_version", mode="before")
    @classmethod
    def _version_como_texto(cls, valor: object) -> object:
        return str(valor) if isinstance(valor, int) and not isinstance(valor, bool) else valor


@router.get(
    "/licitaciones/{licitacion_id:path}/prediccion-baja",
    summary="Intervalo estimado de baja (p10-p90)",
    responses={404: {"description": "Sin predicción para esa licitación"}},
    # Los bloques son condicionales (ver el docstring del DTO): la ausencia de
    # `p50` significa "el batch nunca scoreó esta licitación", distinto de un
    # p50 nulo. Al tipar la respuesta, la serialización pasó a emitir todos los
    # campos con `null` y esa distinción se perdía.
    #
    # `exclude_unset`, NO `exclude_none`: `prediccion_baja` arma el dict por
    # bloques, así que lo que no vino de la BD ni se pasa al constructor y
    # queda sin marcar. Con `exclude_none` se caía además `model_version` nulo,
    # que sí significa algo — "baseline histórico, no modelo" — y que el
    # contrato de trazabilidad exige emitir siempre que haya predicción.
    response_model_exclude_unset=True,
)
async def get_prediccion_baja(
    lote_id: int | None = None,
    _ctx: Principal = Depends(require_any_auth),
    licitacion_id: str = Depends(resolver_licitacion_id),
) -> PrediccionBajaResult:
    try:
        data = await run_db(prediccion_baja, licitacion_id, lote_id)
    except LoteDesconocidoError as exc:
        # 404 y no 422: el lote es un recurso que se pide por id, y "ese lote
        # no está en este expediente" es exactamente un no-encontrado. El
        # mensaje se separa del de abajo porque son dos cosas distintas —id
        # equivocado vs. sin datos todavía— y confundirlas manda a quien
        # depura a buscar el fallo donde no está.
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail=str(exc)) from exc
    if data is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                "Sin predicción ni adjudicación registrada para esa licitación."
                if lote_id is None
                else "Sin predicción ni adjudicación registrada para ese lote."
            ),
        )
    return PrediccionBajaResult(**data)


@router.get(
    "/predicciones/calibracion",
    summary="Calibración del modelo de baja — cobertura empírica del intervalo p10-p90",
    response_model=CalibracionBajaDTO,
)
@cache_response(ttl=_CALIBRACION_CACHE_TTL_S, namespace="ml", user_scoped=False)
async def get_calibracion_baja(
    incluir_lote: bool = False,
    _ctx: Principal = Depends(require_any_auth),
) -> CalibracionBajaDTO:
    """Cobertura real del intervalo p10-p90 vs bajas observadas (closed-loop).

    On-demand: no hay tabla materializada, se computa contra
    ``predicciones_baja``/``adjudicaciones`` al vuelo (cacheado ~15 min).
    ``estado='insuficiente'`` cuando aún no hay suficientes pares
    predicción↔realidad resueltos (menos de 30 licitaciones adjudicadas
    con predicción previa) — no es un error, es el estado esperado en un
    despliegue nuevo o con poco volumen de adjudicaciones recientes.

    ``incluir_lote=true`` añade el bloque ``por_lote`` con la misma medida a
    granularidad de lote (la unidad sobre la que se puja). Es **diagnóstico**:
    los campos de primer nivel siguen describiendo lo que se sirve, y mientras
    ``por_lote.n_prediccion_por_lote`` sea 0 ese bloque es el modelo agregado
    evaluado por lote, no un modelo por lote. Opt-in porque duplica el coste de
    la agregación; la clave de caché incluye el parámetro, así que las dos
    variantes no se pisan.
    """
    return await run_db(calibracion_baja_dto, incluir_lote)


@router.get(
    "/licitaciones/{licitacion_id:path}/escenarios-precio",
    summary="Escenarios descriptivos de precio sobre adjudicaciones comparables",
    response_model=PriceScenariosResult,
    responses={404: {"description": "Licitación (o lote) inexistente"}},
)
async def get_escenarios_precio(
    lote_id: int | None = None,
    competencia_esperada: int | None = None,
    _ctx: Principal = Depends(require_any_auth),
    licitacion_id: str = Depends(resolver_licitacion_id),
) -> PriceScenariosResult:
    """Devuelve cuantiles históricos; deliberadamente no devuelve P(ganar).

    Con ``lote_id`` los tres precios se calculan sobre el presupuesto de ese
    lote (S3.1). Sin él, sobre el del expediente, como siempre.
    """
    if competencia_esperada is not None and competencia_esperada < 1:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="competencia_esperada debe ser al menos 1.",
        )
    data = await run_db(
        get_price_scenarios,
        licitacion_id,
        lote_id=lote_id,
        expected_competition=competencia_esperada,
    )
    if data is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=(
                "Licitación no encontrada."
                if lote_id is None
                # Cubre las dos formas de no encontrarlo —lote de otro
                # expediente, o expediente inexistente— porque desde fuera son
                # la misma: ese lote no está aquí.
                else "Lote no encontrado en esa licitación."
            ),
        )
    return data
