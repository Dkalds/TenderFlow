"""Selección de páginas, normalización y validación de citas para la ficha del pliego."""

from __future__ import annotations

import re
import unicodedata
from bisect import bisect_left
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from functools import cache
from typing import Any, get_args

from annotated_types import MaxLen
from pydantic import ValidationError
from pydantic.fields import FieldInfo

from config.keywords import TECHNOLOGY_KEYWORDS, patron_de_keywords
from db.repositories.documentos import PaginaConCita
from observability.logging import get_logger
from services.rag.valor_en_cita import cantidad_con_unidad
from shared.tender_facts import EvidenceRef, RequiredDocumentFact, TenderFactSheet

log = get_logger(__name__)


# Alias local para las filas de ``documento_pages`` y ``documentos`` devueltas
# por ``DocumentosRepository`` (:class:`PaginaConCita`).
_Pagina = PaginaConCita

#: Tope del esquema para ``EvidenceRef.quote``; el recorte se hace aquí para
#: no perder el hecho por una cita larga.
_MAX_QUOTE_CHARS = 600

_TOPIC_TERMS = (
    "criterio",
    "adjudicación",
    "ponderación",
    "solvencia",
    "garantía",
    "penalidad",
    "penalización",
    "subcontrat",
    "equipo",
    "perfil",
    "experiencia",
    "prórroga",
    "plazo",
    # v3: lotes, certificaciones y niveles de servicio. Sin estos términos la
    # selección de páginas puede dejar fuera el anexo de lotes o el capítulo de
    # ANS, que suelen vivir lejos de los términos administrativos clásicos.
    # Ojo al elegir términos nuevos: se cuentan como substring casefold, así
    # que "ans", "sla" o "iso" puntuarían "transporte", "legislación" y
    # "aviso" — señal falsa que roba presupuesto de contexto a páginas útiles.
    "lote",
    "certificac",
    "certificado",
    "esquema nacional de seguridad",
    "nivel de servicio",
    "niveles de servicio",
    "disponibilidad",
    "indicador",
    # v6: las familias de F2.2-F2.4 (fórmula de precio, documentación por
    # sobre, tarifas, desglose del presupuesto) no tenían ningún término, así
    # que la página de la fórmula solo entraba si por casualidad hablaba de
    # plazos o solvencia.
    "fórmula",
    "oferta económica",
    "puntuación",
    "anormalmente baja",
    "desproporcionada",
    "temerari",
    "presupuesto base",
    "costes directos",
    "costes indirectos",
    "precio/hora",
    "tarifa",
    # No "sobre a/b/c": como substring puntúan «sobre aspectos», «sobre
    # contratación»… en cualquier página.
    "sobre electrónico",
    "archivo electrónico",
    # Art. 130 y 146.3 LCSP: subrogación de personal y corte técnico eliminatorio.
    "subrogación",
    "subrogacion",
    "umbral mínimo",
    "puntuación mínima",
)

# v2 (plan "categorización alimentada por los pliegos"): la selección de
# páginas también pondera menciones de tecnología, o el pliego técnico
# (frecuentemente la página más rica en estos términos) puede quedar fuera
# del presupuesto de contexto si solo se puntúa por términos administrativos.
_TECH_TERMS = ("sap", "oracle", "salesforce", "microsoft", "hana", "erp", "crm", "software")

# Por debajo de ``MAX_CONTEXT_CHARS_EXTRACTION`` (llm/prompts.py): cada página
# añade su cabecera ``--- Fragmento de pliego (…) ---``, y el bloque de CONTEXTO
# que se pasa del presupuesto se corta por el final — justo las últimas páginas.
_MAX_CONTEXT_CHARS = 56_000
_MAX_PAGES = 40

#: Tipos de documento cuya portada entra siempre. La del PCAP suele ser el
#: cuadro resumen (importe, plazo, lotes); la de un ``additional`` es la del
#: DEUC o de un modelo de declaración, y hasta v6 se reservaba igual: en un
#: expediente con tres anexos, tres portadas inútiles se comían un tercio del
#: presupuesto antes de mirar una sola página puntuada.
_PORTADA_SIEMPRE = frozenset({"legal", "technical"})

#: Lo que dice dónde y qué se entrega. Sin «sobre a/b/c» por lo mismo que en
#: ``_TOPIC_TERMS``; «sobre nº» sí es seguro. Ojo: hay PDFs que salen con los
#: acentos rotos («Sobre Nœmero»), así que «número» solo no basta y «nº» y
#: «deuc» llevan el peso.
_DOC_TERMS = (
    "deuc",
    "documento europeo único",
    "declaración responsable",
    "documentación general",
    "documentación administrativa",
    "documentación a presentar",
    "sobre nº",
    "sobre n.º",
    "sobre número",
    "archivo nº",
    "archivo electrónico nº",
    "contenido del sobre",
    "contenido del archivo",
    "compromiso de constitución",
    "garantía provisional",
)
_DOC_MAX_CONTEXT_CHARS = 32_000
_DOC_MAX_PAGES = 10

#: Lo que dice cómo se puntúan las ofertas, también en catalán. «puntos» y sus
#: abreviaturas llevan el peso: la página del cuadro los repite en cada fila.
_CRITERIA_TERMS = (
    "criterios de adjudicación",
    "criterio de adjudicación",
    "criteris d'adjudicació",
    "criterios de valoración",
    "criterios evaluables",
    "criterios cuantificables",
    "juicio de valor",
    "judici de valor",
    "mediante fórmulas",
    "puntos",
    "punts",
    "ptos",
    "puntuación",
    "puntuació",
    "ponderación",
    "ponderació",
    "baremo",
)
_CRITERIA_MAX_CONTEXT_CHARS = 24_000
_CRITERIA_MAX_PAGES = 12


def _page_score(page: _Pagina, terminos: tuple[str, ...] = _TOPIC_TERMS + _TECH_TERMS) -> int:
    text = str(page.get("texto") or "").casefold()
    return sum(text.count(term.casefold()) for term in terminos)


def _select_pages(
    pages: list[_Pagina],
    *,
    terminos: tuple[str, ...] = _TOPIC_TERMS + _TECH_TERMS,
    puntuacion: Mapping[tuple[int, int], float] | None = None,
    con_portadas: bool = True,
    presupuesto: int = _MAX_CONTEXT_CHARS,
    max_paginas: int = _MAX_PAGES,
) -> list[_Pagina]:
    """Selecciona portadas del pliego + páginas densas en ``terminos``.

    Con ``puntuacion`` (``(documento_id, page_number)`` → cercanía), ordena por
    ella en vez de por ``terminos``; una página sin entrada puntúa 0.
    """
    portadas: set[tuple[int, int]] = set()
    vistos: set[int] = set()
    for page in pages if con_portadas else ():
        documento_id = int(page["documento_id"])
        if documento_id in vistos:
            continue
        vistos.add(documento_id)
        if page.get("tipo") in _PORTADA_SIEMPRE:
            portadas.add((documento_id, int(page["page_number"])))

    ranked = sorted(
        pages,
        key=lambda p: (
            (int(p["documento_id"]), int(p["page_number"])) not in portadas,
            -(
                float(_page_score(p, terminos))
                if puntuacion is None
                else puntuacion.get((int(p["documento_id"]), int(p["page_number"])), 0.0)
            ),
            int(p["documento_id"]),
            int(p["page_number"]),
        ),
    )
    selected: list[_Pagina] = []
    used = 0
    for page in ranked:
        text = str(page.get("texto") or "").strip()
        if not text:
            continue
        if selected and used + len(text) > presupuesto:
            continue
        selected.append(page)
        used += len(text)
        if len(selected) >= max_paginas:
            break
    return sorted(
        selected,
        key=lambda p: (int(p["documento_id"]), int(p["page_number"])),
    )


def _select_document_pages(pages: list[_Pagina]) -> list[_Pagina]:
    """Las páginas de la pasada de documentos. Vacío si ninguna habla de ellos.

    Sin páginas que hablen de sobres ni de DEUC no se hace la llamada: sería
    gastarla en las menos malas de un pliego que no lo dice. El eval la usa
    para medir qué documentos llegan al modelo.
    """
    return _select_pages(
        [page for page in pages if _page_score(page, _DOC_TERMS) > 0],
        terminos=_DOC_TERMS,
        con_portadas=False,
        presupuesto=_DOC_MAX_CONTEXT_CHARS,
        max_paginas=_DOC_MAX_PAGES,
    )


def _select_criteria_pages(pages: list[_Pagina]) -> list[_Pagina]:
    """Las páginas de la pasada de criterios. Vacío si ninguna dice cómo se puntúa."""
    return _select_pages(
        [page for page in pages if _page_score(page, _CRITERIA_TERMS) > 0],
        terminos=_CRITERIA_TERMS,
        con_portadas=False,
        presupuesto=_CRITERIA_MAX_CONTEXT_CHARS,
        max_paginas=_CRITERIA_MAX_PAGES,
    )


# ── Normalización y verificación de citas ────────────────────────────────────

#: Letras que algunos PDFs devuelven cambiadas al extraer el texto, por una
#: fuente con su propia tabla de caracteres. Medido el 2026-10-31 en el PCAP de
#: `placsp:10000400045061:IPA 1/27`: «ContendrÆ», «tØcnicas», «Pœblico», «aæos»,
#: «ECONOM˝A» (más de 1.100 veces), mientras «ó» y «í» salen bien. El modelo
#: lee la palabra y al citarla la escribe bien («Contendrá el DEUC»), y la cita
#: no casaba con la página: así se perdía el DEUC del kit. Al comparar, cada
#: grupo cuenta como la misma letra. «æ» es á o ñ según el PDF, por eso los
#: tres van juntos.
_LETRAS_CAMBIADAS = str.maketrans({"æ": "á", "ñ": "á", "ø": "é", "œ": "ú", "˝": "í"})

#: Signos sin contenido que el modelo reescribe al citar, y que por eso se
#: ignoran al comparar, igual que los blancos. Medido el 2026-11-07 sobre las
#: 12 310 citas aceptadas de las fichas v6 a v9.
_SIN_CONTENIDO: dict[int, str | None] = {
    **dict.fromkeys(map(ord, "/÷\"'«»•◦▪▫●○■□►▸➢➤✓✔·-"), None),
    # Barra de fracción, comillas tipográficas y angulares simples.
    **dict.fromkeys([0x2044, *range(0x2018, 0x2020), 0x2039, 0x203A], None),
    # Guiones Unicode, signo menos y guion blando.
    **dict.fromkeys([*range(0x2010, 0x2016), 0x2212, 0x00AD], None),
    # Formato invisible: anchos cero y BOM.
    **dict.fromkeys([0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF], None),
    # Área de uso privado del BMP: viñetas de fuentes Symbol/Wingdings.
    **dict.fromkeys(range(0xE000, 0xF900), None),
    # m² se cita «m2».
    ord("²"): "2",
    ord("³"): "3",
}


def _normalize_quote(value: str) -> str:
    """Clave de comparación de citas: sin mayúsculas y **sin espacios**.

    Sin espacios, no con espacios colapsados: el extractor de PDF mete blancos
    donde el documento no los tiene («( OEmax)», «licitación  (PL)», letras
    espaciadas en cabeceras) y el modelo, que lee el texto con sentido, los
    quita al citar. Quitar los blancos no deja pasar texto inventado: los
    caracteres tienen que estar todos, en orden.

    Tampoco distingue las letras de :data:`_LETRAS_CAMBIADAS` ni mira los
    signos de :data:`_SIN_CONTENIDO`. NFC antes de nada; ``casefold`` ya
    deshace las ligaduras («ﬁ» → «fi»).
    """
    normalizado = (
        unicodedata.normalize("NFC", value)
        .casefold()
        .translate(_LETRAS_CAMBIADAS)
        .translate(_SIN_CONTENIDO)
    )
    return "".join(normalizado.split())


#: Elipsis con la que el modelo abrevia una cita larga («el órgano podrá
#: optar... por la imposición de penalidades»).
_ELIPSIS_RE = re.compile(r"\s*(?:\.{3,}|…)\s*")
#: Un fragmento más corto que esto casa en cualquier página («de la», «1.»)
#: y no prueba nada: una cita con elipsis solo vale si su trozo más largo lo
#: supera.
_MIN_FRAGMENTO_CHARS = 20
#: Entera basta con menos, porque las filas de un cuadro son cortas («Precio 60 %»).
_MIN_CITA_CHARS = 8
#: Y con esto si dice algo por sí sola: una norma o una tecnología del diccionario
#: («ISO 9001», «SAP ERP»), o una cantidad con su unidad («1 año», «60 ptos»).
_MIN_CITA_CON_SENTIDO_CHARS = 5
_MIN_CITA_CON_CANTIDAD_CHARS = 4
_CITA_CON_SENTIDO_RE = re.compile(
    r"\b(?:iso|une|cmmi)\W*\d|\b(?:itil|pmp)\b|\bens\s(?:alt[oa]?|medi[oa]|mitj[aà]|b[aá]sic[oa]?)\b",
    re.IGNORECASE,
)
#: Lo que precede a una cifra que es el final de otra: en número («15 puntos», «2,5 puntos»)
#: o en letra («treinta y dos años», «vint-i-dos anys», «trinta e dous anos»), sin blancos.
_SIN_OTRA_CIFRA = r"(?<!\d)(?<!\d[.,])"
_SIN_OTRA_EN_LETRA = r"(?<![yi])(?<!nta)(?<!ntae)(?<!ntee)(?<!eta)(?<!mil)(?<!cien)(?<!ciento)"


@cache
def _tecnologias_re() -> re.Pattern[str]:
    return patron_de_keywords(k for nombres in TECHNOLOGY_KEYWORDS.values() for k in nombres)


def _dice_algo(quote: str) -> bool:
    return bool(_CITA_CON_SENTIDO_RE.search(quote) or _tecnologias_re().search(quote))


def _es_corta(fragmentos: list[str]) -> bool:
    return max(len(f) for f in fragmentos) < _MIN_CITA_CHARS


def _fragmentos_validos(quote: str) -> list[str] | None:
    """Trozos de ``quote`` entre elipsis, normalizados; ``None`` si no prueban literalidad."""
    fragmentos = [f for f in (_normalize_quote(t) for t in _ELIPSIS_RE.split(quote)) if f]
    entera = len(_normalize_quote(quote))
    minimo = max(_MIN_CITA_CHARS, min(_MIN_FRAGMENTO_CHARS, entera))
    if len(fragmentos) == 1 and entera < _MIN_CITA_CHARS:
        if cantidad_con_unidad(quote):
            minimo = _MIN_CITA_CON_CANTIDAD_CHARS
        elif _dice_algo(quote):
            minimo = _MIN_CITA_CON_SENTIDO_CHARS
    if not fragmentos or max(len(f) for f in fragmentos) < minimo:
        return None
    return fragmentos


def _cita_en_texto(quote: str, fragmentos: list[str], texto_normalizado: str) -> bool:
    """Todos los fragmentos de ``quote`` aparecen literalmente y en orden."""
    en_numero = fragmentos[0][0].isdigit()
    if _es_corta(fragmentos) and (en_numero or cantidad_con_unidad(quote)):
        antes = _SIN_OTRA_CIFRA if en_numero else _SIN_OTRA_EN_LETRA
        return re.search(antes + re.escape(fragmentos[0]), texto_normalizado) is not None
    desde = 0
    for fragmento in fragmentos:
        pos = texto_normalizado.find(fragmento, desde)
        if pos < 0:
            return False
        desde = pos + len(fragmento)
    return True


def cita_literal_en_texto(quote: str, texto_normalizado: str) -> bool:
    """True si ``quote`` aparece literalmente (con elipsis válidas) en ``texto_normalizado``."""
    fragmentos = _fragmentos_validos(quote)
    return fragmentos is not None and _cita_en_texto(quote, fragmentos, texto_normalizado)


def _candidatas_por_cercania(
    claves: tuple[tuple[int, int], ...],
    page_number: int,
) -> Iterator[tuple[int, int]]:
    """Claves de un documento ordenadas de más cercana a más lejana a ``page_number``."""
    if not claves:
        return
    idx = bisect_left(claves, page_number, key=lambda c: c[1])
    if idx < len(claves) and claves[idx][1] == page_number:
        yield claves[idx]
        izq, der = idx - 1, idx + 1
    else:
        izq, der = idx - 1, idx
    while izq >= 0 or der < len(claves):
        if izq < 0:
            yield claves[der]
            der += 1
        elif der >= len(claves) or page_number - claves[izq][1] <= claves[der][1] - page_number:
            yield claves[izq]
            izq -= 1
        else:
            yield claves[der]
            der += 1


class _IndicePaginas:
    """Páginas indexadas con orden por documento y texto normalizado cacheado."""

    __slots__ = ("normalizado", "paginas", "por_documento")

    def __init__(self, paginas: Mapping[tuple[int, int], Mapping[str, object]]) -> None:
        self.paginas = paginas
        agrupadas: dict[int, list[tuple[int, int]]] = {}
        for clave in paginas:
            agrupadas.setdefault(clave[0], []).append(clave)
        self.por_documento: dict[int, tuple[tuple[int, int], ...]] = {
            doc_id: tuple(sorted(claves, key=lambda c: c[1]))
            for doc_id, claves in agrupadas.items()
        }
        self.normalizado: dict[tuple[int, int], str] = {}

    def texto_normalizado(self, clave: tuple[int, int]) -> str:
        """Devuelve el texto normalizado de ``clave``, calculándolo una sola vez."""
        texto = self.normalizado.get(clave)
        if texto is None:
            texto = _normalize_quote(str(self.paginas[clave].get("texto") or ""))
            self.normalizado[clave] = texto
        return texto


def _indexar_paginas(pages: Sequence[_Pagina]) -> _IndicePaginas:
    """Construye :class:`_IndicePaginas` una sola vez por extracción/validación."""
    return _IndicePaginas(
        {(int(page["documento_id"]), int(page["page_number"])): page for page in pages}
    )


def _aplicar_offsets_y_origen(
    evidence: EvidenceRef,
    page: Mapping[str, object],
    page_number: int,
) -> EvidenceRef:
    """Fija página corregida, offsets exactos (si casan) y marca OCR desde la página."""
    evidence.page_number = page_number
    page_text = str(page.get("texto") or "")
    # Offsets solo cuando la cita casa tal cual (sin elipsis ni saltos de línea
    # distintos): el resaltado de la UI necesita posiciones exactas, y un
    # resaltado aproximado es peor que ninguno.
    antes = _SIN_OTRA_CIFRA if evidence.quote[:1].isdigit() else ""
    exacta = re.search(antes + re.escape(evidence.quote.casefold()), page_text.casefold())
    if exacta is not None:
        exact_pos = exacta.start()
        raw_start = page.get("start_offset")
        page_start = int(raw_start) if isinstance(raw_start, int | str) else 0
        evidence.start_offset = page_start + exact_pos
        evidence.end_offset = evidence.start_offset + len(evidence.quote)
    # La procedencia la pone la página persistida, no el LLM (S8.3): el modelo
    # no sabe —ni debe adivinar— si el texto que se le dio venía de un OCR.
    evidence.ocr = bool(page.get("ocr"))
    return evidence


def _validated_evidence(
    evidence: EvidenceRef,
    page_index: Mapping[tuple[int, int], Mapping[str, object]],
    *,
    indice: _IndicePaginas | None = None,
) -> EvidenceRef | None:
    """La cita, si existe literalmente en el pliego; ``None`` si no.

    Literal **por fragmentos**: una elipsis del modelo separa trozos que deben
    estar todos en la página y en ese orden, y el más largo tiene que ser
    significativo. Lo que se relaja es la abreviatura, no la literalidad.

    Si la cita no está en la página citada pero sí en otra del **mismo
    documento**, se corrige la página en vez de tirar el hecho: el modelo
    confunde páginas contiguas (una tabla de criterios que empieza en la 21 y
    se cita como 22), y el texto es el del pliego igual. No se busca en otros
    documentos: la misma frase en el PCAP y en el PPT puede decir cosas
    distintas según el contexto. Una cita corta («5 puntos») tampoco se busca en
    otra página: estaría en varias, hablando de otra cosa.
    """
    fragmentos = _fragmentos_validos(evidence.quote)
    if fragmentos is None:
        return None

    idx = indice if indice is not None else _IndicePaginas(page_index)
    claves_doc = idx.por_documento.get(evidence.documento_id, ())
    encontrada = next(
        (
            clave
            for clave in _candidatas_por_cercania(claves_doc, evidence.page_number)
            if (clave[1] == evidence.page_number or not _es_corta(fragmentos))
            and _cita_en_texto(evidence.quote, fragmentos, idx.texto_normalizado(clave))
        ),
        None,
    )
    if encontrada is None:
        return None
    return _aplicar_offsets_y_origen(evidence, idx.paginas[encontrada], encontrada[1])


# ── Normalización de hechos, validación de esquema y citas ───────────────────

# Ninguna familia declara un tope mayor que este; el default solo cubre que
# alguien añada una sin `max_length`.
_DEFAULT_FAMILY_LIMIT = 50


def _family_limit(field: FieldInfo) -> int:
    """Máximo de elementos que ``TenderFactSheet`` acepta en esa familia."""
    return next(
        (c.max_length for c in field.metadata if isinstance(c, MaxLen)),
        _DEFAULT_FAMILY_LIMIT,
    )


def _params_numericos(params: object) -> dict[str, float]:
    """Las entradas de ``params`` que son un número (o «0,25» escrito como texto)."""
    if not isinstance(params, dict):
        return {}
    numericos: dict[str, float] = {}
    for clave, valor in params.items():
        if isinstance(valor, bool):
            continue
        if isinstance(valor, int | float):
            numericos[str(clave)] = float(valor)
        elif isinstance(valor, str):
            try:
                numericos[str(clave)] = float(valor.strip().replace(",", "."))
            except ValueError:
                continue
    return numericos


def _normalizar_item(item: object) -> object:
    """Arregla las desviaciones de forma que no cambian el significado.

    - ``params`` de la fórmula con prosa entre los números: se quedan los
      números (ver :func:`_params_numericos`).
    - ``evidence`` como objeto suelto en vez de lista (el prompt lo prohíbe,
      pero pasa): se envuelve.
    - Una ``quote`` más larga que el tope del esquema: se recorta. Un prefijo
      de una cita literal sigue siendo literal, así que la verificación contra
      la página (``_validate_fact_evidence``) sigue valiendo igual.

    Lo demás —un ``confidence`` ausente, un enum inventado— no se rellena: sería
    inventar un dato que el modelo no dio, y el hecho se descarta como antes.
    """
    if not isinstance(item, dict):
        return item
    params = item.get("params")
    if params is not None:
        item = {**item, "params": _params_numericos(params)}
    evidencia = item.get("evidence")
    if isinstance(evidencia, dict):
        evidencia = [evidencia]
    if isinstance(evidencia, list):
        normalizada: list[object] = []
        for ref in evidencia:
            if isinstance(ref, dict) and isinstance(ref.get("quote"), str):
                ref = {**ref, "quote": ref["quote"].strip()[:_MAX_QUOTE_CHARS]}
            normalizada.append(ref)
        item = {**item, "evidence": normalizada}
    return item


def _parse_facts(payload: Mapping[str, object]) -> tuple[TenderFactSheet, int]:
    """Valida la respuesta del LLM hecho a hecho, no todo o nada.

    El descarte NO es silencioso: cuenta como ``rejected`` y sale en el log. La
    pantalla dice en su familia que el dato no se localizó con certeza. El tope por
    familia se respeta aquí porque el modelo lo valida de vuelta al releer la fila persistida, y un exceso rompería la lectura, no la escritura.
    """
    facts = TenderFactSheet()
    dropped = 0
    motivos: Counter[str] = Counter()
    if desconocidas := payload.keys() - TenderFactSheet.model_fields.keys():
        log.warning("fact_sheet_unknown_keys", keys=sorted(desconocidas))
    for name, field in TenderFactSheet.model_fields.items():
        items = payload.get(name)
        if items is None:
            continue
        if not isinstance(items, list):
            dropped += 1
            continue
        (item_model,) = get_args(field.annotation)
        limit = _family_limit(field)
        kept: list[object] = []
        for index, item in enumerate(items):
            if len(kept) >= limit:
                dropped += len(items) - index
                break
            try:
                kept.append(item_model.model_validate(_normalizar_item(item)))
            except ValidationError as exc:
                dropped += 1
                for error in exc.errors()[:3]:
                    campo = ".".join(str(p) for p in error["loc"]) or "-"
                    motivos[f"{name}.{campo}:{error['type']}"] += 1
        setattr(facts, name, kept)
    if motivos:
        log.info("fact_sheet_items_invalid", motivos=dict(motivos.most_common(10)))
    return facts, dropped


def _validate_fact_evidence(
    facts: TenderFactSheet,
    pages: list[_Pagina],
    *,
    indice: _IndicePaginas | None = None,
    dudosos: TenderFactSheet | None = None,
) -> tuple[TenderFactSheet, int]:
    """Descarta hechos sin una cita que exista literalmente en la página.

    Con ``dudosos``, los descartados se dejan ahí para el segundo lector.
    """
    idx = indice if indice is not None else _indexar_paginas(pages)
    rechazados: Counter[str] = Counter()
    ejemplos: list[str] = []
    for field_name in TenderFactSheet.model_fields:
        kept: list[object] = []
        for fact in getattr(facts, field_name):
            valid = [
                checked
                for item in fact.evidence
                if (checked := _validated_evidence(item, idx.paginas, indice=idx)) is not None
            ]
            if not valid:
                rechazados[field_name] += 1
                ejemplos.extend(
                    f"{field_name} doc:{item.documento_id} p.{item.page_number}: {item.quote[:160]}"
                    for item in fact.evidence[: 5 - len(ejemplos)]
                )
                if dudosos is not None:
                    getattr(dudosos, field_name).append(fact)
                continue
            fact.evidence = valid
            kept.append(fact)
        setattr(facts, field_name, kept)
    if rechazados:
        log.info("fact_sheet_items_unverifiable", familias=dict(rechazados), ejemplos=ejemplos)
    return facts, sum(rechazados.values())


def _counts(facts: TenderFactSheet) -> tuple[int, int]:
    items = [item for name in TenderFactSheet.model_fields for item in getattr(facts, name)]
    return len(items), sum(len(item.evidence) for item in items)


def _nombre_documento(nombre: str) -> str:
    return " ".join(nombre.casefold().split())


def _fusionar_documentos(
    dedicados: list[RequiredDocumentFact], generales: list[RequiredDocumentFact]
) -> list[RequiredDocumentFact]:
    """Primero los de la pasada dedicada; de la general, los que no repiten nombre."""
    limite = _family_limit(TenderFactSheet.model_fields["required_documents"])
    vistos: set[str] = set()
    fusion: list[RequiredDocumentFact] = []
    for documento in [*dedicados, *generales]:
        clave = _nombre_documento(documento.name)
        if clave in vistos:
            continue
        vistos.add(clave)
        fusion.append(documento)
    return fusion[:limite]


# ── Ficha verificada como contexto del resumen IA ──────────────────────────────

_SUMMARY_FAMILY_LABELS: dict[str, str] = {
    "lots": "Lotes",
    "award_criteria": "Criterios de adjudicación",
    "technical_solvency": "Solvencia técnica",
    "economic_solvency": "Solvencia económica",
    "guarantees": "Garantías",
    "penalties": "Penalizaciones",
    "service_levels": "Niveles de servicio (ANS)",
    "subcontracting": "Subcontratación",
    "team_requirements": "Equipo requerido",
    "certifications": "Certificaciones",
    "extensions": "Prórrogas",
    "critical_deadlines": "Fechas críticas",
    "technologies": "Tecnologías",
    "subrogation": "Subrogación de personal (art. 130 LCSP)",
}
_SUMMARY_MAX_ITEMS_PER_FAMILY = 8


# ``Any``: recibe cualquiera de las familias de ``TenderFactSheet``
# (LotFact, WeightedCriterion, MonetaryFact…), que solo comparten FactItem;
# los campos extra se consultan con getattr.
def _summary_item_line(item: Any) -> str:
    """Línea compacta de un hecho: nombre + atributos tipados + descripción."""
    name = getattr(item, "name", None) or getattr(item, "role", None)
    detalles: list[str] = []
    if getattr(item, "weight_pct", None) is not None:
        detalles.append(f"peso {item.weight_pct}%")
    if getattr(item, "minimum_threshold_points", None) is not None:
        detalles.append(f"corte mín. {item.minimum_threshold_points} pts")
    elif getattr(item, "minimum_threshold_pct", None) is not None:
        detalles.append(f"corte mín. {item.minimum_threshold_pct}%")
    if getattr(item, "amount_eur", None) is not None:
        detalles.append(f"{item.amount_eur} EUR")
    if getattr(item, "num_personas", None) is not None:
        detalles.append(f"{item.num_personas} personas")
    if getattr(item, "coste_anual_eur", None) is not None:
        detalles.append(f"coste anual {item.coste_anual_eur} EUR")
    if getattr(item, "target", None):
        detalles.append(f"objetivo {item.target}")
    if getattr(item, "minimum_years", None) is not None:
        detalles.append(f"{item.minimum_years} años mín.")
    if getattr(item, "date_value", None) is not None:
        detalles.append(str(item.date_value))
    cabecera = str(name) if name else ""
    if detalles:
        cabecera = f"{cabecera} ({', '.join(detalles)})" if cabecera else ", ".join(detalles)
    descripcion = str(getattr(item, "description", "") or "")[:200]
    cuerpo = f"{cabecera}: {descripcion}" if cabecera else descripcion
    return f"- {cuerpo}"


def facts_summary_text(facts: TenderFactSheet, *, max_chars: int = 2500) -> str:
    """Texto compacto de la ficha para inyectar como chunk del resumen IA.

    Son los pocos datos "confiables" del sistema (cada hecho sobrevivió a la
    validación de citas contra el texto persistido), así que el resumen los
    recibe como fragmento etiquetado — el system prompt de modo ``resumen``
    les da prioridad en '## Requisitos clave del pliego'.
    """
    lines: list[str] = []
    for family, label in _SUMMARY_FAMILY_LABELS.items():
        items = getattr(facts, family)
        if not items:
            continue
        lines.append(f"{label}:")
        lines.extend(_summary_item_line(item) for item in items[:_SUMMARY_MAX_ITEMS_PER_FAMILY])
    text = "\n".join(lines)
    return text[:max_chars]
