"""Importar el histórico de ofertas de la empresa desde su hoja de cálculo (CU-59)."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from shared.dto.pursuits import (
    PursuitOutcomeReasonCode,
    PursuitStatus,
    PursuitWithdrawalReasonCode,
)
from shared.hoja_calculo import MAX_CELDA, MAX_FILAS

#: Lo que se aprovecha de la hoja. Una columna que no es ninguna de estas se ignora.
CampoHistorico = Literal[
    "enlace",
    "expediente",
    "organo",
    "lote",
    "fecha_presentacion",
    "fecha_resultado",
    "precio_ofertado",
    "importe_adjudicado",
    "resultado",
    "motivo",
]

#: En qué quedó la oferta, con las palabras de la hoja y no con las fases del tablero.
ResultadoHistorico = Literal[
    "ganada", "perdida", "desierta", "presentada", "no_presentada", "en_preparacion"
]

#: Qué pasa con cada fila. ``crear`` en la vista previa es ``creada`` al confirmar.
SituacionHistorico = Literal[
    "crear", "creada", "ya_existe", "repetida", "elegir", "sin_expediente", "dato"
]

_Celda = Annotated[
    str, StringConstraints(strip_whitespace=True, max_length=MAX_CELDA, pattern=r"^[^\x00]*$")
]


class FilaHoja(BaseModel):
    """Una fila de la hoja, con el número que tiene en ella."""

    model_config = ConfigDict(extra="forbid")

    #: Identifica la fila. Con varias pestañas juntas va corrido, y su sitio lo dice ``donde``.
    n: int
    #: «fila 3 de «2024»», solo si se han juntado varias pestañas.
    donde: str | None = None
    celdas: list[str]


class HojaHistorico(BaseModel):
    """La hoja leída y qué columna parece ser cada dato. Nada se ha guardado."""

    model_config = ConfigDict(extra="forbid")

    #: Las pestañas de las que salen las filas: las que tienen las mismas cabeceras. Vacía en un CSV.
    pestanas: list[str]
    #: Las visibles con algo escrito que se han quedado fuera.
    pestanas_sin_leer: list[str]
    cabeceras: list[str]
    filas: list[FilaHoja]
    #: Posición de la columna de cada dato reconocido. Lo que falta lo elige la persona.
    columnas: dict[CampoHistorico, int]


class FilaHistorico(BaseModel):
    """Una fila de la hoja con cada columna en su sitio, tal como está escrita."""

    model_config = ConfigDict(extra="forbid")

    n: int = Field(ge=1)
    #: El de ``FilaHoja``: los avisos nombran la fila como la ve la persona en su libro.
    donde: _Celda | None = None
    enlace: _Celda = ""
    expediente: _Celda = ""
    organo: _Celda = ""
    lote: _Celda = ""
    fecha_presentacion: _Celda = ""
    fecha_resultado: _Celda = ""
    precio_ofertado: _Celda = ""
    importe_adjudicado: _Celda = ""
    resultado: _Celda = ""
    motivo: _Celda = ""
    #: El expediente que la persona eligió entre los candidatos.
    licitacion_id: Annotated[str, StringConstraints(max_length=500)] | None = None


class HistoricoIn(BaseModel):
    """Las filas que revisar o, con ``confirmar``, importar."""

    model_config = ConfigDict(extra="forbid")

    organization_id: int | None = Field(default=None, ge=1)
    filas: list[FilaHistorico] = Field(min_length=1, max_length=MAX_FILAS)
    #: Qué significa cada palabra de la columna del resultado que no se reconoció.
    resultados: dict[_Celda, ResultadoHistorico] = Field(default_factory=dict, max_length=200)
    #: ``false`` no escribe nada: devuelve lo mismo que pasaría.
    confirmar: bool = False


class ExpedienteHistorico(BaseModel):
    """Un expediente de Outvey con el que casa una fila."""

    model_config = ConfigDict(extra="forbid")

    licitacion_id: str
    expediente: str
    titulo: str | None = None
    organo: str | None = None
    fecha_publicacion: date | None = None


class FilaRevisada(BaseModel):
    """Qué se hará (o se ha hecho) con una fila, y por qué."""

    model_config = ConfigDict(extra="forbid")

    n: int
    donde: str | None = None
    situacion: SituacionHistorico
    #: Por qué no se importa, o qué dato se ha completado con lo publicado.
    nota: str | None = None
    expediente: ExpedienteHistorico | None = None
    #: Los que casan con la fila cuando hay que elegir, los más parecidos primero.
    candidatos: list[ExpedienteHistorico] = Field(default_factory=list)
    lote_numero: str | None = None
    status: PursuitStatus | None = None
    fecha_presentacion: date | None = None
    fecha_cierre: date | None = None
    precio_ofertado_eur: float | None = None
    importe_adjudicado_eur: float | None = None
    outcome_reason_code: PursuitOutcomeReasonCode | PursuitWithdrawalReasonCode | None = None
    #: La oportunidad creada, o la que ya había.
    pursuit_id: int | None = None


class PalabraSinReconocer(BaseModel):
    """Una palabra de la columna del resultado que no dice en qué quedó la oferta."""

    model_config = ConfigDict(extra="forbid")

    #: Vacía: las filas que no dicen nada.
    texto: str
    filas: int


class RevisionHistorico(BaseModel):
    """La vista previa o el resultado de la importación."""

    model_config = ConfigDict(extra="forbid")

    organization_id: int
    confirmada: bool
    filas: list[FilaRevisada]
    sin_reconocer: list[PalabraSinReconocer]
