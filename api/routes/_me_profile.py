"""Sub-rutas del perfil de scoring personalizado bajo ``/me/profile``."""

from __future__ import annotations

import re
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field, field_validator

from api.concurrency import run_cpu, run_db
from api.routes.dual_auth import require_any_auth
from api.techo_analitica import techo_sentencia_analitica
from api.tenancy import require_organization, resolve_organization_ctx
from config.scoring_weights import validate_scoring_weights
from services.analytics.affinity import MAX_KEYWORDS_AFINIDAD, MAX_LONGITUD_KEYWORD
from services.analytics.scoring import ScoringProfile
from services.perfil.encaje import encaje_de
from services.perfil.modelos import EncajeLicitacion, PropuestaDePerfil, ScoringPreview
from services.perfil.propuesta import proponer, proponer_por_nif
from services.perfil.vista_previa import previsualizar
from shared.cache import ainvalidate_organization_scoped, ainvalidate_user_scoped
from shared.dto import StatusOk
from shared.identity import Principal

router = APIRouter()

_CPV_RE = re.compile(r"^\d{4,8}$")
_MAX_CPVS = 50


async def _invalidate_profile_scoring(user_id: int, organization_id: int) -> None:
    """Invalida el ranking y la lista en plazo, propios y de la organización del perfil.

    Con Redis cada invalidación hace E/S por índice ``O(K)``: va a un hilo
    porque quien la llama es un handler ``async``.
    """
    for funcion in ("scoring", "list_en_plazo"):
        await ainvalidate_user_scoped("analytics", funcion, user_id)
        await ainvalidate_organization_scoped("analytics", funcion, organization_id)


class UserProfileBody(BaseModel):
    """Cuerpo para crear/actualizar el perfil de scoring."""

    weights: dict[str, int] | None = None
    afinidad_keywords: list[str] | None = None
    # La columna `cpvs_json` existía y el scoring la leía, pero ningún cuerpo la
    # declaraba: era inescribible por API, y encima cada PUT la machacaba con
    # NULL. La similitud por CPV de la afinidad (1.0 exacto / 0.8 si cae dentro
    # de lo que cubre el código) nunca llegó a activarse en producción.
    cpvs: list[str] | None = None
    ccaa: list[Annotated[str, Field(max_length=80)]] | None = Field(
        default=None, max_length=25, description="Dónde trabajas. Vacío: toda España"
    )
    excluidas: list[str] | None = Field(
        default=None, description="Lo que lleva una de estas palabras no llega al Radar"
    )
    importe_min: float | None = None
    importe_max: float | None = None
    organization_id: int | None = None
    visibility: Literal["private", "organization"] = "private"

    def perfil(self) -> ScoringProfile:
        return ScoringProfile(
            weights=self.weights,
            afinidad_keywords=self.afinidad_keywords,
            cpvs=self.cpvs,
            importe_min=self.importe_min,
            importe_max=self.importe_max,
            ccaa=self.ccaa,
            excluidas=self.excluidas,
        )

    @field_validator("afinidad_keywords", "excluidas")
    @classmethod
    def _acotar_keywords(cls, value: list[str] | None) -> list[str] | None:
        """Tope de la lista y de cada keyword (``services.analytics.affinity``).

        Las keywords se compilan en una sola alternancia de regex que se evalúa
        sobre todo el Radar: sin tope, un cuerpo de 1 MB con ~170.000 keywords
        de tres letras bloqueaba el GIL del proceso.
        """
        if value is None:
            return None
        if len(value) > MAX_KEYWORDS_AFINIDAD:
            raise ValueError(
                f"Máximo {MAX_KEYWORDS_AFINIDAD} keywords de afinidad, llegaron {len(value)}."
            )
        if any(len(kw.strip()) > MAX_LONGITUD_KEYWORD for kw in value):
            raise ValueError(f"Cada keyword admite como máximo {MAX_LONGITUD_KEYWORD} caracteres.")
        return value

    @field_validator("cpvs")
    @classmethod
    def _clean_cpvs(cls, value: list[str] | None) -> list[str] | None:
        if value is None:
            return None
        limpios: list[str] = []
        for raw in value:
            cpv = str(raw).strip()
            if not cpv:
                continue
            if not _CPV_RE.match(cpv):
                raise ValueError(
                    f"CPV invalido: {cpv!r}. Se esperan 4-8 digitos (division, grupo o codigo)."
                )
            if cpv not in limpios:
                limpios.append(cpv)
        if len(limpios) > _MAX_CPVS:
            raise ValueError(f"Maximo {_MAX_CPVS} CPVs por perfil, llegaron {len(limpios)}.")
        return limpios

    def validate_weights(self) -> None:
        """Aplica la misma regla que los pesos globales de settings.

        Antes solo comprobaba la suma, así que `{"foo": 100}` pasaba: las cinco
        dimensiones reales se quedaban a 0 —`w.get(dim, 0)`— y el usuario veía
        el corpus entero en banda Descarte sin ningún error que lo explicara.
        """
        if self.weights is None:
            return
        try:
            validate_scoring_weights(self.weights)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.put("/me/profile", summary="Crear o actualizar el perfil de scoring")
async def put_profile(
    body: UserProfileBody,
    ctx: Principal = Depends(require_any_auth),
) -> StatusOk:
    """Crea o actualiza el perfil de scoring en la organización activa.

    Hay un perfil por organización: guardar en una no toca los de las demás.

    Los pesos, cuando se proporcionan, deben ser dimensiones conocidas, no
    negativas y sumar 100.

    **Reemplaza el perfil completo**: el upsert escribe todas las columnas, así
    que un campo omitido (o `null`) se guarda como `null`, no conserva el valor
    anterior. Enviá siempre el estado íntegro.
    """
    from db.repositories.user_profiles import upsert_user_profile

    body.validate_weights()
    ctx = await resolve_organization_ctx(ctx, body.organization_id, write=True)
    user_id = int(ctx["user_id"])
    await run_db(
        upsert_user_profile,
        {
            "weights": body.weights,
            "afinidad_keywords": body.afinidad_keywords,
            "cpvs": body.cpvs,
            "ccaa": body.ccaa,
            "excluidas": body.excluidas,
            "importe_min": body.importe_min,
            "importe_max": body.importe_max,
        },
        ctx["organization_id"],
        body.visibility,
        user_id=user_id,
    )
    await _invalidate_profile_scoring(user_id, int(ctx["organization_id"]))
    return StatusOk(status="ok")


@router.delete("/me/profile", summary="Eliminar el perfil de scoring")
async def delete_profile(
    ctx: Principal = Depends(require_organization()),
) -> StatusOk:
    """Elimina el perfil de scoring de la organización activa.

    El scoring vuelve al perfil compartido de esa organización o, si no lo hay,
    a los settings globales. Los perfiles de otras organizaciones no se tocan.
    """
    from db.repositories.user_profiles import delete_own_user_profile

    user_id = int(ctx["user_id"])
    organization_id = int(ctx["organization_id"])
    await run_db(delete_own_user_profile, organization_id, user_id=user_id)
    await _invalidate_profile_scoring(user_id, organization_id)
    return StatusOk(status="ok")


@router.post(
    "/me/profile/preview",
    response_model=ScoringPreview,
    summary="Ver cómo quedaría el Radar con un perfil sin guardarlo",
    dependencies=[Depends(techo_sentencia_analitica)],
)
async def preview_profile(
    body: UserProfileBody,
    limit: int = Query(default=10, ge=1, le=25, description="Cuántas oportunidades devolver."),
    ctx: Principal = Depends(require_any_auth),
) -> ScoringPreview:
    """Puntúa el Radar con el perfil del cuerpo y lo compara con el guardado.

    **No guarda nada** ni invalida el ranking: es la respuesta a «¿qué cambia
    si muevo esto?» antes de pulsar Guardar. El cuerpo es el mismo de
    ``PUT /me/profile`` (``visibility`` se ignora) y pasa la misma validación
    de pesos, así que lo que se previsualiza es exactamente lo que se
    guardaría.

    Es ``POST`` porque el perfil no cabe en una query, no porque escriba: lo
    puede pedir también un ``viewer``. Con API key, el prefijo ``/me/profile``
    le exige ``profile:write`` como a cualquier verbo que no sea ``GET``.
    """
    body.validate_weights()
    ctx = await resolve_organization_ctx(ctx, body.organization_id)
    user_id = int(ctx["user_id"])
    organization_id = int(ctx["organization_id"])

    def _calcular() -> ScoringPreview:
        return previsualizar(
            body.perfil(),
            organization_id=organization_id,
            user_id=user_id,
            limit=limit,
        )

    # Dos pasadas de scoring con pandas: al carril de CPU, como el ranking.
    return await run_cpu(_calcular)


@router.post(
    "/me/profile/encaje",
    summary="Por qué una licitación es para ti o no con un perfil sin guardar",
    dependencies=[Depends(techo_sentencia_analitica)],
)
async def encaje_de_licitacion(
    body: UserProfileBody,
    licitacion_id: str = Query(max_length=500),
    ctx: Principal = Depends(require_any_auth),
) -> EncajeLicitacion:
    """Puntúa una licitación con el perfil del cuerpo y dice qué cambio la haría para ti.

    Vale para cualquiera, también las que no pueden salir en el Radar (`fuera` dice
    por qué). Como la vista previa, no guarda nada.
    """
    body.validate_weights()
    ctx = await resolve_organization_ctx(ctx, body.organization_id)
    user_id, organization_id = int(ctx["user_id"]), int(ctx["organization_id"])
    encaje = await run_cpu(
        lambda: encaje_de(
            licitacion_id, body.perfil(), user_id=user_id, organization_id=organization_id
        )
    )
    if encaje is None:
        raise HTTPException(status_code=404, detail="Licitación no encontrada")
    return encaje


@router.get(
    "/me/profile/propuesta",
    summary="Un perfil sacado de los contratos que ha ganado una empresa",
    dependencies=[Depends(techo_sentencia_analitica)],
)
async def propuesta_de_perfil(
    empresa_id: int | None = Query(None, ge=1, le=2**31 - 1),
    nif: str | None = Query(None, max_length=20, description="En lugar de `empresa_id`."),
    _ctx: Principal = Depends(require_any_auth),
) -> PropuestaDePerfil:
    """Lo que dicen de ella sus contratos públicos de tecnología."""
    if empresa_id is not None and nif is None:
        propuesta = await run_cpu(lambda: proponer(empresa_id))
    elif nif is not None and empresa_id is None:
        propuesta = await run_cpu(lambda: proponer_por_nif(nif))
    else:
        raise HTTPException(status_code=422, detail="Indica la empresa o su NIF, y solo uno.")
    if propuesta is None:
        raise HTTPException(status_code=404, detail="Empresa no encontrada")
    return propuesta
