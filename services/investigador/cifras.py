"""Las cifras que el asistente no puede sacar de una lista de cinco expedientes.

«¿Cuántas licitaciones de SAP hay?», «¿cuánto suman?», «¿qué órgano licita
más?». El modelo recibe unos pocos expedientes de contexto y, si cuenta sobre
ellos, contesta «cinco». Aquí se cuenta en la base, con una consulta fija
(``repo.resumen_de_coincidencias``), y se redacta con el criterio delante: el
modelo no escribe SQL ni elige qué se cuenta, solo lee el resultado.
"""

from __future__ import annotations

from collections.abc import Collection, Sequence

from db.repositories import investigador as repo
from db.repositories.investigador import Reparto
from db.terminos_busqueda import Terminos, plegar
from observability.logging import get_logger
from services.classification import ESTADO_LABELS
from services.investigador.busqueda import preparar
from services.investigador.consulta import ConsultaInterpretada, Filtro
from shared.procedimientos import etiqueta_procedimiento

log = get_logger(__name__)

#: Palabras con las que se pregunta por una cifra, plegadas. No son lo que se
#: busca: exigir «órgano» y «licita» en el anuncio dejaría el recuento en cero.
_DE_RECUENTO = frozenset(
    [
        "organo",
        "organos",
        "organismo",
        "organismos",
        "entidad",
        "entidades",
        "administracion",
        "administraciones",
        "comunidad",
        "comunidades",
        "autonoma",
        "autonomas",
        "licita",
        "licitan",
        "contrata",
        "contratan",
        "compra",
        "compran",
        "gasta",
        "gastan",
        "convoca",
        "convocan",
        "publica",
        "publican",
        "total",
        "totales",
        "suma",
        "suman",
        "importe",
        "importes",
        "valor",
        "numero",
        "cantidad",
        "media",
        "promedio",
        "volumen",
        "dinero",
        "reparto",
        "distribucion",
        "ranking",
        "principales",
        "mayor",
        "mayores",
        "mayoria",
        "estado",
        "estados",
        "actualmente",
        "ahora",
        "hoy",
    ]
)


def _terminos(consulta: ConsultaInterpretada) -> Terminos:
    t = consulta.terminos_de_busqueda
    if t.con_operadores:
        return t
    palabras = tuple(p for p in t.palabras if plegar(p) not in _DE_RECUENTO)
    return Terminos(" ".join(palabras), palabras)


def _euros(valor: float) -> str:
    return f"{valor:,.0f} €".replace(",", ".")


def _criterio(
    consulta: ConsultaInterpretada,
    terminos: Terminos,
    *,
    ccaa: Sequence[str],
    tecnologia: Sequence[str],
    fecha_desde: str | None,
    fecha_hasta: str | None,
) -> str:
    """Qué se contó, en una frase: una cifra sin su criterio no se puede usar."""
    partes: list[str] = []
    if terminos.con_operadores:
        partes.append(f"la búsqueda {terminos.texto}")
    elif terminos.palabras:
        partes.append(
            "todas estas palabras en el anuncio o en el nombre del órgano: "
            + ", ".join(terminos.palabras)
        )
    lugares = [*ccaa, *consulta.ccaa, *consulta.provincia]
    if lugares:
        partes.append("en " + " o ".join(lugares))
    if tecnologia:
        partes.append("tecnología " + " o ".join(tecnologia))
    if consulta.en_plazo:
        partes.append("sin adjudicar y con el plazo de presentación sin vencer")
    elif consulta.solo_abiertas:
        partes.append("sin adjudicar")
    if consulta.importe_min is not None:
        partes.append(f"importe desde {_euros(consulta.importe_min)}")
    if consulta.importe_max is not None:
        partes.append(f"importe hasta {_euros(consulta.importe_max)}")
    for nombre, desde, hasta in (
        ("publicados", fecha_desde or consulta.fecha_desde, fecha_hasta or consulta.fecha_hasta),
        ("con cierre", consulta.cierre_desde, consulta.cierre_hasta),
    ):
        if desde:
            partes.append(f"{nombre} desde {desde}")
        if hasta:
            partes.append(f"{nombre} hasta {hasta}")
    if consulta.procedimiento:
        partes.append(
            "procedimiento " + " o ".join(etiqueta_procedimiento(c) for c in consulta.procedimiento)
        )
    if consulta.organo:
        partes.append("órgano " + " o ".join(consulta.organo))
    return "; ".join(partes)


def _reparto(titulo: str, filas: Sequence[Reparto], *, etiquetas: dict[str, str]) -> str:
    valores = ", ".join(
        f"{etiquetas.get(f['valor'], f['valor'])}: {f['n']} ({_euros(f['importe'])})" for f in filas
    )
    return f"- {titulo}: {valores}"


def cifras_para_ask(
    pregunta: str,
    *,
    ccaa: Sequence[str] = (),
    tecnologia: Sequence[str] = (),
    fecha_desde: str | None = None,
    fecha_hasta: str | None = None,
    interpretar: bool = True,
    omitir: Collection[Filtro] = (),
) -> str:
    """El bloque de cifras de una pregunta sobre el corpus, o ``""``.

    Vacío si la pregunta no acota nada (contar el corpus entero no responde a
    nadie) o si la consulta falla: las cifras suman, no sostienen, y sin ellas
    la respuesta es la de antes.
    """
    try:
        consulta, ambito = preparar(
            pregunta,
            ccaa=ccaa,
            tecnologia=tecnologia,
            fecha_desde=fecha_desde,
            fecha_hasta=fecha_hasta,
            interpretar_filtros=interpretar,
            omitir=omitir,
        )
        terminos = _terminos(consulta)
        if terminos.vacio and ambito.vacio:
            return ""
        r = repo.resumen_de_coincidencias(terminos, ambito)
    except Exception:
        log.warning("investigador.cifras_failed", exc_info=True)
        return ""
    lineas = [
        "Criterio: "
        + _criterio(
            consulta,
            terminos,
            ccaa=ccaa,
            tecnologia=tecnologia,
            fecha_desde=fecha_desde,
            fecha_hasta=fecha_hasta,
        ),
        f"- Expedientes que lo cumplen: {r['total']}",
    ]
    if r["total"]:
        lineas += [
            f"- De ellos, sin adjudicar y con el plazo sin vencer: {r['en_plazo']}",
            f"- Suma de importes publicados: {_euros(r['importe_total'])} "
            f"({r['con_importe']} de {r['total']} publican importe; mezcla importes con y sin IVA)",
            _reparto("Por estado", r["por_estado"], etiquetas=ESTADO_LABELS),
            _reparto("Por comunidad autónoma", r["por_ccaa"], etiquetas={}),
            _reparto("Órganos con más expedientes", r["por_organo"], etiquetas={}),
        ]
    return "\n".join(lineas)
