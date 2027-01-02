"""Cuerpos y respuestas de los endpoints IA de ``api/routes/ask.py``."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from services.investigador.consulta import Filtro
from shared.dto import Ficha

_MAX_Q_LEN = 500
_DEFAULT_TOP_K = 5
_MAX_TOP_K = 20
_MAX_HISTORY_MESSAGES = 20
_MAX_HISTORY_CONTENT_LEN = 4000
#: F2.8 — expedientes por pregunta cruzada. Tres es lo que cabe en el
#: presupuesto de contexto con un mínimo de pliego por expediente; con más, cada
#: uno llegaría al modelo con dos fragmentos y la comparación sería de títulos.
_MAX_EXPEDIENTES = 3


class ChatMessageDTO(BaseModel):
    """Mensaje del historial de conversación (multi-turno)."""

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=_MAX_HISTORY_CONTENT_LEN)


class AskRequest(BaseModel):
    """Cuerpo de la petición de preguntas en lenguaje natural."""

    question: str = Field(
        ..., min_length=3, max_length=_MAX_Q_LEN, description="Pregunta en lenguaje natural"
    )
    messages: list[ChatMessageDTO] | None = Field(
        default=None,
        max_length=_MAX_HISTORY_MESSAGES,
        description=(
            "Historial previo de la conversación (no incluye la pregunta actual). "
            "No se persiste en el servidor."
        ),
    )
    model: str = Field(
        # Mantener sincronizado con llm.client.DEFAULT_MODEL (lo comprueba
        # tests/test_llm_client.py).
        default="nvidia/nemotron-3.5-super-vl-120b-a12b",
        description="Modelo LLM a usar. Ver /api/v1/ask/models para modelos disponibles.",
    )
    top_k: int = Field(
        default=_DEFAULT_TOP_K,
        ge=1,
        le=_MAX_TOP_K,
        description=(
            "Número de licitaciones a recuperar como contexto. Se ignora si se envía id_externo."
        ),
    )
    # Los cuatro filtros tienen la forma de los de `SemanticSearchRequest`: el
    # Investigador manda el mismo objeto a sus dos modos, y con `str | None`
    # aquí preguntar con una CCAA o una tecnología marcadas era un 422.
    ccaa: list[str] = Field(
        default_factory=list,
        description=(
            "Filtra el contexto del corpus por CCAA (multi-valor). Solo aplica sin "
            "id_externo/ids_externos. Por compatibilidad acepta también una cadena, "
            "que se lee como CSV."
        ),
    )
    tecnologia: list[str] = Field(
        default_factory=list,
        description=(
            "Filtra el contexto del corpus por tecnología (multi-valor): el código se "
            "busca entre las tecnologías de cada licitación. Solo aplica sin "
            "id_externo/ids_externos. Por compatibilidad acepta también una cadena, "
            "que se lee como CSV."
        ),
    )
    fecha_desde: str | None = Field(
        default=None, description="Fecha de publicación desde (YYYY-MM-DD)"
    )
    fecha_hasta: str | None = Field(
        default=None, description="Fecha de publicación hasta (YYYY-MM-DD)"
    )
    interpretar: bool = Field(
        default=True,
        description=(
            "Lee los filtros que diga la propia pregunta (comunidad, importe, fechas, "
            "«abiertas») al recuperar el contexto del corpus, igual que "
            "`/search/semantic`. Solo aplica sin id_externo/ids_externos."
        ),
    )
    omitir: list[Filtro] = Field(
        default_factory=list,
        max_length=8,
        description="Filtros de la pregunta que no se aplican, como en `/search/semantic`.",
    )
    ficha: Ficha | None = Field(
        default=None,
        description=(
            "Los filtros de una respuesta de `/investigador/preguntar`: el contexto y las "
            "cifras salen de esos contratos, los mismos que enseña la lista, y no de buscar "
            "la pregunta. Manda sobre el resto de filtros. Solo aplica sin "
            "id_externo/ids_externos."
        ),
    )
    id_externo: str | None = Field(
        default=None,
        description=(
            "ID de una licitación específica: el contexto pasa a ser esa licitación "
            "(metadatos del anuncio + fragmentos de sus pliegos) en lugar del retrieval "
            "de corpus."
        ),
    )
    ids_externos: list[str] | None = Field(
        default=None,
        max_length=_MAX_EXPEDIENTES,
        description=(
            "F2.8 — hasta tres licitaciones para una pregunta cruzada (comparar). El "
            "contexto se reparte entre ellas —el presupuesto por expediente se reduce y "
            "se declara en `ask_meta`— y la respuesta cita cada dato con su expediente. "
            "Compatible con `id_externo`: si llegan los dos, `id_externo` va primero."
        ),
    )
    force: bool = Field(
        default=False,
        description=(
            "Salta la caché de respuestas y vuelve a preguntar al proveedor. "
            "Consume presupuesto: es para cuando la respuesta cacheada se sospecha mala, "
            "no el modo por defecto."
        ),
    )

    @field_validator("ccaa", "tecnologia", mode="before")
    @classmethod
    def _cadena_como_lista(cls, value: object) -> object:
        """La forma anterior del contrato (``str | None``) sigue valiendo.

        El OpenAPI la publicó así, y un cliente con API key que manda
        ``"ccaa": "Madrid"`` o ``null`` no puede empezar a recibir 422. La
        cadena se lee como CSV —la codificación multi-valor del resto de la
        API— y ``null`` como «sin filtro». Cualquier otra cosa la valida el tipo.
        """
        if value is None:
            return []
        if isinstance(value, str):
            return [v.strip() for v in value.split(",") if v.strip()]
        return value

    @model_validator(mode="after")
    def _limitar_expedientes(self) -> AskRequest:
        if len(self.expedientes()) > _MAX_EXPEDIENTES:
            raise ValueError(f"Como mucho {_MAX_EXPEDIENTES} expedientes por pregunta.")
        return self

    def expedientes(self) -> list[str]:
        """Los expedientes pedidos, sin vacíos ni repetidos, en orden."""
        vistos: list[str] = []
        for bruto in [self.id_externo, *(self.ids_externos or [])]:
            valor = (bruto or "").strip()
            if valor and valor not in vistos:
                vistos.append(valor)
        return vistos


class AskModelInfo(BaseModel):
    """Información sobre los modelos LLM disponibles."""

    models: list[str]
    default: str


class ResumenRequest(BaseModel):
    """Cuerpo de la petición de resumen IA de una licitación."""

    model: str = Field(
        # Mantener sincronizado con llm.client.DEFAULT_MODEL (lo comprueba
        # tests/test_llm_client.py).
        default="nvidia/nemotron-3.5-super-vl-120b-a12b",
        description="Modelo LLM a usar. Ver /api/v1/ask/models para modelos disponibles.",
    )
    force: bool = Field(
        default=False,
        description="Ignora el resumen cacheado y regenera con el proveedor LLM.",
    )
