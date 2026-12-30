"""Coste y margen de una oferta (CU-44).

El simulador dice cuántos puntos da una baja y los escenarios a qué precio gana
el mercado; nada decía si a ese precio se gana dinero. Aquí el equipo escribe lo
que le cuesta y se contrasta con el precio de la oferta y con cada escenario.

Tres reglas gobiernan el módulo:

* **Sin coste directo no hay margen.** Sin líneas, con solo indirectos o con las
  directas a cero saldría un margen del 100 %, así que se dice que falta y no se
  calcula nada.
* **Solo se comparan importes sin IVA** (ADR-032). La oferta prevista se guarda
  sin IVA; el presupuesto, solo si la fuente lo declara. Con otra base no salen
  escenarios: una baja sobre un presupuesto con IVA da un precio con IVA, y
  restarle un coste sin IVA inventaría un margen del 21 %.
* **El coste unitario lo pone el usuario.** El pliego puede traer perfiles y
  horas, y se proponen con su cita. Su tarifa máxima es un precio de venta, no
  un coste: se enseña al lado, nunca se rellena.

La aritmética va en ``Decimal`` y cada línea se redondea a céntimos antes de
sumar, para que la suma de lo que se ve sea el total que se ve.
"""

from __future__ import annotations

from decimal import ROUND_FLOOR, ROUND_HALF_UP, Decimal
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

from db.repositories.pursuit_costs import (
    LineaCosteRow,
    OfertaRow,
    PursuitCostsRepository,
)
from db.repositories.pursuits import PursuitConcurrencyError
from observability.logging import get_logger
from services.organizations import alcance_resuelto
from services.pursuits import PursuitConflictError, PursuitNotFoundError
from services.simulador_precio import BAJAS_POR_DEFECTO
from shared.dto import SafeStr
from shared.tender_facts import EvidenceRef

log = get_logger(__name__)

_repo = PursuitCostsRepository()

_CENTIMO = Decimal("0.01")
_DIEZMILESIMA = Decimal("0.0001")
_CIEN = Decimal(100)

#: Tope de líneas por oferta. Un presupuesto de costes con más de cien partidas
#: ya vive en una hoja de cálculo; aquí se traen sus totales.
MAX_LINEAS = 100

CategoriaCoste = Literal["personal", "subcontratacion", "licencias", "indirectos", "otros"]
BasePresupuesto = Literal["sin_iva", "con_iva", "desconocido", "sin_dato"]
OrigenEscenario = Literal["oferta_prevista", "defensivo", "central", "competitivo", "simulador"]


class LineaCosteIn(BaseModel):
    """Una línea: ``cantidad`` por ``coste_unitario_eur``, **o** ``porcentaje``.

    El porcentaje va sobre la suma de las líneas directas, así que solo tiene
    sentido en «indirectos». Unos indirectos de importe fijo se escriben como
    cualquier otra línea.
    """

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    categoria: CategoriaCoste
    concepto: SafeStr = Field(min_length=1, max_length=300)
    cantidad: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    coste_unitario_eur: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    porcentaje: Decimal | None = Field(default=None, ge=0, le=999, max_digits=6, decimal_places=3)

    @model_validator(mode="after")
    def _una_sola_forma(self) -> Self:
        if self.porcentaje is not None:
            if self.cantidad is not None or self.coste_unitario_eur is not None:
                raise ValueError("Una línea es una cantidad por su coste, o un porcentaje.")
            if self.categoria != "indirectos":
                raise ValueError("El porcentaje solo vale para los costes indirectos.")
        elif self.cantidad is None or self.coste_unitario_eur is None:
            raise ValueError("Faltan la cantidad o el coste unitario de la línea.")
        return self


class LineaCosteOut(BaseModel):
    """Una línea guardada, con lo que suma."""

    categoria: CategoriaCoste
    concepto: str
    cantidad: float | None = None
    coste_unitario_eur: float | None = None
    porcentaje: float | None = None
    importe_eur: float


class ResumenCoste(BaseModel):
    """Los totales. ``total_eur`` es también el precio de equilibrio, sin IVA."""

    directo_eur: float
    indirectos_eur: float
    total_eur: float
    #: Baja sobre el presupuesto a la que el margen es cero, en tanto por uno.
    #: Redondeada hacia abajo: hacia arriba sería una baja que ya pierde dinero.
    #: Negativa: ni al presupuesto completo se cubre el coste. ``None`` sin
    #: presupuesto comparable.
    baja_equilibrio: float | None = None


class PresupuestoOferta(BaseModel):
    """El presupuesto contra el que se mide la baja, y en qué base viene."""

    importe_eur: float | None = None
    base: BasePresupuesto
    ambito: Literal["expediente", "lote"]


class MargenEscenario(BaseModel):
    """El margen a un precio. ``margen_pct`` es sobre el precio, en tanto por uno."""

    origen: OrigenEscenario
    baja: float | None = None
    precio_eur: float
    margen_eur: float
    margen_pct: float | None = None


class SugerenciaCoste(BaseModel):
    """Un perfil que pide el pliego, como línea de partida **sin coste**."""

    concepto: str
    #: Horas que estima el pliego para el perfil; ``None`` si no las publica.
    horas: float | None = None
    #: Personas que exige el pliego; ``None`` si no lo dice.
    personas: int | None = None
    #: Precio máximo por hora que admite el pliego. Es un precio, no un coste.
    tarifa_maxima_eur_hora: float | None = None
    evidencia: list[EvidenceRef] = Field(default_factory=list)


class CosteOferta(BaseModel):
    """Respuesta de ``/pursuits/{id}/costes``."""

    pursuit_id: int
    #: Versión de la oportunidad: va de vuelta en ``expected_version``.
    version: int
    lineas: list[LineaCosteOut] = Field(default_factory=list)
    #: ``None`` = sin coste directo, haya líneas o no: no hay margen que enseñar.
    resumen: ResumenCoste | None = None
    presupuesto: PresupuestoOferta
    margenes: list[MargenEscenario] = Field(default_factory=list)
    sugerencias: list[SugerenciaCoste] = Field(default_factory=list)


def _centimos(valor: Decimal) -> Decimal:
    return valor.quantize(_CENTIMO, rounding=ROUND_HALF_UP)


def _decimal(valor: float | Decimal | None) -> Decimal | None:
    """``str`` por medio: ``Decimal(0.1)`` arrastraría el error binario."""
    return None if valor is None else Decimal(str(valor))


def importes_de(lineas: list[LineaCosteRow]) -> tuple[list[Decimal], Decimal, Decimal]:
    """``(importe de cada línea, coste directo, coste indirecto)``."""
    directo = Decimal(0)
    fijos: list[Decimal | None] = []
    for linea in lineas:
        cantidad, unitario = linea["cantidad"], linea["coste_unitario_eur"]
        if cantidad is None or unitario is None:
            fijos.append(None)
            continue
        importe = _centimos(cantidad * unitario)
        fijos.append(importe)
        if linea["categoria"] != "indirectos":
            directo += importe
    importes = [
        fijo
        if fijo is not None
        else _centimos(directo * (linea["porcentaje"] or Decimal(0)) / _CIEN)
        for linea, fijo in zip(lineas, fijos, strict=True)
    ]
    return importes, directo, sum(importes, Decimal(0)) - directo


def _presupuesto(oferta: OfertaRow) -> tuple[Decimal | None, PresupuestoOferta]:
    """``(presupuesto comparable, lo que se enseña)``.

    Ni el importe ni la base fiscal de un lote se heredan del expediente.
    """
    if oferta["lote_numero"] is not None:
        importe = _decimal(oferta["lote_importe"])
        if importe is None or importe <= 0:
            return None, PresupuestoOferta(base="sin_dato", ambito="lote")
        tipo = oferta.get("lote_importe_tipo")
        visto = PresupuestoOferta(
            importe_eur=float(importe),
            base=tipo or "desconocido",
            ambito="lote",
        )
        return importe if tipo == "sin_iva" else None, visto
    base_sin_iva = _decimal(oferta["importe_base_sin_iva"])
    if oferta["importe_tipo"] == "sin_iva" and base_sin_iva is not None and base_sin_iva > 0:
        return base_sin_iva, PresupuestoOferta(
            importe_eur=float(base_sin_iva), base="sin_iva", ambito="expediente"
        )
    if not oferta["importe"]:
        return None, PresupuestoOferta(base="sin_dato", ambito="expediente")
    return None, PresupuestoOferta(
        importe_eur=oferta["importe"],
        base="con_iva" if oferta["importe_tipo"] == "con_iva" else "desconocido",
        ambito="expediente",
    )


def _margen(
    origen: OrigenEscenario, precio: Decimal, coste: Decimal, baja: Decimal | None
) -> MargenEscenario:
    margen = precio - coste
    return MargenEscenario(
        origen=origen,
        baja=float(round(baja, 4)) if baja is not None else None,
        precio_eur=float(precio),
        margen_eur=float(margen),
        margen_pct=float(round(margen / precio, 4)) if precio > 0 else None,
    )


def _bajas_de_escenarios(oferta: OfertaRow) -> list[tuple[OrigenEscenario, Decimal]]:
    """Las bajas de los escenarios de precio y las de partida del simulador.

    Las del mercado son un añadido: si fallan, el margen de la oferta prevista
    y el de las bajas del simulador se siguen enseñando.
    """
    from services.ml.pricing_scenarios import get_price_scenarios

    bajas: list[tuple[OrigenEscenario, Decimal]] = []
    try:
        resultado = get_price_scenarios(oferta["licitacion_id"], lote_id=oferta["lote_id"])
    except Exception:
        log.warning("coste_escenarios_error", licitacion_id=oferta["licitacion_id"], exc_info=True)
        resultado = None
    if resultado is not None:
        bajas.extend((e.name, Decimal(str(e.discount))) for e in resultado.scenarios)
    bajas.extend(("simulador", Decimal(str(baja))) for baja in BAJAS_POR_DEFECTO)
    return bajas


def _margenes(
    oferta: OfertaRow, presupuesto: Decimal | None, coste: Decimal
) -> list[MargenEscenario]:
    margenes: list[MargenEscenario] = []
    prevista = oferta["offer_price_eur"]
    if prevista is not None:
        baja = 1 - prevista / presupuesto if presupuesto is not None else None
        margenes.append(_margen("oferta_prevista", prevista, coste, baja))
    if presupuesto is None:
        return margenes
    margenes.extend(
        _margen(origen, _centimos(presupuesto * (1 - baja)), coste, baja)
        for origen, baja in _bajas_de_escenarios(oferta)
    )
    return margenes


def _sugerencias(licitacion_id: str) -> list[SugerenciaCoste]:
    """Los perfiles de la ficha del pliego: primero las tarifas, que traen horas.

    Best-effort: el coste se escribe igual sin ellas.
    """
    from services.rag.fact_sheet import get_fact_sheet

    try:
        ficha = get_fact_sheet(licitacion_id)
    except Exception:
        log.warning("coste_sugerencias_error", licitacion_id=licitacion_id, exc_info=True)
        return []
    if ficha is None or ficha.facts is None:
        return []
    por_perfil: dict[str, SugerenciaCoste] = {}
    for tarifa in ficha.facts.rate_cards:
        por_perfil.setdefault(
            tarifa.role.casefold(),
            SugerenciaCoste(
                concepto=tarifa.role,
                horas=tarifa.estimated_hours,
                tarifa_maxima_eur_hora=tarifa.max_rate_eur_hour,
                evidencia=tarifa.evidence,
            ),
        )
    for requisito in ficha.facts.team_requirements:
        if not requisito.role:
            continue
        conocida = por_perfil.get(requisito.role.casefold())
        if conocida is not None:
            conocida.personas = requisito.quantity
            continue
        por_perfil[requisito.role.casefold()] = SugerenciaCoste(
            concepto=requisito.role,
            personas=requisito.quantity,
            evidencia=requisito.evidence,
        )
    return list(por_perfil.values())


def _coste(organization_id: int, pursuit_id: int) -> CosteOferta:
    oferta = _repo.get_oferta(organization_id, pursuit_id)
    if oferta is None:
        raise PursuitNotFoundError("Oportunidad no encontrada.")
    filas = _repo.list_lines(organization_id, pursuit_id)
    importes, directo, indirectos = importes_de(filas)
    comparable, presupuesto = _presupuesto(oferta)
    total = directo + indirectos
    return CosteOferta(
        pursuit_id=pursuit_id,
        version=oferta["version"],
        lineas=[
            LineaCosteOut.model_validate({**fila, "importe_eur": importe})
            for fila, importe in zip(filas, importes, strict=True)
        ],
        resumen=ResumenCoste(
            directo_eur=float(directo),
            indirectos_eur=float(indirectos),
            total_eur=float(total),
            baja_equilibrio=(
                float((1 - total / comparable).quantize(_DIEZMILESIMA, rounding=ROUND_FLOOR))
                if comparable is not None
                else None
            ),
        )
        if directo > 0
        else None,
        presupuesto=presupuesto,
        margenes=_margenes(oferta, comparable, total) if directo > 0 else [],
        sugerencias=_sugerencias(oferta["licitacion_id"]),
    )


def coste_de_pursuit(
    user_id: int, pursuit_id: int, *, organization_id: int | None = None
) -> CosteOferta:
    """El coste de la oferta y su margen en cada precio."""
    with alcance_resuelto(user_id, organization_id) as (resuelta, _):
        return _coste(resuelta, pursuit_id)


def guardar_coste(
    user_id: int,
    pursuit_id: int,
    *,
    lineas: list[LineaCosteIn],
    expected_version: int,
    organization_id: int | None = None,
) -> CosteOferta:
    """Reemplaza las líneas y devuelve el margen recalculado.

    Van todas juntas, como los NIF o el perfil de capacidad: lo que se guarda es
    lo que se ve en pantalla. Quien solo lee no pasa de ``write=True``.
    """
    with alcance_resuelto(user_id, organization_id, write=True) as (resuelta, _):
        try:
            existe = _repo.replace_lines(
                organization_id=resuelta,
                pursuit_id=pursuit_id,
                actor_user_id=user_id,
                expected_version=expected_version,
                lineas=[
                    LineaCosteRow(
                        categoria=linea.categoria,
                        concepto=linea.concepto,
                        cantidad=linea.cantidad,
                        coste_unitario_eur=linea.coste_unitario_eur,
                        porcentaje=linea.porcentaje,
                    )
                    for linea in lineas
                ],
            )
        except PursuitConcurrencyError as exc:
            raise PursuitConflictError(str(exc)) from exc
        if not existe:
            raise PursuitNotFoundError("Oportunidad no encontrada.")
        return _coste(resuelta, pursuit_id)
