"""Contratos grandes que ha ganado otra empresa, para ofrecerse como subcontrata."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field


class AdjudicacionSubcontrata(BaseModel):
    """Lo que una empresa ha ganado en un expediente de los tuyos."""

    model_config = ConfigDict(extra="forbid")

    id_externo: str
    titulo: str | None = None
    organo_contratacion: str | None = None
    ccaa: str | None = None
    empresa: str
    #: ``None`` si no tiene ficha en el maestro de empresas.
    empresa_id: int | None = None
    es_ute: bool = False
    #: Sin IVA y sumados sus lotes.
    importe: float
    fecha_adjudicacion: str
    duracion_valor: float | None = None
    #: ``ANN``, ``MON`` o ``DAY``.
    duracion_unidad: str | None = None
    #: Lo que dice el anuncio sobre subcontratar, tal cual. ``None`` si no consta.
    segun_anuncio: str | None = None
    #: Lo leído en el pliego sobre subcontratar. ``None`` si no hay pliego leído o no lo trata.
    segun_pliego: str | None = None


class BandejaSubcontratas(BaseModel):
    """Los más recientes y con qué se han filtrado."""

    model_config = ConfigDict(extra="forbid")

    items: list[AdjudicacionSubcontrata]
    #: Cuántos hay, aunque ``items`` no los traiga todos.
    total: int = Field(ge=0)
    #: Cuántas palabras y CPV tiene el perfil. Con cero no hay nada que buscar.
    terminos_perfil: int = Field(ge=0)
    #: ``False`` si la organización no ha declarado su NIF: puede salir lo que ha ganado ella.
    identidad_conocida: bool
    importe_minimo: float
    dias: int
