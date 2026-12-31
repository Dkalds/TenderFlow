"""DTOs de captura (tareas, adjuntos, kit, go/no-go y «mi baja») para ``/pursuits``."""

from __future__ import annotations

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field


class _EsfuerzoTarea(BaseModel):
    # Como `PursuitUpdate`: si no, reenviar la próxima acción derivada parecía un cambio.
    model_config = ConfigDict(str_strip_whitespace=True)

    horas_estimadas: float | None = Field(default=None, gt=0, le=10000, multiple_of=0.01)
    dependencias: list[Annotated[int, Field(gt=0, le=2147483647)]] | None = Field(
        default=None, max_length=100, description="Tareas previas de la misma oferta; [] las quita."
    )


class PursuitTaskCreate(_EsfuerzoTarea):
    """Alta de una tarea. `vence` es `YYYY-MM-DD` o ausente."""

    titulo: str = Field(..., min_length=1, max_length=300)
    responsable_user_id: int | None = Field(default=None, ge=1)
    vence: str | None = Field(default=None, max_length=10)


class PursuitTaskPatch(_EsfuerzoTarea):
    """Cambios sobre una tarea. Ausente = no tocar.

    `limpiar_responsable` y `limpiar_vence` existen porque `null` ya significa
    «no tocar»: sin ellos, quitarle la fecha a una tarea sería imposible, o bien
    no mandarla la borraría sin querer.
    """

    titulo: str | None = Field(default=None, min_length=1, max_length=300)
    responsable_user_id: int | None = Field(default=None, ge=1)
    vence: str | None = Field(default=None, max_length=10)
    estado: str | None = Field(
        default=None, description="pendiente | en_curso | hecha | descartada"
    )
    limpiar_responsable: bool = False
    limpiar_vence: bool = False
    limpiar_horas: bool | None = None


class PursuitTaskOut(BaseModel):
    horas_estimadas: float | None = None
    dependencias: list[int] = Field(default_factory=list)
    id: int
    pursuit_id: int
    organization_id: int
    titulo: str
    responsable_user_id: int | None = None
    responsable_name: str | None = None
    vence: str | None = None
    estado: str
    created_at: str
    updated_at: str


class PursuitAttachmentOut(BaseModel):
    """Un adjunto propio. **Nunca** lleva la `blob_key`.

    La clave del objeto es una coordenada interna del bucket: publicarla
    invitaría a construir URLs a mano contra el almacen, que es justo lo que el
    enlace firmado de `GET /pursuits/adjuntos/{id}/enlace` evita.
    """

    id: int
    pursuit_id: int
    organization_id: int
    filename: str
    content_type: str
    size_bytes: int
    sha256: str
    uploaded_by_user_id: int | None = None
    uploaded_by_name: str | None = None
    #: Opt-in del RAG por adjunto (C6.3). `false` mientras nadie lo levante.
    indexable: bool = False
    #: Dónde va su indexado (ADR-040); `null` mientras no sea indexable.
    #: `unsupported` y `sin_texto` no son fallos: de ese fichero no sale texto.
    index_status: Literal["pending", "indexed", "error", "unsupported", "sin_texto"] | None = None
    #: Por qué no se indexó, en palabras para quien lo subió.
    index_error: str | None = None
    created_at: str


class PursuitAttachmentLink(BaseModel):
    """Ruta firmada de descarga y el instante en que deja de valer (epoch)."""

    path: str
    expira_en: int


class PursuitAttachmentFromLibraryIn(BaseModel):
    documento_id: int = Field(ge=1)


class PursuitAttachmentIndexableIn(BaseModel):
    indexable: bool


class TipoAdjuntoOut(BaseModel):
    """Un tipo de la lista blanca y las extensiones que le corresponden."""

    content_type: str
    extensiones: list[str]


class PursuitAttachmentPolicy(BaseModel):
    """Lo que la consola necesita saber antes de ofrecer «Subir adjunto».

    Sale de las mismas constantes con las que el servidor valida la subida: la
    pantalla no lleva su propia copia de la lista blanca ni del tope, y un
    entorno sin almacén lo dice aquí en vez de con un 503 tras enviar el fichero.
    """

    almacen_disponible: bool
    max_bytes: int
    tipos: list[TipoAdjuntoOut]
    #: Documentos que una organización puede tener indexados a la vez (ADR-040).
    #: `0`: el indexado está apagado en este entorno.
    indexado_max_documentos: int = 0
    #: Tamaño máximo de un fichero para poder indexarse.
    indexado_max_bytes: int = 0
    #: Tipos de los que se sabe extraer texto; los demás se adjuntan, no se indexan.
    indexado_tipos: list[str] = Field(default_factory=list)


class GoNoGoCriterioOut(BaseModel):
    criterio: str
    etiqueta: str
    invertido: bool
    peso: float | None = None
    puntuacion: int | None = None
    motivo: str | None = None
    author_name: str | None = None


class GoNoGoWeightsOut(BaseModel):
    organization_id: int
    umbral: float
    criterios: list[GoNoGoCriterioOut]


class GoNoGoWeightsIn(BaseModel):
    """Pesos por criterio y corte. Lo ausente conserva su valor guardado."""

    pesos: dict[str, float]
    #: Desde qué media se recomienda ir, en la escala de las puntuaciones.
    umbral: float | None = Field(default=None, ge=1, le=5)


class GoNoGoScoreIn(BaseModel):
    criterio: str
    puntuacion: int = Field(..., ge=1, le=5)
    motivo: str | None = Field(default=None, max_length=1000)


class GoNoGoScoreOut(BaseModel):
    pursuit_id: int
    organization_id: int
    criterios: list[GoNoGoCriterioOut]
    total: float
    umbral: float
    recomendacion: str
    criterios_puntuados: int
    completa: bool
    decision: str | None = None
    discrepa: bool


class MiBajaSegmento(BaseModel):
    segmento: str
    clave: str
    n: int
    baja_propia_pct: float | None = None
    baja_mercado_pct: float | None = None
    contratos_mercado: int
    suficiente: bool
    delta_pct: float | None = None


class MiBajaOut(BaseModel):
    organization_id: int
    base: str
    ofertas_consideradas: int
    segmentos: list[MiBajaSegmento]


class KitItemBody(BaseModel):
    """Marcado (o desmarcado) de un documento del kit."""

    clave: str = Field(min_length=1, max_length=120)
    listo: bool
    huella: str | None = Field(default=None, pattern="^[a-f0-9]{64}$")


class KitResponsableBody(BaseModel):
    """Responsable de un documento del kit. Se guarda como tarea (C6.1)."""

    clave: str = Field(min_length=1, max_length=120)
    responsable_user_id: int = Field(ge=1)
    #: `YYYY-MM-DD`, o ausente para no fijar (ni tocar) el plazo.
    vence: str | None = Field(default=None, max_length=10)
