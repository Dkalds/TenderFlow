"""Cuándo se espera el concurso siguiente de un contrato, por lo que pasó con los parecidos.

El valor estimado de un contrato cuenta sus prórrogas y el presupuesto base no, así que
el cociente dice cuánto puede alargarse. Cuenta también las modificaciones previstas, que
por ley no pasan del 20 %: un cociente pequeño puede ser solo eso. Con ese dato se hacen
grupos, y de cada uno se mira a cuántos meses del fin se publicó el concurso siguiente en
los contratos que ya volvieron a salir. Medido en producción el 2027-01-02 en 345
contratos de servicios informáticos, el error medio pasa de 12,2 meses con la regla de
«entre 6 y 3 meses antes del fin» a 7,7. El detalle y sus límites están en
``docs/superpowers/specs/2027-01-02-fecha-del-nuevo-concurso-design.md``.

La tabla se calcula al acabar cada ingesta y **solo se lee de ahí**: sin ella, o con
menos de :data:`MINIMO_CASOS` casos, no hay estimación ni regla fija de respaldo.
"""

from __future__ import annotations

from bisect import bisect_left, bisect_right
from collections import defaultdict
from collections.abc import Iterable, Iterator, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from itertools import groupby
from statistics import fmean, median, quantiles

from pydantic import BaseModel, TypeAdapter

from db.repositories.relicitacion import DatosProrroga, ExpedienteRow, load_expedientes
from observability.logging import get_logger
from services.ml.retencion_labels import (
    MAX_CANDIDATAS,
    UMBRAL_TITULO,
    VENTANA_PARALELOS_DIAS,
    es_de_marco,
)
from services.ml.titulos import Titulos
from services.precalculo import Precalculo
from shared.cpv import cpv4
from shared.dates import a_fecha, es_fecha_plausible, fecha_de_plazo, hoy_peninsular
from shared.dto import EstimacionRelicitacion, GrupoProrroga
from shared.duracion import DIAS_POR_MES
from shared.sistema_contratacion import BASADOS, MARCOS

log = get_logger(__name__)

#: Casos por debajo de los que un margen sería la anécdota de unos pocos contratos.
MINIMO_CASOS = 30
#: Casos con los que una familia de CPV, sin llegar a tener margen propio, ya desmiente el
#: general: si su mitad cae fuera de él, no se estima.
MINIMO_PARA_DESMENTIR = 10

#: Lo publicado antes de estos días es otro trozo de la misma compra, no su edición siguiente.
_DIAS_ENTRE_EDICIONES = timedelta(days=180)
#: Y más de un año antes del fin, otro contrato con el mismo título. La retención usa seis
#: meses, pero cuenta la adjudicación, que llega meses después de publicarse.
_ANTICIPACION = timedelta(days=365)
_PARALELOS = timedelta(days=VENTANA_PARALELOS_DIAS)

#: Duraciones de las que se ha medido el patrón, en meses.
_DURACION_MEDIDA = (6, 60)
#: Fuera de este cociente, uno de los dos importes está mal puesto.
_COCIENTE_CREIBLE = (0.95, 6)

#: El centro de la regla con la que se compara la tabla en cada pasada.
_REGLA_FIJA_MESES = -4.5
_PARTICIONES = 5

#: Los tres meses que Cartera y Agenda se adelantan al margen: uno de cada cuatro concursos
#: sale antes, y preparar una oferta lleva tiempo.
_PREPARACION = timedelta(days=round(3 * DIAS_POR_MES))

#: La clave de todas las familias de CPV juntas.
_TODAS = ""


class Margen(BaseModel):
    """A cuántos meses del fin se publicó el concurso siguiente: la mitad y los dos cuartos."""

    n: int
    p25: float
    p50: float
    p75: float


class ConcursoPublicado(BaseModel):
    """El concurso siguiente de un contrato, que ya ha salido."""

    licitacion_id: str
    #: Último día de presentación, si consta.
    limite: date | None


#: Por familia de CPV (dos cifras) y grupo. ``None``: los pocos casos de esa familia
#: desmienten el margen general.
_Margenes = dict[str, dict[GrupoProrroga, Margen | None]]


class TablaRelicitacion(BaseModel):
    """Lo aprendido en una pasada, con el error que la justifica."""

    margenes: _Margenes
    #: Por contrato, los recientes que ya tienen publicado el concurso siguiente.
    publicados: dict[str, ConcursoPublicado]
    casos: int
    #: Error medio en meses, medido en órganos que no se usaron para hacer la tabla.
    error_tabla_meses: float | None
    error_regla_meses: float | None


def grupo_de(datos: DatosProrroga, fin: date, origen: str | None = None) -> GrupoProrroga | None:
    """El grupo de un contrato que acaba en ``fin``, o ``None`` si no se estima.

    Lo que queda por prorrogar se cuenta desde el inicio, para que una prórroga ya
    aplicada o una fecha puesta a mano (``origen``) se descuenten solas.
    """
    if datos["sistema_contratacion"] in MARCOS | BASADOS or es_de_marco(datos["titulo"]):
        return None
    if datos["duracion_meses"] is None:
        return "sin_dato"
    duracion = float(datos["duracion_meses"])
    if not _DURACION_MEDIDA[0] <= duracion <= _DURACION_MEDIDA[1]:
        return None
    base, estimado = datos["importe_base_sin_iva"], datos["valor_estimado"]
    if not base or not estimado:
        return "sin_dato"
    cociente = estimado / base
    if not _COCIENTE_CREIBLE[0] <= cociente <= _COCIENTE_CREIBLE[1]:
        return "sin_dato"
    inicio = a_fecha(datos["fecha_inicio"])
    if inicio is None:
        if origen in ("prorroga", "manual"):
            return "sin_dato"
        movido = 0.0
    else:
        movido = (fin - inicio).days / DIAS_POR_MES - duracion
        # Prorrogado y sin moverse de su duración: la fuente alargó la propia duración.
        if origen == "prorroga" and abs(movido) < 1:
            return "sin_dato"
    # Redondeado: en días, 24 meses exactos son 23,98 y un 0,6 justo cambiaría de grupo.
    pendiente = round(cociente - 1 - movido / duracion, 2)
    # Sin nada por encima de la base no hay prórroga, aunque acabe antes de su duración.
    if cociente <= 1 or pendiente < 0.15:
        return "ninguna"
    if pendiente <= 0.6:
        return "parcial"
    return "una" if pendiente <= 1.3 else "varias"


def _margen_de(margenes: _Margenes, cpv: str | None, grupo: GrupoProrroga) -> Margen | None:
    familia = margenes.get((cpv or "")[:2], {})
    return familia[grupo] if grupo in familia else margenes.get(_TODAS, {}).get(grupo)


def _fechas(fin: date, margen: Margen) -> tuple[date, date, date] | None:
    """Cuándo empieza, parte por la mitad y acaba el margen; ``None`` fuera del calendario."""
    try:
        desde, central, hasta = (
            fin + timedelta(days=round(meses * DIAS_POR_MES))
            for meses in (margen.p25, margen.p50, margen.p75)
        )
    except OverflowError:
        return None
    return desde, central, hasta


def estimar(
    tabla: TablaRelicitacion | None,
    datos: DatosProrroga,
    fin: object,
    origen: str | None = None,
) -> EstimacionRelicitacion:
    """Cuándo se espera el concurso siguiente, o cuál es si ya ha salido."""
    acaba = a_fecha(fin)
    if tabla is None or acaba is None:
        return EstimacionRelicitacion()
    if (publicado := tabla.publicados.get(datos["licitacion_id"])) is not None:
        return EstimacionRelicitacion(
            relicitacion_licitacion_id=publicado.licitacion_id,
            relicitacion_limite=publicado.limite,
        )
    grupo = grupo_de(datos, acaba, origen)
    margen = _margen_de(tabla.margenes, datos["cpv"], grupo) if grupo is not None else None
    fechas = _fechas(acaba, margen) if margen is not None else None
    if margen is None or fechas is None:
        return EstimacionRelicitacion()
    desde, central, hasta = fechas
    return EstimacionRelicitacion(
        relicitacion_desde=desde,
        relicitacion_central=central,
        relicitacion_hasta=hasta,
        relicitacion_preparar=desde - _PREPARACION,
        relicitacion_n=margen.n,
        relicitacion_grupo=grupo,
    )


def esta_vivo(fin: date | None, estimado: EstimacionRelicitacion, hoy: date) -> bool:
    """Si el contrato sigue contando: no consta que acabara o su concurso está por decidir.

    Pasada la fecha de fin sigue vivo mientras su margen esté abierto, porque puede estar
    prorrogado sin que se haya publicado, o mientras se pueda presentar al concurso nuevo.
    """
    fechas = (fin, estimado.relicitacion_hasta, estimado.relicitacion_limite)
    return fin is None or any(fecha is not None and fecha >= hoy for fecha in fechas)


def cuando_prepararse(estimado: EstimacionRelicitacion, hoy: date) -> date | None:
    """El día que toca moverse: el plazo del concurso si ya ha salido y sigue abierto o,
    si no ha salido, cuándo empezar a prepararlo."""
    limite = estimado.relicitacion_limite
    return limite if limite is not None and limite >= hoy else estimado.relicitacion_preparar


def turno(estimado: EstimacionRelicitacion, hoy: date) -> tuple[int, date]:
    """El puesto de un contrato al ordenar por su concurso siguiente.

    Primero a los que todavía se puede ir, por plazo; luego los que se esperan, desde hoy
    si su fecha central ya pasó y el margen sigue abierto. Detrás, lo que no da fecha: sin
    estimar, con el margen ya pasado o con el plazo del concurso cerrado.
    """
    limite, central = estimado.relicitacion_limite, estimado.relicitacion_central
    if limite is not None and limite >= hoy:
        return 0, limite
    hasta = estimado.relicitacion_hasta
    if central is not None and hasta is not None and hasta >= hoy:
        return 1, max(central, hoy)
    return 2, date.max


# ── La tabla ───────────────────────────────────────────────────────────────


@dataclass(frozen=True, slots=True)
class _Pareja:
    """Un contrato y la edición siguiente, ya publicada."""

    contrato: ExpedienteRow
    siguiente: ExpedienteRow
    fin: date
    grupo: GrupoProrroga

    @property
    def retraso(self) -> float:
        """Meses entre el fin y la publicación del siguiente; negativo si salió antes."""
        return (self.siguiente["publicacion"] - self.fin).days / DIAS_POR_MES

    def cabe_en_prorroga(self, hoy: date) -> bool:
        """Si aún puede estar prorrogado, como en ``en_prorroga_sql``: Renovaciones lo enseña."""
        # shortcut: sin fechas publicadas y con lotes adjudicados en días distintos, cuenta
        # desde el primero y el SQL desde el de cada uno; mirar lote a lote si se echa en falta.
        datos = self.contrato
        base, estimado = datos["importe_base_sin_iva"], datos["valor_estimado"]
        if self.grupo in ("ninguna", "sin_dato") or not (
            datos["duracion_meses"] and base and estimado
        ):
            return False
        duracion = float(datos["duracion_meses"]) * DIAS_POR_MES
        inicio = a_fecha(datos["fecha_inicio"])
        transcurrido = (hoy - inicio).days if inicio else (hoy - self.fin).days + duracion
        return transcurrido <= duracion * estimado / base


def _parejas(expedientes: Sequence[ExpedienteRow]) -> Iterator[_Pareja]:
    """Empareja cada contrato con el primer concurso posterior del mismo órgano, CPV-4 y objeto.

    Con los descartes de la retención: ni marcos, ni contratos paralelos con el mismo
    título, ni lo que aparece tras más de :data:`MAX_CANDIDATAS` expedientes, que es
    como compra una central.
    """
    titulos = Titulos(e["titulo"] for e in expedientes)

    def mismo_objeto(uno: ExpedienteRow, otro: ExpedienteRow) -> bool:
        return titulos.parecido(uno["titulo"], otro["titulo"]) >= UMBRAL_TITULO

    for _, filas in groupby(expedientes, key=lambda e: (e["organo_id"], cpv4(e["cpv"]))):
        segmento = list(filas)
        publicadas = [e["publicacion"] for e in segmento]
        for contrato in segmento:
            fin = a_fecha(contrato["fin"]) if es_fecha_plausible(contrato["fin"]) else None
            grupo = grupo_de(contrato, fin) if fin is not None else None
            publicado = contrato["publicacion"]
            if fin is None or grupo is None or fin <= publicado:
                continue
            primera = bisect_left(
                publicadas, max(publicado + _DIAS_ENTRE_EDICIONES, fin - _ANTICIPACION)
            )
            siguiente = next(
                (
                    otro
                    for otro in segmento[primera : primera + MAX_CANDIDATAS]
                    if mismo_objeto(contrato, otro)
                ),
                None,
            )
            if siguiente is None:
                continue
            a_la_vez = segmento[
                bisect_left(publicadas, publicado - _PARALELOS) : bisect_right(
                    publicadas, publicado + _PARALELOS
                )
            ]
            if any(otro is not contrato and mismo_objeto(contrato, otro) for otro in a_la_vez):
                continue
            yield _Pareja(contrato, siguiente, fin, grupo)


def _margenes(parejas: Iterable[_Pareja]) -> _Margenes:
    """El margen de cada grupo, en general y en cada familia de CPV con muestra."""
    retrasos: defaultdict[tuple[str, GrupoProrroga], list[float]] = defaultdict(list)
    for pareja in parejas:
        for familia in (_TODAS, (pareja.contrato["cpv"] or "")[:2]):
            retrasos[familia, pareja.grupo].append(pareja.retraso)

    margenes: _Margenes = defaultdict(dict)
    for (familia, grupo), valores in retrasos.items():
        if len(valores) >= MINIMO_CASOS:
            p25, p50, p75 = quantiles(valores, n=4, method="inclusive")
            margenes[familia][grupo] = Margen(n=len(valores), p25=p25, p50=p50, p75=p75)
    for (familia, grupo), valores in retrasos.items():
        general = margenes[_TODAS].get(grupo)
        pocos = MINIMO_PARA_DESMENTIR <= len(valores) < MINIMO_CASOS
        if general and pocos and not general.p25 <= median(valores) <= general.p75:
            margenes[familia][grupo] = None
    return dict(margenes)


def _errores(parejas: Sequence[_Pareja]) -> tuple[float, float] | None:
    """Error medio de la tabla y de la regla fija, en órganos que la tabla no ha visto."""
    de_la_tabla: list[float] = []
    de_la_regla: list[float] = []
    for particion in range(_PARTICIONES):
        margenes = _margenes(
            p for p in parejas if p.contrato["organo_id"] % _PARTICIONES != particion
        )
        for pareja in parejas:
            if pareja.contrato["organo_id"] % _PARTICIONES != particion:
                continue
            margen = _margen_de(margenes, pareja.contrato["cpv"], pareja.grupo)
            if margen is not None:
                de_la_tabla.append(abs(pareja.retraso - margen.p50))
                de_la_regla.append(abs(pareja.retraso - _REGLA_FIJA_MESES))
    return (fmean(de_la_tabla), fmean(de_la_regla)) if de_la_tabla else None


def calcular_tabla() -> TablaRelicitacion:
    """La tabla de esta pasada. Si no acierta más que la regla fija, sale sin márgenes."""
    hoy = hoy_peninsular()
    parejas = list(_parejas(load_expedientes()))
    errores = _errores(parejas)
    margenes: _Margenes = {}
    if errores is not None and errores[0] < errores[1]:
        margenes = _margenes(parejas)
    else:
        log.warning("relicitacion_tabla_no_publicada", errores=errores, casos=len(parejas))

    publicados: dict[str, ConcursoPublicado] = {}
    for pareja in parejas:
        margen = _margen_de(margenes, pareja.contrato["cpv"], pareja.grupo)
        fechas = _fechas(pareja.fin, margen) if margen is not None else None
        sigue_abierto = fechas is not None and fechas[2] >= hoy
        reciente = pareja.siguiente["publicacion"] >= hoy - _ANTICIPACION
        limite = fecha_de_plazo(pareja.siguiente["fecha_limite"])
        # En un SDA se entra mientras dura: su plazo pasado era solo el de la primera fase.
        if pareja.siguiente["sistema_contratacion"] == "sda" and limite and limite < hoy:
            limite = None
        # Mientras alguna pantalla lo enseñe: sin él, diría que su concurso no consta.
        if sigue_abierto or reciente or pareja.cabe_en_prorroga(hoy):
            publicados[pareja.contrato["licitacion_id"]] = ConcursoPublicado(
                licitacion_id=pareja.siguiente["licitacion_id"], limite=limite
            )
    return TablaRelicitacion(
        margenes=margenes,
        publicados=publicados,
        casos=len(parejas),
        error_tabla_meses=errores[0] if errores else None,
        error_regla_meses=errores[1] if errores else None,
    )


#: Vale una semana: el patrón no cambia de un día a otro y, sin tabla, los contratos en
#: prórroga saldrían de la Agenda y de las cifras de Cartera al pararse la ingesta.
#: shortcut: si en una pasada falla solo esta pieza, lo guardado se borra y no hay tabla
#: hasta la siguiente; conservar la anterior si ``precalculo_fallido`` la nombra a menudo.
RELICITACION: Precalculo[TablaRelicitacion] = Precalculo(
    "relicitacion_v1", TypeAdapter(TablaRelicitacion), calcular_tabla, caduca_s=7 * 86_400
)


def tabla_vigente() -> TablaRelicitacion | None:
    """La tabla de la última pasada; ``None`` si falta o caducó, que es «sin estimar»."""
    leido = RELICITACION.leer()
    return None if leido is None else leido[1]
