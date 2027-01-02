"""Búsqueda por texto del Investigador: anuncios y pliegos, con la frase entendida.

Lo comparten ``POST /search/semantic`` (la lista de resultados) y el modo
general de ``POST /ask`` (el contexto del asistente): la respuesta se apoya en
los mismos expedientes que la lista enseña, no en una recuperación aparte que
podía contradecirla.

El orden de los resultados tiene tres escalones, y cada resultado dice en cuál
está:

1. **El anuncio casa con todos los términos** (título, descripción, CPV o
   nombre del órgano).
2. **Un pasaje del pliego contiene todos los términos**, aunque el anuncio no:
   «baja temeraria» no está en el título de casi ningún expediente y sí en el
   pliego de cláusulas de muchos.
3. **El anuncio casa con parte de los términos**; el resultado dice cuáles
   faltan.

Dentro de cada escalón manda el orden de ``db.repositories.investigador``.
Si nada casa, queda un último recurso por subcadena (``like``).

Si la flag ``busqueda_semantica`` está encendida para quien busca y la
instalación puede codificar la consulta, :func:`buscar` completa esa
lista con lo que la fusión RRF (texto + similitud vectorial sobre los pliegos)
encuentra **por significado**, detrás de los tres escalones y si queda sitio
(:func:`combinar`). La fusión ya no sustituye a la lista: un resultado que solo
llega por ahí lo dice (``coincide_en=["significado"]``). Si la
fusión no está disponible (sin modelo de embeddings, sin pgvector o sin
fragmentos embebidos) o falla, la respuesta es la del texto, sin error:
``semantica`` en el :class:`Resultado` dice por qué.

``preparar`` es pura; ``buscar_por_texto`` y ``buscar`` son las que consultan.
"""

from __future__ import annotations

import dataclasses
import re
import time
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, TypedDict

from db.feature_flags import FLAG_BUSQUEDA_SEMANTICA, is_enabled
from db.repositories import investigador as repo
from db.repositories.investigador import (
    MARCA_FIN,
    MARCA_INICIO,
    Ambito,
    AnuncioEncontrado,
    Orden,
    PasajePliego,
    PliegoPorPaginas,
)
from observability.logging import get_logger
from services.investigador.consulta import ConsultaInterpretada, Filtro, interpretar
from shared.dates import a_fecha
from shared.geo import PROVINCIAS

log = get_logger(__name__)

# Caminos posibles, de más a menos informado. Son las claves que etiqueta el
# Investigador (``web/.../investigador/_lib/source-label.ts``);
# ``tests/test_search_semantic_source.py`` comprueba que no se separen.
FUENTE_FUSION = "rrf"
FUENTE_TEXTO = "fts"
FUENTE_LITERAL = "like"
FUENTE_FILTROS = "filtros"
FUENTES: tuple[str, ...] = (FUENTE_FUSION, FUENTE_TEXTO, FUENTE_LITERAL, FUENTE_FILTROS)

# Qué fue de la búsqueda por significado en una petición. No viaja en la
# respuesta —``source`` ya dice si la fusión aportó—: va al log
# ``semantic_search.ok``, que es donde se lee si una instalación con la flag
# encendida está sirviendo significado o degradando, y por qué.
#: La flag está apagada para quien busca (el valor por defecto).
SEMANTICA_APAGADA = "apagada"
#: La consulta no admite fusión (:func:`aplica_significado`).
SEMANTICA_NO_APLICA = "no_aplica"
#: No hay con qué codificar la consulta (ni sentence-transformers ni el modelo
#: ONNX de ``EMBEDDINGS_ONNX_DIR``).
SEMANTICA_SIN_MOTOR = "sin_motor"
#: La fusión corrió y no trajo nada que la lista del texto no tuviera, o no
#: hay fragmentos embebidos / pgvector con los que fusionar.
SEMANTICA_SIN_APORTE = "sin_aporte"
#: La fusión lanzó una excepción: se responde con el texto.
SEMANTICA_ERROR = "error"
#: La respuesta lleva lo que la fusión encontró (``source=rrf``).
SEMANTICA_SERVIDA = "servida"

EN_ANUNCIO = "anuncio"
EN_PLIEGO = "pliego"
#: El resultado se parece a la consulta por significado (la lista vectorial de
#: la fusión), con o sin casar por texto.
EN_SIGNIFICADO = "significado"

#: Caracteres del fragmento de pliego que se enseña de un resultado que solo
#: llegó por significado: no hay términos que resaltar, así que se enseña el
#: arranque del fragmento más cercano.
_MAX_FRAGMENTO_PARECIDO = 320

#: Expedientes cuyos pliegos se miran página a página: leer los de todos costaría más que
#: la búsqueda.
_PLIEGOS_POR_PAGINAS = 5

#: Columnas de un expediente que viajan en cada resultado.
_CAMPOS = (
    "id_externo",
    "titulo",
    "organo_contratacion",
    "importe",
    "descripcion",
    "url",
    "fecha_publicacion",
    "fecha_limite",
    "ccaa",
    "estado",
    "tecnologia",
)

_ESPACIOS_RE = re.compile(r"\s+")


class Tramo(TypedDict):
    """Un trozo de un título o de un extracto, y si casa con la consulta."""

    texto: str
    resaltado: bool


class PasajeHit(TypedDict):
    """El pasaje del pliego que casó, partido en tramos."""

    documento_id: int | None
    tipo: str | None
    filename: str | None
    page_number: int | None
    tramos: list[Tramo]


class FragmentoCitable(TypedDict):
    """Un fragmento de pliego en la forma que cita ``/ask``."""

    documento_id: int | None
    chunk_index: int | None
    page_number: int | None
    tipo: str | None
    filename: str | None
    texto: str


class Hit(TypedDict):
    """Un resultado de la búsqueda, antes de pasar por el DTO de la ruta.

    Las columnas del expediente (:data:`_CAMPOS`) y la explicación de por qué
    salió. ``chunks`` no viaja a la lista: es lo que ``/ask`` puede citar.
    """

    id_externo: str
    titulo: str | None
    organo_contratacion: str | None
    importe: float | None
    descripcion: str | None
    url: str | None
    fecha_publicacion: str | None
    fecha_limite: str | None
    ccaa: str | None
    estado: str | None
    tecnologia: str | None
    coincide_en: list[str]
    terminos_ausentes: list[str]
    titulo_tramos: list[Tramo]
    extracto: list[Tramo]
    score: float
    pasaje: PasajeHit | None
    chunks: list[FragmentoCitable]


@dataclass(frozen=True)
class Resultado:
    """Lo que devolvió una búsqueda y por qué camino."""

    hits: list[Hit]
    #: Camino REALMENTE ejecutado: uno de :data:`FUENTES`.
    fuente: str
    #: Qué fue de la búsqueda por significado: uno de los ``SEMANTICA_*``.
    semantica: str = SEMANTICA_APAGADA
    #: Milisegundos que costó el paso de la fusión (codificar la consulta y
    #: la consulta vectorial), ``None`` si no corrió. El presupuesto está en
    #: ``docs/sli-slo.md`` § «Búsqueda por significado».
    fusion_ms: int | None = None
    #: Expedientes del ámbito cuyo anuncio tiene **todos** los términos, estén o
    #: no en ``hits``; sin texto, los del ámbito. ``None`` si no se contó.
    total: int | None = None


def preparar(
    q: str,
    *,
    ccaa: Sequence[str] = (),
    tecnologia: Sequence[str] = (),
    fecha_desde: str | None = None,
    fecha_hasta: str | None = None,
    interpretar_filtros: bool = True,
    omitir: Collection[Filtro] = (),
    orden: Orden | None = None,
    hoy: date | None = None,
) -> tuple[ConsultaInterpretada, Ambito]:
    """La consulta entendida y el ámbito con el que se va a buscar.

    Los filtros que llegan explícitos —los de la barra de ámbito— mandan sobre
    los que salen de la frase, dimensión a dimensión: con «Madrid» marcado en la
    barra, un «en Andalucía» escrito no ensancha ni cambia el ámbito. Una
    comunidad marcada, o una provincia suya, sí se aplica, porque lo acota: «en
    Sevilla» con «Andalucía» en la barra. La consulta que se devuelve trae solo
    lo que **sí** se aplicó desde la frase, que es lo que la pantalla enseña
    como «entendido», y en ``ignorado_por_ambito`` lo que la barra pisó.

    ``omitir`` son los filtros de la frase que quien busca quitó de la pantalla,
    y ``orden``, el que eligió en ella; ``None`` es el que diga la frase.
    """
    hoy = hoy or date.today()
    consulta = interpretar(q, hoy=hoy, filtros=interpretar_filtros).sin(omitir)
    if orden is not None:
        consulta = dataclasses.replace(consulta, orden=orden)
    regiones = tuple(c.strip() for c in ccaa if c and c.strip())
    tecnologias = tuple(t.strip() for t in tecnologia if t and t.strip())
    con_fechas = bool(fecha_desde or fecha_hasta)
    ignorado: list[Filtro] = []
    if regiones:
        dentro = tuple(p for p in consulta.provincia if PROVINCIAS[p].ccaa in regiones)
        comunes = tuple(c for c in consulta.ccaa if c in regiones)
        if len(dentro) < len(consulta.provincia) or len(comunes) < len(consulta.ccaa):
            ignorado.append("lugar")
        # Una comunidad de la barra también la acota: con «Andalucía, Madrid»
        # marcadas, «en Sevilla o Madrid» son las dos. Si las nombra todas, no.
        if not dentro and set(comunes) == set(regiones):
            comunes = ()
        consulta = dataclasses.replace(consulta, ccaa=comunes, provincia=dentro)
    if con_fechas:
        if consulta.fecha_desde or consulta.fecha_hasta:
            ignorado.append("publicacion")
        consulta = dataclasses.replace(consulta, fecha_desde=None, fecha_hasta=None)
    consulta = dataclasses.replace(consulta, ignorado_por_ambito=tuple(ignorado))
    # «Abiertas» es poder presentarse: sin adjudicar **y** con el plazo sin
    # vencer. Solo con el estado, 3.056 de las 5.718 tenían el plazo vencido y
    # 1.901 no publicaban ninguno (producción, 2026-12-26).
    cierre_desde = consulta.cierre_desde
    if consulta.en_plazo:
        cierre_desde = max(cierre_desde or "", hoy.isoformat())
    ambito = Ambito(
        ccaa=regiones,
        ccaa_del_texto=consulta.ccaa,
        provincia_del_texto=consulta.provincia,
        tecnologia=tecnologias,
        fecha_desde=fecha_desde if con_fechas else consulta.fecha_desde,
        fecha_hasta=fecha_hasta if con_fechas else consulta.fecha_hasta,
        importe_min=consulta.importe_min,
        importe_max=consulta.importe_max,
        solo_abiertas=consulta.solo_abiertas or consulta.en_plazo,
        cierre_desde=cierre_desde,
        cierre_hasta=consulta.cierre_hasta,
        procedimiento=consulta.procedimiento,
        organo=consulta.organo,
    )
    return consulta, ambito


def filtros_de_fusion(ambito: Ambito) -> dict[str, Any]:
    """El ámbito en la forma de ``hybrid_search_docs``, solo lo que acota.

    La fusión no distingue las comunidades de la barra de las de la frase: las
    recibe juntas, como igualdad. De una provincia recibe su comunidad;
    :func:`combinar` acota después con el ámbito exacto.
    """
    # shortcut: la fusión trae candidatos de toda la comunidad y se quedan los
    # de la provincia, pasarle la provincia si una búsqueda por significado en
    # una provincia pequeña vuelve corta.
    de_provincias = (PROVINCIAS[p].ccaa for p in ambito.provincia_del_texto)
    filtros = {
        "ccaa": list(dict.fromkeys(ambito.ccaa or (*ambito.ccaa_del_texto, *de_provincias))),
        "tecnologia": list(ambito.tecnologia),
        "fecha_desde": ambito.fecha_desde,
        "fecha_hasta": ambito.fecha_hasta,
        "solo_abiertas": ambito.solo_abiertas,
        "cierre_desde": ambito.cierre_desde,
        "cierre_hasta": ambito.cierre_hasta,
        "procedimiento": list(ambito.procedimiento),
        "organo": list(ambito.organo),
    }
    # Un importe de 0 sí acota: solo se descarta el ausente.
    importes = {"importe_min": ambito.importe_min, "importe_max": ambito.importe_max}
    return {k: v for k, v in filtros.items() if v} | {
        k: v for k, v in importes.items() if v is not None
    }


def tramos(marcado: str | None) -> list[Tramo]:
    """Texto con marcas de ``ts_headline`` → ``[{texto, resaltado}]``.

    Las marcas no salen de aquí: el contrato lleva tramos tipados y quien pinta
    decide cómo se ve un resaltado. Los saltos de línea de un PDF se colapsan
    en espacios, que es como se lee un extracto de una línea.
    """
    if not marcado:
        return []
    plano = _ESPACIOS_RE.sub(" ", marcado).strip()
    partes = plano.split(MARCA_INICIO)
    salida: list[Tramo] = []
    if partes[0]:
        salida.append({"texto": partes[0], "resaltado": False})
    for parte in partes[1:]:
        dentro, _, fuera = parte.partition(MARCA_FIN)
        if dentro:
            salida.append({"texto": dentro, "resaltado": True})
        if fuera:
            salida.append({"texto": fuera, "resaltado": False})
    return salida


def _con_resaltado(lista: list[Tramo]) -> list[Tramo]:
    """Los tramos, o nada si ninguno resalta: un extracto sin coincidencia es
    el arranque del texto, y eso no explica por qué salió el resultado."""
    return lista if any(t["resaltado"] for t in lista) else []


def _hit(
    fila: AnuncioEncontrado,
    *,
    coincide_en: list[str],
    score: float,
    terminos_ausentes: list[str] | None = None,
    titulo_tramos: list[Tramo] | None = None,
    extracto: list[Tramo] | None = None,
    pasaje: PasajeHit | None = None,
    chunks: list[FragmentoCitable] | None = None,
) -> Hit:
    """Un resultado: las columnas de ``fila`` y lo que explica por qué salió."""
    return Hit(
        id_externo=str(fila["id_externo"]),
        titulo=fila.get("titulo"),
        organo_contratacion=fila.get("organo_contratacion"),
        importe=fila.get("importe"),
        descripcion=fila.get("descripcion"),
        url=fila.get("url"),
        fecha_publicacion=fila.get("fecha_publicacion"),
        fecha_limite=fila.get("fecha_limite"),
        ccaa=fila.get("ccaa"),
        estado=fila.get("estado"),
        tecnologia=fila.get("tecnologia"),
        coincide_en=coincide_en,
        terminos_ausentes=terminos_ausentes or [],
        titulo_tramos=titulo_tramos or [],
        extracto=extracto or [],
        score=score,
        pasaje=pasaje,
        chunks=chunks or [],
    )


def _pasaje(fragmento: PasajePliego) -> PasajeHit:
    return {
        "documento_id": fragmento.get("documento_id"),
        "tipo": fragmento.get("tipo"),
        "filename": fragmento.get("filename"),
        "page_number": fragmento.get("page_number"),
        "tramos": tramos(fragmento.get("extracto")),
    }


def _chunk(fragmento: Mapping[str, Any]) -> FragmentoCitable:
    """El fragmento en la forma que cita ``/ask`` (``llm.prompts._doc_block``)."""
    return {
        "documento_id": fragmento.get("documento_id"),
        "chunk_index": fragmento.get("chunk_index"),
        "page_number": fragmento.get("page_number"),
        "tipo": fragmento.get("tipo"),
        "filename": fragmento.get("filename"),
        "texto": fragmento.get("texto") or "",
    }


def _pasajes_seguro(
    consulta: ConsultaInterpretada, ambito: Ambito, limit: int
) -> list[tuple[str, int]]:
    """Expedientes con pasaje, o ``[]`` si la consulta falla.

    Los pliegos suman, no sostienen: una instalación sin ``documento_chunks``
    (anterior a v56) o un fallo de esa consulta no puede tumbar la búsqueda en
    los anuncios, que es la que casi siempre responde.
    """
    try:
        return repo.licitaciones_con_pasaje(
            consulta.texto,
            ambito,
            expresion=consulta.con_operadores,
            acentuado=consulta.texto_acentuado,
            limit=limit,
        )
    except Exception:
        log.warning("investigador.pasajes_failed", exc_info=True)
        return []


def _mejores_seguro(ids: list[str], consulta: ConsultaInterpretada) -> dict[str, PasajePliego]:
    if not ids:
        return {}
    try:
        return repo.mejores_pasajes(
            ids,
            consulta.texto,
            expresion=consulta.con_operadores,
            acentuado=consulta.texto_acentuado,
        )
    except Exception:
        log.warning("investigador.mejores_pasajes_failed", exc_info=True)
        return {}


def pliegos_por_paginas(
    hits: Sequence[Hit], consulta: ConsultaInterpretada
) -> list[PliegoPorPaginas]:
    """Página a página, los pliegos de los primeros ``hits`` con pasaje, o ``[]`` si falla:
    acompañan a la lista, no la sostienen."""
    ids = [h["id_externo"] for h in hits if EN_PLIEGO in h["coincide_en"]][:_PLIEGOS_POR_PAGINAS]
    if not ids:
        return []
    try:
        return repo.paginas_de_pliegos(
            ids,
            consulta.texto,
            consulta.terminos,
            acentuadas=consulta.acentuadas,
            expresion=consulta.con_operadores,
            acentuado=consulta.texto_acentuado,
        )
    except Exception:
        log.warning("investigador.pliegos_por_paginas_failed", exc_info=True)
        return []


def _proporcion(fila: AnuncioEncontrado) -> float:
    """Parte de los términos que casan en el anuncio, en ``[0, 1]``."""
    total = int(fila.get("n_terminos") or 0)
    if total <= 0:
        return 1.0
    return round(min(1.0, int(fila.get("cobertura") or 0) / total), 6)


def _clave_de_orden(fila: AnuncioEncontrado, orden: Orden) -> tuple[bool, str | float]:
    """La misma clave de ``repo._clave_de_orden``, para ordenar en ascendente."""
    if orden == "importe":
        importe = fila.get("importe")
        return importe is None, -(importe or 0.0)
    if orden == "plazo":
        limite = fila.get("fecha_limite") or ""
        return limite < date.today().isoformat(), limite
    # De la más nueva a la más vieja: el ordinal negado de la fecha.
    dia = a_fecha(fila.get("fecha_publicacion"))
    if dia is None:
        return True, 0.0
    return False, float(-dia.toordinal())


def _por_texto(consulta: ConsultaInterpretada, ambito: Ambito, top_k: int) -> tuple[list[Hit], int]:
    """``(resultados, total)``; ``total`` son los anuncios con todos los términos."""
    if consulta.con_operadores:
        anuncios = repo.anuncios_por_expresion(
            consulta.texto, ambito, limit=top_k, orden=consulta.orden
        )
    else:
        anuncios = repo.anuncios_por_terminos(
            consulta.terminos,
            ambito,
            limit=top_k,
            orden=consulta.orden,
            acentuadas=consulta.acentuadas,
        )
    pasajes = _pasajes_seguro(consulta, ambito, top_k)

    por_id = {str(a["id_externo"]): a for a in anuncios}
    con_pasaje = {id_ for id_, _ in pasajes}

    def _completo(fila: AnuncioEncontrado) -> bool:
        return consulta.con_operadores or fila.get("cobertura") == fila.get("n_terminos")

    completos = [str(a["id_externo"]) for a in anuncios if _completo(a)]
    por_pliego = [id_ for id_, _ in pasajes if id_ not in completos]
    por_relevancia = consulta.orden == "relevancia"
    # Un expediente que solo llegó por su pliego no trae fila de anuncio. Con
    # otro orden hacen falta todas, para ordenar el escalón antes de cortarlo.
    a_la_vista = por_pliego[: max(0, top_k - len(completos))] if por_relevancia else por_pliego
    if faltan := [i for i in a_la_vista if i not in por_id]:
        por_id.update(repo.anuncios_por_id(faltan))
    if not por_relevancia:
        por_pliego = sorted(
            (i for i in por_pliego if i in por_id),
            key=lambda i: _clave_de_orden(por_id[i], consulta.orden),
        )
    en_parte = [str(a["id_externo"]) for a in anuncios]
    ids = list(dict.fromkeys([*completos, *por_pliego, *en_parte]))[:top_k]
    mejores = _mejores_seguro([i for i in ids if i in con_pasaje], consulta)

    hits: list[Hit] = []
    for id_ in ids:
        fila = por_id.get(id_)
        if fila is None:
            # El índice de pliegos apunta a un expediente que ya no existe: no
            # se inventa un resultado sin datos.
            continue
        en_anuncio = "cobertura" in fila or (consulta.con_operadores and "rank" in fila)
        en_pliego = id_ in con_pasaje
        fragmento = mejores.get(id_)
        hits.append(
            _hit(
                fila,
                coincide_en=[
                    lugar for lugar, si in ((EN_ANUNCIO, en_anuncio), (EN_PLIEGO, en_pliego)) if si
                ],
                terminos_ausentes=[] if en_pliego else list(fila.get("ausentes") or []),
                titulo_tramos=tramos(fila.get("titulo_marcado")),
                extracto=_con_resaltado(tramos(fila.get("extracto"))),
                score=1.0 if en_pliego else _proporcion(fila),
                pasaje=_pasaje(fragmento) if fragmento else None,
                chunks=[_chunk(fragmento)] if fragmento else [],
            )
        )
    return hits, int(anuncios[0].get("total") or 0) if anuncios else 0


def _simples(filas: list[AnuncioEncontrado], *, con_proporcion: bool) -> list[Hit]:
    """Resultados sin marcas ni pasaje: el último recurso y el de solo filtros."""
    return [
        _hit(
            fila,
            coincide_en=[EN_ANUNCIO] if con_proporcion else [],
            score=_proporcion(fila) if con_proporcion else 0.0,
            terminos_ausentes=list(fila.get("ausentes") or []),
        )
        for fila in filas
    ]


def buscar_por_texto(consulta: ConsultaInterpretada, ambito: Ambito, top_k: int) -> Resultado:
    """Busca ``consulta`` dentro de ``ambito`` y dice por qué camino respondió.

    Sin texto que buscar —la frase eran solo filtros, o «las más recientes»—
    devuelve lo del ámbito (``filtros``), lo más reciente primero si no se pide
    otro orden. Sin texto **ni** ámbito no hay nada que preguntar a la base, y
    la lista sale vacía en vez de devolver el corpus entero ordenado por fecha a
    quien escribió «de la».
    """
    if not consulta.tiene_texto:
        if ambito.vacio and consulta.orden == "relevancia":
            return Resultado([], FUENTE_TEXTO)
        orden: Orden = "recientes" if consulta.orden == "relevancia" else consulta.orden
        filas = repo.anuncios_del_ambito(ambito, limit=top_k, orden=orden)
        return Resultado(
            _simples(filas, con_proporcion=False),
            FUENTE_FILTROS,
            total=None if ambito.vacio else repo.contar_del_ambito(ambito),
        )

    hits, total = _por_texto(consulta, ambito, top_k)
    if hits or consulta.con_operadores:
        return Resultado(hits, FUENTE_TEXTO, total=total)

    literales = repo.anuncios_literales(consulta.terminos, ambito, limit=top_k)
    return Resultado(_simples(literales, con_proporcion=True), FUENTE_LITERAL)


def _parecido(doc: dict[str, Any], fila: AnuncioEncontrado, score: float) -> Hit:
    """Un resultado que solo trajo la fusión, con el fragmento que lo acercó.

    Ese fragmento viaja también en ``chunks``: es lo que lo trajo, y lo que
    ``/ask`` tiene que poder citar de él.
    """
    chunks = doc.get("chunks") or []
    texto = _ESPACIOS_RE.sub(" ", str(chunks[0].get("texto") or "")).strip() if chunks else ""
    if len(texto) > _MAX_FRAGMENTO_PARECIDO:
        texto = texto[:_MAX_FRAGMENTO_PARECIDO].rsplit(" ", 1)[0] + " …"
    return _hit(
        fila,
        coincide_en=[EN_SIGNIFICADO],
        score=score,
        pasaje=(
            {
                "documento_id": None,
                "tipo": None,
                "filename": None,
                "page_number": None,
                "tramos": [{"texto": texto, "resaltado": False}],
            }
            if texto
            else None
        ),
        chunks=[_chunk(chunks[0])] if texto else [],
    )


def _con_significado(hit: Hit) -> Hit:
    """``hit`` con ``significado`` añadido a ``coincide_en``, sin tocar el original."""
    nuevo = hit.copy()
    nuevo["coincide_en"] = [*hit["coincide_en"], EN_SIGNIFICADO]
    return nuevo


def combinar(
    por_texto: Resultado,
    fusion: list[dict[str, Any]],
    top_k: int,
    ambito: Ambito | None = None,
) -> Resultado:
    """La lista del texto completada con lo que la fusión encontró por significado.

    La fusión **no sustituye** al motor de texto: hasta 2026-10 lo hacía, y una
    instalación con embeddings perdía todo lo que explica un resultado (dónde
    casa, qué términos faltan, el pasaje del pliego, el plazo) y el orden por
    fecha que pedía «las más recientes». Ahora:

    1. primero lo que casa con todos los términos, con su explicación;
    2. después lo que casa con parte de los términos, o por subcadena;
    3. y en el hueco que quede, lo que solo se parece por significado, en el orden
       de la fusión.

    Así la lista con significado nunca es peor que la del texto solo. Hasta 2026-12
    lo parecido iba delante de lo que casa en parte y, como la lista vectorial
    siempre trae algo, lo echaba entero de la página. Alternarlos encuentra más, a
    costa de perder alguno que casaba en parte
    (``tests/eval/test_eval_significado.py``).

    Solo cuenta como «por significado» lo que llegó por la lista vectorial, que
    es lo que trae ``chunks``: lo que la fusión encontró solo por su lado léxico
    ya lo ordena —mejor— el motor de texto. Un resultado del texto que la
    lista vectorial también trae suma ``significado`` a ``coincide_en``. El
    ``score`` de los que solo trae la fusión se escala contra el mejor de la
    fusión en esta respuesta. Sin nada que aportar, la fuente sigue siendo la
    del texto. ``ambito`` descarta lo que la fusión trajo de más: no sabe de
    provincias (:func:`filtros_de_fusion`).
    """
    fusion = [d for d in fusion if d.get("chunks")]
    if not fusion:
        return por_texto
    max_rrf = max(float(d.get("rrf_score") or 0.0) for d in fusion)
    vistos = {h["id_externo"] for h in por_texto.hits}
    nuevos = [d for d in fusion if str(d.get("id_externo")) not in vistos]
    filas = repo.anuncios_por_id([str(d["id_externo"]) for d in nuevos], ambito) if nuevos else {}
    parecidos = [
        _parecido(
            d,
            filas[str(d["id_externo"])],
            round(float(d.get("rrf_score") or 0.0) / max_rrf, 6) if max_rrf > 0 else 0.0,
        )
        for d in nuevos
        if str(d["id_externo"]) in filas
    ]
    en_fusion = {str(d.get("id_externo")) for d in fusion}
    texto = [_con_significado(h) if h["id_externo"] in en_fusion else h for h in por_texto.hits]
    hits = [*texto, *parecidos][:top_k]
    if not any(EN_SIGNIFICADO in h["coincide_en"] for h in hits):
        return por_texto
    return Resultado(hits, FUENTE_FUSION, total=por_texto.total)


def semantica_activa(user_email: str | None) -> bool:
    """Si la búsqueda por significado está encendida para quien busca.

    La gobierna la flag ``busqueda_semantica`` (``db.feature_flags``), apagada
    mientras no exista su fila: encenderla, o graduarla por porcentaje o por
    correo, es cosa de Administración, sin desplegar. Fail-closed: si la tabla
    no responde, se busca por texto, que es la búsqueda de siempre.
    """
    try:
        return is_enabled(FLAG_BUSQUEDA_SEMANTICA, user_email=user_email)
    except Exception:
        log.warning("busqueda.flag_semantica_ilegible", exc_info=True)
        return False


def buscar(
    consulta: ConsultaInterpretada,
    ambito: Ambito,
    top_k: int,
    *,
    alpha: float | None = None,
    semantica: bool = False,
) -> Resultado:
    """La búsqueda del Investigador: el texto y, si se pide y se puede, la fusión.

    ``semantica`` dice si quien busca tiene encendida la búsqueda por
    significado (:func:`semantica_activa`); sin ella la respuesta es la del
    texto. La ruta de la lista llama a los dos pasos por separado, porque cada
    uno va a su pool de hilos.
    """
    por_texto = buscar_por_texto(consulta, ambito, top_k)
    if not semantica:
        return por_texto
    if not aplica_significado(consulta, alpha):
        return dataclasses.replace(por_texto, semantica=SEMANTICA_NO_APLICA)
    return completar_con_significado(por_texto, consulta, ambito, top_k, alpha=alpha)


def aplica_significado(consulta: ConsultaInterpretada, alpha: float | None) -> bool:
    """Si la fusión puede aportar algo a ``consulta`` sin contradecirla.

    No, sin texto que buscar; con operadores (la lista vectorial no sabe excluir
    ``-palabra`` ni respetar comillas); con un orden pedido (el suyo es de
    parecido, no de fecha ni de importe); ni con ``alpha=0`` (el significado no
    pesa: la lista es la del texto).
    """
    return (
        consulta.tiene_texto
        and not consulta.con_operadores
        and consulta.orden == "relevancia"
        and (alpha is None or alpha > 0)
    )


def codificar_pregunta(
    pregunta: str, *, interpretar_filtros: bool = True, omitir: Collection[Filtro] = ()
) -> None:
    """Deja codificada la frase con la que va a buscar :func:`buscar`.

    Es el paso de ``/ask`` que va al pool de ML; un fallo no importa aquí,
    porque la fusión lo vuelve a intentar y degrada al texto.
    """
    from services.embeddings import embeddings_available
    from services.investigador.search_engine import codificar_consulta

    try:
        consulta, _ = preparar(pregunta, interpretar_filtros=interpretar_filtros, omitir=omitir)
        if aplica_significado(consulta, None) and embeddings_available():
            codificar_consulta(consulta.texto)
    except Exception:
        log.warning("busqueda.codificar_fallido", exc_info=True)


def completar_con_significado(
    por_texto: Resultado,
    consulta: ConsultaInterpretada,
    ambito: Ambito,
    top_k: int,
    *,
    alpha: float | None = None,
) -> Resultado:
    """La fusión (``search_engine.hybrid_search``) sobre la lista del texto.

    Codifica la consulta con el modelo de embeddings: es el paso que ocupa CPU.
    La degradación es limpia: sin modelo de embeddings, sin pgvector o sin
    fragmentos embebidos, o si la fusión falla, se devuelve la lista del texto
    tal cual y ``Resultado.semantica`` dice por qué. Una búsqueda que el texto
    resolvía no se convierte en un 503 porque el lado vectorial no esté.
    """
    from services.embeddings import embeddings_available
    from services.investigador.search_engine import hybrid_search

    if not embeddings_available():
        return dataclasses.replace(por_texto, semantica=SEMANTICA_SIN_MOTOR)
    t0 = time.perf_counter()
    try:
        fusion = hybrid_search(
            consulta.texto,
            min(top_k * 2, 200),
            alpha=alpha,
            filtros=filtros_de_fusion(ambito),
        )
        combinado = combinar(por_texto, fusion, top_k, ambito)
    except Exception:
        log.warning("busqueda.fusion_fallida", exc_info=True)
        return dataclasses.replace(
            por_texto,
            semantica=SEMANTICA_ERROR,
            fusion_ms=round((time.perf_counter() - t0) * 1000),
        )
    fusion_ms = round((time.perf_counter() - t0) * 1000)
    servida = combinado.fuente == FUENTE_FUSION
    return dataclasses.replace(
        combinado,
        semantica=SEMANTICA_SERVIDA if servida else SEMANTICA_SIN_APORTE,
        fusion_ms=fusion_ms,
    )


#: Lo que ocupa en el contexto un expediente sin pliego: el extracto de la
#: descripción del modo general y, de margen, sus metadatos y cabeceras. Es el
#: mismo margen que ``api.routes._ask_contexto._presupuesto_por_expediente``.
_MARGEN_ANUNCIO = 600
#: Cabecera de cada fragmento en el bloque («--- Fragmento de pliego (…) ---»).
_CABECERA_FRAGMENTO = 100


def _presupuesto_de_pliego(n_docs: int) -> int:
    """Caracteres de pliego que caben junto a ``n_docs`` anuncios en modo general.

    ``llm.prompts.build_context_block`` corta en el techo y descarta lo que
    queda: un fragmento de más en el primer expediente dejaba fuera al último.
    """
    from llm.prompts import context_chars_for, excerpt_chars_for

    por_anuncio = excerpt_chars_for("general") + _MARGEN_ANUNCIO
    return max(0, context_chars_for("general") - n_docs * por_anuncio)


def _doc(hit: Hit) -> dict[str, Any]:
    """Las columnas del expediente, sin la explicación del resultado."""
    return {k: v for k, v in hit.items() if k in _CAMPOS}


def documentos_por_id(ids: Sequence[str], pregunta: str) -> list[dict[str, object]]:
    """Esos expedientes, en ese orden, en la forma que ``/ask`` manda al modelo."""
    filas = repo.anuncios_por_id(ids)
    hits = _simples([filas[i] for i in ids if i in filas], con_proporcion=False)
    return documentos_de_contexto(hits, preparar(pregunta)[0])


def documentos_de_contexto(hits: list[Hit], consulta: ConsultaInterpretada) -> list[dict[str, Any]]:
    """Los resultados en la forma que ``/ask`` manda al modelo, con su pliego.

    Las columnas del expediente y un fragmento de pliego en ``chunks``, que es
    lo que el asistente puede citar: el pasaje que casó, si lo hubo, o el que
    mejor responde a la pregunta (``repo.pasajes_de_contexto``). Hasta
    2026-11 solo llevaba pliego el expediente cuyo pasaje contenía **todos**
    los términos, y el resto llegaba al modelo con título y descripción.

    Un fragmento por expediente, en el orden de la lista y mientras quepa en el
    presupuesto del modo general (:func:`_presupuesto_de_pliego`). Los campos
    de presentación (tramos, escalón) no viajan al modelo. Si la consulta de
    fragmentos falla, se responde sin ellos: los pliegos suman, no sostienen.
    """
    sin_pliego = [h["id_externo"] for h in hits if not h["chunks"]]
    try:
        extra = (
            repo.pasajes_de_contexto(sin_pliego, consulta.terminos, consulta.acentuadas)
            if sin_pliego
            else {}
        )
    except Exception:
        log.warning("investigador.pasajes_de_contexto_failed", exc_info=True)
        extra = {}

    libre = _presupuesto_de_pliego(len(hits))
    docs: list[dict[str, Any]] = []
    for hit in hits:
        doc = _doc(hit)
        fragmento = extra.get(hit["id_externo"])
        chunks = hit["chunks"] or ([_chunk(fragmento)] if fragmento else [])
        coste = sum(len(c["texto"]) + _CABECERA_FRAGMENTO for c in chunks)
        # El pasaje que casó viaja siempre, como antes; el añadido, si cabe.
        if chunks and (hit["chunks"] or coste <= libre):
            doc["chunks"] = chunks
            libre -= coste
        docs.append(doc)
    return docs
