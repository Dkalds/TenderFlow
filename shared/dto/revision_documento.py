"""Lo que encuentra el revisor en un documento de la oferta antes de presentarla (CU-56)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from shared.tender_facts import EvidenceRef

#: De más a menos grave. ``dato`` no es un problema: lo que se pudo contrastar.
GravedadHallazgo = Literal["exclusion", "puntos", "revisar", "dato"]
ComprobacionDocumento = Literal["sobre", "extension", "formato", "criterios", "restos", "lectura"]
#: En qué sobre va el documento: en el de fórmulas, llevar el precio es lo correcto.
SobreDocumento = Literal["juicio_valor", "formulas"]


class RevisarDocumentoIn(BaseModel):
    """Cómo revisar el documento."""

    model_config = ConfigDict(extra="forbid")

    sobre: SobreDocumento = "juicio_valor"
    #: Mandar el texto al modelo para buscar los criterios que no aparecen.
    con_ia: bool = False


class CitaDocumento(BaseModel):
    """Una frase literal del documento propio."""

    model_config = ConfigDict(extra="forbid")

    #: ``None`` en los formatos sin páginas fijas (Word, OpenDocument).
    pagina: int | None = None
    cita: str


class HallazgoDocumento(BaseModel):
    """Algo que mirar antes de firmar, con dónde está."""

    model_config = ConfigDict(extra="forbid")

    comprobacion: ComprobacionDocumento
    gravedad: GravedadHallazgo
    titulo: str
    detalle: str
    citas: list[CitaDocumento] = Field(default_factory=list)
    #: En cuántas páginas más aparece, sin contar las citadas.
    mas: int = 0
    pliego: list[EvidenceRef] = Field(default_factory=list)


class CriterioDocumento(BaseModel):
    """Un criterio de juicio de valor y dónde lo trata el documento."""

    model_config = ConfigDict(extra="forbid")

    nombre: str
    estado: Literal["tratado", "dudoso", "no_encontrado"]
    cita: CitaDocumento | None = None
    #: La cita la propuso el modelo; que es literal se comprobó después.
    con_ia: bool = False
    #: De dónde sale el criterio; ``None`` si es el del anuncio oficial.
    pliego: EvidenceRef | None = None


class RevisionDocumento(BaseModel):
    """La última revisión de un adjunto. Va atada a su fichero: otra versión es otro adjunto."""

    model_config = ConfigDict(extra="forbid")

    estado: Literal["pendiente", "hecha", "error"]
    sobre: SobreDocumento
    con_ia: bool = False
    creada_at: datetime
    #: Huella del fichero revisado.
    sha256: str
    #: Huella del precio, el lote y el pliego con los que se comparó.
    base: str = ""
    #: El precio, el lote o el pliego han cambiado desde entonces.
    revisar: bool = False
    error: str | None = None
    #: Páginas del fichero; ``None`` si el formato no las fija.
    paginas: int | None = None
    hallazgos: list[HallazgoDocumento] = Field(default_factory=list)
    criterios: list[CriterioDocumento] = Field(default_factory=list)
    #: Lo que no se pudo comprobar, y por qué.
    sin_mirar: list[str] = Field(default_factory=list)
