"""Admin — hasta dónde llega el pliego de lo que admite ofertas hoy.

El total de documentos y de fichas mezcla años de archivo: la pregunta de cada día es
cuántos expedientes **en plazo** tienen ya su ficha, en qué paso se quedan los demás y
por qué. El de un expediente concreto está en ``GET /admin/expedientes/{id}``.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from datetime import UTC, date, datetime, timedelta

from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field

from api.cache_http import cache_response
from api.concurrency import run_db
from api.routes.dual_auth import require_admin
from db.repositories.tender_fact_sheets import (
    FichasDelDia,
    PliegoEnPlazo,
    TenderFactSheetsRepository,
)
from services.motivos_ficha import OrigenFallo, motivo_de_ficha, motivo_sin_texto
from shared.dates import hoy_peninsular
from shared.identity import Principal

router = APIRouter(prefix="/admin/pliegos", tags=["admin"])

#: La lectura de lo que está en plazo pasa de medio segundo en producción, y las
#: fichas se hacen por lotes: la cifra lleva su hora.
_CACHE_TTL_S = 600

_DIAS = 14

#: Los que se listan. Van por fecha de cierre: del resto se ve cuántos son.
_MAX_SIN_FICHA = 20


class EmbudoPliegos(BaseModel):
    """Expedientes distintos que admiten ofertas hoy, sin duplicados."""

    en_plazo: int = Field(ge=0)
    con_documentos: int = Field(ge=0)
    con_texto: int = Field(ge=0)
    #: Fichas que se enseñan, también las que tienen algo por confirmar (ADR-046).
    con_ficha: int = Field(ge=0)
    ficha_fallida: int = Field(ge=0)


class MotivoRepetido(BaseModel):
    origen: OrigenFallo
    motivo: str
    n: int = Field(ge=1)


class DiaDeFichas(BaseModel):
    """Un día (hora de Madrid) y un modelo. Con los dos ceros, ninguna ficha es de ese día."""

    dia: str
    modelo: str | None = None
    hechas: int = Field(ge=0)
    fallidas: int = Field(ge=0)


class PliegoSinFicha(BaseModel):
    """Un expediente en plazo con documentos y sin ficha que enseñar."""

    id_externo: str
    titulo: str | None = None
    fecha_limite: str | None = None
    #: ``None``: tiene texto y aún no se ha intentado.
    motivo: str | None = None
    #: Falso cuando a sus documentos no les cambiaría nada pedir la lectura.
    se_puede_pedir: bool
    intentos: int = Field(ge=0)


class PliegosResumen(BaseModel):
    embudo: EmbudoPliegos
    motivos: list[MotivoRepetido]
    dias: list[DiaDeFichas]
    sin_ficha_total: int = Field(ge=0)
    sin_ficha: list[PliegoSinFicha]
    generado_at: str


def _dias_seguidos(filas: Sequence[FichasDelDia], *, hoy: date) -> list[DiaDeFichas]:
    """Los :data:`_DIAS` días, el de hoy delante; el que no dejó ninguna ficha también sale."""
    dias: list[DiaDeFichas] = []
    for atras in range(_DIAS):
        dia = (hoy - timedelta(days=atras)).isoformat()
        del_dia = [DiaDeFichas.model_validate(f) for f in filas if f["dia"] == dia]
        dias += del_dia or [DiaDeFichas(dia=dia, hechas=0, fallidas=0)]
    return dias


def _sin_ficha(e: PliegoEnPlazo) -> PliegoSinFicha:
    motivo: str | None = None
    se_puede_pedir = True
    if not e["con_texto"]:
        # Aunque la ficha fallara antes: sus documentos pueden haber cambiado desde entonces.
        motivo, se_puede_pedir = motivo_sin_texto(e["estados_documentos"])
    elif e["ficha_fallida"]:
        motivo = motivo_de_ficha(e["error_detail"]).texto
    return PliegoSinFicha(
        id_externo=e["id_externo"],
        titulo=e["titulo"],
        fecha_limite=e["fecha_limite"],
        motivo=motivo,
        se_puede_pedir=se_puede_pedir,
        intentos=e["intentos"],
    )


def componer_resumen(
    expedientes: Sequence[PliegoEnPlazo], fichas: Sequence[FichasDelDia], *, ahora: datetime
) -> PliegosResumen:
    motivos = Counter(motivo_de_ficha(e["error_detail"]) for e in expedientes if e["ficha_fallida"])
    sin_ficha = [e for e in expedientes if e["con_documentos"] and not e["ficha_visible"]]
    return PliegosResumen(
        embudo=EmbudoPliegos(
            en_plazo=len(expedientes),
            con_documentos=sum(e["con_documentos"] for e in expedientes),
            con_texto=sum(e["con_texto"] for e in expedientes),
            con_ficha=sum(e["ficha_visible"] for e in expedientes),
            ficha_fallida=sum(e["ficha_fallida"] for e in expedientes),
        ),
        motivos=[
            MotivoRepetido(origen=m.origen, motivo=m.texto, n=n) for m, n in motivos.most_common()
        ],
        dias=_dias_seguidos(fichas, hoy=hoy_peninsular(ahora)),
        sin_ficha_total=len(sin_ficha),
        sin_ficha=[_sin_ficha(e) for e in sin_ficha[:_MAX_SIN_FICHA]],
        generado_at=ahora.isoformat(),
    )


@router.get(
    "",
    response_model=PliegosResumen,
    summary="Pliegos de lo que está en plazo: documentos, texto, fichas y por qué fallan",
)
@cache_response(ttl=_CACHE_TTL_S, namespace="admin", user_scoped=False, servir_caducada=False)
async def resumen_pliegos(_admin: Principal = Depends(require_admin)) -> PliegosResumen:
    def _leer() -> tuple[list[PliegoEnPlazo], list[FichasDelDia]]:
        repo = TenderFactSheetsRepository()
        return repo.pliegos_en_plazo(), repo.fichas_por_dia(dias=_DIAS)

    expedientes, fichas = await run_db(_leer)
    return componer_resumen(expedientes, fichas, ahora=datetime.now(UTC))
