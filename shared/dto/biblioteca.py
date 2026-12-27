"""Biblioteca de documentos de la organización (v218)."""

from __future__ import annotations

from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from shared.dto.capacidad import EstadoVigencia
from shared.dto.primitivas import PgDateTime, SafeStr

#: Espejo del ``CHECK`` de v218.
TipoDocumentoBiblioteca = Literal["certificado", "curriculum", "memoria", "solvencia", "otro"]


class DocumentoBibliotecaIn(BaseModel):
    """Lo que se corrige de un documento sin volver a subirlo."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    titulo: SafeStr = Field(min_length=1, max_length=300)
    tipo: TipoDocumentoBiblioteca
    #: ``null``: sin caducidad declarada.
    vigente_hasta: date | None


class CertificacionEnlazada(BaseModel):
    """La certificación declarada en el perfil de capacidad que este fichero acredita."""

    nombre: str
    #: La fecha del perfil, que puede no ser la del fichero.
    vigente_hasta: date | None = None


class DocumentoBibliotecaOut(BaseModel):
    """Un documento de la biblioteca. **Nunca** lleva la ``blob_key``."""

    id: int
    organization_id: int
    tipo: TipoDocumentoBiblioteca
    titulo: str
    vigente_hasta: date | None = None
    #: El mismo juicio que la documentación del perfil de capacidad.
    estado: EstadoVigencia
    dias_restantes: int | None = None
    #: Solo en los certificados cuyo título es el nombre de una certificación
    #: declarada. Se busca por nombre al leer: guardar el perfil reescribe esas
    #: filas y su ``id`` no dura.
    certificacion: CertificacionEnlazada | None = None
    filename: str
    content_type: str
    size_bytes: int
    #: Huella del contenido: con ella la consola sabe si ya está en una oportunidad.
    sha256: str
    uploaded_by_user_id: int | None = None
    uploaded_by_name: str | None = None
    created_at: PgDateTime
