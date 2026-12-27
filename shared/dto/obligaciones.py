"""Obligaciones de un contrato ganado y sus revisiones (CU-49)."""

from __future__ import annotations

from datetime import date
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from shared.tender_facts import EvidenceRef

#: Las tres familias que lee la ficha del pliego, y ``otra`` para lo que se
#: añade a mano y no cabe en ninguna.
TipoObligacion = Literal["nivel_servicio", "penalidad", "garantia", "otra"]

#: En qué estado está la ficha de la que salen las propuestas.
EstadoFichaObligaciones = Literal["sin_ficha", "fallida", "extraida"]

# Sin ``SafeStr``: con su validador delante, pydantic mide ``min_length`` antes de
# recortar y deja pasar un título en blanco. El patrón rechaza el NUL igual.
_SIN_NUL = r"^[^\x00]*$"
_Titulo = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300, pattern=_SIN_NUL)
]
_Texto = Annotated[str, StringConstraints(strip_whitespace=True, max_length=2000, pattern=_SIN_NUL)]
#: Tope de cordura: ``inf`` y los importes imposibles se quedan en el contrato.
_Euros = Annotated[float, Field(ge=0, le=1e11, allow_inf_nan=False)]


class RevisionObligacion(BaseModel):
    """Una revisión, ya con su última corrección aplicada."""

    model_config = ConfigDict(extra="forbid")

    #: Id del evento del ledger que la dejó como está. Es lo que cita ``corrige``.
    id: int
    fecha: date
    cumple: bool
    nota: str | None = None
    #: ``None`` es «no se anotó», que no es lo mismo que cero euros.
    penalizacion_eur: float | None = None
    registrada_por: str | None = None
    corregida: bool = False


class ObligacionContrato(BaseModel):
    """Una obligación: propuesta por el pliego, vigente o descartada."""

    model_config = ConfigDict(extra="forbid")

    clave: str
    tipo: TipoObligacion
    titulo: str
    #: Lo que exige: el objetivo de un nivel de servicio o el texto añadido.
    detalle: str | None = None
    importe_eur: float | None = None
    #: ``pliego`` si la leyó la ficha, ``manual`` si la escribió el equipo.
    origen: Literal["pliego", "manual"]
    citas: list[EvidenceRef] = Field(default_factory=list)
    #: De la más reciente a la más antigua por fecha de revisión.
    revisiones: list[RevisionObligacion] = Field(default_factory=list)
    #: Fecha y persona de la próxima revisión: las de su tarea. Con
    #: ``revision_sin_registrar`` no hay fecha, y la persona es quien la llevaba.
    proxima_revision: date | None = None
    responsable_user_id: int | None = None
    responsable_name: str | None = None
    #: La tarea que la recordaba se completó desde la oportunidad y nadie ha
    #: registrado cómo fue la revisión.
    revision_sin_registrar: bool = False


class ObligacionesContrato(BaseModel):
    """``GET /pursuits/cartera/{id}/obligaciones``."""

    model_config = ConfigDict(extra="forbid")

    cartera_id: int
    #: Expediente cuyos documentos citan las propuestas.
    licitacion_id: str
    estado_ficha: EstadoFichaObligaciones
    propuestas: list[ObligacionContrato] = Field(default_factory=list)
    vigentes: list[ObligacionContrato] = Field(default_factory=list)
    descartadas: list[ObligacionContrato] = Field(default_factory=list)
    #: Suma de las penalizaciones anotadas en todas las revisiones, también las
    #: de una obligación que se descartó después: el dinero se perdió igual.
    #: ``None`` si no se anotó ninguna.
    penalizaciones_eur: float | None = None


class ProximaRevisionIn(BaseModel):
    """La próxima revisión que se fija al aceptar, añadir o revisar."""

    model_config = ConfigDict(extra="forbid")

    proxima_revision: date | None = None
    responsable_user_id: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _responsable_con_fecha(self) -> ProximaRevisionIn:
        if self.responsable_user_id is not None and self.proxima_revision is None:
            raise ValueError("Pon la fecha de la próxima revisión para asignársela a alguien.")
        return self


class ObligacionNueva(ProximaRevisionIn):
    """Una obligación que el equipo añade a mano."""

    tipo: TipoObligacion = "otra"
    titulo: _Titulo
    detalle: _Texto | None = None
    importe_eur: _Euros | None = None


class ObligacionCambio(ProximaRevisionIn):
    """Aceptar o recuperar (``vigente``), descartar, o fechar la próxima revisión."""

    estado: Literal["vigente", "descartada"]

    @model_validator(mode="after")
    def _descartada_sin_fecha(self) -> ObligacionCambio:
        if self.estado == "descartada" and self.proxima_revision is not None:
            raise ValueError("Una obligación descartada no tiene próxima revisión.")
        return self


class RevisionNueva(ProximaRevisionIn):
    """Una revisión, o la corrección de otra si trae ``corrige``."""

    fecha: date
    cumple: bool
    nota: _Texto | None = None
    penalizacion_eur: _Euros | None = None
    #: Id de la revisión que corrige. La original no se edita: queda en el ledger.
    corrige: int | None = Field(default=None, ge=1)

    @model_validator(mode="after")
    def _penalizacion_solo_si_no_cumple(self) -> RevisionNueva:
        if self.cumple and self.penalizacion_eur:
            raise ValueError("Una revisión que cumple no lleva penalización.")
        return self
