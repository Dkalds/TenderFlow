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
#: Medias que no se calculan. Ninguna de las que sí la sustituye.
OTRA_MEDIA = r"(?:tarifa|duracion|peso|plazo|presupuesto) medi[ao]"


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
        # «Certificados digitales» se compran; no se exigen.
        r"exij\w+|exig\w+|requieren?|requieran?|requisitos?|obligatori\w+|solvencia|"
        r"certificad[ao]s? (?:en|con)|certificacion(?:es)?|iso ?\d{4,5}|ens (?:de )?(?:nivel )?(?:alt|medi|basic)[ao]|"
        r"clasificacion (?:empresarial|de contratista)",
        _nunca,
    ),
    ("ute", r"utes?|union(?:es)? temporal(?:es)?", _nunca),
    (
        "pymes",
        r"(?:micro)?pymes?|start-? ?ups?|(?:pequen|median)as? (?:y medianas? )?empresas?",
        _nunca,
    ),
    ("lotes", r"lotes?", _nunca),
    (
        "competidores",
        # La Comisión de los Mercados y la Competencia entra en la ficha por sus siglas.
        r"(?<!y la )competencia|competidor\w*|compit\w+|rival(?:es)?|"
        r"(?:gan(?:a|an|ado|aron|o)|venc(?:e|en|ido|ieron)) a (?!partir|traves|nivel|lo |la |"
        r"precio|principios|finales|mediados)\w+",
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
    ("desiertas", r"desiert[oa]s?", _nunca),
    ("duracion", r"dur(?:an?|en?|acion|ado|aron)|plurianual(?:es)?", _con_duracion),
    (
        "duracion",
        rf"(?:mas|menos|minimo|maximo|superior(?:es)?|inferior(?:es)?) (?:de|a) {_NUMERO} "
        r"(?:anos?|mes(?:es)?)",
        _con_duracion_o_fechas,
    ),
    (
        "media",
        r"de media|media de|promedi\w+|"
        r"(?:importe|valor|gasto|precio|coste|tamano|ticket|numero) medio",
        lambda ficha: ficha.salida in _MEDIAS,
    ),
    ("media", OTRA_MEDIA, _nunca),
    ("cpv", r"cpvs?", lambda ficha: bool(ficha.cpv)),
)
_PATRONES = [(dice, re.compile(rf"\b(?:{p})(?!\w)"), lleva) for dice, p, lleva in _CONDICIONES]


def sin_cubrir(frase: str | None, anteriores: Iterable[str], ficha: Ficha) -> list[SinCubrir]:
    """Las condiciones de la conversación que ``ficha`` no lleva.

    De las frases ``anteriores`` solo lo que ningún filtro cubre: lo demás se ha podido
    cambiar o quitar después.
    """
    # shortcut: solo avisa de lo que está en la lista; añadir aquí lo que el registro de
    # ``no_cubierto`` y las preguntas de prueba enseñen que falta.
    ahora = _plegar(frase or "", ficha)
    antes = [_plegar(f, ficha) for f in anteriores]
    dichas = [
        dice
        for dice, patron, lleva in _PATRONES
        if (patron.search(ahora) and not lleva(ficha))
        or (lleva is _nunca and any(patron.search(f) for f in antes))
    ]
    return list(dict.fromkeys(dichas))


def _plegar(frase: str, ficha: Ficha) -> str:
    """Sin tildes, en minúsculas y sin los compradores que ya filtran: la Agencia de la
    Competencia no es un competidor. Las empresas se quedan: «han ganado a Indra»."""
    plegada = sin_tildes(frase).lower()
    for nombre in (*ficha.organos, *ficha.organos_excluir):
        plegada = plegada.replace(sin_tildes(nombre).lower(), " ")
    return plegada
