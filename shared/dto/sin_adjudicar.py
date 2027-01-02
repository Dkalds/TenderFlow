"""Lo que se cerró sin adjudicar, y la convocatoria que parece volver a sacarlo."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict

from shared.dto.modificaciones import BaseImporte

#: ``desierto``: no hubo oferta admisible. ``desistimiento``: el órgano lo dejó por un
#: error del procedimiento. ``renuncia``: ya no le interesa contratar (LCSP, art. 152).
#: ``sin_adjudicar``: la fuente dice que no se adjudicó, y el motivo no es ninguno de esos.
MotivoSinAdjudicar = Literal["desierto", "desistimiento", "renuncia", "sin_adjudicar"]
#: El mismo, o ``anulada`` cuando la fuente solo dice que se anuló.
MotivoFallida = Literal["desierto", "desistimiento", "renuncia", "sin_adjudicar", "anulada"]


class LoteSinAdjudicar(BaseModel):
    """Un lote que nadie ganó, o el expediente entero si ``lote_numero`` es ``None``."""

    model_config = ConfigDict(extra="forbid")

    lote_numero: str | None = None
    motivo: MotivoSinAdjudicar
    #: ``YYYY-MM-DD`` de lo que la fuente feche: la resolución en PLACSP, el aviso en TED y
    #: la publicación en PSCP. No se enseña como «resuelto el…».
    fecha: str | None = None
    n_ofertas_recibidas: int | None = None


class ConvocatoriaAnterior(BaseModel):
    """Ninguna fuente publica el enlace: se deduce del órgano, el título y el presupuesto."""

    model_config = ConfigDict(extra="forbid")

    id_externo: str
    titulo: str
    motivo: MotivoFallida
    fecha_publicacion: str | None = None
    importe: float | None = None
    importe_tipo: BaseImporte
    #: El presupuesto de esta licitación en la misma base que ``importe``. ``None`` si no
    #: se pueden comparar.
    importe_actual: float | None = None
    #: Días entre la publicación y el fin de plazo de cada una.
    dias_de_plazo: int | None = None
    dias_de_plazo_actual: int | None = None
