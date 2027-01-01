"""Lo leído del pliego contra lo que publica el anuncio: si se contradicen, gana el anuncio.

El anuncio es un dato del órgano y la ficha, una lectura (ADR-046). El hecho que lo
contradice no se enseña: el dato oficial ya está, con su fuente, encima de la ficha.
No se borra de la tabla, así que vuelve si el órgano rectifica.

Solo se quita lo que se contradice **sin interpretar nada**: el peso del precio, si el
pliego y el anuncio traen uno cada uno, y el porcentaje de una garantía, igual. El texto
de los dos tiene que hablar de eso y de nada más. También el juicio de valor que no cabe
al lado del precio publicado, si la ficha reparte los 100 puntos sin nombrar el precio.
Ante la duda, el hecho se queda.

shortcut: solo expedientes sin lotes, porque un hecho del pliego no siempre dice de qué
lote es; abrirlo a los lotes si la medida semanal los señala.

Puro: sin base de datos.
"""

from __future__ import annotations

import math
import re
from collections.abc import Iterable

from services.rag.ficha_eval import _palabras
from shared.dto import CondicionesAmbito, CondicionesOficiales, CriterioOficial, GarantiaOficial
from shared.tender_facts import FactItem, MonetaryFact, TenderFactSheet, WeightedCriterion

#: Medio punto: el mismo margen con el que se examinan los modelos.
TOLERANCIA_PESO = 0.5
_PRECIO = frozenset(["precio", "precios", "economica", "economico", "economicas", "economicos"])
#: Con cualquiera de estos, el precio puede estar en la ficha aunque lleve otro tipo.
_OTRO_NOMBRE_DEL_PRECIO = (
    _PRECIO
    | frozenset(["coste", "costes", "cost", "baja", "tarifa", "tarifas"])
    | frozenset(["presupuesto", "importe", "descuento"])
    | frozenset(["preu", "preus", "prezo", "prezos", "prezioa"])
)
#: Lo que puede acompañar al precio sin sumarle ni quitarle nada.
_JUNTO_AL_PRECIO = _PRECIO | frozenset(
    [
        "oferta",
        "ofertado",
        "ofertada",
        "proposicion",
        "propuesta",
        "importe",
        "criterio",
        "valoracion",
        "total",
        "puntos",
        "hasta",
        "maximo",
        "contrato",
        "licitacion",
    ]
)
_JUNTO_A_LA_GARANTIA = frozenset(
    [
        "garantia",
        "ciento",
        "importe",
        "precio",
        "final",
        "ofertado",
        "adjudicacion",
        "presupuesto",
        "base",
        "licitacion",
        "valor",
        "contrato",
        "sin",
        "iva",
        "excluido",
        "sobre",
        "se",
        "exige",
        "exigira",
        "constituir",
    ]
)
_PORCENTAJE = re.compile(r"(\d+(?:[.,]\d+)?)\s*(?:%|por ciento)")
#: ``GuaranteeTypeCode`` de CODICE.
_TIPO_POR_CODIGO = {"1": "provisional", "2": "definitiva"}

#: Un hecho y la familia de la ficha en la que está.
HechoQuitado = tuple[str, FactItem]


def _solo_dice(texto: str | None, palabras: frozenset[str]) -> bool:
    return all(p in palabras or p.isdigit() for p in _palabras(texto or ""))


def _cerca(leidos: Iterable[float], publicado: float, *, margen: float) -> bool:
    """¿Es ``publicado`` alguno de ``leidos``, aunque uno venga en tanto por uno?"""
    return any(
        math.isclose(a, b, abs_tol=margen)
        for leido in leidos
        for a in ((leido, leido * 100) if leido <= 1 else (leido,))
        for b in ((publicado, publicado * 100) if publicado <= 1 else (publicado,))
    )


def _precio_leido(facts: TenderFactSheet) -> WeightedCriterion | None:
    """El criterio del precio, si la ficha trae uno solo y no puede ser una parte o una suma."""
    candidatos = [
        c
        for c in facts.award_criteria
        if c.criterion_type == "price" or _palabras(c.name) & _PRECIO
    ]
    if len(candidatos) != 1:
        return None
    (c,) = candidatos
    es_el_precio = c.criterion_type == "price" and _palabras(c.name) & _PRECIO
    return c if es_el_precio and _solo_dice(c.name, _JUNTO_AL_PRECIO) else None


def _juicio_sin_precio(facts: TenderFactSheet) -> list[WeightedCriterion]:
    """El juicio de valor con peso, si la ficha reparte 100 puntos y no nombra el precio.

    Los demás tipos no cuentan: «criterios automáticos, 60» puede traer el precio dentro.
    """
    con_peso = [c for c in facts.award_criteria if c.weight_pct]
    total = sum(c.weight_pct or 0.0 for c in con_peso)
    if not _cerca((total,), 100.0, margen=TOLERANCIA_PESO) or any(
        c.criterion_type == "price" or _palabras(c.name) & _OTRO_NOMBRE_DEL_PRECIO
        for c in facts.award_criteria
    ):
        return []
    return [c for c in con_peso if c.criterion_type == "judgement"]


def _peso_del_precio(oficiales: list[CriterioOficial]) -> float | None:
    """El peso oficial del precio; ``None`` si no está claro cuál es.

    ``es_precio`` no basta: la ingesta lo deduce también de «los demás criterios
    mediante fórmulas», por el código.
    """
    del_precio = [c for c in oficiales if c.es_precio or _palabras(c.descripcion or "") & _PRECIO]
    if len(del_precio) != 1 or any(c.padre_orden is not None for c in oficiales):
        return None
    (c,) = del_precio
    nombra_el_precio = _palabras(c.descripcion or "") & _PRECIO
    return c.peso_pct if nombra_el_precio and _solo_dice(c.descripcion, _JUNTO_AL_PRECIO) else None


def _garantia_leida(facts: TenderFactSheet, tipo: str) -> tuple[MonetaryFact, float] | None:
    """La garantía de ``tipo`` y su porcentaje, si la ficha trae una y solo dice eso."""
    del_tipo = [g for g in facts.guarantees if tipo in _palabras(g.description)]
    if len(del_tipo) != 1:
        return None
    (g,) = del_tipo
    porcentajes = _PORCENTAJE.findall(g.description)
    if len(porcentajes) != 1 or not _solo_dice(g.description, _JUNTO_A_LA_GARANTIA | {tipo}):
        return None
    return g, float(porcentajes[0].replace(",", "."))


def _porcentaje_de_garantia(oficiales: list[GarantiaOficial], tipo: str) -> float | None:
    """El publicado para ``tipo``; ``None`` si no hay uno solo."""
    del_tipo = [g for g in oficiales if _TIPO_POR_CODIGO.get(g.tipo_codigo or "") == tipo]
    return del_tipo[0].porcentaje if len(del_tipo) == 1 else None


def contrastable(facts: TenderFactSheet) -> bool:
    """¿Trae la ficha algo que el anuncio pueda contradecir? Si no, ni se lee el anuncio."""
    return len(facts.lots) <= 1 and (
        _precio_leido(facts) is not None
        or bool(_juicio_sin_precio(facts))
        or any(_garantia_leida(facts, tipo) for tipo in _TIPO_POR_CODIGO.values())
    )


def contrastar(
    facts: TenderFactSheet, oficiales: CondicionesOficiales | None, *, con_lotes: bool = False
) -> tuple[TenderFactSheet, list[HechoQuitado]]:
    """La ficha sin lo que contradice al anuncio, y lo que se ha quitado.

    ``con_lotes``: el expediente está dividido, aunque sus condiciones sean comunes.
    """
    if oficiales is None or con_lotes or len(facts.lots) > 1 or len(oficiales.ambitos) != 1:
        return facts, []
    ambito: CondicionesAmbito = oficiales.ambitos[0]
    if ambito.lote_numero is not None:
        return facts, []
    quitados: list[HechoQuitado] = []
    # El anuncio contradice el peso, no el mínimo para pasar: ese sigue, sin su peso.
    cortes: list[FactItem] = []
    # Un cero publicado es un campo sin rellenar, no un peso ni un porcentaje.
    precio, peso = _precio_leido(facts), _peso_del_precio(ambito.criterios)
    leidos = [c.weight_pct for c in facts.award_criteria if c.weight_pct is not None]
    total = sum(leidos)
    # El pliego puede repartir 80 puntos donde el anuncio reparte 100. Si a algún criterio
    # le falta el peso no se sabe cuántos reparte, salvo que los demás ya sumen 100.
    se_sabe = len(leidos) == len(facts.award_criteria) or _cerca(
        (total,), 100.0, margen=TOLERANCIA_PESO
    )
    if precio is not None and precio.weight_pct and peso and se_sabe:
        pesos = (precio.weight_pct, precio.weight_pct * 100 / total)
        if not _cerca(pesos, peso, margen=TOLERANCIA_PESO):
            quitados.append(("award_criteria", precio))
    # Con el precio en 51, el juicio no puede pasar de 49: son notas de dentro de la
    # evaluación técnica, que a veces solo es un mínimo para pasar. Si el anuncio publica
    # alguno de esos pesos, el que no cuadra es otro.
    juicio = _juicio_sin_precio(facts)
    puntos = [c.weight_pct or 0.0 for c in juicio]
    publicados = [c.peso_pct for c in ambito.criterios if c.peso_pct and not c.es_precio]
    if (
        peso
        and peso > 1
        and sum(puntos) + peso > 100.0 + TOLERANCIA_PESO
        and not any(_cerca([*puntos, sum(puntos)], p, margen=TOLERANCIA_PESO) for p in publicados)
    ):
        quitados += [("award_criteria", c) for c in juicio]
        cortes = [
            c.model_copy(update={"weight_pct": None})
            for c in juicio
            if c.minimum_threshold_pct is not None or c.minimum_threshold_points is not None
        ]
    for tipo in _TIPO_POR_CODIGO.values():
        garantia = _garantia_leida(facts, tipo)
        publicado = _porcentaje_de_garantia(ambito.garantias, tipo)
        if garantia and publicado and not _cerca((garantia[1],), publicado, margen=0.01):
            quitados.append(("guarantees", garantia[0]))
    if not quitados:
        return facts, []
    fuera = {id(hecho) for _, hecho in quitados}
    return facts.model_copy(
        update={
            familia: [
                *(h for h in getattr(facts, familia) if id(h) not in fuera),
                *(cortes if familia == "award_criteria" else ()),
            ]
            for familia, _ in quitados
        }
    ), quitados
