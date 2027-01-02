"""La montaña del año en Dirección: qué se ganó, qué queda por decidir y cómo acabaría.

``ObjetivoAnual`` dice cuánto; esto dice **de qué está hecho**: un contrato por
estrato y una oferta presentada por cada bloque que aún se puede sumar. También
el reparto de lo que costó preparar lo que se cerró. Funciones puras sobre las
filas que ya leyó ``services/direccion.py``, que comprueba el permiso.
"""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from datetime import date
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from db.repositories.base import csv_values
from db.repositories.pursuit_reviews import Esfuerzo
from db.repositories.pursuits import MetricRow
from services.direccion_prevision import ObjetivoAnual, ProbabilidadEtapa, objetivo_anual
from services.pursuits_metricas import AbiertaPonderada, es_perdida
from shared.dates import a_fecha, hoy_peninsular, instante_utc

#: Nombre con el que se escribe el cliente de una fila; ``None`` si no consta.
NombreCliente = Callable[[MetricRow], str | None]


class ContratoCumbre(BaseModel):
    """Un contrato ganado o una oferta presentada, con lo que hace falta para pintarlo."""

    model_config = ConfigDict(extra="forbid")

    pursuit_id: int = Field(ge=1)
    titulo: str
    cliente: str | None = None
    tecnologia: str | None = None
    #: Lo adjudicado si está ganada; si no, el precio ofertado o, sin él, el de licitación.
    importe_eur: float = Field(ge=0)
    #: Cierre de la ganada o presentación de la que sigue sin resultado.
    fecha: date | None = None


class CumbreAnual(BaseModel):
    """El año natural contrato a contrato, y cómo acabaría."""

    model_config = ConfigDict(extra="forbid")

    hoy: date
    #: Ganadas del año con importe, en el orden en que se cerraron.
    ganadas: list[ContratoCumbre] = Field(default_factory=list)
    #: Presentadas sin resultado que se pueden adjudicar este año, la mayor primero.
    presentadas: list[ContratoCumbre] = Field(default_factory=list)
    #: Presentadas cuya adjudicación se prevé para después del 31 de diciembre.
    presentadas_despues: int = Field(default=0, ge=0)
    #: Presentadas sin precio ofertado ni presupuesto: no se pueden dibujar.
    presentadas_sin_importe: int = Field(default=0, ge=0)
    #: Lo ganado hasta este mismo día del año pasado. ``None`` si no se registró
    #: ningún cierre ese año, o si alguna de esas ganadas no tiene importe:
    #: comparar con un año a medio apuntar no diría nada.
    ganado_hace_un_anio_eur: float | None = Field(default=None, ge=0)
    #: Lo ganado este año menos lo de hace uno. ``None`` también si a alguna de
    #: este año le falta el importe.
    delta_eur: float | None = None
    #: Ganado más lo previsto con las probabilidades en uso.
    fin_previsto_eur: float = Field(default=0, ge=0)
    #: Lo mismo con las que salen de los cierres de la organización. ``None`` si
    #: ninguna etapa tiene base para medirla.
    fin_historico_eur: float | None = Field(default=None, ge=0)
    #: Importe que habría que presentar además, y que se resolviera este año, para
    #: llegar al objetivo ganando la parte que se viene ganando. ``None`` sin
    #: objetivo, si ya se llega o si no hay base para saber qué parte se gana.
    por_presentar_eur: float | None = Field(default=None, gt=0)


class AnioCerrado(BaseModel):
    """Un año natural que ya acabó: cuánto se ganó, de qué, y si se cumplió."""

    model_config = ConfigDict(extra="forbid")

    objetivo: ObjetivoAnual
    cumbre: CumbreAnual


class GastoPreventa(BaseModel):
    """Lo que costó preparar lo que se cerró en la ventana, según cómo acabó."""

    model_config = ConfigDict(extra="forbid")

    ganadas_eur: float = Field(default=0, ge=0)
    perdidas_eur: float = Field(default=0, ge=0)
    #: Retiradas, y las desiertas o anuladas: nadie las ganó.
    sin_adjudicar_eur: float = Field(default=0, ge=0)
    total_eur: float = Field(default=0, ge=0)
    #: Parte del total que se fue en ofertas que no se ganaron. ``None`` con menos
    #: ofertas con coste que el mínimo de los demás cortes.
    parte_sin_ganar: float | None = Field(default=None, ge=0, le=1)
    #: Ganadas y perdidas sin coste registrado: no suman, tampoco como cero.
    sin_coste: int = Field(default=0, ge=0)
    #: Importe adjudicado menos coste real de las ganadas que tienen los dos.
    margen_eur: float | None = None
    con_margen: int = Field(default=0, ge=0)


def _contrato(
    fila: MetricRow, importe: float, fecha: date | None, cliente: NombreCliente
) -> ContratoCumbre:
    return ContratoCumbre(
        pursuit_id=fila["pursuit_id"],
        titulo=fila.get("titulo") or fila["licitacion_id"],
        cliente=cliente(fila),
        tecnologia=next(iter(csv_values(fila.get("tender_tecnologia"))), None),
        importe_eur=importe,
        fecha=fecha,
    )


def _dia_de_cierre(fila: MetricRow) -> date | None:
    momento = instante_utc(fila.get("closed_at"))
    return hoy_peninsular(momento) if momento is not None else None


def _es_de_este_anio(trimestre: str | None, hoy: date) -> bool:
    """Lo que ya debía estar adjudicado y sigue abierto se gana, como pronto, ahora."""
    return trimestre is not None and int(trimestre[:4]) <= hoy.year


def cumbre_anual(
    filas: Sequence[MetricRow],
    objetivo: ObjetivoAnual,
    abiertas: Sequence[AbiertaPonderada],
    probabilidades: Sequence[ProbabilidadEtapa],
    hoy: date,
    cliente: NombreCliente,
) -> CumbreAnual:
    """El año contrato a contrato, con el mismo universo que ``objetivo``."""
    ganadas: list[ContratoCumbre] = []
    hace_un_anio = 0.0
    hay_anio_anterior = False
    #: Años con alguna ganada sin importe hasta este día.
    incompletos: set[int] = set()
    for fila in filas:
        resultado, cierre = fila.get("outcome"), _dia_de_cierre(fila)
        if resultado not in ("won", "lost") or cierre is None:
            continue
        importe = fila.get("awarded_amount_eur") if resultado == "won" else None
        a_estas_alturas = (cierre.month, cierre.day) <= (hoy.month, hoy.day)
        if resultado == "won" and importe is None and a_estas_alturas:
            incompletos.add(cierre.year)
        if cierre.year == hoy.year and importe is not None:
            ganadas.append(_contrato(fila, float(importe), cierre, cliente))
        elif cierre.year == hoy.year - 1:
            hay_anio_anterior = True
            if importe is not None and a_estas_alturas:
                hace_un_anio += float(importe)
    ganadas.sort(key=lambda c: (c.fecha or date.min, c.pursuit_id))
    consta_el_anterior = hay_anio_anterior and hoy.year - 1 not in incompletos

    por_id = {fila["pursuit_id"]: fila for fila in filas if fila.get("pursuit_id")}
    enviadas = [a for a in abiertas if a.etapa == "submitted" and a.pursuit_id in por_id]
    # Sin fecha prevista no se puede decir que sea del año que viene: se ofrece.
    del_anio = [a for a in enviadas if a.trimestre is None or _es_de_este_anio(a.trimestre, hoy)]
    presentadas = [
        _contrato(
            fila := por_id[a.pursuit_id], a.importe, a_fecha(fila.get("submitted_at")), cliente
        )
        for a in del_anio
    ]
    presentadas.sort(key=lambda c: (-c.importe_eur, c.pursuit_id))

    # Una etapa sin base propia se queda con la que ya usa: es lo mismo que hace
    # «Usar tu histórico», que solo cambia las medidas.
    propias = {p.etapa: p.observada if p.observada is not None else p.usada for p in probabilidades}
    con_historico = sum(
        a.importe * propias.get(a.etapa, 0) / 100
        for a in abiertas
        if _es_de_este_anio(a.trimestre, hoy)
    )
    ganado = objetivo.ganado_eur
    fin_previsto = round(ganado + objetivo.previsto_eur, 2)
    fin_historico = (
        round(ganado + con_historico, 2)
        if any(p.observada is not None for p in probabilidades)
        else None
    )
    return CumbreAnual(
        hoy=hoy,
        ganadas=ganadas,
        presentadas=presentadas,
        presentadas_despues=len(enviadas) - len(del_anio),
        presentadas_sin_importe=sum(
            fila.get("status") == "submitted"
            and fila.get("offer_price_eur") is None
            and fila.get("tender_importe") is None
            for fila in filas
        ),
        ganado_hace_un_anio_eur=round(hace_un_anio, 2) if consta_el_anterior else None,
        delta_eur=(
            round(ganado - hace_un_anio, 2)
            if consta_el_anterior and hoy.year not in incompletos
            else None
        ),
        fin_previsto_eur=fin_previsto,
        fin_historico_eur=fin_historico,
        por_presentar_eur=_por_presentar(
            objetivo.objetivo_eur, fin_previsto, fin_historico, probabilidades
        ),
    )


def _por_presentar(
    objetivo: float | None,
    fin_previsto: float,
    fin_historico: float | None,
    probabilidades: Sequence[ProbabilidadEtapa],
) -> float | None:
    """Lo que falta por presentar para llegar. Ver ``CumbreAnual.por_presentar_eur``.

    Se cuenta desde el final con la tasa propia y no desde el previsto: pedir lo
    nuevo al ritmo real y dar lo ya presentado por ganado a otro se quedaría corto.
    """
    observada = next((p.observada for p in probabilidades if p.etapa == "submitted"), None)
    if objetivo is None or fin_historico is None or not observada:
        return None
    if max(fin_previsto, fin_historico) >= objetivo:
        return None
    return round((objetivo - fin_historico) * 100 / observada, 2)


def anio_cerrado(
    filas: Sequence[MetricRow],
    objetivo_eur: float | None,
    anio: int,
    cliente: NombreCliente,
) -> AnioCerrado | None:
    """``anio`` visto desde su 31 de diciembre; ``None`` si no se cerró nada en él."""
    fin = date(anio, 12, 31)
    # Sin lo abierto: un año acabado no tiene nada por decidir.
    cerradas = [fila for fila in filas if fila.get("outcome") in ("won", "lost")]
    if not any((dia := _dia_de_cierre(fila)) and dia.year == anio for fila in cerradas):
        return None
    objetivo = objetivo_anual(cerradas, objetivo_eur, {}, fin)
    return AnioCerrado(
        objetivo=objetivo, cumbre=cumbre_anual(cerradas, objetivo, [], [], fin, cliente)
    )


def gasto_preventa(
    en_ventana: Sequence[MetricRow], esfuerzos: Mapping[int, Esfuerzo], *, minimo: int
) -> GastoPreventa:
    """Reparte el coste de preventa registrado de lo cerrado en la ventana.

    Con menos de ``minimo`` ofertas con coste no se dice qué parte se fue en las
    que no se ganaron.
    """
    gasto = {"ganadas": Decimal(0), "perdidas": Decimal(0), "sin_adjudicar": Decimal(0)}
    margen, con_margen, con_coste, sin_coste = Decimal(0), 0, 0, 0
    for fila in en_ventana:
        ganada, perdida = fila.get("outcome") == "won", es_perdida(fila)
        registro = esfuerzos.get(fila.get("pursuit_id", 0))
        coste = registro["coste_eur"] if registro else None
        if coste is not None:
            gasto["ganadas" if ganada else "perdidas" if perdida else "sin_adjudicar"] += coste
            con_coste += 1
        elif ganada or perdida:
            sin_coste += 1
        real = registro["coste_real_eur"] if registro else None
        importe = fila.get("awarded_amount_eur")
        if ganada and real is not None and importe is not None:
            margen += Decimal(str(importe)) - real
            con_margen += 1
    total = sum(gasto.values(), Decimal(0))
    return GastoPreventa(
        ganadas_eur=float(gasto["ganadas"]),
        perdidas_eur=float(gasto["perdidas"]),
        sin_adjudicar_eur=float(gasto["sin_adjudicar"]),
        total_eur=float(total),
        parte_sin_ganar=(
            float((total - gasto["ganadas"]) / total) if total and con_coste >= minimo else None
        ),
        sin_coste=sin_coste,
        margen_eur=float(margen) if con_margen else None,
        con_margen=con_margen,
    )
