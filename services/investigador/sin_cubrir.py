"""Lo que una pregunta pide y la ficha que salió de ella no lleva (spec 2026-12-30, §4).

La IA traduce lo que sabe y calla lo demás: «contratos de SAP para pymes» daba los de SAP
como si fueran la respuesta. Se le pidió que lo dijera ella y acertó en 3 de 14, así que lo
mira el código, con una lista cerrada de condiciones sobre la frase plegada.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable

from shared.dto import Ficha, SinCubrir
from shared.texto import sin_tildes

_NUMERO = r"(?:\d+|un|una|dos|tres|cuatro|cinco|seis|siete|ocho|nueve|diez|doce)"
_FECHAS = [c for c in Ficha.model_fields if c.endswith(("_desde", "_hasta"))]
_MEDIAS = ("baja_media", "media_adjudicado", "media_ofertas")
_SIN_MEDIA = r"(?:tarifa|duracion|peso|plazo|presupuesto)s?"
#: Medias que no se calculan. Ninguna de las que sí la sustituye.
OTRA_MEDIA = (
    rf"(?:{_SIN_MEDIA} (?:de )?medi[ao]s?|media (?:de |de la |del ){_SIN_MEDIA}|"
    r"medi[ao] (?:por|de la|la) hora|medio de licitacion)"
)
#: Cómo se nombra un CPV. Con «código» o «grupo» basta el número.
CPV = r"(?:cpvs?|(?:codigos?|grupos?|division(?:es)?) (?:de )?\d{2,8})"
_UTE = r"(?:utes?|union(?:es)? temporal(?:es)?)"
_PYME = r"(?:(?:micro)?pymes?|start-? ?ups?|(?:pequen|median)as? (?:y medianas? )?empresas?)"
#: «Para pymes» no es ganados por ellas, y «que no sean pymes» no tiene valor en la ficha.
#: Entre el «no» y el nombre, solo lo que los une: «sin prórroga ganados por pymes» niega otra cosa.
_HASTA_EL_NOMBRE = (
    r"(?: (?:sean?|son|es|fue\w*|ha|han|hayan?|sido|gan\w+|adjudic\w+|contar|incluir|que|del?|a|por|"
    r"en|las?|los|unas?|ningun\w*))*"
)
_NO_GANADORA = rf"(?:para(?: (?:las?|unas?))?|(?:no|ni|sin|excepto|menos|salvo){_HASTA_EL_NOMBRE})"
NO_ES_LA_GANADORA = rf"{_NO_GANADORA} (?:{_UTE}|{_PYME})"
#: «Quita el filtro del 72»: que la ficha no lo lleve es lo que se pide.
_QUITADO = re.compile(
    r"\b(?:quit\w+|elimin\w+|borr\w+|sin) (?:el |la |ese |esa )?"
    r"(?:filtro|limite|cpv|codigo|grupo|duracion)\b[^,.;]*"
)


def _nunca(_: Ficha) -> bool:
    return False


def _con_duracion(ficha: Ficha) -> bool:
    return ficha.duracion_min is not None or ficha.duracion_max is not None


def _con_duracion_o_fechas(ficha: Ficha) -> bool:
    # «Que vencen en menos de seis meses» es una fecha.
    return _con_duracion(ficha) or any(getattr(ficha, c) for c in _FECHAS)


def _con_ofertas(ficha: Ficha) -> bool:
    # «Sin competencia» es una sola oferta.
    return ficha.ofertas_min is not None or ficha.ofertas_max is not None


#: Qué se dice, cómo, y si la ficha ya lo lleva. Sin ningún filtro que valga, :func:`_nunca`.
_CONDICIONES: tuple[tuple[SinCubrir, str, Callable[[Ficha], bool]], ...] = (
    (
        "requisitos",
        # «Certificados digitales» y «formación obligatoria» se compran; no se exigen.
        r"exij\w+|exig\w+|requieren?|requieran?|requisitos?|solvencia|"
        r"(?<!formacion )(?<!secundaria )obligatori\w+|"
        r"certificad[ao]s? (?:en|con)|certificacion(?:es)?(?! (?:electronic|energetic|digital))|"
        r"iso(?:/iec)? ?\d{4,5}|ens (?:de )?(?:nivel )?(?:alt|medi|basic)[ao]|"
        r"(?:con|cumpl\w+(?: con)?) (?:el )?ens|clasificacion (?:empresarial|de contratista)",
        _nunca,
    ),
    ("ute", _UTE, lambda ficha: ficha.adjudicataria == "ute"),
    ("ute", f"{_NO_GANADORA} {_UTE}", _nunca),
    ("pymes", _PYME, lambda ficha: ficha.adjudicataria == "pyme"),
    ("pymes", f"{_NO_GANADORA} {_PYME}", _nunca),
    ("lotes", r"lotes?", _nunca),
    (
        "competidores",
        # La Comisión de los Mercados y la Competencia entra en la ficha por sus siglas.
        r"(?<!y la )competencia(?! digital)|competidor\w*|compit\w+|rival(?:es)?|"
        # «Vencen a fin de año» es el contrato.
        r"(?:gan(?:a|an|ado|aron|o)|vencido|vencieron|quien(?:es)? vencen?) a (?!partir|traves|"
        r"nivel|lo |la |precio|principios|fin|mediados|menudo|veces|\d)\w+",
        _con_ofertas,
    ),
    (
        "cuota",
        r"cuotas?|que (?:porcentaje|proporcion) de (?!(?:la )?(?:baja|descuento|rebaja))\w+",
        _nunca,
    ),
    (
        "mi_empresa",
        r"para (?:mi|nosotros|nosotras)|encaj\w+|"
        r"(?:mi|nuestr[ao]) (?:empresa|perfil|organizacion|equipo|oferta|cartera)",
        _nunca,
    ),
    (
        "poblacion",
        r"habitantes|(?:grandes|pequen[ao]s|median[ao]s) (?:municipios|ayuntamientos|ciudades)|"
        r"(?:municipios|ayuntamientos|ciudades) (?:mas )?(?:grandes|pequen[ao]s|median[ao]s)",
        _nunca,
    ),
    ("prorrogas", r"prorrog\w+", _nunca),
    ("modificados", r"modificad[oa]s?|modificacion(?:es)?|sobrecostes?", _nunca),
    (
        "fondos_europeos",
        r"fondos? (?:\w+ )?europeos?|next ?generation(?: eu)?|ngeu|prtr|feder|"
        r"plan de recuperacion",
        _nunca,
    ),
    ("subcontratacion", r"subcontrat\w+", _nunca),
    ("desiertas", r"desiert[oa]s?", lambda ficha: ficha.situacion == "desierta"),
    ("duracion", r"(?<!\ba )dur(?:an?|en?|acion|ado|aron)|plurianual(?:es)?", _con_duracion),
    (
        "duracion",
        r"(?:mas|menos|minimo|maximo|superior(?:es)?|inferior(?:es)?|contratos?(?: de \w+)?|"
        rf"acuerdos? marco) (?:de|a) {_NUMERO} "
        r"(?:anos?|mes(?:es)?)",
        _con_duracion_o_fechas,
    ),
    (
        "media",
        r"de media(?! (?:tension|y baja))|(?<!ensenanza )(?<!social )media del?|promedi\w+|"
        r"(?:importe|valor|gasto|precio|coste|tamano|ticket|numero) medio",
        lambda ficha: ficha.salida in _MEDIAS,
    ),
    ("media", OTRA_MEDIA, _nunca),
    ("cpv", CPV, lambda ficha: bool(ficha.cpv)),
)
_PATRONES = [(dice, re.compile(rf"\b(?:{p})(?!\w)"), lleva) for dice, p, lleva in _CONDICIONES]


def sin_cubrir(frase: str | None, anteriores: Iterable[str], ficha: Ficha) -> list[SinCubrir]:
    """Las condiciones de la conversación que ``ficha`` no lleva.

    De las frases ``anteriores`` solo lo que ningún filtro cubre: lo demás se ha podido
    cambiar o quitar después.
    """
    # shortcut: solo avisa de lo que está en la lista; añadir aquí lo que el registro de
    # ``no_cubierto`` y las preguntas de prueba enseñen que falta.
    ahora = _QUITADO.sub(" ", _plegar(frase or "", ficha))
    antes = [_plegar(f, ficha) for f in anteriores]
    dichas = [
        dice
        for dice, patron, lleva in _PATRONES
        if (patron.search(ahora) and not lleva(ficha))
        or (lleva is _nunca and any(patron.search(f) for f in antes))
    ]
    return list(dict.fromkeys(dichas))


def _plegar(frase: str, ficha: Ficha) -> str:
    """Sin tildes, en minúsculas y sin los compradores ni las palabras que ya filtran: la
    Agencia de la Competencia no es un competidor. Las empresas se quedan: «han ganado a
    Indra»."""
    plegada = sin_tildes(frase).lower()
    for nombre in (*ficha.organos, *ficha.organos_excluir, *ficha.texto):
        plegada = re.sub(rf"\b{re.escape(sin_tildes(nombre).lower())}\b", " ", plegada)
    return plegada
