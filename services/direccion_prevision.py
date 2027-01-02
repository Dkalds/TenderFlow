"""Lo que Dirección compara con una meta: objetivo, probabilidades e historial público.

Son tres preguntas que las cifras del periodo no responden: ¿llegamos al
objetivo del año?, ¿las probabilidades con las que se pondera el pipeline se
parecen a lo que nos pasa de verdad?, y ¿qué se sabe de nosotros cuando aún no
hay cierres registrados? Funciones puras sobre las filas que ya leyó
``services/direccion.py``, que es quien comprueba el permiso y el ámbito.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from db.repositories.competencia_esperada import FilaAdjudicacionPropiaReferencia
from db.repositories.pursuits import MetricRow
from shared.dates import a_fecha, hoy_peninsular, instante_utc
from shared.dto.organizaciones import PROBABILIDADES_ETAPA_DEFAULT, OrganizationSettings

#: Cierres que hacen falta en una etapa para publicar su probabilidad medida.
#: Diez y no cinco: es un número que se puede copiar a la configuración y
#: mover el valor ponderado entero, no una fila más de un corte.
MINIMO_PROBABILIDAD = 10

#: Etapas del pipeline, en su orden.
_ETAPAS: tuple[str, ...] = tuple(PROBABILIDADES_ETAPA_DEFAULT)

#: Años de adjudicaciones publicadas que se enseñan mientras no hay cierres.
ANIOS_HISTORIAL = 3
MUESTRA_HISTORIAL = 5
#: Contratos del año pasado que se dibujan uno a uno. Con más, un estrato no se ve.
MUESTRA_ANIO = 60


class ObjetivoAnual(BaseModel):
    """Lo ganado en el año natural frente al objetivo de la organización."""

    model_config = ConfigDict(extra="forbid")

    anio: int
    #: `None` = la organización no ha fijado objetivo.
    objetivo_eur: float | None = Field(default=None, gt=0)
    #: Importe adjudicado de lo ganado con cierre en el año.
    ganado_eur: float = Field(default=0, ge=0)
    #: Ganadas del año sin importe registrado: no suman, tampoco como cero.
    ganadas_sin_importe: int = Field(default=0, ge=0)
    #: Valor ponderado del pipeline abierto con adjudicación prevista en el año.
    previsto_eur: float = Field(default=0, ge=0)
    #: Lo que queda por ganar para llegar. `0` si ya se llegó; `None` sin objetivo.
    falta_eur: float | None = Field(default=None, ge=0)
    #: `ganado / objetivo`. Pasa de 1 cuando se supera.
    pct: float | None = Field(default=None, ge=0)

    @property
    def fin_previsto_eur(self) -> float:
        """En cuánto acabaría el año: lo ganado más lo previsto hasta diciembre."""
        return round(self.ganado_eur + self.previsto_eur, 2)


class ProbabilidadEtapa(BaseModel):
    """La probabilidad que se usa en una etapa, frente a la que se observa."""

    model_config = ConfigDict(extra="forbid")

    etapa: str
    #: Porcentaje con el que se pondera hoy (configurado o por defecto).
    usada: int = Field(ge=0, le=100)
    #: Porcentaje de las cerradas que pasaron por la etapa y acabaron ganadas.
    #: `None` por debajo de `n_minimo`.
    observada: int | None = Field(default=None, ge=0, le=100)
    #: Cerradas que pasaron por la etapa: ganadas, perdidas, desiertas y
    #: retiradas. Todas cuentan, porque ninguna salvo la ganada factura. Lo importado de una
    #: hoja, solo en la de presentada.
    n: int = Field(default=0, ge=0)
    ganadas: int = Field(default=0, ge=0)
    n_minimo: int = MINIMO_PROBABILIDAD


class ContratoPublico(BaseModel):
    """Un expediente que la organización ganó, según las adjudicaciones publicadas."""

    model_config = ConfigDict(extra="forbid")

    licitacion_id: str
    organo: str
    fecha: str
    importe_eur: float | None = None


class ObjetivoSugerido(BaseModel):
    """Una cifra de partida para el objetivo, a partir de lo ganado el año pasado."""

    model_config = ConfigDict(extra="forbid")

    clave: Literal["igual", "un_cuarto_mas", "doble"]
    importe_eur: float = Field(gt=0)


class AnioPublico(BaseModel):
    """El último año natural completo según lo publicado, contrato a contrato."""

    model_config = ConfigDict(extra="forbid")

    anio: int
    contratos: int = Field(default=0, ge=0)
    importe_eur: float = Field(default=0, ge=0)
    #: Los de más importe (hasta ``MUESTRA_ANIO``), por fecha de adjudicación.
    muestra: list[ContratoPublico] = Field(default_factory=list)
    objetivos: list[ObjetivoSugerido] = Field(default_factory=list)


class HistorialPublico(BaseModel):
    """Lo que se sabe de la organización por las adjudicaciones publicadas.

    Sólo dice lo que **ganó**: las derrotas no se publican por licitador en la
    mayoría de fuentes, así que de aquí no sale ninguna tasa de éxito.
    """

    model_config = ConfigDict(extra="forbid")

    #: NIF declarados por la organización. Con cero no hay nada que buscar.
    nifs: int = Field(default=0, ge=0)
    desde: str
    contratos: int = Field(default=0, ge=0)
    importe_eur: float = Field(default=0, ge=0)
    #: Los de más importe.
    muestra: list[ContratoPublico] = Field(default_factory=list)
    #: Con qué compararse al fijar el primer objetivo. ``None`` sin NIF declarado.
    anio_anterior: AnioPublico | None = None


def objetivo_anual(
    filas: Sequence[MetricRow],
    objetivo: float | None,
    prevision: Mapping[str, float],
    hoy: date,
) -> ObjetivoAnual:
    """Ganado, previsto y lo que falta en el año natural de ``hoy``.

    El año no depende del periodo de la pantalla: un objetivo anual contado
    sobre «últimos 90 días» no se podría leer.
    """
    ganadas = [
        fila
        for fila in filas
        if fila.get("outcome") == "won"
        and (cierre := instante_utc(fila.get("closed_at"))) is not None
        and hoy_peninsular(cierre).year == hoy.year
    ]
    importes = [float(v) for fila in ganadas if (v := fila.get("awarded_amount_eur")) is not None]
    ganado = round(sum(importes), 2)
    return ObjetivoAnual(
        anio=hoy.year,
        objetivo_eur=objetivo,
        ganado_eur=ganado,
        ganadas_sin_importe=len(ganadas) - len(importes),
        # También lo previsto para años anteriores: si sigue abierto, no se ha
        # adjudicado todavía, y lo antes que puede ganarse es este año.
        previsto_eur=round(
            sum(v for trimestre, v in prevision.items() if int(trimestre[:4]) <= hoy.year), 2
        ),
        falta_eur=round(max(objetivo - ganado, 0.0), 2) if objetivo else None,
        pct=ganado / objetivo if objetivo else None,
    )


def probabilidades_observadas(
    filas: Sequence[MetricRow],
    etapas_de_retirada: Mapping[int, str],
    ajustes: OrganizationSettings,
) -> list[ProbabilidadEtapa]:
    """De lo que pasó por cada etapa y ya se cerró, cuánto se ganó.

    Una ganada o perdida pasó por todas: sólo se llega a ellas desde
    presentada. Una retirada llegó hasta la etapa desde la que se retiró, que
    está en el ledger (``etapas_de_retirada``); sin ese dato se cuenta sólo en
    la primera, que es lo único seguro.

    Lo importado de una hoja (CU-59) cuenta sólo entre lo presentado. Una hoja de ofertas
    trae las que se presentaron, no las que se dejaron antes: en las etapas anteriores
    subiría la probabilidad sin que el equipo gane más.
    """
    n = dict.fromkeys(_ETAPAS, 0)
    ganadas = dict.fromkeys(_ETAPAS, 0)
    for fila in filas:
        resultado = fila.get("outcome")
        if resultado in ("won", "lost"):
            alcanzada = _ETAPAS[-1]
        elif resultado == "cancelled":
            alcanzada = etapas_de_retirada.get(int(fila["pursuit_id"]), _ETAPAS[0])
        else:
            continue
        tope = _ETAPAS.index(alcanzada) if alcanzada in _ETAPAS else 0
        primera = len(_ETAPAS) - 1 if fila.get("importada") else 0
        for etapa in _ETAPAS[primera : tope + 1]:
            n[etapa] += 1
            ganadas[etapa] += resultado == "won"
    return [
        ProbabilidadEtapa(
            etapa=etapa,
            usada=ajustes.probabilidad_de(etapa),
            observada=(
                round(100 * ganadas[etapa] / n[etapa]) if n[etapa] >= MINIMO_PROBABILIDAD else None
            ),
            n=n[etapa],
            ganadas=ganadas[etapa],
        )
        for etapa in _ETAPAS
    ]


def _contrato_publico(fila: FilaAdjudicacionPropiaReferencia) -> ContratoPublico:
    importe = fila["importe_adjudicado"]
    return ContratoPublico(
        licitacion_id=str(fila["licitacion_id"]),
        organo=str(fila["organo"]),
        fecha=(a_fecha(fila["fecha_adjudicacion"]) or date.min).isoformat(),
        importe_eur=float(importe) if importe is not None else None,
    )


def _totales(filas: Sequence[FilaAdjudicacionPropiaReferencia]) -> tuple[int, float]:
    """Expedientes e importe del conjunto entero: van repetidos en cada fila."""
    if not filas:
        return 0, 0.0
    return int(filas[0]["total_expedientes"]), round(float(filas[0]["total_importe"] or 0), 2)


def construir_historial(
    filas: Sequence[FilaAdjudicacionPropiaReferencia],
    *,
    nifs: int,
    desde: str,
    anio_anterior: AnioPublico | None = None,
) -> HistorialPublico:
    """El historial publicado a partir de las adjudicaciones propias, ya ordenadas."""
    contratos, importe = _totales(filas)
    return HistorialPublico(
        nifs=nifs,
        desde=desde,
        contratos=contratos,
        importe_eur=importe,
        muestra=[_contrato_publico(fila) for fila in filas[:MUESTRA_HISTORIAL]],
        anio_anterior=anio_anterior,
    )


def construir_anio_publico(
    filas: Sequence[FilaAdjudicacionPropiaReferencia], anio: int
) -> AnioPublico:
    """El año natural ``anio`` a partir de sus adjudicaciones, con objetivos de partida."""
    contratos, importe = _totales(filas)
    factores: tuple[tuple[Literal["igual", "un_cuarto_mas", "doble"], float], ...] = (
        ("igual", 1),
        ("un_cuarto_mas", 1.25),
        ("doble", 2),
    )
    return AnioPublico(
        anio=anio,
        contratos=contratos,
        importe_eur=importe,
        muestra=sorted((_contrato_publico(fila) for fila in filas), key=lambda c: c.fecha),
        # Tres cifras significativas: un objetivo se dice redondo.
        objetivos=[
            ObjetivoSugerido(clave=clave, importe_eur=float(f"{importe * factor:.3g}"))
            for clave, factor in factores
            if importe > 0
        ],
    )
