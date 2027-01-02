"""Pipeline de renovaciones: contratos adjudicados que vencen próximamente.

La fecha de fin efectiva se calcula en SQL con esta prioridad:

1. ``licitaciones.fecha_fin`` explícita (solo ~6% de las filas).
2. ``fecha_inicio + duracion`` (unidades CODICE: ANN/MON/DAY).
3. ``fecha_adjudicacion + duracion`` como último recurso.

Un contrato que vence es una oportunidad: o lo defiende el adjudicatario
actual o se lo disputa quien llegue primero a la relicitación.

Aquí quedan los DTOs del contrato API↔web y los dos agregados de la ventana.
El **listado** (``proximas_renovaciones``, con su orden por score de
oportunidad) se movió a ``db/repositories/renovaciones.py`` por ADR-022 y se
re-exporta desde aquí, y el SQL de los dos agregados bajó a ese mismo
módulo el 2026-10-25: aquí queda la definición de «contrato caliente»
(:data:`RIESGO_ALTO`, :data:`DIAS_CALIENTE`) y la forma de la respuesta.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from typing import Literal

from pydantic import BaseModel, Field, TypeAdapter

from db.repositories.licitaciones.filtros import Clausula

# Los dos agregados aplican el mismo tope que `GET /renovaciones` y que el
# horizonte del scoring de retención (`HORIZONTE_RENOVACIONES_MAX_MESES`, en el
# repositorio): un clamp propio aquí dejaría el resumen y el listado midiendo
# ventanas distintas el día que alguien cambie uno.
from db.repositories.renovaciones import (
    FilaRenovacion,
    OrderBy,
    TotalesVentanaFila,
    resumen_por_empresa,
    totales_ventana,
)

# `proximas_renovaciones` se re-exporta: su SQL se movió a `db/` (ADR-022) pero
# el nombre sigue importándose desde aquí en `services/pursuits_agenda.py`,
# `scheduler/competitor_alerts.py` y la suite. Es un alias, no una capa
# passthrough (ADR-024): los llamadores nuevos deben ir al repository.
from db.repositories.renovaciones import (
    proximas_renovaciones as proximas_renovaciones,
)
from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
from services.precalculo import Precalculo
from services.relicitacion import TablaRelicitacion, estimar, tabla_vigente, turno
from services.renovaciones_prorroga import meses_de_prorroga, sumar_meses
from services.segmento_renovaciones import Segmento
from shared.dates import hoy_peninsular
from shared.dto import EstimacionRelicitacion
from shared.sistema_contratacion import SistemaContratacion

SIN_SEGMENTO = Segmento()

# ── Umbrales de "contrato caliente" ───────────────────────────────────────
# Definición canónica y única (ADR-014): vivía duplicada en el cliente
# (`renovaciones/page.tsx` la calculaba sobre una lista truncada a 1000 filas y
# la presentaba como total del dataset). Al vivir aquí, el número que ve el
# usuario es el del dataset completo y hay un solo sitio donde cambiarla.
#
# Uno de cada cuatro contratos que se vuelven a licitar cambia de proveedor, así
# que alto es claramente más que eso: 406 de 7.528 contratos que vencían en 12
# meses el 2026-12-27. Era 0,6, el corte de un modelo que daba un 83 % de media;
# con la regla histórica no lo pasaba casi ninguno.
RIESGO_ALTO = 0.35
DIAS_CALIENTE = 30


# ── DTOs de respuesta ─────────────────────────────────────────────────────
# El contrato API↔web (AGENTS §3.5) exige que la forma viaje en el OpenAPI:
# sin esto las rutas devuelven `dict[str, Any]`, el cliente generado las tipa
# como `{ [key: string]: unknown }` y el frontend reescribe la forma a mano.
# Ver scripts/check_openapi_contract.py.


class Renovacion(EstimacionRelicitacion):
    """Un contrato-adjudicatario que acaba dentro de la ventana, o que puede estar en prórroga.

    Los campos **no llevan default**: la query siempre devuelve todas las
    columnas, así que la clave está siempre presente aunque el valor sea
    ``None``. Ponerles default los marcaría opcionales en el OpenAPI y el
    cliente generado tendría que tratar `undefined` en sitios donde nunca
    ocurre.
    """

    licitacion_id: str
    titulo: str | None
    organo_contratacion: str | None
    cpv: str | None
    ccaa: str | None
    url: str | None
    #: ``marco`` o ``sda`` cuando lo que vence es un acuerdo marco o un sistema
    #: dinámico: se relicita el marco entero, y la fila es uno de sus admitidos,
    #: no un contrato con importe propio. ``None`` si la fuente no lo dice.
    sistema_contratacion: SistemaContratacion | None
    empresa_id: int | None
    empresa: str | None
    es_ute: int | None
    importe_adjudicado: float | None
    fecha_adjudicacion: str | None
    duracion_valor: float | None
    duracion_unidad: str | None
    fecha_fin_efectiva: str | None
    #: Negativo si ya acabó y sigue aquí porque su prórroga puede estar viva.
    dias_restantes: int | None
    riesgo_cambio: float | None
    retencion_model_version: int | None
    #: ``real`` si la fuente publicó la fecha de fin; ``estimada_inicio`` o
    #: ``estimada_adjudicacion`` si se calculó con la duración; ``desconocida``
    #: si no hubo con qué. Ver ``db/sql_fragments.py::FECHA_FIN_ORIGEN_SQL``.
    fecha_fin_origen: str | None
    #: Prórroga máxima que declara el pliego, leída de la ficha estructurada.
    #: ``None`` cuando no hay ficha o la cláusula no expresa una duración.
    prorroga_meses: int | None
    #: ``fecha_fin_efectiva`` más la prórroga: el último día en que el contrato
    #: puede seguir vivo sin volver a licitarse.
    fecha_fin_con_prorroga: str | None


class FilaListado(FilaRenovacion):
    """Una fila con la prórroga del pliego ya leída. Es lo que guarda la ingesta.

    La estimación del concurso siguiente no está: se hace al servirla, con la tabla de
    la última pasada, que en la propia pasada todavía es la anterior.
    """

    prorroga_meses: int | None
    fecha_fin_con_prorroga: str | None


def _con_prorroga(filas: Sequence[FilaRenovacion]) -> list[FilaListado]:
    """Añade a cada fila la prórroga que dice la ficha del pliego y la fecha fin máxima.

    Se hace aquí y no en SQL porque la cláusula de prórroga es texto con
    evidencia, no un número: interpretarla es dominio.
    """
    clausulas = TenderFactSheetsRepository().hechos_de_plazo(
        sorted({f["licitacion_id"] for f in filas}), lista="extensions"
    )
    salida: list[FilaListado] = []
    for fila in filas:
        hechos, _ = clausulas.get(fila["licitacion_id"], ([], None))
        meses = meses_de_prorroga({"extensions": hechos})
        salida.append(
            {
                **fila,
                "prorroga_meses": meses,
                "fecha_fin_con_prorroga": sumar_meses(fila["fecha_fin_efectiva"], meses),
            }
        )
    return salida


class RenovacionesResult(BaseModel):
    """Respuesta de ``GET /competitive/renovaciones``."""

    items: list[Renovacion] = Field(default_factory=list)
    months_ahead: int


class CarteraEmpresa(BaseModel):
    """Cartera en juego de una empresa dentro de la ventana."""

    empresa_id: int | None
    empresa: str | None
    contratos_venciendo: int
    importe_en_juego: float
    proximo_vencimiento: str | None


class RenovacionesTotales(BaseModel):
    """Totales sobre el dataset completo (no sobre la página servida)."""

    contratos_venciendo: int
    importe_en_juego: float
    importe_alto_riesgo: float
    calientes: int
    #: Desde qué ``riesgo_cambio`` cuentan los dos anteriores (0-1): la pantalla
    #: lo rotula y colorea con él.
    riesgo_alto: float


class RenovacionesResumenResult(BaseModel):
    """Respuesta de ``GET /competitive/renovaciones/resumen``."""

    items: list[CarteraEmpresa] = Field(default_factory=list)
    months_ahead: int
    totales: RenovacionesTotales


resumen_renovaciones = resumen_por_empresa


def totales_renovaciones(
    *,
    months_ahead: int = 6,
    tecnologias: list[str] | None = None,
    min_importe: float | None = None,
    max_importe: float | None = None,
    segmento: Sequence[Clausula] = (),
) -> TotalesVentanaFila:
    """Totales agregados (sin GROUP BY) de contratos que vencen en la ventana.

    Devuelve las cuatro cifras del panel de renovaciones calculadas sobre el
    **dataset completo**: número de contratos, importe en juego, importe en
    riesgo alto y contratos "calientes" (riesgo alto venciendo en menos de
    ``DIAS_CALIENTE`` días).

    Las dos últimas se computaban en el cliente sumando la lista paginada
    (`limit=1000`) y se presentaban como totales, que es el patrón nº2 de
    ADR-014: si hay más contratos que el tope, el usuario ve cifras
    silenciosamente bajas.
    """
    rows = totales_ventana(
        months_ahead=months_ahead,
        tecnologias=tecnologias,
        riesgo_alto=RIESGO_ALTO,
        dias_caliente=DIAS_CALIENTE,
        min_importe=min_importe,
        max_importe=max_importe,
        segmento=segmento,
    )
    if not rows:
        return {
            "contratos_venciendo": 0,
            "importe_en_juego": 0.0,
            "importe_alto_riesgo": 0.0,
            "calientes": 0,
        }
    return rows[0]


# ── Lo que sirven las dos rutas ───────────────────────────────────────────

#: Los órdenes del SQL y el que se hace aquí: por cuándo se espera el concurso siguiente.
Orden = Literal[OrderBy, "concurso"]


@dataclass(frozen=True)
class FiltrosRenovaciones(Segmento):
    """Los filtros del listado; por defecto, los de la pantalla al abrirse.

    Un segmento (:class:`services.segmento_renovaciones.Segmento`) más la ventana
    y la página. Los valores por defecto tienen que ser los de
    ``use-renovaciones.ts``: con otros, la primera carga no encuentra lo que dejó
    la ingesta y vuelve a calcular.
    """

    months: int = 6
    empresa_id: int | None = None
    empresa_ids: tuple[int, ...] = ()
    #: También los que ya acabaron y cuya prórroga puede seguir viva.
    en_prorroga: bool = True
    order_by: Orden = "score"
    limit: int = 200
    offset: int = 0


def listado_renovaciones(filtros: FiltrosRenovaciones) -> RenovacionesResult:
    """El listado de vencimientos, con la prórroga del pliego y el concurso siguiente."""
    guardadas = RENOVACIONES.leer_de_hoy() if filtros == FiltrosRenovaciones() else None
    filas = _calcular_filas(filtros) if guardadas is None else guardadas
    tabla = tabla_vigente()
    return RenovacionesResult.model_validate(
        {
            "items": [{**fila, **_estimar(tabla, fila).model_dump()} for fila in filas],
            "months_ahead": filtros.months,
        }
    )


def _estimar(tabla: TablaRelicitacion | None, fila: FilaRenovacion) -> EstimacionRelicitacion:
    return estimar(tabla, fila, fila["fecha_fin_efectiva"], fila["fecha_fin_origen"])


def _calcular_filas(filtros: FiltrosRenovaciones) -> list[FilaListado]:
    # La estimación no está en SQL: para ordenar por ella se trae la ventana entera y se
    # corta después. Cortar antes ordenaría las que acaban antes, no las que salen antes.
    # shortcut: a 5 años son miles de filas por petición sin caché; guardar la fecha
    # estimada en una columna si ese orden llega a tardar.
    por_concurso = filtros.order_by == "concurso"
    filas = proximas_renovaciones(
        months_ahead=filtros.months,
        empresa_id=filtros.empresa_id,
        empresa_ids=filtros.empresa_ids,
        tecnologias=list(filtros.tecnologias),
        min_importe=filtros.min_importe,
        max_importe=filtros.max_importe,
        segmento=filtros.sin_tecnologias.clausulas(),
        en_prorroga=filtros.en_prorroga,
        order_by="fecha" if filtros.order_by == "concurso" else filtros.order_by,
        limit=None if por_concurso else filtros.limit,
        offset=filtros.offset,
    )
    if por_concurso:
        tabla, hoy = tabla_vigente(), hoy_peninsular()
        filas.sort(key=lambda fila: turno(_estimar(tabla, fila), hoy))
        filas = filas[filtros.offset : filtros.offset + filtros.limit]
    return _con_prorroga(filas)


def cartera_en_juego(
    *, months: int, segmento: Segmento = SIN_SEGMENTO
) -> RenovacionesResumenResult:
    """La cartera por empresa y los totales de la ventana, del segmento pedido."""
    de_entrada = months == FiltrosRenovaciones.months and segmento == SIN_SEGMENTO
    guardada = CARTERA.leer_de_hoy() if de_entrada else None
    return _calcular_cartera(months, segmento) if guardada is None else guardada


def _calcular_cartera(months: int, segmento: Segmento = SIN_SEGMENTO) -> RenovacionesResumenResult:
    tecnologias = list(segmento.tecnologias)
    clausulas = segmento.sin_tecnologias.clausulas()
    return RenovacionesResumenResult.model_validate(
        {
            "items": resumen_renovaciones(
                months_ahead=months,
                tecnologias=tecnologias,
                min_importe=segmento.min_importe,
                max_importe=segmento.max_importe,
                segmento=clausulas,
            ),
            "months_ahead": months,
            "totales": {
                **totales_renovaciones(
                    months_ahead=months,
                    tecnologias=tecnologias,
                    min_importe=segmento.min_importe,
                    max_importe=segmento.max_importe,
                    segmento=clausulas,
                ),
                "riesgo_alto": RIESGO_ALTO,
            },
        }
    )


RENOVACIONES = Precalculo(
    "cm_renovaciones_v3",
    TypeAdapter(list[FilaListado]),
    lambda: _calcular_filas(FiltrosRenovaciones()),
)
CARTERA = Precalculo(
    "cm_renovaciones_cartera_v2",
    TypeAdapter(RenovacionesResumenResult),
    lambda: _calcular_cartera(FiltrosRenovaciones.months),
)
