"""Lo que responde «Mi perfil»."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

from services.analytics.para_ti import Estado
from services.analytics.scoring import MotivoFuera
from shared.dto import OrganizationCertification, OrganizationReferencia


class ScoringPreviewItem(BaseModel):
    """Una oportunidad en la vista previa de un perfil que aún no se ha guardado.

    Lleva las dos puntuaciones a la vez —la del perfil de prueba y la del
    guardado— porque lo que el usuario necesita ver es el salto, y calcularlo
    en el cliente con dos peticiones compararía dos universos distintos si
    entre una y otra entrara una ingesta.
    """

    id_externo: str
    titulo: str | None = None
    organo_contratacion: str | None = None
    importe: float | None = None
    fecha_limite: str | None = None
    score: int = Field(description="Score con el perfil de prueba.")
    band: str = Field(description="Banda con el perfil de prueba.")
    posicion: int = Field(ge=1, description="Puesto con el perfil de prueba; 1 es la primera.")
    score_actual: int = Field(description="Score con el perfil guardado (o los pesos globales).")
    posicion_actual: int = Field(ge=1, description="Puesto con el perfil guardado.")


class PrimeraParaTi(BaseModel):
    """Una de las primeras para ti con el perfil de prueba."""

    id_externo: str
    titulo: str | None = None
    organo_contratacion: str | None = None
    importe: float | None = None
    fecha_limite: str | None = None
    score: int
    band: str
    posicion_actual: int | None = Field(
        description="Puesto entre las que son para ti con el perfil guardado; null si no lo es."
    )


class PuntoDelPerfil(BaseModel):
    """Una licitación abierta, lo justo para dibujarla."""

    id_externo: str
    importe: float | None
    score: int
    encaje: Estado


class BandasParaTi(BaseModel):
    """Cuántas de las que son para ti caen en cada banda."""

    caliente: int = 0
    atractiva: int = 0
    tibia: int = 0
    descarte: int = 0


class PalabraDelPerfil(BaseModel):
    termino: str
    abiertas: int = Field(description="Abiertas que la llevan, sean para ti o no.")
    solo: int = Field(description="Las que son para ti únicamente por esta palabra.")
    con_alerta: bool = Field(description="Hay una alerta activa con esta palabra.")


class CpvDelPerfil(BaseModel):
    codigo: str
    nombre: str | None = Field(description="Nombre oficial, o el del grupo que lo contiene.")
    abiertas: int


class PalabraConCuenta(BaseModel):
    termino: str
    licitaciones: int


class ComunidadParaTi(BaseModel):
    ccaa: str
    para_ti: int


class ImporteDeOrgano(BaseModel):
    organo_contratacion: str | None
    importe: float


class Hallazgo(BaseModel):
    """Algo del perfil que conviene afinar, y con qué."""

    codigo: Literal["palabra_amplia", "importe_max_corto", "palabra_sin_abiertas"]
    termino: str
    cuenta: int = Field(
        description=(
            "`palabra_amplia`: las que son para ti solo por ella. `importe_max_corto`: las que "
            "deja fuera el máximo. `palabra_sin_abiertas`: las que salieron en el último año."
        )
    )
    subir_a: float | None = Field(
        default=None, description="Máximo que las recuperaría; null es quitarlo."
    )
    ejemplos: list[ImporteDeOrgano] = Field(default_factory=list)


class Sugerencias(BaseModel):
    anadir: list[PalabraConCuenta] = Field(
        default_factory=list,
        description="Palabras de las fichas que has abierto, con cuántas hay abiertas.",
    )
    apartar: list[PalabraConCuenta] = Field(
        default_factory=list,
        description="Palabras de lo que ahora es para ti, con cuántas quitarían.",
    )


class ScoringPreview(BaseModel):
    """Cómo quedaría el Radar con un perfil de prueba, frente a cómo está hoy."""

    opportunities: list[ScoringPreviewItem] = Field(
        default_factory=list,
        description="Las primeras con el perfil de prueba, en ese orden.",
    )
    salen: list[ScoringPreviewItem] = Field(
        default_factory=list,
        description=(
            "Las que hoy están entre las primeras y con el perfil de prueba dejan de "
            "estarlo, en su orden actual."
        ),
    )
    total_scored: int = Field(default=0, description="Tamaño del universo puntuado.")
    afinidad_origen: str = Field(
        default="ninguno",
        description="Con qué se comparó la afinidad de la prueba: perfil | organizacion | ninguno",
    )
    para_ti: int = Field(
        default=0,
        description=(
            "Las que encajan con el perfil: una de sus palabras o CPV, en sus comunidades, "
            "dentro de su importe y sin ninguna palabra apartada."
        ),
    )
    bandas: BandasParaTi = Field(default_factory=BandasParaTi)
    primeras: list[PrimeraParaTi] = Field(
        default_factory=list, description="Las primeras para ti; a igual score, la de más importe."
    )
    puntos: list[PuntoDelPerfil] = Field(default_factory=list, description="El universo entero.")
    palabras: list[PalabraDelPerfil] = Field(default_factory=list)
    cpvs: list[CpvDelPerfil] = Field(default_factory=list)
    excluidas: list[PalabraConCuenta] = Field(default_factory=list)
    comunidades: list[ComunidadParaTi] = Field(
        default_factory=list, description="Para ti en cada comunidad, las que tienen alguna."
    )
    sin_comunidad: int = Field(default=0, description="Para ti y sin comunidad publicada.")
    chequeo: list[Hallazgo] = Field(default_factory=list)
    sugerencias: Sugerencias = Field(default_factory=Sugerencias)


class ArregloDelPerfil(BaseModel):
    """El primer cambio que le falta a la licitación para ser para ti. Puede no bastar solo."""

    campo: Literal["palabra", "cpv", "ccaa", "importe_max", "importe_min", "excluida"]
    valor: str | float | None = Field(
        description="Lo que se añade o, en `excluida`, se quita. Un importe null quita el límite."
    )


class EncajeLicitacion(BaseModel):
    """Por qué una licitación es para ti o no con un perfil."""

    id_externo: str
    titulo: str | None
    organo_contratacion: str | None
    importe: float | None
    fecha_limite: str | None
    ccaa: str | None
    score: int
    band: str
    desglose: dict[str, float]
    pesos: dict[str, int]
    encaje: Estado
    palabras: list[str] = Field(description="Las tuyas que lleva.")
    cpvs: list[str] = Field(description="Los tuyos en los que cae.")
    excluida: str | None = Field(description="La que no quieres ver y lleva.")
    arreglo: ArregloDelPerfil | None
    fuera: MotivoFuera | None = Field(
        description="Por qué no puede salir en tu Radar sea cual sea el perfil."
    )


class _DeContratos(BaseModel):
    contratos: int
    marcada: bool = Field(description="Va en el perfil propuesto; el resto solo se ofrece.")


class PalabraDeContratos(_DeContratos):
    termino: str


class CpvDeContratos(_DeContratos):
    codigo: str
    nombre: str | None


class ComunidadDeContratos(_DeContratos):
    ccaa: str


class TecnologiaDeContratos(BaseModel):
    tecnologia: str
    contratos: int


class PropuestaDePerfil(BaseModel):
    """Un perfil sacado de los contratos públicos que una empresa ha ganado."""

    empresa: str
    nif: str | None
    contratos: int = Field(description="0 si no consta ninguno de tecnología.")
    importe_adjudicado: float
    organismos: int
    desde: int | None = Field(description="Año de la primera adjudicación que consta.")
    tecnologias: list[TecnologiaDeContratos] = Field(
        description="Todas las que admite el ámbito de una organización, de más a menos contratos."
    )
    palabras: list[PalabraDeContratos]
    cpvs: list[CpvDeContratos]
    comunidades: list[ComunidadDeContratos]
    importe_min: float | None
    importe_max: float | None
    es_pyme: bool | None = Field(
        description="Lo que dice su contrato más reciente que lo diga; null si ninguno."
    )
    referencias: list[OrganizationReferencia] = Field(
        description="Las de más importe de los tres últimos años, diez como mucho."
    )
    certificaciones: list[OrganizationCertification] = Field(
        description="ENS en vigor según el registro del CCN, uno por categoría. Solo por NIF."
    )
    domicilio: str | None = Field(description="Del mismo registro. Solo por NIF.")
