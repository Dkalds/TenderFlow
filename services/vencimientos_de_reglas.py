"""Los contratos que se acaban en el mercado de las reglas de una persona.

Qué contratos se acaban en doce meses es lo mismo para todos y solo cambia con la
ingesta: recorrerlos cuesta 2,2 s (producción, 2026-12-31), así que la lista se
precalcula. Con qué reglas casan se mira en cada petición.
"""

from __future__ import annotations

from collections.abc import Sequence

from pydantic import BaseModel, TypeAdapter

from db.repositories.licitaciones.filtros import Clausula
from db.repositories.renovaciones import VencimientoVentana, vencimientos_de_la_ventana
from services.precalculo import Precalculo
from services.segmento_renovaciones import Segmento, casan_por_tandas
from services.watchlist_rules import WatchlistRule, clausulas_criterios

#: Hasta cuándo se mira: lo que se empieza a preparar con un año.
MESES = 12

#: ``(contrato, importe adjudicado)``, lo que antes acaba, primero. Sin título ni
#: empresas: con ellos la ventana pesa 3,7 MB y solo se enseñan unos pocos.
VENTANA = Precalculo(
    "wl_vencimientos",
    TypeAdapter(list[tuple[str, float | None]]),
    lambda: [
        (f["licitacion_id"], f["importe_adjudicado"])
        for f in vencimientos_de_la_ventana(months_ahead=MESES)
    ],
)


class VencimientoDeRegla(BaseModel):
    """Un contrato que se acaba, con quien lo tiene."""

    licitacion_id: str
    titulo: str | None = None
    organo: str | None = None
    #: Quienes lo tienen: más de una en una UTE o con lotes.
    empresas: list[str]
    #: Sin IVA (ADR-032). ``None`` con varias adjudicaciones: una UTE repite la
    #: del contrato en cada miembro, y sumarlas la contaría dos veces.
    importe_adjudicado: float | None = None
    fecha_fin: str
    #: ``real`` o de qué rama se estimó: la mayoría de las fechas se calcula.
    fecha_fin_origen: str


class VencimientosDeReglas(BaseModel):
    """Los contratos que se acaban en el mercado de varias reglas, sin repetir."""

    items: list[VencimientoDeRegla]
    total: int


def vencimientos_de_reglas(reglas: Sequence[WatchlistRule], *, limit: int) -> VencimientosDeReglas:
    """Lo que antes acaba, primero. Una regla sin segmento no aporta ninguno."""
    con_segmento = [
        (segmento, _clausulas(regla, segmento))
        for regla in reglas
        if not regla.solo_relanzadas
        and (not (segmento := Segmento.de_regla(regla)).vacio or regla.cpvs_efectivos)
    ]
    if not con_segmento:
        return VencimientosDeReglas(items=[], total=0)
    ventana = VENTANA.leer_de_hoy() or VENTANA.calcular()
    casan = casan_por_tandas(
        [clausulas for _, clausulas in con_segmento],
        list({licitacion_id for licitacion_id, _ in ventana}),
    )
    # Con un lote que cumpla el importe entra el contrato entero.
    contratos = list(
        dict.fromkeys(
            licitacion_id
            for licitacion_id, importe in ventana
            if any(
                licitacion_id in ids and segmento.en_importe(importe)
                for (segmento, _), ids in zip(con_segmento, casan, strict=True)
            )
        )
    )
    por_contrato: dict[str, list[VencimientoVentana]] = {}
    for fila in vencimientos_de_la_ventana(months_ahead=MESES, licitacion_ids=contratos[:limit]):
        por_contrato.setdefault(fila["licitacion_id"], []).append(fila)
    return VencimientosDeReglas(
        items=[_contrato(filas) for filas in por_contrato.values()], total=len(contratos)
    )


def _clausulas(regla: WatchlistRule, segmento: Segmento) -> list[Clausula]:
    """Las del segmento y lo que la pestaña Renovaciones no filtra: aquí no se enlaza con ella."""
    return [
        *segmento.clausulas(),
        *clausulas_criterios(
            WatchlistRule(
                cpvs=list(regla.cpvs_efectivos),
                excluir_cpvs=regla.excluir_cpvs,
                excluir_organos=regla.excluir_organos,
            )
        ),
    ]


def _contrato(filas: Sequence[VencimientoVentana]) -> VencimientoDeRegla:
    primera = filas[0]
    return VencimientoDeRegla(
        licitacion_id=primera["licitacion_id"],
        titulo=primera["titulo"],
        organo=primera["organo"],
        empresas=list(dict.fromkeys(f["empresa"] for f in filas if f["empresa"])),
        importe_adjudicado=primera["importe_adjudicado"] if len(filas) == 1 else None,
        fecha_fin=primera["fecha_fin"],
        fecha_fin_origen=primera["fecha_fin_origen"],
    )
