"""Admin — qué ha pasado con un expediente concreto, de la fuente a la ficha.

Para atender un «esto no aparece» o un «aquí falta el pliego» había que abrir la ficha,
tres colas y la base de datos. Aquí se lee junto y no se decide nada: cada cosa se
arregla en su sitio, y la consola enlaza a él.

Es dato de mercado y de proceso. No dice quién sigue el expediente ni quién lo reportó.
"""

from __future__ import annotations

import re
from collections import Counter
from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from api.concurrency import run_db
from api.routes.dual_auth import require_admin
from api.routes.licitaciones.analitica import TecnologiaDetalle, get_tecnologias
from db.connection import lecturas_agrupadas
from db.dlq import Fallo, sin_resolver_de_expediente
from db.repositories.diagnostico_expediente import (
    CabeceraExpediente,
    DiagnosticoExpedienteRepository,
    GrupoDocumentos,
    MarcaDuplicado,
)
from db.repositories.identidad import resolver_id_licitacion
from db.repositories.tender_fact_sheets import EstadoFicha, TenderFactSheetsRepository
from services.motivos_ficha import motivo_de_ficha
from shared.identity import Principal
from shared.public_ref import decodificar_ref

router = APIRouter(prefix="/admin/expedientes", tags=["admin"])

_MAX_ERROR = 300

Senal = Literal["titulo", "clasificador", "palabras_del_pliego", "ia_del_pliego"]


class ParDuplicado(BaseModel):
    id_externo: str
    titulo: str | None = None
    #: Sin confirmar, el par espera una decisión.
    confirmado: bool


class DocumentosPorEstado(BaseModel):
    #: El de ``documentos.status``, o ``sin_publicar``: la fuente lo anuncia y no lo sirve.
    estado: str
    motivo: str | None = None
    n: int = Field(ge=1)


class FichaDiagnostico(BaseModel):
    estado: str
    motivo: str | None = None
    error: str | None = None
    intentos: int = Field(ge=0)
    modelo: str | None = None
    actualizada_at: str


class TecnologiaDetectada(BaseModel):
    tecnologia: str
    senales: list[Senal]


class OrganoDiagnostico(BaseModel):
    #: Como lo publica la fuente.
    nombre: str | None = None
    #: El órgano del maestro, si ya se ha asociado.
    canonico: str | None = None
    en_revision: bool


class ReporteDiagnostico(BaseModel):
    tipo: str
    creado_at: str


class ErrorDeIngesta(BaseModel):
    id: int
    fuente: str
    error: str
    intentos: int = Field(ge=0)
    ultimo_intento_at: str
    #: Ya no se reintenta solo.
    agotado: bool


class DiagnosticoExpediente(BaseModel):
    id_externo: str
    titulo: str | None = None
    fuente: str
    primera_lectura_at: str | None = None
    ultima_lectura_at: str | None = None
    estado: str | None = None
    fecha_limite: str | None = None
    en_plazo: bool
    #: De quién es copia este expediente: el otro es el que sale en los listados.
    copia_de: list[ParDuplicado]
    copias: list[ParDuplicado]
    documentos: list[DocumentosPorEstado]
    #: ``None``: nunca se ha intentado.
    ficha: FichaDiagnostico | None = None
    tecnologias: list[TecnologiaDetectada]
    organo: OrganoDiagnostico
    empresas_en_revision: list[str]
    reportes_abiertos: list[ReporteDiagnostico]
    errores_ingesta: list[ErrorDeIngesta]


def _limpiar(detalle: str | None) -> str | None:
    """El error recortado y sin los parámetros de los enlaces, que en PLACSP son un token."""
    if not detalle:
        return None
    texto = re.sub(r"\?\S+", "?…", detalle)
    return texto if len(texto) <= _MAX_ERROR else texto[: _MAX_ERROR - 1] + "…"


def _pares(marcas: list[MarcaDuplicado], *, es_la_copia: bool) -> list[ParDuplicado]:
    return [
        ParDuplicado(
            id_externo=m["otro_id"], titulo=m["otro_titulo"], confirmado=m["status"] == "confirmed"
        )
        for m in marcas
        if m["es_la_copia"] == es_la_copia
    ]


def _documentos(grupos: list[GrupoDocumentos]) -> list[DocumentosPorEstado]:
    """Reagrupa ya sin el token de cada enlace: si no, salía una línea por documento."""
    cuenta: Counter[tuple[str, str | None]] = Counter()
    for g in grupos:
        estado = "sin_publicar" if g["sin_publicar"] else g["status"]
        cuenta[(estado, _limpiar(g["error_detail"]))] += g["n"]
    return [
        DocumentosPorEstado(estado=estado, motivo=motivo, n=n)
        for (estado, motivo), n in cuenta.most_common()
    ]


def _ficha(fila: EstadoFicha | None) -> FichaDiagnostico | None:
    if fila is None:
        return None
    fallida = fila["status"] == "failed"
    return FichaDiagnostico(
        estado=fila["status"],
        motivo=motivo_de_ficha(fila["error_detail"]).texto if fallida else None,
        error=_limpiar(fila["error_detail"]) if fallida else None,
        intentos=fila["intentos"],
        modelo=fila["model"],
        actualizada_at=fila["updated_at"],
    )


def _tecnologia(item: TecnologiaDetalle) -> TecnologiaDetectada:
    vistas: dict[Senal, bool] = {
        "titulo": item.en_titulo,
        "clasificador": item.ml_probabilidad is not None,
        "palabras_del_pliego": item.pliego_keywords_score is not None,
        "ia_del_pliego": item.pliego_llm_score is not None,
    }
    return TecnologiaDetectada(
        tecnologia=item.tecnologia, senales=[senal for senal, vista in vistas.items() if vista]
    )


def _error(fallo: Fallo) -> ErrorDeIngesta:
    detalle = ": ".join(p for p in (fallo["error_type"], fallo["error_message"]) if p)
    return ErrorDeIngesta(
        id=fallo["id"],
        fuente=fallo["fuente"],
        error=_limpiar(detalle) or "Sin detalle",
        intentos=int(fallo["retry_count"] or 0),
        ultimo_intento_at=fallo["last_attempt_at"] or fallo["created_at"],
        agotado=fallo["exhausted_at"] is not None,
    )


def _localizar(pedido: str) -> CabeceraExpediente | None:
    """Por su identificador, el que tuvo antes de una re-key o la referencia de su ficha pública."""
    for candidato in (pedido, decodificar_ref(pedido)):
        if candidato and (resuelto := resolver_id_licitacion(candidato)) is not None:
            return DiagnosticoExpedienteRepository().cabecera(resuelto.id_externo)
    return None


@router.get(
    "/{id_externo:path}",
    response_model=DiagnosticoExpediente,
    summary="Qué ha pasado con un expediente: fuente, duplicados, documentos, ficha y colas",
    responses={404: {"description": "No hay ningún expediente con ese identificador"}},
)
async def diagnostico_expediente(
    id_externo: str, admin: Principal = Depends(require_admin)
) -> DiagnosticoExpediente:
    cabecera = await run_db(_localizar, id_externo)
    if cabecera is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="No hay ningún expediente con ese identificador.",
        )
    vigente = cabecera["id_externo"]
    tecnologias = await get_tecnologias(_ctx=admin, id_externo=vigente)

    def _componer() -> DiagnosticoExpediente:
        repo = DiagnosticoExpedienteRepository()
        with lecturas_agrupadas():
            marcas = repo.duplicados(vigente)
            return DiagnosticoExpediente(
                id_externo=vigente,
                titulo=cabecera["titulo"],
                fuente=cabecera["fuente"],
                primera_lectura_at=cabecera["primera_extraccion"],
                ultima_lectura_at=cabecera["fecha_extraccion"],
                estado=cabecera["estado"],
                fecha_limite=cabecera["fecha_limite"],
                en_plazo=cabecera["en_plazo"],
                copia_de=_pares(marcas, es_la_copia=True),
                copias=_pares(marcas, es_la_copia=False),
                documentos=_documentos(repo.documentos(vigente)),
                ficha=_ficha(TenderFactSheetsRepository().estado(vigente)),
                tecnologias=[_tecnologia(t) for t in tecnologias.items],
                organo=OrganoDiagnostico(
                    nombre=cabecera["organo_contratacion"],
                    canonico=cabecera["organo_canonico"],
                    en_revision=cabecera["organo_en_revision"],
                ),
                empresas_en_revision=repo.empresas_en_revision(vigente),
                reportes_abiertos=[
                    ReporteDiagnostico(tipo=r["tipo"], creado_at=r["created_at"])
                    for r in repo.reportes_abiertos(vigente)
                ],
                errores_ingesta=[_error(f) for f in sin_resolver_de_expediente(vigente)],
            )

    return await run_db(_componer)
