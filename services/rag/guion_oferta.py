"""F2.6 — el esqueleto de la oferta técnica, criterio a criterio (D33).

D33 lo decidió y esta implementación lo respeta: **sólo esquema de puntos con
citas al pliego, nunca prosa**. Un producto que vende confianza en el dato no
puede ofrecer párrafos que parezcan escritos por el equipo y no lo estén, y
quien recibe una memoria técnica generada la copia sin leerla — que es la peor
forma de perder un contrato.

Lo que sí resuelve
------------------
La página en blanco. Delante de un pliego con nueve criterios, saber **qué hay
que cubrir en cada uno y dónde lo dice el pliego** es la mitad del trabajo, y
es exactamente lo que hoy se hace a mano subrayando el PDF.

La regla que hace esto publicable
---------------------------------
Cada punto lleva al menos una cita **verificable** —existe en
``documento_pages``— y un punto sin cita se marca ``sin base en el pliego``.
No se descarta: que el modelo proponga algo que el pliego no pide es
información útil (a veces es una buena idea), pero tiene que verse que es una
propuesta y no una exigencia.

El contrato de forma
--------------------
:func:`validar_esquema` rechaza los párrafos: ningún punto puede tener más de
dos frases. Es lo que convierte «solo esquema» de una instrucción al modelo
—que a veces se ignora— en una propiedad comprobable de la respuesta.
"""

from __future__ import annotations

import re
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from typing import cast

from pydantic import BaseModel, ConfigDict, Field

from observability.logging import get_logger
from services.memoria_organizacion import MAX_CITAS, CitaOrganizacion
from services.pdf_accesible import compilar, sello
from shared.tender_facts import EvidenceRef, WeightedCriterion

log = get_logger(__name__)

__all__ = [
    "MAX_FRASES_POR_PUNTO",
    "GuionCriterio",
    "GuionOferta",
    "PuntoGuion",
    "a_pdf",
    "con_citas_de_organizacion",
    "contar_frases",
    "generar_guion",
    "guion_generado",
    "guion_para_descargar",
    "guion_pdf",
    "marcar_sin_base",
    "origen_de_cita",
    "referencias",
    "validar_esquema",
]

#: Tope de frases por punto. Dos es un punto con matiz; tres ya es prosa, y
#: prosa es lo que D33 dice que no.
MAX_FRASES_POR_PUNTO = 2

#: Marca de un punto que el pliego no respalda. Es un valor y no un texto
#: suelto porque la UI lo pinta distinto y el test lo comprueba.
SIN_BASE = "sin base en el pliego"

#: Rótulo del bloque de citas propias de cada criterio en las exportaciones.
DE_TUS_DOCUMENTOS = "De tus documentos"
#: Lo mismo que dice la pantalla: un fallo de la búsqueda no es «no había nada».
CITAS_FALLIDAS = (
    "No se pudieron consultar los documentos de tu organización: este guion sale sin sus citas."
)


def origen_de_cita(cita: CitaOrganizacion) -> str:
    """«Propuesta.pdf p. 3», o solo el fichero si la cita no tiene página."""
    return cita.filename if cita.page_number is None else f"{cita.filename} p. {cita.page_number}"


_FIN_DE_FRASE = re.compile(r"[.!?]+(?:\s|$)")


def contar_frases(texto: str) -> int:
    """Frases de un texto, contando por puntuación terminal.

    Aproximado a propósito: un contador exacto necesitaría un tokenizador y la
    diferencia entre «dos frases» y «dos frases y una abreviatura» no cambia
    la decisión. Lo que importa es distinguir un punto de un párrafo, y para
    eso esto basta.
    """
    limpio = texto.strip()
    if not limpio:
        return 0
    frases = [f for f in _FIN_DE_FRASE.split(limpio) if f.strip()]
    return max(1, len(frases))


class PuntoGuion(BaseModel):
    """Un punto a cubrir dentro de un criterio."""

    model_config = ConfigDict(extra="forbid")

    texto: str = Field(min_length=1, max_length=400)
    #: Al menos una cita, salvo que el punto se marque `sin_base`.
    evidencia: list[EvidenceRef] = Field(default_factory=list, max_length=4)
    #: `True` cuando el punto no tiene respaldo en el pliego. No se descarta:
    #: puede ser una buena idea, pero tiene que verse que es una propuesta.
    sin_base: bool = False


class GuionCriterio(BaseModel):
    """Los puntos de un criterio de adjudicación."""

    model_config = ConfigDict(extra="forbid")

    criterio: str
    peso_pct: float | None = Field(default=None, ge=0, le=100)
    puntos: list[PuntoGuion] = Field(default_factory=list)
    #: Extractos de documentos que la organización de quien pregunta indexó
    #: (ADR-040). Los pone :func:`con_citas_de_organizacion` por petición: el
    #: guion cacheado es el mismo para todas las organizaciones y nunca los lleva.
    citas_organizacion: list[CitaOrganizacion] = Field(default_factory=list, max_length=MAX_CITAS)


class GuionOferta(BaseModel):
    """El guion completo."""

    model_config = ConfigDict(extra="forbid")

    licitacion_id: str
    criterios: list[GuionCriterio] = Field(default_factory=list)
    #: Firma de la ficha y los documentos con la que se generó. Es la clave de
    #: caché: mientras no cambien, el guion es el mismo y no se vuelve a
    #: gastar presupuesto de LLM.
    firma: str | None = None
    #: Por qué no hay guion, cuando no lo hay.
    sin_guion: str | None = None
    #: La búsqueda en los documentos de la organización falló: que no haya
    #: citas propias no significa que no las hubiera.
    citas_organizacion_fallidas: bool = False


def referencias(punto: PuntoGuion, nombres: Mapping[int, str]) -> str:
    """«pliego.pdf p. 3, doc 8 p. 1»: el fichero cuando se conoce, y si no el id."""
    return ", ".join(
        f"{nombres.get(c.documento_id, f'doc {c.documento_id}')} p. {c.page_number}"
        for c in punto.evidencia
    )


def validar_esquema(guion: GuionOferta) -> list[str]:
    """Los puntos que incumplen el contrato de forma. Vacío = correcto.

    Devuelve los textos infractores en vez de lanzar: el llamante decide si
    recorta, reintenta o rechaza, y el test de contrato afirma sobre la lista.
    Lanzar aquí obligaría a atrapar la excepción para poder examinarla.
    """
    return [
        punto.texto
        for criterio in guion.criterios
        for punto in criterio.puntos
        if contar_frases(punto.texto) > MAX_FRASES_POR_PUNTO
    ]


def marcar_sin_base(
    guion: GuionOferta,
    paginas_validas: set[tuple[int, int]],
    *,
    textos_pagina: Mapping[tuple[int, int], str] | None = None,
) -> GuionOferta:
    """Marca ``sin_base`` los puntos cuya cita no existe de verdad.

    ``paginas_validas`` son los pares ``(documento_id, page_number)`` que
    ``documento_pages`` tiene para este expediente. Una cita a una página que
    no existe **no** es una cita: es una alucinación con formato de cita, que
    es peor que no citar porque parece verificada.

    Cuando se pasa ``textos_pagina`` (``(documento_id, page_number) -> texto``),
    se exige además que ``quote`` exista literalmente en el texto de esa página
    con la misma normalización que la ficha del pliego
    (:func:`services.rag._fact_sheet_parsing.cita_literal_en_texto`): una cita inventada
    atribuida a una página real tampoco tiene base.

    Devuelve un guion nuevo en vez de mutar el recibido: el original es lo que
    devolvió el modelo, y conservarlo intacto es lo que permite comparar
    después qué se marcó y por qué.
    """
    from services.rag._fact_sheet_parsing import _normalize_quote, cita_literal_en_texto

    normalizados = {
        clave: _normalize_quote(texto) for clave, texto in (textos_pagina or {}).items()
    }

    def _cita_valida(cita: EvidenceRef) -> bool:
        clave = (cita.documento_id, cita.page_number)
        return clave in paginas_validas and (
            textos_pagina is None or cita_literal_en_texto(cita.quote, normalizados.get(clave, ""))
        )

    def _marcado(punto: PuntoGuion) -> PuntoGuion:
        validas = [cita for cita in punto.evidencia if _cita_valida(cita)]
        return punto.model_copy(update={"evidencia": validas, "sin_base": not validas})

    return _con_puntos(guion, _marcado)


def _con_puntos(guion: GuionOferta, cambiar: Callable[[PuntoGuion], PuntoGuion]) -> GuionOferta:
    """Copia del guion con cada punto pasado por ``cambiar``."""
    criterios = [
        c.model_copy(update={"puntos": [cambiar(p) for p in c.puntos]}) for c in guion.criterios
    ]
    return guion.model_copy(update={"criterios": criterios})


def con_citas_de_organizacion(guion: GuionOferta, organization_id: int) -> GuionOferta:
    """El guion con, en cada criterio, lo que la organización ya escribió sobre él.

    Son extractos **literales** de sus documentos indexados, no puntos nuevos:
    D33 sigue valiendo, y lo que se añade se comprueba abriendo el fichero.

    Devuelve una copia. El guion que entra es el de la caché, compartido entre
    organizaciones: escribir las citas sobre él las serviría a la siguiente.
    Si la búsqueda falla, el guion sale igual sin ellas y lo dice
    (``citas_organizacion_fallidas``): un fallo no es «no había nada».
    """
    if not guion.criterios:
        return guion
    from services.memoria_organizacion import citas

    try:
        por_criterio = citas(organization_id, [c.criterio for c in guion.criterios])
    except Exception:
        log.warning("guion_citas_organizacion_fallidas", exc_info=True)
        return guion.model_copy(update={"citas_organizacion_fallidas": True})
    if not any(por_criterio):
        return guion
    return guion.model_copy(
        update={
            "criterios": [
                criterio.model_copy(update={"citas_organizacion": propias})
                for criterio, propias in zip(guion.criterios, por_criterio, strict=True)
            ]
        }
    )


def firma_de(
    ficha: object,
    documentos: Sequence[object],
    *,
    model: str | None = None,
    max_criterios: int | None = None,
) -> str:
    """Firma de caché: cambia si cambia la ficha, los documentos, la pregunta o las opciones.

    Se usa el hash de la representación estable de ficha, páginas, modelo,
    límite de criterios y pregunta: un guion pedido de otra forma no se sirve. Con la misma firma, el guion no se regenera — que es
    lo que impide que abrir la pestaña tres veces cueste tres llamadas al LLM.
    """
    import hashlib

    partes = [
        str(getattr(ficha, "model_dump_json", lambda: "")()),
        *sorted(str(getattr(d, "id", d)) for d in documentos),
        f"model={model or ''}",
        f"max_criterios={'' if max_criterios is None else max_criterios}",
        _PREGUNTA,
    ]
    return hashlib.sha256("|".join(partes).encode("utf-8")).hexdigest()[:32]


# ── Generación ──────────────────────────────────────────────────────────────
#
# La forma de la respuesta la impone el prompt **y** la comprueba
# `validar_esquema` después. Las dos cosas: pedirle al modelo que no escriba
# prosa funciona casi siempre, y «casi siempre» no es un contrato.

#: Tope total de lectura del stream del guion (segundos). El timeout del
#: proveedor acota cada lectura individual, no la duración total de un stream
#: lento; sin esta cota una petición podría retener el hilo indefinidamente.
_TOPE_STREAM_SEGUNDOS = 180.0
_MAX_CRITERIOS = 12


def _primeros_elementos(valor: object, maximo: int) -> list[object]:
    return valor[:maximo] if isinstance(valor, list) else []


def _consumir_stream(respuesta: Iterator[str]) -> str:
    """Consume el stream acotando su duración total con ``time.monotonic()``."""
    limite = time.monotonic() + _TOPE_STREAM_SEGUNDOS
    partes: list[str] = []
    try:
        for parte in respuesta:
            if time.monotonic() >= limite:
                raise TimeoutError(
                    f"La generación del guion superó el tope de {_TOPE_STREAM_SEGUNDOS:.0f} s"
                )
            partes.append(parte)
    finally:
        cerrar = getattr(respuesta, "close", None)
        if callable(cerrar):
            cerrar()
    return "".join(partes)


_PREGUNTA = (
    "Para cada criterio de la lista numerada «criterios de la ficha», enumera los "
    "PUNTOS que la oferta técnica debe cubrir. Devuelve SOLO un objeto JSON con esta "
    "forma: {criterios: [{numero, puntos: [{texto, evidencia: "
    "[{documento_id, page_number, quote}]}]}]}.\n\n"
    "REGLAS ESTRICTAS:\n"
    "1. Cada `texto` es un PUNTO, no un párrafo: como mucho DOS frases. No "
    "redactes la oferta, enumera qué hay que cubrir.\n"
    "2. Cada punto lleva al menos una cita con el documento y la página donde "
    "el pliego lo exige. Si propones algo que el pliego no pide, deja la "
    "evidencia vacía — no inventes una página.\n"
    "3. No repitas el criterio dentro de sus propios puntos.\n"
    "4. `numero` es el del criterio en esa lista. No añadas criterios que no estén "
    "en ella; si para uno no hay puntos, no lo incluyas."
)


def _criterios_numerados(criterios: Sequence[WeightedCriterion]) -> dict[str, object]:
    """Los criterios de la ficha como fragmento, sin marcador: no se citan, se numeran."""
    lineas = [f"{n}. {' '.join(c.name.split())}" for n, c in enumerate(criterios, start=1)]
    return {"tipo": "criterios de la ficha", "texto": "\n".join(lineas)}


def _numero_de_criterio(valor: object, total: int) -> int | None:
    """El número que devolvió el modelo, si es el de un criterio de la lista."""
    if isinstance(valor, bool) or not isinstance(valor, (int, str)):
        return None
    try:
        numero = int(valor)
    except ValueError:
        return None
    return numero if 1 <= numero <= total else None


def generar_guion(licitacion_id: str) -> GuionOferta:
    """Genera el guion y lo devuelve **ya validado**.

    Tres capas, y ninguna sobra:

    1. El prompt pide puntos, no prosa.
    2. :func:`marcar_sin_base` cruza cada cita con las páginas reales y su texto.
    3. :func:`validar_esquema` recorta los puntos que aun así salieron largos.

    La tercera no es paranoia: un modelo que devuelve un párrafo cuando se le
    piden puntos es el caso normal, no el excepcional, y D33 no dice «pídele
    que no lo haga» sino «no ofrezcas prosa».

    El presupuesto lo aplica el ``BudgetGuard`` del proceso, que la ruta ata al
    sujeto con ``bind_budget_subject`` como hace la ficha. El tope por guion
    sale de ``LLM_GUION_MAX_TOKENS``.
    """
    from config import settings
    from db.repositories.documentos import DocumentosRepository
    from llm.budget import LLMBudgetExceeded
    from llm.client import DEFAULT_MODEL, stream_llm_response
    from llm.json_utils import extract_json_object
    from services.dedupe import expediente_del_pliego
    from services.modelos_llm import modelo_para
    from services.rag.fact_sheet import _construir_docs_extraccion, get_fact_sheet

    record = get_fact_sheet(licitacion_id)
    facts = record.facts if record else None
    if facts is None or not facts.award_criteria:
        # Sin criterios extraídos no hay guion que estructurar. Se dice, en vez
        # de pedirle al modelo que se los invente — que es exactamente el tipo
        # de contenido que D33 descarta.
        return GuionOferta(
            licitacion_id=licitacion_id,
            sin_guion=(
                "El pliego no publica criterios de adjudicación ponderados, o todavía no "
                "se han extraído. Sin ellos no hay guion que estructurar."
            ),
        )

    # Las páginas del mismo expediente del que salió la ficha: el de una
    # republicación confirmada es su canónica (``get_fact_sheet`` ya lo sigue).
    paginas = DocumentosRepository().list_pages_by_licitacion(expediente_del_pliego(licitacion_id))
    textos_pagina = {
        (int(p["documento_id"]), int(p["page_number"])): str(p.get("texto") or "") for p in paginas
    }
    validas = set(textos_pagina)
    if not validas:
        return GuionOferta(
            licitacion_id=licitacion_id,
            sin_guion="Todavía no hay texto extraído de los pliegos de este expediente.",
        )

    cacheado = _guion_en_cache(licitacion_id, facts, paginas)
    if cacheado is not None:
        # Mismo pliego, mismo guion: pedirlo otra vez no gasta presupuesto.
        return cacheado
    modelo_efectivo = modelo_para("fichas", DEFAULT_MODEL)
    firma = firma_de(facts, paginas, model=modelo_efectivo, max_criterios=_MAX_CRITERIOS)

    (doc,) = _construir_docs_extraccion(licitacion_id, paginas, "Guion de la oferta técnica")
    chunks = [_criterios_numerados(facts.award_criteria), *cast("list[object]", doc["chunks"])]

    try:
        respuesta = stream_llm_response(
            question=_PREGUNTA,
            docs=[{**doc, "chunks": chunks}],
            model=modelo_efectivo,
            # Sin keywords: el guion se estructura sobre los criterios que
            # la ficha ya extrajo, no sobre términos que haya que buscar.
            keywords=[],
            mode="extraction",
            max_tokens=int(getattr(settings, "LLM_GUION_MAX_TOKENS", 2500)),
            # Sin fallback de proveedor, como la ficha: un cambio silencioso
            # de modelo haría mentir a la firma de caché sobre quién generó
            # este guion.
            fallback=False,
        )
        datos = extract_json_object(_consumir_stream(respuesta))
    except LLMBudgetExceeded:
        raise
    except Exception as exc:
        log.warning("guion_generacion_fallida", licitacion_id=licitacion_id, error=str(exc)[:200])
        return GuionOferta(
            licitacion_id=licitacion_id,
            sin_guion="No se pudo generar el guion. Vuelve a intentarlo en unos minutos.",
        )

    puntos_de: dict[int, list[PuntoGuion]] = {}
    for bruto in _primeros_elementos(datos.get("criterios"), _MAX_CRITERIOS):
        if not isinstance(bruto, dict):
            continue
        numero = _numero_de_criterio(bruto.get("numero"), len(facts.award_criteria))
        if numero is None:
            log.info("guion_criterio_fuera_de_la_ficha", licitacion_id=licitacion_id)
            continue
        puntos = puntos_de.setdefault(numero, [])
        for punto in _primeros_elementos(bruto.get("puntos"), 20):
            if not isinstance(punto, dict):
                continue
            texto = str(punto.get("texto") or "").strip()
            if not texto:
                continue
            citas: list[EvidenceRef] = []
            for cita in _primeros_elementos(punto.get("evidencia"), 4):
                if not isinstance(cita, dict):
                    continue
                try:
                    citas.append(EvidenceRef(**cita))
                except Exception as exc:
                    # Una cita malformada se descarta; el punto sobrevive y
                    # `marcar_sin_base` lo etiquetará si se queda sin ninguna.
                    # Se registra porque una racha de citas malformadas es una
                    # señal sobre el modelo, no sobre el pliego.
                    log.debug("guion_cita_invalida", error=str(exc)[:120])
            puntos.append(PuntoGuion(texto=texto[:400], evidencia=citas))

    # El nombre y el peso son los de la ficha, nunca los que repita el modelo.
    criterios = [
        GuionCriterio(criterio=criterio.name, peso_pct=criterio.weight_pct, puntos=puntos_de[n])
        for n, criterio in enumerate(facts.award_criteria, start=1)
        if puntos_de.get(n)
    ]

    guion = marcar_sin_base(
        GuionOferta(
            licitacion_id=licitacion_id,
            criterios=criterios,
            firma=firma,
        ),
        validas,
        textos_pagina=textos_pagina,
    )

    infractores = validar_esquema(guion)
    if infractores:
        # Se recorta a las dos primeras frases en vez de rechazar el guion
        # entero: el resto de los puntos son útiles, y un guion que falla
        # porque uno de doce salió largo no lo usaría nadie.
        log.info("guion_puntos_recortados", licitacion_id=licitacion_id, n=len(infractores))
        guion = _con_puntos(guion, lambda p: p.model_copy(update={"texto": _dos_frases(p.texto)}))
    if guion.criterios:
        # Solo se cachea un guion con contenido: uno vacío por un JSON roto
        # del modelo sería la respuesta oficial hasta que cambiara el pliego.
        _guardar_cache(guion)
    return guion


# ── Caché por firma y exportación ──────────────────────────────────────────
#
# La firma (ficha + páginas) es la clave: mientras el pliego no cambie, el
# guion es el mismo. Es también lo que deja exportarlo a PDF **sin volver a
# llamar al LLM**: la descarga lee lo que la generación dejó aquí.

GUION_CACHE_NAMESPACE = "guion_oferta"

#: Treinta días. La firma ya invalida la entrada en cuanto cambia el pliego;
#: el TTL solo acota cuánto sobrevive un guion de un expediente que nadie abre.
GUION_CACHE_TTL_SECONDS = 30 * 86_400


def _clave_cache(licitacion_id: str, firma: str) -> str:
    return f"{licitacion_id}:{firma}"


def _leer_cache(licitacion_id: str, firma: str) -> GuionOferta | None:
    from shared.cache import get_cache

    try:
        crudo = get_cache(GUION_CACHE_NAMESPACE).get(_clave_cache(licitacion_id, firma))
    except Exception:
        log.debug("guion_cache_get_failed", exc_info=True)
        return None
    if crudo is None:
        return None
    try:
        return GuionOferta.model_validate(crudo)
    except Exception:
        # Una entrada de otra versión del modelo no se sirve: se regenera.
        log.debug("guion_cache_ilegible", licitacion_id=licitacion_id)
        return None


def _guion_en_cache(
    licitacion_id: str, facts: object, paginas: Sequence[object]
) -> GuionOferta | None:
    """El guion vigente del pliego, lo generara el modelo por defecto o un relevo.

    La firma lleva el modelo, así que se prueba con todos los que ``modelo_para``
    pudo elegir. No llama al LLM.
    """
    from llm.client import DEFAULT_MODEL, FALLBACK_MODELS
    from services.modelos_llm import aptos

    for candidato in dict.fromkeys([*aptos("fichas"), DEFAULT_MODEL, *FALLBACK_MODELS]):
        firma = firma_de(facts, paginas, model=candidato, max_criterios=_MAX_CRITERIOS)
        cacheado = _leer_cache(licitacion_id, firma)
        if cacheado is not None:
            return cacheado
    return None


def _guardar_cache(guion: GuionOferta) -> None:
    from shared.cache import get_cache

    if not guion.firma:
        return
    try:
        get_cache(GUION_CACHE_NAMESPACE).set(
            _clave_cache(guion.licitacion_id, guion.firma),
            guion.model_dump(mode="json"),
            ttl=GUION_CACHE_TTL_SECONDS,
        )
    except Exception:
        log.debug("guion_cache_set_failed", exc_info=True)


def guion_generado(licitacion_id: str) -> GuionOferta | None:
    """El guion ya generado para el estado vigente del pliego, o ``None``.

    **Nunca llama al LLM**: recalcula la firma (ficha + páginas, dos lecturas)
    y busca en la caché. ``None`` significa «no se ha generado para este
    pliego», y quien descarga tiene que generarlo antes — descargar no puede
    ser una forma de gastar presupuesto sin que se vea.
    """
    from db.repositories.documentos import DocumentosRepository
    from services.dedupe import expediente_del_pliego
    from services.rag.fact_sheet import get_fact_sheet

    record = get_fact_sheet(licitacion_id)
    if record is None or not record.facts or not record.facts.award_criteria:
        return None
    paginas = DocumentosRepository().list_pages_by_licitacion(expediente_del_pliego(licitacion_id))
    if not paginas:
        return None
    return _guion_en_cache(licitacion_id, record.facts, paginas)


def guion_para_descargar(
    licitacion_id: str, organization_id: int | None = None
) -> tuple[GuionOferta, dict[int, str]] | None:
    """El guion ya generado y el nombre de los documentos que cita. Nunca llama al LLM.

    Los nombres están para que el fichero diga «pliego técnico.pdf p. 12» y no
    «doc 4812 p. 12»; si esa lectura falla, sale igual con los ids, que siguen
    siendo verificables.

    Con ``organization_id`` lleva además las citas de los documentos de esa
    organización, como el guion que devuelve el ``POST`` (ADR-040). Quien llama
    decide si la tiene: la ruta pasa la de ``organizacion_para_citas``.
    """
    guion = guion_generado(licitacion_id)
    if guion is None:
        return None
    if organization_id is not None:
        guion = con_citas_de_organizacion(guion, organization_id)
    return guion, nombres_de_documentos(licitacion_id)


def nombres_de_documentos(licitacion_id: str) -> dict[int, str]:
    """``documento_id`` → nombre de fichero de los pliegos; vacío si la lectura falla."""
    from db.repositories.documentos import DocumentosRepository
    from services.dedupe import expediente_del_pliego

    nombres: dict[int, str] = {}
    try:
        documentos = DocumentosRepository().list_by_licitacion(expediente_del_pliego(licitacion_id))
        for doc in documentos:
            nombre = doc.get("filename") or doc.get("tipo")
            if doc.get("id") is not None and nombre:
                nombres[int(doc["id"])] = str(nombre)
    except Exception:
        log.warning("guion_nombres_fallidos", licitacion_id=licitacion_id, exc_info=True)
    return nombres


def guion_pdf(licitacion_id: str, organization_id: int | None = None) -> bytes | None:
    """El PDF del guion ya generado, o ``None`` si no lo hay (ver :func:`guion_para_descargar`)."""
    descarga = guion_para_descargar(licitacion_id, organization_id)
    return None if descarga is None else a_pdf(*descarga)


def a_pdf(guion: GuionOferta, nombres: dict[int, str] | None = None) -> bytes:
    """El guion en PDF.

    La cita se imprime como referencia al documento y la página, no como el
    texto citado: el texto ya está en el pliego, y repetirlo aquí convertiría
    un esquema de una página en un documento de veinte. ``nombres`` traduce
    ``documento_id`` a nombre de fichero cuando se conoce; sin él la cita sale
    como «doc N». Las citas propias de cada criterio (ADR-040), si el guion las
    trae, van en un bloque aparte y sí llevan el extracto: son pocas y salen de
    un fichero que quien lee el guion no tiene delante. Sale de ``plantillas_pdf/guion.typ`` como PDF/UA-1, y el texto del
    pliego viaja como dato: un ``<`` de la cita sale literal.
    """
    nombres = nombres or {}
    aviso = guion.sin_guion or (CITAS_FALLIDAS if guion.citas_organizacion_fallidas else "")
    return compilar(
        "guion",
        {
            "titulo": f"Guion de la oferta técnica — {guion.licitacion_id}",
            "asunto": f"Expediente {guion.licitacion_id}",
            "intro": (
                "Esquema de puntos a cubrir por criterio, con citas al pliego. No redacta la "
                "oferta: la prosa la escribe el equipo."
            ),
            "exportado": sello("Exportado el %Y-%m-%d a las %H:%M UTC")
            + (f" · firma {guion.firma[:12]}" if guion.firma else ""),
            "aviso": aviso or "",
            "de_tus_documentos": DE_TUS_DOCUMENTOS,
            "criterios": [
                {
                    "titulo": criterio.criterio
                    + (f" ({criterio.peso_pct:g} puntos)" if criterio.peso_pct is not None else ""),
                    "puntos": [
                        {
                            "texto": punto.texto,
                            "sin_base": SIN_BASE if punto.sin_base else "",
                            "refs": "" if punto.sin_base else referencias(punto, nombres),
                        }
                        for punto in criterio.puntos
                    ],
                    "propias": [
                        {"cita": c.cita, "origen": origen_de_cita(c)}
                        for c in criterio.citas_organizacion
                    ],
                }
                for criterio in guion.criterios
            ],
        },
    )


def _dos_frases(texto: str) -> str:
    """Las dos primeras frases del texto, con su puntuación."""
    partes = _FIN_DE_FRASE.split(texto.strip())
    utiles = [p.strip() for p in partes if p.strip()][:MAX_FRASES_POR_PUNTO]
    if not utiles:
        return texto.strip()[:400]
    return ". ".join(utiles).rstrip(".") + "."
