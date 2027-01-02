"""La ficha de filtros del Investigador y lo que responde (spec 2026-12-30).

La IA solo rellena :class:`Ficha`; la consulta la hace ``db/``. Por eso es estricta: un
campo desconocido, un valor fuera de lista o unos límites cruzados no se ejecutan. La
``description`` de cada campo es la instrucción que lee la IA.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date
from typing import Annotated, Literal, Self

from pydantic import (
    AfterValidator,
    BaseModel,
    BeforeValidator,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
)

from config.keywords import TECH_CATEGORIAS
from shared.dto.primitivas import _reject_nul_bytes
from shared.geo import NUTS3_TO_CCAA, PROVINCIAS
from shared.procedimientos import PROCEDIMIENTOS

#: Los de ``services.organos_adscripcion.SECTORES``, que esta capa no puede importar.
Sector = Literal[
    "administracion_general",
    "defensa",
    "seguridad",
    "economia",
    "medio_ambiente",
    "vivienda",
    "sanidad",
    "cultura",
    "educacion",
    "proteccion_social",
    "transporte",
    "energia",
    "correos",
    "agua",
]
Situacion = Literal["admite_ofertas", "en_evaluacion", "adjudicada", "desierta", "anulada"]
SalidaFicha = Literal[
    "listado",
    "ranking_empresas",
    "ranking_organos",
    "recuento",
    "suma_adjudicado",
    "suma_presupuesto",
    "baja_media",
    "media_adjudicado",
    "media_ofertas",
]
OrdenFicha = Literal["recientes", "importe", "baja", "plazo", "vencimiento"]

_CCAA = tuple(dict.fromkeys(NUTS3_TO_CCAA.values()))


def _de_la_lista(valores: Iterable[str]) -> tuple[AfterValidator, object]:
    """Validador y esquema de una lista cerrada que sale de un catálogo, no de un ``Literal``."""
    validos = list(valores)

    def comprobar(valor: str) -> str:
        if valor not in validos:
            raise ValueError("no está en la lista")
        return valor

    return AfterValidator(comprobar), Field(json_schema_extra={"enum": list(validos)})


def _grupo_cpv(valor: object) -> object:
    """«72000000-5» es todo el grupo 72: los ceros del final no dicen nada, y el dígito de
    control tampoco."""
    if not isinstance(valor, str):
        return valor
    codigo = valor.strip().split("-")[0]
    return codigo.rstrip("0").ljust(min(len(codigo), 2), "0")


_v_tec, _f_tec = _de_la_lista(TECH_CATEGORIAS)
_v_ccaa, _f_ccaa = _de_la_lista(_CCAA)
_v_prov, _f_prov = _de_la_lista(PROVINCIAS)
_v_proc, _f_proc = _de_la_lista(PROCEDIMIENTOS)

# Los límites van pegados a ``str``: detrás de ``SafeStr`` se comprueban antes de recortar
# y un nombre de solo espacios pasaba.
_Texto = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=1, max_length=120),
    BeforeValidator(_reject_nul_bytes),
]
_Textos = Annotated[tuple[_Texto, ...], Field(max_length=20)]
_Tecnologia = Annotated[str, _v_tec, _f_tec]
_Comunidad = Annotated[str, _v_ccaa, _f_ccaa]
_Provincia = Annotated[str, _v_prov, _f_prov]
_Procedimiento = Annotated[str, _v_proc, _f_proc]
_Euros = Annotated[float, Field(ge=0, allow_inf_nan=False)]
_Baja = Annotated[float, Field(ge=-100, le=100)]
_Peso = Annotated[float, Field(ge=0, le=100)]
#: «Sin tope» se dice dejando el campo vacío, no con el año 9999.
_Dia = Annotated[date, Field(ge=date(1990, 1, 1), le=date(2100, 12, 31))]
_Ofertas = Annotated[int, Field(ge=0, le=100_000)]
_Meses = Annotated[float, Field(ge=0, le=1_200)]
_Cpv = Annotated[str, StringConstraints(pattern=r"^[0-9]{2,8}$"), BeforeValidator(_grupo_cpv)]


class Ficha(BaseModel):
    """Los filtros de una pregunta. Todos se cumplen a la vez; en una lista basta uno."""

    model_config = ConfigDict(extra="forbid", frozen=True)

    tecnologias: Annotated[tuple[_Tecnologia, ...], Field(max_length=20)] = Field(
        default=(), description="Tecnología o fabricante, por su código."
    )
    texto: _Textos = Field(
        default=(),
        description=(
            "Lo que se compra, cuando ninguna tecnología de la lista lo cubre: palabras o "
            "frases que deben salir en el título o la descripción. Varias son alternativas."
        ),
    )
    cpv: Annotated[tuple[_Cpv, ...], Field(max_length=20)] = Field(
        default=(),
        description=(
            "Código CPV, solo si la persona escribe el número. El de un grupo incluye lo que "
            "cuelga de él."
        ),
    )
    organos: _Textos = Field(
        default=(),
        description=(
            "Organismo comprador concreto, por su nombre o sus siglas (INTA, Ayuntamiento de "
            "Sevilla). Incluye lo que depende de él. Varios son alternativas."
        ),
    )
    organos_excluir: _Textos = Field(
        default=(), description="Organismos que no deben salir, por su nombre."
    )
    ministerio: _Texto | None = Field(
        default=None, description="Ministerio del que depende el comprador, con sus sociedades."
    )
    sector: Sector | None = Field(
        default=None, description="A qué se dedica el comprador (sanidad = hospitales, salud…)."
    )
    empresas: _Textos = Field(
        default=(),
        description="Empresa adjudicataria, por la parte de su nombre que la distingue.",
    )
    adjudicataria: Literal["ute", "pyme"] | None = Field(
        default=None,
        description=(
            "Qué es la ganadora. ute: una unión temporal de empresas. pyme: una pequeña o "
            "mediana empresa. Para las que no lo son no hay valor: déjalo vacío."
        ),
    )
    ccaa: Annotated[tuple[_Comunidad, ...], Field(max_length=20)] = Field(
        default=(),
        description=(
            "Comunidad autónoma, como lugar. Su gobierno (Junta de Andalucía, Gobierno de "
            "Canarias) va en organos."
        ),
    )
    provincia: Annotated[tuple[_Provincia, ...], Field(max_length=20)] = Field(
        default=(), description="Provincia o isla; las de una sola provincia van en ccaa."
    )
    procedimiento: Annotated[tuple[_Procedimiento, ...], Field(max_length=20)] = Field(
        default=(),
        description="Código del procedimiento: "
        + "; ".join(f"{c} {p.etiqueta}" for c, p in PROCEDIMIENTOS.items()),
    )
    situacion: Situacion | None = Field(
        default=None,
        description=(
            "admite_ofertas: plazo abierto hoy. en_evaluacion: el anuncio dice que se "
            "están valorando las ofertas. "
            "adjudicada: ya tiene ganador. desierta: se resolvió sin que nadie se la llevara. "
            "anulada: desistida o anulada. Estas dos no tienen fecha de adjudicación: sus "
            "fechas son las de publicación."
        ),
    )
    presupuesto_min: _Euros | None = Field(
        default=None, description="Presupuesto de licitación mínimo, en euros sin IVA."
    )
    presupuesto_max: _Euros | None = Field(default=None, description="Presupuesto máximo.")
    adjudicado_min: _Euros | None = Field(
        default=None, description="Importe adjudicado mínimo, en euros."
    )
    adjudicado_max: _Euros | None = Field(default=None, description="Importe adjudicado máximo.")
    baja_min: _Baja | None = Field(
        default=None,
        description=(
            "Baja mínima en porcentaje: cuánto menos que el presupuesto se adjudicó (bajada, "
            "descuento). Negativa si se adjudicó por encima."
        ),
    )
    baja_max: _Baja | None = Field(default=None, description="Baja máxima en porcentaje.")
    tarifa_min: _Euros | None = Field(
        default=None, description="Tarifa máxima por hora que fija el pliego: desde, en euros."
    )
    tarifa_max: _Euros | None = Field(default=None, description="Tarifa por hora: hasta.")
    perfiles: _Textos = Field(
        default=(), description="Perfil profesional de la tarifa (jefe de proyecto, consultor)."
    )
    ofertas_min: _Ofertas | None = Field(
        default=None, description="Ofertas recibidas, mínimo. Una sola oferta: mínimo y máximo 1."
    )
    ofertas_max: _Ofertas | None = Field(default=None, description="Ofertas recibidas, máximo.")
    peso_precio_min: _Peso | None = Field(
        default=None, description="Peso del precio en la valoración, en puntos sobre 100: mínimo."
    )
    peso_precio_max: _Peso | None = Field(default=None, description="Peso del precio: máximo.")
    duracion_min: _Meses | None = Field(
        default=None,
        description=(
            "Lo que dura el contrato, en meses, sin prórrogas: mínimo, incluido. Tres años o más "
            "es 36; más de tres años, 37, porque los de tres no entran."
        ),
    )
    duracion_max: _Meses | None = Field(
        default=None,
        description=(
            "Lo que dura el contrato, en meses: máximo, incluido. Hasta un año es 12; menos de un "
            "año, 11."
        ),
    )
    publicada_desde: _Dia | None = Field(
        default=None, description="Publicada desde este día, incluido."
    )
    publicada_hasta: _Dia | None = Field(default=None, description="Publicada hasta, incluido.")
    adjudicada_desde: _Dia | None = Field(
        default=None, description="Adjudicada desde este día, incluido."
    )
    adjudicada_hasta: _Dia | None = Field(default=None, description="Adjudicada hasta, incluido.")
    cierra_desde: _Dia | None = Field(
        default=None, description="El plazo para presentar ofertas cierra desde este día."
    )
    cierra_hasta: _Dia | None = Field(default=None, description="El plazo cierra hasta este día.")
    vence_desde: _Dia | None = Field(
        default=None, description="El contrato en marcha vence desde este día (renovaciones)."
    )
    vence_hasta: _Dia | None = Field(default=None, description="El contrato vence hasta este día.")
    salida: SalidaFicha = Field(
        default="listado",
        description=(
            "Qué se pide: contratos (listado), quién gana más (ranking_empresas), quién compra "
            "más (ranking_organos) o una cifra: cuántos (recuento), cuánto se adjudicó o gastó "
            "(suma_adjudicado), cuánto se licitó (suma_presupuesto), la baja media "
            "(baja_media, con fechas de adjudicación), el importe medio de un contrato "
            "(media_adjudicado) o cuántas ofertas recibe de media (media_ofertas)."
        ),
    )
    medida: Literal["contratos", "importe"] = Field(
        default="contratos",
        description="En un ranking, si se ordena por número de contratos o por importe.",
    )
    por_anio: bool = Field(default=False, description="La cifra, separada por años.")
    orden: OrdenFicha = Field(
        default="recientes",
        description=(
            "Orden del listado. recientes: lo último primero. importe y baja: de mayor a menor. "
            "plazo y vencimiento: lo que antes acaba, primero."
        ),
    )

    @model_validator(mode="before")
    @classmethod
    def _sin_nulos(cls, datos: object) -> object:
        """La IA escribe ``null`` en lo que no usa; en una lista es lo mismo que no ponerlo."""
        if isinstance(datos, dict):
            return {k: v for k, v in datos.items() if v is not None}
        return datos

    @model_validator(mode="after")
    def _limites_en_orden(self) -> Self:
        for campo in type(self).model_fields:
            for abajo, arriba in (("_min", "_max"), ("_desde", "_hasta")):
                if not campo.endswith(abajo):
                    continue
                desde = getattr(self, campo)
                hasta = getattr(self, campo.removesuffix(abajo) + arriba)
                if desde is not None and hasta is not None and desde > hasta:
                    raise ValueError(f"{campo} supera a su límite")
        return self


_Frase = Annotated[
    str,
    StringConstraints(strip_whitespace=True, min_length=3, max_length=500),
    BeforeValidator(_reject_nul_bytes),
]


class PreguntaIn(BaseModel):
    """Una frase, o una ficha ya corregida. Con frase, la ficha es la que está en pantalla.

    Con la ficha sola, las frases anteriores no se vuelven a leer: solo dicen qué condiciones
    siguen sin tenerse en cuenta."""

    model_config = ConfigDict(extra="forbid")

    frase: _Frase | None = None
    anteriores: list[_Frase] = Field(default_factory=list, max_length=5)
    ficha: Ficha | None = None
    desde: int = Field(default=0, ge=0, le=10_000)
    limite: int = Field(default=50, ge=1, le=100)

    @model_validator(mode="after")
    def _algo_que_responder(self) -> Self:
        if self.frase is None and self.ficha is None:
            raise ValueError("Falta la frase o la ficha")
        return self


Duda = Literal["tecnologia_posible", "iva_desconocido", "varias_adjudicaciones"]


class TarifaLeida(BaseModel):
    """Tarifa máxima por hora que la IA leyó en el pliego, con su cita."""

    perfil: str
    eur_hora: float
    documento_id: int | None
    pagina: int | None


class ContratoEncontrado(BaseModel):
    id_externo: str
    titulo: str | None
    organo: str | None
    estado: str | None
    ccaa: str | None
    fecha_publicacion: str | None
    fecha_limite: str | None
    fecha_adjudicacion: str | None
    vence: str | None
    adjudicatarias: list[str]
    presupuesto: float | None
    adjudicado: float | None
    #: La del lote que casa, o la mayor confirmada; con el presupuesto y lo adjudicado
    #: **de ese lote**, que no son los del contrato.
    baja_pct: float | None
    baja_base: float | None = None
    baja_adjudicado: float | None = None
    tarifa: TarifaLeida | None = None
    #: Vacía = comprobado.
    dudas: list[Duda] = Field(default_factory=list)


class FilaRanking(BaseModel):
    clave: str
    nombre: str
    contratos: int
    #: Adjudicado. En un ranking de órganos, lo que han adjudicado ellos.
    importe: float | None


class ResumenRanking(BaseModel):
    """De dónde salen los primeros de un ranking."""

    contratos: int
    #: Los que tienen alguna adjudicación con nombre. Con organismos, todos.
    con_nombre: int
    #: Cuántas empresas u organismos hay, y lo que suman sus ``contratos``: uno de una UTE
    #: cuenta en cada socio.
    nombres: int
    participaciones: int
    #: Quien va primero por la otra medida.
    primero_por_la_otra: FilaRanking | None = None


class Cifra(BaseModel):
    #: ``None``: todo el periodo.
    anio: int | None
    valor: float | None
    #: Los que entran en ``valor``: en una suma, los que traen el importe.
    contratos: int


TipoAviso = Literal[
    "organismos_sin_clasificar",
    "tecnologia_posible",
    "baja_no_calculable",
    "baja_dudosa",
    "avisos_agregados",
    "pliegos_leidos",
    "posibles_repetidos",
    "sin_fecha",
    "presupuesto_no_declarado",
    "duracion_desconocida",
    "pyme_desconocida",
    "desierta_desconocida",
    "desierta_en_parte",
]


class AvisoInvestigador(BaseModel):
    """Lo que la respuesta no cubre, siempre con un número."""

    tipo: TipoAviso
    n: int
    de: int | None = None


#: Lo que se pide y aún no se puede filtrar. Lista cerrada para contarlo sin guardar la frase.
Asunto = Literal[
    "texto_del_pliego",
    "requisitos_y_solvencia",
    "prorrogas_y_modificados",
    "comparar_expedientes",
    "datos_de_mi_organizacion",
    "otro",
]


#: Lo que la frase pide y la ficha no lleva, aunque sí haya qué enseñar. Lista cerrada por lo
#: mismo que :data:`Asunto`.
SinCubrir = Literal[
    "requisitos",
    "ute",
    "pymes",
    "lotes",
    "competidores",
    "cuota",
    "mi_empresa",
    "poblacion",
    "prorrogas",
    "modificados",
    "fondos_europeos",
    "subcontratacion",
    "desiertas",
    "duracion",
    "media",
    "cpv",
]


class RespuestaInvestigador(BaseModel):
    #: ``palabras``: no hay ficha que ejecutar; la pantalla busca con ``/search/semantic``.
    salida: Literal["resultado", "sin_datos", "no_cubierto", "palabras"]
    motivo: str | None = None
    asunto: Asunto | None = None
    ficha: Ficha | None = None
    #: La frase se entendía sola y no parte de la ficha que había en pantalla.
    otra_pregunta: bool = False
    contratos: list[ContratoEncontrado] = Field(default_factory=list)
    total: int = 0
    dudosos: list[ContratoEncontrado] = Field(default_factory=list)
    total_dudosos: int = 0
    #: Lo más parecido cuando nada llega al límite pedido.
    cercanos: list[ContratoEncontrado] = Field(default_factory=list)
    ranking: list[FilaRanking] = Field(default_factory=list)
    resumen_ranking: ResumenRanking | None = None
    cifras: list[Cifra] = Field(default_factory=list)
    avisos: list[AvisoInvestigador] = Field(default_factory=list)
    #: Organismos que entraron por ministerio, sector o nombre.
    organismos: list[str] = Field(default_factory=list)
    #: Nombres pedidos que no están en ningún contrato.
    sin_resolver: list[str] = Field(default_factory=list)
    #: Condiciones de la frase, o de las anteriores, que no se han tenido en cuenta.
    sin_cubrir: list[SinCubrir] = Field(default_factory=list)


class CribaIn(BaseModel):
    """La ficha que se dibuja y otras que solo se cuentan: la misma con menos filtros."""

    model_config = ConfigDict(extra="forbid")

    ficha: Ficha | None = None
    pasos: list[Ficha] = Field(default_factory=list, max_length=12)


class RepartoSector(BaseModel):
    #: ``None``: el organismo está sin clasificar.
    sector: Sector | None
    #: Los que cumplen todo menos el sector y la baja.
    contratos: int
    #: Los que además cumplen la baja, comprobada.
    cumplen: int


class PuntoContrato(BaseModel):
    """Un contrato en el dibujo: solo el dato que lo coloca."""

    id_externo: str
    #: Sin él cuando son tantos que el punto no se puede señalar.
    titulo: str | None
    organo: str | None = None
    baja_pct: float | None = None
    #: En un vencimiento, lo adjudicado; en una suma, lo que pone en ella.
    importe: float | None = None
    vence: str | None = None
    anio: int | None = None
    duda: Duda | None = None


class MesVencimiento(BaseModel):
    #: ``AAAA-MM``.
    mes: str
    #: Sin los dudosos.
    contratos: int
    #: Lo adjudicado en ellos.
    importe: float | None


class Criba(BaseModel):
    #: Cuántos cumplen cada paso, en su orden. ``None``: no dio tiempo a contarlo.
    pasos: list[int | None] = Field(default_factory=list)
    sectores: list[RepartoSector] = Field(default_factory=list)
    #: Uno por contrato, con baja, vencimiento o importe según lo que se pregunta. En una suma
    #: por años, uno por contrato y año.
    puntos: list[PuntoContrato] = Field(default_factory=list)
    #: Cuántos serían con uno por contrato: por importe, ``puntos`` trae solo los mayores.
    total_puntos: int = 0
    #: Cuántos contratos vale cada punto, si son demasiados para uno por contrato.
    cada: int = 1
    meses: list[MesVencimiento] = Field(default_factory=list)
    #: Lo adjudicado en los que vencen entre las dos fechas pedidas, sin los dudosos. ``None``
    #: si falta alguna o se salen de los meses dibujados.
    importe_pedido: float | None = None
