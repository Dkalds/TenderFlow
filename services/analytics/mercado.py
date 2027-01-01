"""Mercado: qué compra el sector público en tecnología, en un año y contra el anterior.

Una sola respuesta con todos los ámbitos (toda la tecnología, cada fabricante, cada tipo
de proyecto y los códigos CPV más usados): la pantalla cambia de uno a otro sin volver a
preguntar, y cada comparación entre ellos sale del mismo cálculo.

La ingesta deja hecho lo del año, que recorre dos de licitaciones y sus adjudicaciones.
Lo que está en plazo depende del día y se cuenta al pedirlo, sobre la misma lista que
enseña Licitaciones: el número de un enlace es el de la pantalla que abre.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable
from datetime import date, timedelta
from itertools import pairwise
from typing import Literal

from pydantic import BaseModel, Field, TypeAdapter

from config.keywords import TECH_LABEL_TIPO
from db.repositories.aggregates import AggregateRepository
from db.repositories.aggregates.mercado import (
    CORTES_IMPORTE,
    PREFIJO_CPV,
    TODO,
    CorteFila,
    EnPlazoFila,
    OfertasFila,
    OrganoMercadoFila,
    OtrasPlataformasFila,
    RecienteFila,
    TramoFila,
    VentanaMercado,
)
from observability.logging import get_logger
from services.classification import cpv_nombre, tecnologia_label
from services.precalculo import Precalculo
from shared.dates import hoy_peninsular

log = get_logger(__name__)

_repo = AggregateRepository()

#: Con menos licitaciones, o con menos contratos con sus ofertas o su baja, una mediana o
#: un porcentaje se mueven con cada caso: no se dan. La web lo dice en «Cómo se calcula».
MINIMO = 20
#: Cuántos órganos y cuántas licitaciones sueltas se nombran.
N_NOMBRADOS = 5
#: Días que faltan, como mucho, para lo que cierra pronto.
DIAS_PRONTO = 15

#: Una comunidad compra una tecnología más que la media si es al menos una de cada veinte
#: de las suyas y un 20 % más que en el conjunto.
_ESPECIALIDAD_CUOTA = 0.05
_ESPECIALIDAD_VECES = 1.2

GrupoMercado = Literal["todo", "fabricante", "proyecto", "cpv"]


class TramoPresupuesto(BaseModel):
    """Licitaciones con un presupuesto de ``desde`` (incluido) a ``hasta``."""

    desde: float | None = None
    hasta: float | None = None
    licitaciones: int = 0
    importe: float = 0.0


class TramoOfertas(BaseModel):
    """Contratos que recibieron ``desde`` ofertas o más, hasta el tramo siguiente."""

    desde: Literal[1, 2, 3, 5]
    contratos: int = 0
    baja_mediana: float | None = Field(
        default=None, description="Bajada típica del precio, en %. Nula si hay pocos casos."
    )


class OrganoMercado(BaseModel):
    organo: str
    licitaciones: int


class Especialidad(BaseModel):
    """La tecnología que una comunidad compra más que la media."""

    codigo: str
    nombre: str
    pct: float = Field(description="De sus licitaciones, en %.")
    pct_media: float = Field(description="De las de todas las comunidades, en %.")


class ComunidadMercado(BaseModel):
    ccaa: str
    anterior: int = 0
    actual: int = 0
    presupuesto_tipico: float | None = Field(
        default=None, description="Mediana sin IVA del último año. Nula si hay pocas."
    )
    contratos: int = 0
    una_oferta_pct: float | None = Field(
        default=None, description="Contratos con una sola oferta, en %. Nulo si hay pocos."
    )
    en_plazo: int = 0
    otras_plataformas: int = Field(
        default=0,
        description="Las del último año que solo están en la plataforma de la comunidad.",
    )
    incompleta: bool = Field(
        default=False,
        description="La mayoría está en su plataforma, que aún no cubre los dos años.",
    )
    especialidad: Especialidad | None = None
    organo_principal: OrganoMercado | None = None


class LicitacionReciente(BaseModel):
    id_externo: str
    titulo: str
    fecha_publicacion: str
    importe: float | None = None
    fuera_del_total: bool = Field(
        default=False, description="Llegó por una fuente que aún no cubre los dos años."
    )


class AmbitoMercado(BaseModel):
    """Una tecnología, un código CPV o toda la tecnología."""

    codigo: str
    nombre: str
    grupo: GrupoMercado
    anterior: int = 0
    actual: int = 0
    por_mes: list[int] = Field(description="Una por cada mes de `meses`.")
    sin_importe: int = 0
    sin_comunidad: int = 0
    presupuesto_p25: float | None = None
    presupuesto_tipico: float | None = Field(
        default=None, description="Mediana sin IVA del último año. Nula si hay pocas."
    )
    presupuesto_p75: float | None = None
    tramos: list[TramoPresupuesto]
    contratos: int = Field(default=0, description="Adjudicados en los dos años, con sus ofertas.")
    una_oferta_pct: float | None = None
    ofertas: list[TramoOfertas]
    baja_mediana: float | None = None
    organos: int = 0
    organos_principales: list[OrganoMercado] = Field(default_factory=list)
    comunidades: list[ComunidadMercado] = Field(default_factory=list)
    en_plazo: int = 0
    cierran_pronto: int = 0
    recientes: list[LicitacionReciente] = Field(
        default_factory=list, description="Solo si son tan pocas que no hay cifras que dar."
    )
    recientes_fuera: int = Field(
        default=0, description="Cuántas llegaron por una fuente que no cuenta en el total."
    )


class MercadoResult(BaseModel):
    desde: date = Field(description="Primer día del último año.")
    hasta: date = Field(description="Último día del último año.")
    meses: list[str] = Field(description="Los 24 meses (`AAAA-MM`); el último año, los 12 finales.")
    con_fabricante: int = Field(description="Licitaciones del año que nombran un fabricante.")
    cierre_pronto: date | None = Field(
        default=None, description="`cierran_pronto` cuenta las que cierran antes de este día."
    )
    ambitos: list[AmbitoMercado] = Field(description="Toda la tecnología va la primera.")


#: Las comunidades de cada ámbito, por nombre.
_Comunidades = defaultdict[str, dict[str, ComunidadMercado]]


def ventana(hoy: date) -> VentanaMercado:
    """Doce meses enteros y los doce de antes. El último día del mes ya lo da por acabado."""
    hasta = (hoy + timedelta(days=1)).replace(day=1)
    return VentanaMercado(
        hasta.replace(year=hasta.year - 2), hasta.replace(year=hasta.year - 1), hasta
    )


def _meses(v: VentanaMercado) -> list[str]:
    primero = v.desde.year * 12 + v.desde.month - 1
    return [f"{m // 12}-{m % 12 + 1:02d}" for m in range(primero, primero + 24)]


def _ambito(codigo: str, nombre: str, grupo: GrupoMercado) -> AmbitoMercado:
    limites = (None, *CORTES_IMPORTE, None)
    return AmbitoMercado(
        codigo=codigo,
        nombre=nombre,
        grupo=grupo,
        por_mes=[0] * 24,
        tramos=[TramoPresupuesto(desde=desde, hasta=hasta) for desde, hasta in pairwise(limites)],
        ofertas=[TramoOfertas(desde=n) for n in (1, 2, 3, 5)],
    )


def _ambito_de(codigo: str) -> AmbitoMercado | None:
    """El ámbito de un código de las consultas, o ``None`` si ya no está en el diccionario."""
    if codigo == TODO:
        return _ambito(TODO, "Toda la tecnología", "todo")
    if codigo.startswith(PREFIJO_CPV):
        cpv = codigo.removeprefix(PREFIJO_CPV)
        return _ambito(cpv, cpv_nombre(cpv) or cpv, "cpv")
    match TECH_LABEL_TIPO.get(codigo):
        case "fabricante":
            return _ambito(codigo, tecnologia_label(codigo), "fabricante")
        case "categoria":
            return _ambito(codigo, tecnologia_label(codigo), "proyecto")
        case None:
            return None


def _pct(parte: int, total: int) -> float | None:
    return round(100 * parte / total, 1) if total >= MINIMO else None


def _poner_cortes(
    ambitos: dict[str, AmbitoMercado],
    comunidades: _Comunidades,
    cortes: Iterable[CorteFila],
    meses: list[str],
) -> None:
    for f in cortes:
        codigo, valor = f["codigo"], f["valor"]
        if codigo not in ambitos:
            nuevo = _ambito_de(codigo)
            if nuevo is None:
                continue
            ambitos[codigo] = nuevo
        a = ambitos[codigo]
        hay_presupuesto = f["con_importe"] >= MINIMO
        if f["corte"] == "total":
            a.anterior, a.actual, a.organos = f["anterior"], f["actual"], f["organos"]
            a.sin_importe = f["actual"] - f["con_importe"]
            if hay_presupuesto:
                a.presupuesto_p25, a.presupuesto_p75 = f["p25"], f["p75"]
                a.presupuesto_tipico = f["p50"]
        elif valor is None:
            a.sin_comunidad = f["actual"]
        elif f["corte"] == "mes":
            a.por_mes[meses.index(valor)] = f["anterior"] + f["actual"]
        elif a.grupo != "cpv":
            comunidades[codigo][valor] = ComunidadMercado(
                ccaa=valor,
                anterior=f["anterior"],
                actual=f["actual"],
                presupuesto_tipico=f["p50"] if hay_presupuesto else None,
            )


def _poner_ofertas(
    ambitos: dict[str, AmbitoMercado], comunidades: _Comunidades, ofertas: Iterable[OfertasFila]
) -> None:
    for o in ofertas:
        a = ambitos.get(o["codigo"])
        if a is None:
            continue
        baja = o["baja_mediana"] if o["con_baja"] >= MINIMO else None
        baja = None if baja is None else round(baja, 1)
        una_oferta = _pct(o["una_oferta"], o["contratos"])
        if o["corte"] == "total":
            a.contratos, a.una_oferta_pct, a.baja_mediana = o["contratos"], una_oferta, baja
        elif o["corte"] == "tramo":
            tramo = next(t for t in a.ofertas if t.desde == o["tramo"])
            tramo.contratos, tramo.baja_mediana = o["contratos"], baja
        elif o["ccaa"] in comunidades[a.codigo]:
            c = comunidades[a.codigo][o["ccaa"]]
            c.contratos, c.una_oferta_pct = o["contratos"], una_oferta


def _poner_especialidades(ambitos: dict[str, AmbitoMercado], comunidades: _Comunidades) -> None:
    """La tecnología que más se sale de la media en cada comunidad con datos completos."""
    total = ambitos[TODO].actual
    for ccaa, c in comunidades[TODO].items():
        if c.incompleta:
            continue
        mejor = _ESPECIALIDAD_VECES
        for codigo, a in ambitos.items():
            suya = comunidades[codigo].get(ccaa)
            if codigo == TODO or suya is None or suya.actual < MINIMO:
                continue
            cuota, media = suya.actual / c.actual, a.actual / total
            if cuota < _ESPECIALIDAD_CUOTA or cuota / media < mejor:
                continue
            mejor = cuota / media
            c.especialidad = Especialidad(
                codigo=codigo,
                nombre=a.nombre,
                pct=round(100 * cuota, 1),
                pct_media=round(100 * media, 1),
            )


def componer(
    v: VentanaMercado,
    *,
    cortes: Iterable[CorteFila],
    tramos: Iterable[TramoFila],
    ofertas: Iterable[OfertasFila],
    organos: Iterable[OrganoMercadoFila],
    otras: Iterable[OtrasPlataformasFila],
    con_fabricante: int,
) -> MercadoResult:
    """Junta las filas de cada consulta en un ámbito por tecnología, sin tocar la base."""
    meses = _meses(v)
    ambitos = {TODO: _ambito(TODO, "Toda la tecnología", "todo")}
    comunidades: _Comunidades = defaultdict(dict)
    _poner_cortes(ambitos, comunidades, cortes, meses)
    _poner_ofertas(ambitos, comunidades, ofertas)

    for t in tramos:
        if t["codigo"] in ambitos:
            tramo = ambitos[t["codigo"]].tramos[t["tramo"]]
            tramo.licitaciones, tramo.importe = t["licitaciones"], round(t["importe"], 2)

    for g in organos:
        nombrado = OrganoMercado(organo=g["organo"], licitaciones=g["licitaciones"])
        if g["ccaa"] is not None:
            comunidades[TODO][g["ccaa"]].organo_principal = nombrado
        elif g["codigo"] in ambitos:
            ambitos[g["codigo"]].organos_principales.append(nombrado)

    for p in otras:
        c = comunidades[TODO].setdefault(p["ccaa"], ComunidadMercado(ccaa=p["ccaa"]))
        c.otras_plataformas = p["licitaciones"]
        c.incompleta = p["licitaciones"] > c.actual
    _poner_especialidades(ambitos, comunidades)

    incompletas = {c.ccaa for c in comunidades[TODO].values() if c.incompleta}
    for codigo, a in ambitos.items():
        for c in comunidades[codigo].values():
            c.incompleta = c.ccaa in incompletas
        a.comunidades = sorted(comunidades[codigo].values(), key=lambda c: (-c.actual, c.ccaa))
    return MercadoResult(
        desde=v.mitad,
        hasta=v.hasta - timedelta(days=1),
        meses=meses,
        con_fabricante=con_fabricante,
        ambitos=sorted(ambitos.values(), key=lambda a: (a.grupo != "todo", -a.actual, a.nombre)),
    )


def _poner_recientes(resultado: MercadoResult, filas: Iterable[RecienteFila]) -> None:
    ambitos = {a.codigo: a for a in resultado.ambitos}
    for f in filas:
        a = ambitos[f["codigo"]]
        a.recientes_fuera = f["fuera"]
        a.recientes.append(LicitacionReciente.model_validate(f))


def _poner_en_plazo(resultado: MercadoResult, hoy: date) -> None:
    """Lo que Licitaciones tiene en plazo, contado en cada ámbito."""
    resultado.cierre_pronto = hoy + timedelta(days=DIAS_PRONTO)
    por_codigo: defaultdict[str, list[EnPlazoFila]] = defaultdict(list)
    for f in _repo.mercado_en_plazo(hoy, pronto=resultado.cierre_pronto):
        por_codigo[f["codigo"]].append(f)

    incompletas = {c.ccaa for c in resultado.ambitos[0].comunidades if c.incompleta}
    for a in resultado.ambitos:
        filas = por_codigo[a.codigo]
        a.en_plazo = sum(f["licitaciones"] for f in filas)
        a.cierran_pronto = sum(f["pronto"] for f in filas)
        if a.grupo == "cpv":
            continue
        suyas = {f["ccaa"]: f["licitaciones"] for f in filas if f["ccaa"]}
        for c in a.comunidades:
            c.en_plazo = suyas.pop(c.ccaa, 0)
        a.comunidades.extend(
            ComunidadMercado(ccaa=ccaa, en_plazo=n, incompleta=ccaa in incompletas)
            for ccaa, n in sorted(suyas.items())
        )


def _calcular() -> MercadoResult:
    v = ventana(hoy_peninsular())
    log.info("analytics_mercado_start", desde=v.desde.isoformat(), hasta=v.hasta.isoformat())
    fabricantes = [codigo for codigo, tipo in TECH_LABEL_TIPO.items() if tipo == "fabricante"]
    resultado = componer(
        v,
        cortes=_repo.mercado_cortes(v),
        tramos=_repo.mercado_tramos(v),
        ofertas=_repo.mercado_ofertas(v),
        organos=_repo.mercado_organos(v, limite=N_NOMBRADOS),
        otras=_repo.mercado_otras_plataformas(v),
        con_fabricante=_repo.mercado_con_alguna(v, fabricantes),
    )
    pocas = [
        a.codigo
        for a in resultado.ambitos
        if a.grupo in ("fabricante", "proyecto") and a.actual < MINIMO
    ]
    _poner_recientes(resultado, _repo.mercado_recientes(v, pocas, limite=N_NOMBRADOS))
    log.info("analytics_mercado_done", ambitos=len(resultado.ambitos))
    return resultado


MERCADO = Precalculo("cm_mercado", TypeAdapter(MercadoResult), _calcular)


def get_mercado() -> MercadoResult:
    """Lo que dejó la ingesta, con lo que está en plazo hoy."""
    resultado = MERCADO.obtener()
    _poner_en_plazo(resultado, hoy_peninsular())
    return resultado
