"""El segundo lector de la ficha: lo dudoso entra solo si otro modelo lee lo mismo (ADR-046).

Es dudoso un hecho cuya cita no aparece en el pliego, todos los de una respuesta
cortada y, mientras el titular esté degradado, todos. Otro modelo, de otra familia,
lee solo las páginas que citaban y las de al lado, sin saber qué dijo el primero.

Puro: sin base de datos ni red. La llamada la hace ``services/rag/fact_sheet.py``.
"""

from __future__ import annotations

import re
from collections import Counter
from collections.abc import Sequence
from datetime import date

from db.repositories.documentos import PaginaConCita
from services.rag.ficha_eval import (
    _NO_ALFANUMERICO,
    _PALABRAS_VACIAS,
    _comparar_campo,
    _mismo_nombre,
    _palabras,
    _plano,
    _vinculo,
)
from shared.tender_facts import FactItem, TenderFactSheet, WeightedCriterion

_SIN_DATO = frozenset({"description", "confidence", "evidence"})
#: De qué habla el hecho. No bastan para darlo por confirmado: no dicen qué exige.
_NOMBRES = frozenset({"name", "role", "concept"})
#: Los que el pliego redacta: dos lectores los copian con palabras distintas.
_ESCRITOS = _NOMBRES | {"target", "convenio"}
#: Dónde coloca cada lector el hecho. Si no coinciden, queda sin decir.
_COLOCACION = frozenset({"criterion_type", "scope", "subsanable"})
#: Lo que lleva un campo cuando el pliego no lo dice.
_VACIOS: tuple[object, ...] = (None, {}, "other", "otro", "otra")
_CIFRA = re.compile(r"\d+(?:[.,]\d+)*")
_MILES = re.compile(r"\d{1,3}(?:\.\d{3})+")
_EN_LETRA = {
    "dos": 2, "tres": 3, "cuatro": 4, "cinco": 5, "seis": 6, "siete": 7, "ocho": 8, "nueve": 9,
    "diez": 10, "doce": 12, "quince": 15, "dieciocho": 18, "veinte": 20, "veinticuatro": 24,
    "treinta": 30, "cuarenta": 40, "cincuenta": 50, "sesenta": 60, "noventa": 90, "cien": 100,
}  # fmt: skip
_NEGACION = frozenset(
    [
        "no",
        "ni",
        "sin",
        "ningun",
        "ninguna",
        "ninguno",
        "nunca",
        "prohibe",
        "prohibida",
        "prohibido",
        "exenta",
        "exento",
        "salvo",
        "excepto",
    ]
)
#: Lo que va entre la negación y lo que niega («no se permite»).
_TRAS_LA_NEGACION = _PALABRAS_VACIAS | {"se", "sera", "un", "una"}
#: Palabras que hacen de dos hechos con la misma cifra dos hechos distintos.
_CLASES = frozenset(
    ["provisional", "definitiva", "complementaria", "leve", "leves", "grave", "graves"]
)
#: Si un lector dice lo de la izquierda y el otro lo de la derecha, se contradicen. Que
#: uno de los dos no lo diga no los separa.
_OPUESTAS = (
    (
        frozenset(["obligatoria", "obligatorio", "exige", "exigen", "exigira", "exigida"]),
        frozenset(["potestativa", "potestativo", "voluntaria", "voluntario", "valora", "valorara"]),
    ),
    (frozenset(["global"]), frozenset(["ambito"])),
    (
        frozenset(["minimo", "minima", "minimos", "minimas"]),
        frozenset(["maximo", "maxima", "maximos", "maximas"]),
    ),
)
#: El año de una norma («ISO 9001:2015»): unos pliegos lo escriben y otros no.
_EDICION = re.compile(r"(?<=\d):((?:19|20)\d\d)\b")
#: Los organismos que adoptan una norma, que tampoco se escriben siempre.
_ORGANISMOS = frozenset({"une", "iec"})
#: Familias en las que cada hecho que falta es una pérdida. En las demás, dos lecturas
#: redactan lo mismo de tantas formas que compararlas hecho a hecho lo duplicaría.
_HECHO_A_HECHO = frozenset(
    {"award_criteria", "guarantees", "technical_solvency", "economic_solvency"}
)


def paginas_a_releer(
    dudosos: TenderFactSheet, paginas: Sequence[PaginaConCita], *, max_chars: int
) -> list[PaginaConCita]:
    """Las páginas citadas y sus vecinas que caben en ``max_chars``, en orden.

    Primero las más citadas. shortcut: una sola llamada, así que lo citado en
    páginas que no caben se descarta; repartirlo en varias si el registro
    ``fact_sheet_segundo_lector`` descarta mucho por eso.
    """
    por_clave = {(p["documento_id"], p["page_number"]): p for p in paginas}
    citadas = Counter(
        clave
        for familia in TenderFactSheet.model_fields
        for hecho in getattr(dudosos, familia)
        for clave in {(e.documento_id, e.page_number) for e in hecho.evidence}
        if clave in por_clave
    )
    orden = [clave for clave, _ in citadas.most_common()]
    vecinas = [(doc, n + paso) for doc, n in orden for paso in (-1, 1)]
    elegidas: set[tuple[int, int]] = set()
    usados = 0
    for clave in dict.fromkeys([*orden, *vecinas]):
        pagina = por_clave.get(clave)
        if pagina is None or usados + len(pagina["texto"]) > max_chars:
            continue
        elegidas.add(clave)
        usados += len(pagina["texto"])
    return [por_clave[clave] for clave in sorted(elegidas)]


def familias_con_hechos(facts: TenderFactSheet) -> list[str]:
    return [familia for familia in TenderFactSheet.model_fields if getattr(facts, familia)]


def _numero(cifra: str) -> float | str:
    """«300.000», «300000» y «300.000,00» son el mismo número; «5» y «5,00», también."""
    if "," in cifra or _MILES.fullmatch(cifra):
        cifra = cifra.replace(".", "").replace(",", ".")
    try:
        return float(cifra)
    except ValueError:
        return cifra


def _cifras(texto: str) -> set[float | str]:
    texto = _EDICION.sub("", texto)
    en_letra = {float(_EN_LETRA[p]) for p in _palabras(texto) if p in _EN_LETRA}
    return {_numero(c) for c in _CIFRA.findall(texto)} | en_letra


def _valor(hecho: FactItem, campo: str) -> object:
    """El campo tal cual, salvo que no decir cuántos es decir uno."""
    valor: object = getattr(hecho, campo)
    return 1 if campo == "quantity" and valor is None else valor


def _cifras_de_mas(hecho: FactItem) -> set[float | str]:
    """Las del texto que no están ya en un campo, que se compara aparte."""
    ya: set[float | str] = set()
    for campo in type(hecho).model_fields.keys() - _SIN_DATO:
        valor = _valor(hecho, campo)
        if isinstance(valor, date):
            ya |= {float(valor.day), float(valor.month), float(valor.year)}
        elif isinstance(valor, int | float):
            # Un umbral en tanto por uno está escrito en tanto por ciento.
            ya |= {float(valor), round(valor * 100, 6)} if valor <= 1 else {float(valor)}
        elif isinstance(valor, str):
            ya |= _cifras(valor)
    return _cifras(hecho.description) - ya


def _mismo_dato(campo: str, a: object, b: object) -> bool:
    if campo == "criterion_type":
        return (a == "price") == (b == "price")
    if campo in _COLOCACION:
        return True
    if a is None or b is None:
        return a is b
    if campo in _ESCRITOS:
        a, b = (_EDICION.sub("", str(x)) for x in (a, b))
        return _cifras(a) == _cifras(b) and _comparar_campo("name", a, b) == "igual"
    return _comparar_campo(campo, a, b) == "igual"


def _negado(texto: str) -> frozenset[str]:
    """Qué niega el texto: la palabra que sigue a cada negación, o ella misma si va al final."""
    palabras = [p for p in _NO_ALFANUMERICO.split(_plano(texto)) if p]
    return frozenset(
        next((q for q in palabras[i + 1 :] if q not in _TRAS_LA_NEGACION), p)
        for i, p in enumerate(palabras)
        if p in _NEGACION
    )


def _se_contradicen(a: str, b: str) -> bool:
    """¿Niegan cosas distintas, hablan de otra clase o dice uno lo opuesto que el otro?"""
    na, nb = _negado(a), _negado(b)
    pa, pb = _palabras(a), _palabras(b)
    ediciones = [set(_EDICION.findall(t)) for t in (a, b)]
    return (
        bool(na) != bool(nb)
        or bool(na and not na & nb)
        or pa & _CLASES != pb & _CLASES
        or any(
            bool(x & uno and y & otro) and not (x & otro or y & uno)
            for x, y in _OPUESTAS
            for uno, otro in ((pa, pb), (pb, pa))
        )
        or (all(ediciones) and ediciones[0] != ediciones[1])
    )


def _casi_las_mismas_palabras(a: str, b: str) -> bool:
    pa, pb = (frozenset(p for p in _palabras(t) if not p.isdigit()) for t in (a, b))
    return len(pa & pb) * 2 > min(len(pa), len(pb))


def _son_el_precio(a: FactItem, b: FactItem) -> bool:
    return (
        isinstance(a, WeightedCriterion)
        and isinstance(b, WeightedCriterion)
        and a.criterion_type == b.criterion_type == "price"
    )


def _nombre(texto: str) -> frozenset[str]:
    return _palabras(_EDICION.sub("", texto)) - _ORGANISMOS


def coinciden(familia: str, a: FactItem, b: FactItem) -> bool:
    """¿Dicen lo mismo dos hechos de ``familia`` leídos por separado?

    Los mismos datos, también los que faltan, y un texto con las mismas cifras que no
    se contradiga. Sin nombre que diga de qué hablan, además casi las mismas palabras;
    y sin más dato que el nombre o el texto, la misma cita. Dos precios del mismo peso
    son el mismo criterio se llamen como se llamen.
    """
    campos = type(a).model_fields.keys() - _SIN_DATO
    mismo_precio = _son_el_precio(a, b) and getattr(a, "weight_pct", None) is not None
    if mismo_precio:
        campos -= {"name"}
    if not all(_mismo_dato(c, _valor(a, c), _valor(b, c)) for c in campos):
        return False
    nombres = [c for c in campos & _NOMBRES if getattr(a, c)]
    textos = [" . ".join([h.description, *(getattr(h, c) for c in nombres)]) for h in (a, b)]
    if _cifras_de_mas(a) != _cifras_de_mas(b) or _se_contradicen(*textos):
        return False
    if (
        not nombres
        and not mismo_precio
        and not _casi_las_mismas_palabras(a.description, b.description)
    ):
        return False
    if any(getattr(a, c) not in _VACIOS for c in campos - _NOMBRES - _COLOCACION):
        return True
    return (
        all(_nombre(getattr(a, c)) == _nombre(getattr(b, c)) for c in nombres)
        and _vinculo(familia, a, b).casa
    )


def _identicos(_familia: str, a: FactItem, b: FactItem) -> bool:
    fuera = {"confidence", "evidence"}
    return a.model_dump(exclude=fuera) == b.model_dump(exclude=fuera)


def _mismo_asunto(familia: str, a: FactItem, b: FactItem) -> bool:
    """¿Hablan de lo mismo, aunque digan otra cosa? El precio, una garantía definitiva…"""
    if isinstance(a, WeightedCriterion) and isinstance(b, WeightedCriterion):
        return _son_el_precio(a, b) or _mismo_nombre(a.name, b.name)
    clases = [_palabras(h.description) & _CLASES for h in (a, b)]
    if any(clases):
        return clases[0] == clases[1]
    return _casi_las_mismas_palabras(a.description, b.description)


def _misma_cita(familia: str, a: FactItem, b: FactItem) -> bool:
    if _palabras(a.description) & _CLASES != _palabras(b.description) & _CLASES:
        return False
    v = _vinculo(familia, a, b)
    # La frase que reparte los pesos trae varios criterios, no uno corregido.
    return v.casa or (familia != "award_criteria" and v.mismo_sitio_otro_dato)


def lo_que_falta(
    familia: str, guardados: Sequence[FactItem], nuevos: Sequence[FactItem]
) -> list[FactItem]:
    """Los hechos guardados que la lectura nueva ni repite ni corrige.

    Cada uno nuevo responde por uno solo de los guardados: el idéntico; si no, el que dice
    lo mismo; si no, el que habla de lo mismo con otro dato, que queda corregido.
    """
    if not nuevos:
        return list(guardados)
    if familia not in _HECHO_A_HECHO:
        return []
    quedan, libres = list(guardados), list(nuevos)
    for responde in (_identicos, coinciden, _mismo_asunto, _misma_cita):
        for guardado in list(quedan):
            nuevo = next((n for n in libres if responde(familia, guardado, n)), None)
            if nuevo is not None:
                quedan.remove(guardado)
                libres.remove(nuevo)
    return quedan


def _sin_lo_que_difiere(leido: FactItem, dudoso: FactItem) -> FactItem:
    """``leido`` sin la colocación en la que no están de acuerdo."""
    campos = type(leido).model_fields
    return leido.model_copy(
        update={
            c: campos[c].default
            for c in campos.keys() & _COLOCACION
            if getattr(leido, c) != getattr(dudoso, c)
        }
    )


def confirmados(
    dudosos: TenderFactSheet, leidos: TenderFactSheet, *, ciertos: TenderFactSheet
) -> TenderFactSheet:
    """De lo que leyó el segundo, lo que confirma algo dudoso; con su cita, ya comprobada.

    Lo que ya estaba entre los ``ciertos`` no se repite.
    """
    resultado = TenderFactSheet()
    for familia in familias_con_hechos(dudosos):
        quedan = list(getattr(leidos, familia))
        for dudoso in getattr(dudosos, familia):
            if any(coinciden(familia, dudoso, h) for h in getattr(ciertos, familia)):
                continue
            igual = next((h for h in quedan if coinciden(familia, dudoso, h)), None)
            if igual is not None:
                quedan.remove(igual)
                getattr(resultado, familia).append(_sin_lo_que_difiere(igual, dudoso))
    return resultado
