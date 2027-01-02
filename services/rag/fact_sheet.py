"""Extracción tipada y verificable de la ficha del pliego."""

from __future__ import annotations

import threading
import time
from collections.abc import Callable, Iterator, Mapping, Sequence
from concurrent.futures import ThreadPoolExecutor
from contextvars import copy_context
from dataclasses import dataclass
from functools import partial
from typing import Protocol

from pydantic import ValidationError

from db import registros_mantenimiento as registros
from db.repositories.documentos import TIPOS_PLIEGO, DocumentosRepository, PaginaConCita
from db.repositories.tender_fact_sheets import TenderFactSheetsRepository
from llm.budget import LLMBudgetExceeded
from llm.client import DEFAULT_MODEL, stream_llm_response
from llm.disponibilidad import anotar_respuesta
from llm.json_utils import extract_json_object, extract_json_object_admitiendo_corte
from observability.logging import get_logger
from services.rag._fact_sheet_parsing import (
    _CRITERIA_TERMS,
    _DOC_TERMS,
    _MAX_CONTEXT_CHARS,
    _TOPIC_TERMS,
    _counts,
    _family_limit,
    _fusionar_documentos,
    _indexar_paginas,
    _IndicePaginas,
    _parse_facts,
    _select_criteria_pages,
    _select_document_pages,
    _select_pages,
    _validate_fact_evidence,
)
from services.rag._fact_sheet_parsing import (
    _validated_evidence as _validated_evidence,
)
from services.rag.contraste_oficial import TOLERANCIA_PESO
from services.rag.ficha_vigente import contradicciones, ficha_vigente
from services.rag.segundo_lector import (
    coinciden,
    confirmados,
    familias_con_hechos,
    lo_que_falta,
    paginas_a_releer,
)
from services.rag.valor_en_cita import escrito
from shared.tender_facts import (
    RequiredDocumentFact,
    TenderFactSheet,
    TenderFactSheetRecord,
    WeightedCriterion,
)

log = get_logger(__name__)


# v4: mismo esquema de datos que v3, pero la pregunta vuelve a caber en el
# límite del cliente LLM (v3 nunca llegó a producir una ficha) y los hechos se
# validan uno a uno. Se bumpea para poder distinguir en la BD una fila escrita
# por el extractor arreglado de las que dejó el roto.
#
# v5: la pregunta pide además las cuatro familias de F2.2/F2.3/F2.4
# (`price_formula`, `required_documents`, `rate_cards`, `budget_breakdown`).
# El bump es obligatorio: sin él las fichas escritas por v4 —que no las
# contienen— se darían por completas, y el simulador de precio, el kit y el
# margen implícito seguirían vacíos para siempre sobre pliegos ya extraídos.
#
# Sin bump el 2026-09-24, a propósito: la pregunta repite `description` en las
# llaves de cada familia. Los Nemotron de NVIDIA, que sustituyeron a DeepSeek
# ese día, tomaban esas llaves como el esquema completo y omitían el campo: 14
# de 17 hechos de un pliego de prueba caían por «description: Field required».
# El esquema no cambia y las fichas v5 ya guardadas son válidas, así que un
# bump solo las reencolaría para extraer lo mismo otra vez.
#
# v6 (2026-09-28): la ficha v5 con Nemotron salía vacía casi siempre —de 886
# filas, 17 `extracted` y 70 `needs_review` con 0 hechos; el resto `failed`—.
# Cuatro causas, medidas sobre pliegos reales de producción:
# 1. Contexto: 15k chars son ~5 páginas de un PCAP de 118; los criterios y la
#    fórmula de precio casi nunca entraban. Ahora 56k chars y hasta 40 páginas,
#    sin reservar la portada de cada anexo (el DEUC se comía el presupuesto).
# 2. `confidence`: Nemotron lo omite si no va en las llaves de la familia, y
#    sin él el hecho se descartaba entero. Mismo arreglo que `description`.
# 3. Salida: `max_tokens=3500` cortaba el JSON a media ficha en los pliegos con
#    contenido (el caso que importa). Ahora 8000 y descripciones acotadas.
# 4. Una cita más larga que el tope del esquema tiraba el hecho; ahora se
#    recorta (sigue siendo literal: un prefijo de la cita está en la página).
# El bump es obligatorio: las `needs_review` vacías de v5 no se reencolan solas.
#
# v7 (2026-10-29): segunda llamada al modelo solo para `required_documents`
# (`_extraer_documentos`), con sus propias páginas. El presupuesto de 56k es de
# suma cero y ninguna página de documentación puntuaba: en el PCAP de la
# oportunidad 17 (93 páginas, 290k chars) entraban 15 y se quedaban fuera las
# dos que listan el Sobre nº 1 —el kit salía sin DEUC ni compromiso de UTE—.
# Reservarles sitio desplazaba páginas de otras familias sin eval para medirlo;
# una pasada aparte no toca lo que ya se extraía. El bump reencola primero las
# fichas con oportunidad abierta (`list_pending_licitaciones`), con el mismo
# tope por noche.
#
# v8 (2026-10-30): `price_formula` acotada a la fórmula del precio. En el PCAP
# de la oportunidad 18 el modelo guardó ahí la de experiencia de perfiles
# («P = Σ min(años; umbral) · 100 / Σ umbrales», tipo `otra`, 100 puntos) y la
# del precio —proporcionalidad inversa, 40 puntos— solo quedó en prosa en
# `award_criteria`: el simulador respondía «fórmula no calculable». El bump
# reencola las fichas ya extraídas con esa mezcla.
#
# v9 (2026-10-31): `inversa_precio` en el catálogo de fórmulas. Reextraída con
# v8, la ficha de la oportunidad 18 salió con `price_formula` vacía: el pliego
# dice «proporcionalidad inversa simple» (precio más bajo / precio ofertado) y
# la pregunta solo ofrecía `proporcional_inversa` definida como
# `max * baja / baja_mayor`, otra fórmula. La pregunta separa ahora las dos.
#
# v10 (2026-11-14): `umbral_temeridad_sobre`. La temeridad del art. 85 RGLCAP
# es relativa a la media de las ofertas, y el umbral se guardaba como baja fija:
# en la oportunidad 18 quedó 0,25, el tope absoluto de la cláusula, y el
# simulador marcaba «Temeraria» desde el 25 % cuando puede serlo antes. El bump
# reencola las fichas guardadas sin saber sobre qué se mide su umbral.
EXTRACTION_VERSION = "tender-facts-v10"
#: Un anexo sin ninguno no puede dar criterios a una ficha ya hecha: no la rehace.
TERMINOS_DE_CRITERIOS = _CRITERIA_TERMS
_MAX_OUTPUT_TOKENS = 8000
# Tope total de cada llamada al modelo, no por lectura. La ficha hace dos tandas (la
# general; la de criterios y la de documentos, a la vez), y una más si algo quedó en
# duda, y todas tienen que acabar antes de que la barrida de locks reclame el job
# (``JOBS_LOCK_TTL_SEGUNDOS``, 900 s): si no, otro worker la repite mientras la
# primera sigue viva. El 2026-10-31 un stream lento ocupó el hilo de la cola 15
# minutos; el reintento sano tardó ~4,5 min en total.
_TOPE_LLAMADA_SEGUNDOS = 360.0
#: Todas juntas: la del segundo lector tiene lo que dejen las demás.
_TOPE_FICHA_SEGUNDOS = 840.0

# El texto viaja como ``question`` a ``stream_llm_response`` en modo interno
# (``extraction``), acotado por ``MAX_INTERNAL_QUESTION_LEN`` — el tope de
# plantilla, no el de usuario. La historia importa: cuando compartía el límite
# de 2000 chars de /ask, v3 (lotes/ANS/certificaciones) lo dejó en 2070 y la
# ficha falló SIEMPRE —botón «Extraer ficha» y cron nocturno por igual— con
# «La pregunta excede el máximo…», que la UI enseñaba tal cual. El tope interno
# da holgura real y `test_extraction_question_fits_llm_limit` sigue fijándolo.
#
# Los valores cerrados (`criterion_type`, `scope`), el formato de fecha y el
# techo de la cita se enuncian aquí porque el modelo los valida en
# ``shared/tender_facts.py``: un "calidad" en vez de "quality" o un
# "15/10/2026" en vez de ISO ya no tira la ficha entera (ver ``_parse_facts``),
# pero sí pierde ese hecho.
_EXTRACTION_QUESTION = """
Devuelve un objeto JSON con estas claves exactas. Cada valor es una lista de
objetos con los campos indicados; description, confidence y evidence son
OBLIGATORIOS en todos. description es una frase corta (máx. 200 caracteres) de
lo que dice el pliego; confidence es un número de 0 a 1:
lots: {description, confidence, evidence, lot_number, name, amount_eur},
award_criteria: {description, confidence, evidence, name, weight_pct, criterion_type,
minimum_threshold_pct, minimum_threshold_points},
technical_solvency: {description, confidence, evidence},
economic_solvency: {description, confidence, evidence, amount_eur},
guarantees: {description, confidence, evidence, amount_eur},
penalties: {description, confidence, evidence, amount_eur},
service_levels: {description, confidence, evidence, name, target},
subcontracting: {description, confidence, evidence},
team_requirements: {description, confidence, evidence, role, minimum_years, quantity},
certifications: {description, confidence, evidence, name, scope},
extensions: {description, confidence, evidence},
critical_deadlines: {description, confidence, evidence, name, date_value},
technologies: {description, confidence, evidence, name},
price_formula: {description, confidence, evidence, formula_type, lot_number, max_points,
umbral_temeridad, umbral_temeridad_sobre, params},
required_documents: {description, confidence, evidence, name, scope, subsanable},
rate_cards: {description, confidence, evidence, role, max_rate_eur_hour, estimated_hours},
budget_breakdown: {description, confidence, evidence, concept, category, amount_eur, pct},
subrogation: {description, confidence, evidence, obligatoria, num_personas,
coste_anual_eur, convenio}.
lots: un elemento por lote publicado, con lot_number tal como aparece ("1",
"Lote III") y su presupuesto sin IVA si es inequívoco; vacío si no hay lotes.
criterion_type: solo "price", "quality", "automatic", "judgement" u "other".
minimum_threshold_pct / minimum_threshold_points: umbral eliminatorio del art. 146.3
LCSP (p.ej. 50% o 25 puntos mínimos en juicio de valor para pasar al sobre económico);
null si no hay corte.
subrogation: obligación de subrogar personal (art. 130 LCSP): obligatoria true/false
si el pliego lo dice expresamente, num_personas, coste_anual_eur y convenio aplicable
cuando consten; vacío si el pliego no habla de subrogación.
lot_number en price_formula: el lote al que aplica la fórmula si el pliego da una
fórmula por lote ("1", "Lote 2"); null si es común a todo el expediente.
certifications: scope "company" si la acredita la empresa (ISO 27001, ENS),
"team" si la exige a personas del equipo, "other" si no está claro.
service_levels: el indicador en name y el compromiso en target ("Disponibilidad
del servicio" / "99,9% mensual"); sus penalizaciones van en penalties.
technologies: solo plataformas que el contrato implanta, mantiene, migra o
licencia ("migración a SAP S/4HANA"), nunca menciones incidentales.
date_value: fecha ISO AAAA-MM-DD, o null si el pliego no fija una exacta.
price_formula: solo la fórmula que puntúa la oferta económica (precio o baja),
aunque el pliego la describa en palabras; las de otros criterios (experiencia,
mejoras, plazos) nunca van aquí. Si el pliego no da la del precio, lista vacía.
max_points: los del criterio precio.
formula_type: solo "inversa_precio" (proporcionalidad inversa: puntos = max *
precio_más_bajo / precio_ofertado), "proporcional_inversa" (proporcional a la
baja: puntos = max * baja_propia / baja_mayor; pese al nombre, no es la
inversa), "lineal_por_tramos", "con_umbral_temeridad" u "otra"; usa "otra"
cuando la fórmula no encaje, nunca la más parecida. params es un objeto
{nombre: número} (los tramos, el umbral), {} si no hay, jamás prosa ni lista;
umbral_temeridad en tanto por uno
(0,25 para un 25%) y umbral_temeridad_sobre "presupuesto" si es una baja sobre
el presupuesto base, o "media_ofertas" si son puntos por encima de la baja media
de las ofertas (art. 85 RGLCAP: "10 unidades porcentuales" → 0,10); null si el
pliego no lo dice. Una entrada por lote si el pliego publica varias.
required_documents: scope "sobre_a" (documentación administrativa), "sobre_b"
(criterios sujetos a juicio de valor), "sobre_c" (criterios automáticos) u
"otro"; subsanable solo si el pliego lo dice, si no null.
rate_cards: una entrada por perfil con tarifa máxima publicada; deja
estimated_hours a null si el pliego no da horas.
budget_breakdown: una entrada por línea del desglose del presupuesto base, con
category "salariales", "directos", "indirectos", "beneficio" u "otro".
evidence es una lista de citas [{documento_id, page_number, quote}], nunca un
objeto suelto: documento_id y page_number son los números N y M de la cabecera
[doc:N p.M] del fragmento, y quote se copia literalmente de él, en menos de 300
caracteres: la frase clave, no el párrafo entero. Usa null cuando un valor tipado no aparezca y listas vacías cuando
no haya evidencia.
""".strip()


@dataclass(frozen=True)
class Pregunta:
    """Lo que se le pide al modelo y la versión que llevan las fichas que salen de ahí."""

    version: str
    texto: str


#: La pregunta no se edita: se escribe aquí la nueva, con la versión siguiente.
#: ``scheduler/jobs/modelos_ia.py`` la examina con los casos de los modelos y solo
#: entra si acierta al menos lo mismo; entonces pasa a ser la vigente y las fichas se
#: rehacen. ``tests/test_unit_ficha_segundo_lector.py`` fija la vigente (ADR-046).
PREGUNTA_CANDIDATA: Pregunta | None = None


def pregunta_vigente() -> Pregunta:
    """La candidata si aprobó su examen; si no, la de siempre."""
    vigente = Pregunta(EXTRACTION_VERSION, _EXTRACTION_QUESTION)
    if PREGUNTA_CANDIDATA is None:
        return vigente
    try:
        examen = registros.leer(registros.PREGUNTA_FICHAS, PREGUNTA_CANDIDATA.version)
    except Exception as exc:
        log.warning("fact_sheet_examen_sin_leer", error=str(exc)[:200])
        return vigente
    return PREGUNTA_CANDIDATA if examen is not None and examen.ok else vigente


#: Consultas por familia de la ficha para puntuar páginas con pgvector. Son la
#: versión semántica de ``_TOPIC_TERMS`` + ``_TECH_TERMS``
#: (:mod:`services.rag._fact_sheet_parsing`): cada página puntúa con la mejor
#: cercanía de sus chunks a cualquiera de ellas.
_CONSULTAS_FAMILIA = (
    "criterios de adjudicación y su ponderación, fórmula de valoración del precio",
    "solvencia económica y financiera, solvencia técnica exigida al licitador",
    "presupuesto base de licitación, valor estimado del contrato e IVA",
    "plazo de ejecución, duración del contrato y prórrogas",
    "garantía provisional y garantía definitiva",
    "perfiles profesionales, equipo de trabajo, horas y tarifas",
    "tecnologías y software del contrato: SAP, Oracle, Salesforce, Microsoft, ERP, CRM",
    "lotes del contrato y su objeto",
)


def _puntuacion_pgvector(licitacion_id: str) -> dict[tuple[int, int], float] | None:
    """Mejor cercanía coseno por página ``(documento_id, page_number)``, o ``None``.

    ``None`` (motor de embeddings ausente, consulta fallida o sin chunks
    embebidos con página) deja la selección por términos. Una consulta por
    familia: el nightly hace ~25 fichas, así que son ~200 lecturas cortas.
    """
    from config.settings import settings
    from services.embeddings import embeddings_available, encode_texts

    if not embeddings_available():
        return None
    repo = DocumentosRepository()
    puntos: dict[tuple[int, int], float] = {}
    try:
        vectores = encode_texts(list(_CONSULTAS_FAMILIA))
        for vector in vectores:
            for fila in repo.search_chunks_by_embedding(
                licitacion_id,
                [float(x) for x in vector],
                limit=24,
                embedding_version=settings.EMBEDDING_VERSION,
            ):
                if (pagina := fila.get("page_number")) is None:
                    continue
                clave = (int(fila["documento_id"]), int(pagina))
                puntos[clave] = max(puntos.get(clave, 0.0), float(fila.get("score") or 0.0))
    except Exception:
        log.warning("fact_sheet_pgvector_failed", licitacion_id=licitacion_id, exc_info=True)
        return None
    return puntos or None


def _seleccion_general(licitacion_id: str, pages: list[PaginaConCita]) -> list[PaginaConCita]:
    """Páginas de la pasada general: por pgvector si está encendido y hay con qué."""
    from config.settings import settings

    puntuacion = (
        _puntuacion_pgvector(licitacion_id) if settings.PLIEGO_FACTS_PAGINAS_PGVECTOR else None
    )
    log.info(
        "fact_sheet_seleccion",
        licitacion_id=licitacion_id,
        via="pgvector" if puntuacion is not None else "terminos",
    )
    return _select_pages(pages, puntuacion=puntuacion)


# ── Pasadas dedicadas: documentos a presentar (v7) y criterios de adjudicación ──

_DEDICADA_MAX_OUTPUT_TOKENS = 4000

_DOCUMENTS_QUESTION = """
Devuelve un objeto JSON con una sola clave, required_documents: la lista de los
documentos que el licitador tiene que presentar con su oferta, un objeto por
documento con {description, confidence, evidence, name, scope, subsanable}.
description, confidence y evidence son OBLIGATORIOS. description es una frase
corta (máx. 200 caracteres); confidence es un número de 0 a 1.
name: el documento como lo llama el pliego («DEUC», «Compromiso de constitución
de UTE», «Garantía provisional»), uno por elemento y no uno por sobre.
scope: "sobre_a" (documentación administrativa o general), "sobre_b" (criterios
sujetos a juicio de valor), "sobre_c" (criterios automáticos y oferta
económica) u "otro" si el pliego no dice en qué sobre va. Si el pliego numera
los sobres o archivos («Sobre nº 1», «archivo electrónico 2»), clasifica por lo
que dice que contiene cada uno, no por el número.
Incluye los documentos que solo se piden en un caso («en caso de UTE…»,
«si recurre a medios de otras empresas…») y di el caso en description.
subsanable solo si el pliego lo dice; si no, null.
evidence es una lista de citas [{documento_id, page_number, quote}]:
documento_id y page_number son los números N y M de la cabecera [doc:N p.M] del
fragmento, y quote se copia literalmente de él, en menos de 300 caracteres.
Lista vacía si el pliego no enumera documentos a presentar.
""".strip()


#: La general pide 18 familias y resumía los criterios en uno solo sin peso.
_CRITERIA_QUESTION = """
Devuelve un objeto JSON con una sola clave, award_criteria: los criterios con los
que se puntúan las ofertas, un objeto por criterio con exactamente estos campos:
{description, confidence, evidence, name, weight_pct, criterion_type,
minimum_threshold_pct, minimum_threshold_points}. description, confidence y
evidence son OBLIGATORIOS. description es una frase corta (máx. 200 caracteres);
confidence es un número de 0 a 1.
Un elemento por cada criterio que puntúa, el precio incluido y también los que
valen pocos puntos. Nunca un solo elemento que los resuma.
Si un bloque («criterios automáticos», «juicio de valor») se reparte en criterios
con su propia puntuación, pon cada uno de ellos y no el bloque: juntos suman lo
que reparte el pliego, casi siempre 100, sin contar nada dos veces. Los grados de
una misma valoración («excelente: 10 puntos; bueno: 5») y los tramos no son
criterios.
name: el criterio como lo llama el pliego.
weight_pct: los puntos máximos del criterio, o su porcentaje, copiados del pliego
sin calcularlos; null solo si el pliego no los dice.
criterion_type: solo "price", "quality", "automatic", "judgement" u "other".
minimum_threshold_pct / minimum_threshold_points: umbral eliminatorio del criterio
(art. 146.3 LCSP); null si no hay corte.
evidence es una lista de citas [{documento_id, page_number, quote}]: documento_id y
page_number son los números N y M de la cabecera [doc:N p.M] del fragmento, y quote
se copia literalmente de él: una sola línea o fila seguida, la que da los puntos
del criterio, sin unir trozos de sitios distintos ni añadir signos.
Lista vacía si el pliego no dice cómo se puntúa.
""".strip()


def _pdf_extraction_available() -> bool:
    """pypdfium2 puede faltar en un entorno a medio instalar. Se comprueba ANTES
    de intentar el fetch: sin él,
    ``fetch_and_extract`` marcaría el documento como ``error`` y esa fila
    dejaría de ser elegible para el cron nocturno (que solo toma ``pending``).
    """
    import importlib.util

    return importlib.util.find_spec("pypdfium2") is not None


_ONDEMAND_MAX_DOCUMENTS = 8
_DOC_TIPO_PRIORITY = {"legal": 0, "technical": 1}


class DocumentFetcher(Protocol):
    """Colaborador que descarga y extrae el texto de un documento pendiente."""

    def __call__(self, documento: Mapping[str, object]) -> str: ...


_document_fetcher: DocumentFetcher | None = None


def register_document_fetcher(fetcher: DocumentFetcher | None) -> DocumentFetcher | None:
    """Registra el colaborador de descarga para :func:`ensure_documents_ready`.

    Invierte la dependencia ``services/rag/fact_sheet.py -> scraper.document_fetcher``:
    los puntos de entrada (``scheduler/worker.py``, ``api/app.py`` vía
    ``scheduler``, ``tests/conftest.py``) inyectan la implementación al arrancar.
    Devuelve el colaborador anterior.
    """
    global _document_fetcher
    anterior = _document_fetcher
    _document_fetcher = fetcher
    return anterior


def _seleccionar_candidatos_descarga(
    rows: Sequence[Mapping[str, object]],
    *,
    tipos: frozenset[str],
    orden: Callable[[Mapping[str, object]], int] | None,
) -> list[Mapping[str, object]]:
    """Filtra por tipo y publicación, decide reintentos de error y ordena por prioridad."""
    # Solo los tipos pedidos: por defecto las actas quedan fuera (spec §3.3).
    relevantes = [row for row in rows if row.get("tipo") in tipos]
    descargables = [row for row in relevantes if not row.get("sin_publicar")]
    pending = [row for row in descargables if row.get("status") == "pending"]
    any_extracted = any(row.get("status") == "extracted" for row in relevantes)
    candidates = (
        pending
        if (pending or any_extracted)
        else [row for row in descargables if row.get("status") == "error"]
    )
    candidates.sort(
        key=lambda row: (
            _DOC_TIPO_PRIORITY.get(str(row.get("tipo")), 2),
            orden(row) if orden else 0,
        )
    )
    return candidates


def ensure_documents_ready(
    licitacion_id: str,
    *,
    tipos: frozenset[str] = TIPOS_PLIEGO,
    max_documentos: int = _ONDEMAND_MAX_DOCUMENTS,
    orden: Callable[[Mapping[str, object]], int] | None = None,
) -> dict[str, int]:
    """Descarga+extrae bajo demanda los adjuntos pendientes de una licitación.

    El cron nocturno drena el backlog global por lotes y una licitación
    concreta puede tardar semanas en tocar turno; quien la tiene abierta no
    puede esperar. Descargar en el momento también maximiza la probabilidad
    de que el enlace PLACSP siga vivo (sus tokens rotan y caducan).

    Los documentos en ``error`` solo se reintentan si ninguno llegó a
    ``extracted``: sin eso la ficha sería imposible, y con eso reintentarlos
    en cada clic no resucita enlaces con token caducado. Fail-open por
    documento, mismo criterio que el job nocturno.

    Lo que PLACSP ha anunciado sin publicarlo todavía (``sin_publicar``) no se
    intenta, esté ``pending`` o en ``error``: el servlet contesta 500 hasta que
    sale el pliego, y cada intento son cuatro reintentos con espera —76 s para
    un expediente de cuatro documentos, medido el 2026-10-04— para acabar
    dejando la fila en ``error``.

    ``tipos`` acota qué documentos entran, y no solo cuáles se descargan:
    ``any_extracted`` también se calcula sobre ellos, de modo que un acta ya
    leída no cuenta como pliego extraído (ni al revés). Por defecto son los
    pliegos; la lectura de las actas pide ``tipos={"acta"}`` (puntuaciones del
    acta, spec §3.3). ``max_documentos`` es el tope de intentos por llamada, y
    ``orden`` decide quién entra dentro de él: clave de ordenación (menor, antes)
    que desempata dentro de cada tipo, tras la prioridad del tipo; sin ella manda
    el orden de ``list_by_licitacion``.
    """
    if not _pdf_extraction_available():
        log.warning("fact_sheet_ondemand_fetch_skipped_no_pliegos_extra")
        return {"attempted": 0, "extracted": 0, "error": 0, "skipped_no_extra": 1}

    repo = DocumentosRepository()
    candidates = _seleccionar_candidatos_descarga(
        repo.list_by_licitacion(licitacion_id),
        tipos=tipos,
        orden=orden,
    )

    # ``skipped`` lo devuelve el fetcher cuando el breaker está abierto: no se
    # llegó a intentar la descarga y la fila sigue ``pending``.
    # ``skipped_no_extra``, cuando el formato se sabe leer pero no en este
    # proceso: también sigue ``pending``. Hoy ningún formato lo produce (DOCX y
    # OpenDocument se leen con la biblioteca estándar); sin pypdfium2 se sale antes.
    # ``unsupported`` (S8.2) es un formato que no sabemos leer. Se declaran para
    # que el diagnóstico pueda distinguirlos de un fallo real.
    counts = {
        "attempted": 0,
        "extracted": 0,
        "error": 0,
        "skipped": 0,
        "skipped_no_extra": 0,
        "unsupported": 0,
        # ``sin_texto``: PDF escaneado sin capa de texto que el OCR no leyó.
        "sin_texto": 0,
    }
    objetivos = candidates[:max_documentos]
    if not objetivos:
        return counts

    if _document_fetcher is None:
        raise RuntimeError(
            "No hay colaborador de descarga registrado para ensure_documents_ready; "
            "llama a register_document_fetcher() al arrancar."
        )

    for row in objetivos:
        counts["attempted"] += 1
        try:
            outcome = _document_fetcher(row)
        except Exception as exc:
            log.warning(
                "fact_sheet_ondemand_fetch_failed",
                documento_id=row.get("id"),
                error=str(exc),
            )
            outcome = "error"
        counts[outcome] = counts.get(outcome, 0) + 1
    return counts


def _missing_pages_detail(licitacion_id: str, fetched: dict[str, int]) -> str:
    """Mensaje 422 accionable según por qué no hay texto que extraer."""
    # Solo pliegos: un acta no es «un pliego que existe» (spec §3.3).
    rows = [
        row
        for row in DocumentosRepository().list_by_licitacion(licitacion_id)
        if row.get("tipo") in TIPOS_PLIEGO
    ]
    if not rows:
        return (
            "La licitación no referencia ningún pliego descargable; "
            "la ficha necesita al menos un documento adjunto en PLACSP."
        )
    if any(row.get("sin_publicar") for row in rows):
        # Va antes que el resto porque es la causa y no un síntoma: hablar de
        # descargas fallidas o de enlaces caducados mandaría a esperar a «la
        # ingesta diaria», que no arregla nada mientras PLACSP no publique.
        return (
            "PLACSP ha anunciado los pliegos de este expediente, pero todavía no "
            "ha publicado el pliego: hasta que lo haga, sus enlaces dan error. "
            "La ficha se podrá extraer cuando lo publique."
        )
    if fetched.get("skipped_no_extra"):
        # Sin pypdfium2 no se intenta nada y la fila sigue `pending` para el job
        # nocturno, que sí lo tiene. DOCX y OpenDocument ya no pasan por aquí:
        # se leen con la biblioteca estándar en cualquier proceso.
        return (
            "Los pliegos siguen en cola de procesado (este servidor no tiene "
            "instalado el extractor de su formato); el job nocturno los procesará."
        )
    if any(row.get("rechazado") for row in rows):
        # Ni enlace caducado ni formato sin soporte: la plataforma contestó, y fue
        # su cortafuegos rechazando la petición (el de PLACSP, o el reto del de
        # TED con el anuncio). Va antes que el circuito abierto porque son esos
        # rechazos los que lo abren: «no está respondiendo» mandaría a
        # reintentar en minutos algo que no cambia en minutos.
        return (
            "La plataforma de origen ha rechazado la descarga de los documentos (su "
            "cortafuegos bloqueó la petición), así que todavía no hay texto del que "
            "extraer la ficha. Se vuelve a intentar cada vez que se abre la ficha; "
            "mientras tanto, los documentos se pueden consultar en su enlace."
        )
    if fetched.get("skipped") and not fetched.get("error"):
        # Breaker abierto: no se intentó ninguna descarga, así que hablar de
        # "descargas fallaron" mandaría a mirar los pliegos cuando el problema
        # es que PLACSP está rechazando y hay que reintentar más tarde.
        return (
            "PLACSP no está respondiendo ahora mismo, así que no se ha llegado "
            "a descargar ningún pliego. Los documentos siguen en cola: "
            "reintentá en unos minutos o esperá al job nocturno."
        )
    # S8.2: un formato que no sabemos leer no es una descarga fallida, y
    # mandar a alguien a esperar «a la ingesta diaria» por un .doc binario es
    # mandarlo a esperar para siempre. Se dice lo que pasa de verdad.
    no_soportados = [row for row in rows if row.get("status") == "unsupported"]
    if no_soportados and not any(row.get("status") == "error" for row in rows):
        formatos = sorted({str(row.get("content_type") or "desconocido") for row in no_soportados})
        return (
            f"Los pliegos de esta licitación están en un formato que todavía no "
            f"se sabe leer ({', '.join(formatos)}); no hay texto del que extraer "
            "la ficha."
        )
    # Escaneados sin OCR: el documento existe y se lee en el navegador, pero no
    # tiene capa de texto. Decir «descargas fallidas» mandaría a esperar a la
    # ingesta diaria, que no lo arregla; lo que falta es OCR.
    escaneados = [row for row in rows if row.get("status") == "sin_texto"]
    if escaneados and not any(row.get("status") == "error" for row in rows):
        return (
            f"{_plural_pliegos(len(escaneados), len(rows))} un PDF escaneado sin capa de "
            "texto, y este servidor no pudo aplicarle OCR; no hay texto del que "
            "extraer la ficha. Se puede consultar abriendo el documento original."
        )
    errores = sum(1 for row in rows if row.get("status") == "error")
    return (
        f"No se pudo extraer texto de los pliegos ({errores} de {len(rows)} "
        "descargas fallaron). Los enlaces de PLACSP caducan por tokens "
        "rotativos; suelen volver a estar disponibles tras la ingesta diaria."
    )


def _plural_pliegos(escaneados: int, total: int) -> str:
    """«El pliego es» / «Los 3 pliegos son» / «2 de los 3 pliegos son»."""
    if total == 1:
        return "El pliego de esta licitación es"
    if escaneados == total:
        return f"Los {total} pliegos de esta licitación son cada uno"
    return f"{escaneados} de los {total} pliegos de esta licitación son"


class SinPaginasError(ValueError):
    """No hay texto de pliegos del que extraer la ficha.

    ``ValueError`` porque así lo traducen ya sus llamadores (422 en la ruta
    síncrona, ``failed`` con detalle en la de background). Lleva el expediente
    que se miró, que en una republicación no es el que se pidió: es donde hay
    que dejar el ``failed`` para que la siguiente lectura lo encuentre.

    ``reintentable`` dice si repetirlo en minutos puede cambiar algo: solo con
    el breaker de PLACSP abierto, cuando no se llegó a intentar ninguna
    descarga. Un expediente sin pliegos, uno anunciado sin publicar o un
    formato que no se lee no se curan con el backoff de la cola, sino con la
    ingesta siguiente.
    """

    def __init__(self, mensaje: str, *, licitacion_id: str, reintentable: bool = False) -> None:
        super().__init__(mensaje)
        self.licitacion_id = licitacion_id
        self.reintentable = reintentable


class RespuestaVaciaError(ValueError):
    """El proveedor no devolvió nada tras sus reintentos: saturado o caído."""


class SinSegundoLectorError(ValueError):
    """El modelo que lee está degradado y no hay otro, de otra familia, que lo confirme."""


class RespuestaCortadaError(ValueError):
    """La respuesta salió cortada y el segundo lector, que la confirmaría, no la leyó."""


class LecturaPeorError(ValueError):
    """La lectura nueva trae menos que la ficha guardada y no se pueden juntar."""


def extract_fact_sheet_on_demand(
    licitacion_id: str,
    *,
    model: str = DEFAULT_MODEL,
    on_etapa: Callable[[str, str | None], None] | None = None,
    ultimo_intento: bool = True,
) -> TenderFactSheetRecord:
    """Ficha bajo demanda: trae los pliegos que falten y extrae después.

    Es el camino del botón «Extraer ficha» de la UI; el batch nocturno usa
    ``extract_fact_sheet`` directamente porque su selector ya garantiza
    páginas persistidas y su fase de fetch cubre las descargas.

    La falta de páginas se comprueba aquí (y no capturando el ``ValueError``
    de ``extract_fact_sheet``): ``pydantic.ValidationError`` hereda de
    ``ValueError``, y reescribir un fallo de validación del LLM como «no hay
    páginas» mandaría al usuario a mirar el documento equivocado.

    Pedida sobre una republicación confirmada, se extrae la de su canónica:
    es la que tiene los pliegos (:func:`services.dedupe.expediente_del_pliego`).
    """
    from services.dedupe import expediente_del_pliego

    licitacion_id = expediente_del_pliego(licitacion_id)
    if on_etapa is not None:
        on_etapa("descargando", "Descargando y leyendo pliegos…")
    fetched = ensure_documents_ready(licitacion_id)
    pages = DocumentosRepository().list_pages_by_licitacion(licitacion_id)
    if not any(str(page.get("texto") or "").strip() for page in pages):
        raise SinPaginasError(
            _missing_pages_detail(licitacion_id, fetched),
            licitacion_id=licitacion_id,
            reintentable=bool(fetched.get("skipped")) and not fetched.get("error"),
        )
    return extract_fact_sheet(
        licitacion_id, model=model, on_etapa=on_etapa, ultimo_intento=ultimo_intento
    )


_SIN_TEXTO = "No hay texto por página disponible para extraer la ficha"


@dataclass(frozen=True)
class ExtraccionHechos:
    """Lo que sale de un pliego antes de persistir nada."""

    facts: TenderFactSheet
    #: Elementos que no encajaron en el esquema (``_parse_facts``).
    invalidos: int
    #: Hechos dudosos que el segundo lector no confirmó (``services/rag/segundo_lector.py``).
    inverificables: int
    #: Las páginas que vio el modelo, en orden de documento y página.
    seleccionadas: list[PaginaConCita]
    #: Los dudosos que sí confirmó; ya están en ``facts``.
    confirmados: int = 0
    #: Quedó algo dudoso sin que nadie más lo leyera: la ficha se guarda para releer.
    a_releer: bool = False
    #: Familias en las que pudo quedar algo sin leer: con dudosos sin confirmar, y todas
    #: si la respuesta se cortó.
    incompletas: frozenset[str] = frozenset()


def _construir_docs_extraccion(
    licitacion_id: str,
    selected: list[PaginaConCita],
    titulo: str = "Ficha estructurada del pliego",
) -> list[dict[str, object]]:
    """Empaqueta las páginas seleccionadas en el formato que espera ``stream_llm_response``."""
    chunks = [
        {
            "documento_id": int(page["documento_id"]),
            "page_number": int(page["page_number"]),
            "tipo": page.get("tipo"),
            "filename": page.get("filename"),
            "texto": page.get("texto") or "",
        }
        for page in selected
    ]
    return [{"id_externo": licitacion_id, "titulo": titulo, "descripcion": "", "chunks": chunks}]


def _consumir_stream_con_tope(
    respuesta: Iterator[str],
    parada: threading.Event,
    *,
    model: str,
    tope: float,
) -> str:
    """Lee el stream hasta completarse o activarse ``parada``, cerrándolo siempre."""
    partes: list[str] = []
    cortada = False
    desde = time.monotonic()
    try:
        for parte in respuesta:
            if parada.is_set():
                cortada = True
                break
            partes.append(parte)
    finally:
        # Cerrar el generador llega al proveedor, que cierra la respuesta HTTP y
        # deja de generar (y de facturar) tokens que nadie va a leer.
        cerrar = getattr(respuesta, "close", None)
        if callable(cerrar):
            cerrar()
    raw = "".join(partes)
    # Sin tokens y con la parada activa, el cliente no arrancó más intentos: es
    # tiempo, no proveedor. Un stream completo cuya parada llegó después vale.
    if cortada or (parada.is_set() and not raw.strip()):
        raise TimeoutError(
            f"La llamada al modelo {model} superó el tope de "
            f"{tope:.0f} s y se cortó; se reintentará."
        )
    anotar_respuesta(model, vacia=not raw.strip(), desde=desde)
    if not raw.strip():
        # El cliente devuelve stream vacío cuando el proveedor falló en
        # todos sus reintentos (saturación, 5xx). Dicho así, y no como «no
        # devolvió un objeto JSON», que mandaba a revisar el prompt.
        raise RespuestaVaciaError(
            f"El modelo {model} devolvió una respuesta vacía "
            "(proveedor saturado o caído); se reintentará en el próximo lote."
        )
    return raw


def _llamar_modelo(
    question: str,
    selected: list[PaginaConCita],
    *,
    licitacion_id: str,
    model: str,
    keywords: tuple[str, ...],
    max_tokens: int,
    stop: threading.Event | None = None,
    tope: float | None = None,
) -> str:
    """Una llamada de extracción sobre unas páginas; el texto crudo devuelto.

    La llamada entera tiene un tope, ``tope`` o ``_TOPE_LLAMADA_SEGUNDOS``: al vencer se
    activa ``stop``, que impide intentos nuevos en el cliente, y aquí se deja
    de leer y se cierra el stream aunque siga mandando tokens (el timeout del
    proveedor acota cada lectura, no la llamada). Sale ``TimeoutError``.

    ``stop`` es la señal de quien pone un tope más corto (la lectura del acta);
    sin ella se usa una propia. Si la activa quien llama, también sale
    ``TimeoutError``: quien la activó sabe que fue por su tope.
    """
    docs = _construir_docs_extraccion(licitacion_id, selected)
    parada = stop or threading.Event()
    tope = _TOPE_LLAMADA_SEGUNDOS if tope is None else tope
    temporizador = threading.Timer(tope, parada.set)
    temporizador.daemon = True  # un job colgado no retiene el apagado del proceso
    temporizador.start()
    try:
        respuesta = stream_llm_response(
            question=question,
            docs=docs,
            model=model,
            keywords=list(keywords),
            mode="extraction",
            max_tokens=max_tokens,
            # Sin fallback de proveedor: la fila persiste `model`, y un
            # cambio silencioso de modelo la haría mentir sobre quién
            # extrajo. Si el proveedor está caído, la extracción falla
            # visible y el cron/botón reintentan.
            fallback=False,
            stop=parada,
        )
        return _consumir_stream_con_tope(respuesta, parada, model=model, tope=tope)
    finally:
        temporizador.cancel()


def _pasada_dedicada(
    familia: str,
    pregunta: str,
    selected: list[PaginaConCita],
    pages: list[PaginaConCita],
    *,
    licitacion_id: str,
    model: str,
    keywords: tuple[str, ...],
    indice: _IndicePaginas | None,
    dudosos: TenderFactSheet | None,
) -> tuple[TenderFactSheet, int]:
    """Una llamada para una sola familia, con sus páginas: hechos e inválidos.

    Fail-open ante errores del proveedor/parseo: si esta llamada falla, la ficha
    sale con lo que dio la pasada general. El agotamiento de presupuesto
    (:class:`LLMBudgetExceeded`) sí se propaga para que la ruta responda 429 en vez
    de persistir una ficha parcial.
    """
    if not selected:
        return TenderFactSheet(), 0
    try:
        raw = _llamar_modelo(
            pregunta,
            selected,
            licitacion_id=licitacion_id,
            model=model,
            keywords=keywords,
            max_tokens=_DEDICADA_MAX_OUTPUT_TOKENS,
        )
        payload = extract_json_object(raw)
    except LLMBudgetExceeded:
        raise
    except Exception as exc:
        log.warning(
            "fact_sheet_pasada_dedicada_failed",
            familia=familia,
            licitacion_id=licitacion_id,
            error=str(exc)[:200],
        )
        return TenderFactSheet(), 0
    # Solo la familia pedida: si el modelo devuelve más, no se cuenta dos veces.
    facts, invalid = _parse_facts({familia: payload.get(familia)})
    facts, _ = _validate_fact_evidence(facts, pages, indice=indice, dudosos=dudosos)
    return facts, invalid


def _extraer_documentos(
    pages: list[PaginaConCita],
    *,
    licitacion_id: str,
    model: str,
    indice: _IndicePaginas | None = None,
    dudosos: TenderFactSheet | None = None,
) -> tuple[list[RequiredDocumentFact], int]:
    """La pasada dedicada a ``required_documents``: documentos e inválidos."""
    facts, invalid = _pasada_dedicada(
        "required_documents",
        _DOCUMENTS_QUESTION,
        _select_document_pages(pages),
        pages,
        licitacion_id=licitacion_id,
        model=model,
        keywords=_DOC_TERMS,
        indice=indice,
        dudosos=dudosos,
    )
    return facts.required_documents, invalid


def _extraer_criterios_aparte(
    pages: list[PaginaConCita],
    *,
    licitacion_id: str,
    model: str,
    indice: _IndicePaginas,
    dudosos: TenderFactSheet,
) -> tuple[list[WeightedCriterion], int]:
    """La pasada dedicada a ``award_criteria``: criterios e inválidos."""
    facts, invalid = _pasada_dedicada(
        "award_criteria",
        _CRITERIA_QUESTION,
        _select_criteria_pages(pages),
        pages,
        licitacion_id=licitacion_id,
        model=model,
        keywords=_CRITERIA_TERMS,
        indice=indice,
        dudosos=dudosos,
    )
    return facts.award_criteria, invalid


_TOPE_PUNTOS = 100.0 + TOLERANCIA_PESO


def _puntos(criterios: list[WeightedCriterion]) -> float:
    return sum(c.weight_pct or 0.0 for c in criterios)


def _reparten_todo(criterios: list[WeightedCriterion]) -> bool:
    return abs(_puntos(criterios) - 100.0) <= TOLERANCIA_PESO


def _corrigen(puntos: float, de_mas: float) -> bool:
    """¿Vale más una lectura de ``puntos`` que otra que pasa de 100, sin lotes?

    Si trae al menos la mitad y no queda más lejos de 100: 92 sí, 10 no. A igual
    distancia, mejor quedarse corto que contar doble.
    """
    return puntos >= 50.0 and abs(puntos - 100.0) <= de_mas - 100.0


def _corta(c: WeightedCriterion) -> bool:
    return c.minimum_threshold_pct is not None or c.minimum_threshold_points is not None


def _cortes_que_faltan(
    antes: list[WeightedCriterion], nuevos: list[WeightedCriterion]
) -> list[WeightedCriterion]:
    """Los umbrales eliminatorios de ``antes`` si ``nuevos`` no trae ninguno.

    Sin su peso, que ya está repartido: los lee el simulador (art. 146.3 LCSP).
    """
    if any(_corta(c) for c in nuevos):
        return []
    return [c.model_copy(update={"weight_pct": None}) for c in antes if _corta(c)]


#: Con qué tipos puede ir el total de un bloque: el juicio de valor no se mezcla con las
#: fórmulas (art. 146.2 LCSP). El precio nunca es un total.
_SIN_BLOQUE = frozenset({"quality", "other"})
_PARTES: dict[str, tuple[frozenset[str], ...]] = {
    "judgement": (frozenset({"judgement"}),),
    "automatic": (frozenset({"automatic", "price"}),),
} | {t: (frozenset({"judgement"}), frozenset({"automatic"})) for t in _SIN_BLOQUE}


def _partes_del_total(
    c: WeightedCriterion, otros: list[WeightedCriterion]
) -> list[WeightedCriterion]:
    """Si ``c`` es el total de los demás de su grupo, sus partes; puede faltar alguna."""
    for grupo in _PARTES.get(c.criterion_type, ()):
        for tipos in (grupo, grupo | _SIN_BLOQUE):
            partes = [o for o in otros if o.weight_pct and o.criterion_type in tipos]
            # Con una sola parte serían dos criterios que valen lo mismo.
            if (
                c.weight_pct
                and len(partes) > 1
                and 0.8 * c.weight_pct <= _puntos(partes) <= c.weight_pct + TOLERANCIA_PESO
            ):
                return partes
    return []


def _sin_totales(criterios: list[WeightedCriterion]) -> list[WeightedCriterion]:
    """Si pasan de 100, quita el total de cada bloque y deja sus partes.

    Una suma puede cuadrar por casualidad: solo vale si lo que queda son 100 puntos, menos
    los de las partes que falten. Si no, la misma lista: por eso vale también con varios
    lotes, que si puntúan distinto suman 100 cada uno. El umbral eliminatorio del que se
    quita se queda, sin su peso.
    """
    limpios, faltan = criterios, 0.0
    ya_partes: set[int] = set()
    for c in sorted(criterios, key=lambda c: -(c.weight_pct or 0.0)):
        if _puntos(limpios) <= _TOPE_PUNTOS:
            break
        # Lo que ya es parte de un total no es otro: se irían quitando en cadena.
        if id(c) in ya_partes:
            continue
        otros = [o for o in limpios if o is not c]
        if partes := _partes_del_total(c, otros):
            ya_partes |= {id(p) for p in partes}
            faltan += max(0.0, (c.weight_pct or 0.0) - _puntos(partes))
            limpios = [*otros, c.model_copy(update={"weight_pct": None})] if _corta(c) else otros
    cuadran = 100.0 - faltan - TOLERANCIA_PESO <= _puntos(limpios) <= _TOPE_PUNTOS
    return limpios if cuadran else criterios


def _mejoran(nuevos: list[WeightedCriterion], facts: TenderFactSheet) -> bool:
    """¿Dice la pasada dedicada al menos lo que la general?

    Si la general pasa de 100 cuenta un bloque y sus partes, y basta con que la corrija
    (:func:`_corrigen`). Con varios lotes puede estar bien y se queda.
    """
    generales = facts.award_criteria
    if not nuevos:
        return False
    if _puntos(generales) > _TOPE_PUNTOS:
        return len(facts.lots) <= 1 and _corrigen(_puntos(nuevos), _puntos(generales))
    return (_puntos(nuevos), len(nuevos)) >= (_puntos(generales), len(generales))


def _poner_criterios(
    facts: TenderFactSheet,
    dudosos: TenderFactSheet,
    nuevos: list[WeightedCriterion],
    nuevos_dudosos: list[WeightedCriterion],
) -> None:
    """Cambia los criterios de la general por los de la dedicada, si no dicen menos.

    Enteros: juntar dos lecturas repetiría criterios con otro nombre. Si falta algo por
    repartir, lo dudoso de la general sigue en duda.
    """
    facts.award_criteria = _sin_totales(facts.award_criteria)
    # Pasar de 100 es contar un bloque y sus partes, o porcentajes de dentro de un bloque:
    # los 29 pesos equivocados de 90 pliegos salieron de lecturas así (2027-01-01).
    if _puntos(_sin_totales(nuevos)) > _TOPE_PUNTOS:
        return
    # La pregunta pide que la cita traiga los puntos: uno que no está lo puso el modelo.
    # Si al releer eso deja menos puntos que los guardados, `_rescatar` conserva los guardados.
    nuevos = [
        c
        if c.weight_pct is None or escrito("weight_pct", c.weight_pct, c.evidence)
        else c.model_copy(update={"weight_pct": None})
        for c in nuevos
    ]
    # Después de lo anterior: un total no se quita si sus partes se quedan sin valor.
    nuevos = _sin_totales(nuevos)
    if not _mejoran(nuevos, facts):
        return
    cortes = _cortes_que_faltan(facts.award_criteria, nuevos)
    facts.award_criteria = nuevos
    _anadir(facts, TenderFactSheet(award_criteria=cortes))
    dudosos.award_criteria = [
        d
        for d in dudosos.award_criteria
        if not _reparten_todo(nuevos)
        and not any(coinciden("award_criteria", d, n) for n in [*nuevos, *nuevos_dudosos])
    ]
    _anadir(dudosos, TenderFactSheet(award_criteria=nuevos_dudosos))


def _extraer_pasada_general(
    pages: list[PaginaConCita],
    selected: list[PaginaConCita],
    *,
    licitacion_id: str,
    model: str,
    pregunta: str | None = None,
    indice: _IndicePaginas | None = None,
    dudosos: TenderFactSheet | None = None,
) -> tuple[TenderFactSheet, int, bool]:
    """Pasada principal: hechos, inválidos y si la salida se cortó."""
    raw = _llamar_modelo(
        pregunta or pregunta_vigente().texto,
        selected,
        licitacion_id=licitacion_id,
        model=model,
        keywords=_TOPIC_TERMS,
        max_tokens=_MAX_OUTPUT_TOKENS,
    )
    payload, cortado = extract_json_object_admitiendo_corte(raw)
    facts, invalid = _parse_facts(payload)
    if cortado:
        # La salida llegó al tope de tokens: el último hecho, a medias, cuenta como
        # inválido y los completos quedan en duda.
        invalid += 1
        log.warning("fact_sheet_salida_cortada", licitacion_id=licitacion_id, chars=len(raw))
    # Contra todas las páginas, no solo las seleccionadas: una cita que el
    # modelo atribuye a la página contigua se corrige si el texto está allí.
    facts, _ = _validate_fact_evidence(facts, pages, indice=indice, dudosos=dudosos)
    return facts, invalid, cortado


def _anadir(destino: TenderFactSheet, hechos: TenderFactSheet) -> None:
    """Suma ``hechos`` a ``destino`` sin pasar del tope de cada familia."""
    for familia, campo in TenderFactSheet.model_fields.items():
        juntos = [*getattr(destino, familia), *getattr(hechos, familia)]
        setattr(destino, familia, juntos[: _family_limit(campo)])


def _confirmar(
    dudosos: TenderFactSheet,
    pages: list[PaginaConCita],
    *,
    ciertos: TenderFactSheet,
    licitacion_id: str,
    model: str,
    indice: _IndicePaginas,
    tope: float,
) -> TenderFactSheet:
    """Los dudosos que otro modelo lee igual en las páginas que citaban (ADR-046)."""
    from services.modelos_llm import segundo_lector

    selected = paginas_a_releer(dudosos, pages, max_chars=_MAX_CONTEXT_CHARS)
    if not selected:
        return TenderFactSheet()
    otro = segundo_lector("fichas", model)
    if otro is None:
        raise SinSegundoLectorError("No hay segundo lector para la ficha")
    claves = ", ".join(familias_con_hechos(dudosos))
    # No se le enseña lo que leyó el primero: confirmaría en vez de leer.
    raw = _llamar_modelo(
        f"Busca solo lo que va en estas claves y deja vacías las demás: {claves}.\n"
        f"{pregunta_vigente().texto}",
        selected,
        licitacion_id=licitacion_id,
        model=otro,
        keywords=_TOPIC_TERMS,
        max_tokens=_MAX_OUTPUT_TOKENS,
        tope=min(_TOPE_LLAMADA_SEGUNDOS, tope),
    )
    leidos, _ = _parse_facts(extract_json_object_admitiendo_corte(raw)[0])
    leidos, _ = _validate_fact_evidence(leidos, pages, indice=indice)
    return confirmados(dudosos, leidos, ciertos=ciertos)


def _extraer_de_seleccion(
    pages: list[PaginaConCita],
    selected: list[PaginaConCita],
    *,
    licitacion_id: str,
    model: str,
    on_etapa: Callable[[str, str | None], None] | None = None,
    todo_en_duda: bool = False,
) -> ExtraccionHechos:
    """De las páginas seleccionadas a hechos con cita validada. Sin persistencia.

    ``todo_en_duda``: ``model`` está degradado, así que nada entra sin el segundo
    lector, y si este falla la ficha falla; igual con una respuesta cortada. Si no, su
    fallo solo cuesta lo dudoso. Antes del primer examen de modelos no hay segundo
    lector: entra todo lo que tiene la cita comprobada, también de una cortada.
    """
    from services.modelos_llm import sin_examinar

    inicio = time.monotonic()
    indice = _indexar_paginas(pages)
    dudosos = TenderFactSheet()
    if on_etapa is not None:
        on_etapa("extrayendo_hechos", "Extrayendo criterios, solvencia y condiciones…")
    facts, invalid, cortada = _extraer_pasada_general(
        pages, selected, licitacion_id=licitacion_id, model=model, indice=indice, dudosos=dudosos
    )
    incompletas = set(TenderFactSheet.model_fields) if cortada else set()
    a_releer = cortada and sin_examinar("fichas")
    cortada = cortada and not a_releer
    if cortada:
        _anadir(dudosos, facts)
        facts = TenderFactSheet()
    if on_etapa is not None:
        on_etapa("extrayendo_documentos", "Extrayendo documentación por sobres…")
    # A la vez: no dependen una de otra, y en fila restarían fichas al lote de la noche.
    # El contexto lleva a quién se apunta el gasto.
    criterios_dudosos = TenderFactSheet()
    with ThreadPoolExecutor(max_workers=1) as hilo:
        criterios_aparte = hilo.submit(
            copy_context().run,
            partial(
                _extraer_criterios_aparte,
                pages,
                licitacion_id=licitacion_id,
                model=model,
                indice=indice,
                dudosos=criterios_dudosos,
            ),
        )
        documentos, invalid_docs = _extraer_documentos(
            pages, licitacion_id=licitacion_id, model=model, indice=indice, dudosos=dudosos
        )
    criterios, invalid_criterios = criterios_aparte.result()
    invalid += invalid_criterios
    if not cortada:
        # De una cortada, los criterios no tapan que falta el resto: confirma o falla.
        _poner_criterios(facts, dudosos, criterios, criterios_dudosos.award_criteria)
    if not documentos:
        incompletas.add("required_documents")  # también sale así si el proveedor falla
    facts.required_documents = _fusionar_documentos(documentos, facts.required_documents)
    if todo_en_duda:
        _anadir(dudosos, facts)
        facts = TenderFactSheet()

    en_duda, _ = _counts(dudosos)
    nuevos = TenderFactSheet()
    if en_duda:
        try:
            nuevos = _confirmar(
                dudosos,
                pages,
                ciertos=facts,
                licitacion_id=licitacion_id,
                model=model,
                indice=indice,
                tope=max(1.0, _TOPE_FICHA_SEGUNDOS - (time.monotonic() - inicio)),
            )
        except LLMBudgetExceeded:
            raise
        except Exception as exc:
            if todo_en_duda:
                raise
            if cortada:
                raise RespuestaCortadaError(
                    "La respuesta del modelo salió cortada y el segundo lector no contestó "
                    f"({str(exc)[:200]}); se reintentará."
                ) from exc
            a_releer = True
            log.warning(
                "fact_sheet_segundo_lector_fallido",
                licitacion_id=licitacion_id,
                en_duda=en_duda,
                error=str(exc)[:200],
            )
    ya = _puntos(facts.award_criteria)
    if ya and len(facts.lots) <= 1 and ya + _puntos(nuevos.award_criteria) > _TOPE_PUNTOS:
        # Confirmado y todo, sería el bloque de unos criterios que ya están.
        nuevos.award_criteria = [c for c in nuevos.award_criteria if not c.weight_pct]
    confirma, _ = _counts(nuevos)
    if en_duda:
        log.info(
            "fact_sheet_segundo_lector",
            licitacion_id=licitacion_id,
            en_duda=en_duda,
            confirmados=confirma,
        )
    incompletas |= {
        familia
        for familia in familias_con_hechos(dudosos)
        if len(getattr(nuevos, familia)) < len(getattr(dudosos, familia))
    }
    sobres = _fusionar_documentos(facts.required_documents, nuevos.required_documents)
    _anadir(facts, nuevos)
    # Con varios lotes lo confirmado sí puede pasar de 100, pero no por ser un total.
    facts.award_criteria = _sin_totales(facts.award_criteria)
    facts.required_documents = sobres
    return ExtraccionHechos(
        facts=facts,
        invalidos=invalid + invalid_docs,
        inverificables=en_duda - confirma,
        seleccionadas=selected,
        confirmados=confirma,
        a_releer=a_releer,
        incompletas=frozenset(incompletas),
    )


def extraer_hechos(
    pages: list[PaginaConCita],
    *,
    licitacion_id: str,
    model: str = DEFAULT_MODEL,
) -> ExtraccionHechos:
    """Extrae los hechos de un pliego a partir de sus páginas, sin base de datos.

    Es el mismo camino que ``extract_fact_sheet`` —selector, pregunta, modelo y
    validación de citas— sin leer ni escribir nada: lo que ejecuta el eval de
    la ficha (``scripts/eval_ficha.py``) sobre los casos del golden, para medir
    producción y no una copia. Sin base no hay segundo lector: lo dudoso se
    descarta y una respuesta cortada es un fallo.
    """
    selected = _select_pages(pages)
    if not selected:
        raise ValueError(_SIN_TEXTO)
    return _extraer_de_seleccion(pages, selected, licitacion_id=licitacion_id, model=model)


def extraer_criterios(
    pages: list[PaginaConCita], *, licitacion_id: str, model: str, pregunta: str | None = None
) -> list[WeightedCriterion]:
    """Los criterios que ``model`` saca de un pliego, con la pregunta general de producción.

    Una sola de las llamadas de :func:`extraer_hechos`: la batería de modelos
    (``services/bateria_modelos.py``) no mira las pasadas dedicadas, para que la nota
    de un modelo se pueda comparar con las ya guardadas. El total de un bloque se quita
    como en producción: no es un peso inventado. Con ``pregunta`` se examina una candidata.
    """
    selected = _select_pages(pages)
    if not selected:
        raise ValueError(_SIN_TEXTO)
    facts, *_ = _extraer_pasada_general(
        pages, selected, licitacion_id=licitacion_id, model=model, pregunta=pregunta
    )
    return _sin_totales(facts.award_criteria)


def _rescatar(
    guardada: Mapping[str, object] | None, extraccion: ExtraccionHechos, pages: list[PaginaConCita]
) -> TenderFactSheet:
    """Lo que la ficha guardada dice, con su cita en el pliego de hoy, y la lectura nueva no.

    Con la misma pregunta, que falte es un olvido. Una pregunta nueva pudo venir a quitarlo:
    solo cuenta en las familias que dejó incompletas.
    """
    faltan = TenderFactSheet()
    try:
        antes = TenderFactSheet.model_validate((guardada or {}).get("facts") or {})
    except ValidationError:
        return faltan
    misma = (guardada or {}).get("extraction_version") == pregunta_vigente().version
    antes, _ = _validate_fact_evidence(antes, pages)
    con_lotes = max(len(antes.lots), len(extraccion.facts.lots)) > 1
    guardados = antes.award_criteria
    antes.award_criteria = _sin_totales(guardados)
    # Contaba algo dos veces: aunque la nueva no sirva, se guarda lo corregido.
    de_mas = _puntos(guardados) > _TOPE_PUNTOS and (
        not con_lotes or _puntos(antes.award_criteria) <= _TOPE_PUNTOS
    )
    for familia in familias_con_hechos(antes):
        if misma or familia in extraccion.incompletas:
            nuevos = getattr(extraccion.facts, familia)
            setattr(faltan, familia, lo_que_falta(familia, getattr(antes, familia), nuevos))

    nuevo, viejo, falta = (
        sum(c.weight_pct or 0.0 for c in f.award_criteria)
        for f in (extraccion.facts, antes, faltan)
    )
    comparable = misma or "award_criteria" in extraccion.incompletas
    if _reparten_todo(extraccion.facts.award_criteria) and (viejo <= _TOPE_PUNTOS or not con_lotes):
        # Están todos: lo guardado es un resumen de ellos o el mismo con otro nombre.
        faltan.award_criteria = _cortes_que_faltan(
            antes.award_criteria if comparable else [], extraccion.facts.award_criteria
        )
    # Con lotes, la guardada puede pasar de 100 y estar bien.
    elif falta and nuevo + falta > max(100.0, viejo if con_lotes else 0.0) + TOLERANCIA_PESO:
        if nuevo < viejo - TOLERANCIA_PESO and not de_mas:
            raise LecturaPeorError(
                "La lectura nueva trae menos criterios y con otro reparto que la ficha "
                "guardada; se conserva la guardada."
            )
        sin_peso = [c for c in faltan.award_criteria if not c.weight_pct]
        faltan.award_criteria = sin_peso + _cortes_que_faltan(
            [c for c in faltan.award_criteria if c.weight_pct],
            extraccion.facts.award_criteria,
        )
    # Un criterio releído sin peso, o con otro menor, da por corregido al guardado: si así
    # se pierden puntos, valen los criterios que había. El resto de la lectura sí entra.
    queda = nuevo + sum(c.weight_pct or 0.0 for c in faltan.award_criteria)
    if con_lotes:
        # Tampoco mejora a una ya corregida otra que vuelve a pasar de 100.
        peor = queda < viejo - TOLERANCIA_PESO or (de_mas and queda > _TOPE_PUNTOS)
    elif viejo > _TOPE_PUNTOS:
        peor = not _corrigen(queda, viejo)
    else:
        # Sin lotes, una que pasa de 100 no mejora ni a una sin pesos.
        peor = queda < viejo - TOLERANCIA_PESO or queda > _TOPE_PUNTOS
    # De otra versión pudo venir a corregir pesos: solo cuenta si arriba se quitaron los de más.
    vale = misma or (comparable and de_mas)
    nuevos_bien = _reparten_todo(extraccion.facts.award_criteria)
    if antes.award_criteria and vale and peor and not nuevos_bien:
        extraccion.facts.award_criteria = []
        faltan.award_criteria = antes.award_criteria
    return faltan


def _persistir_extraccion(
    sheets: TenderFactSheetsRepository,
    licitacion_id: str,
    model: str,
    extraccion: ExtraccionHechos,
    pages: list[PaginaConCita],
) -> None:
    """Persiste lo cierto en ``tender_fact_sheets``, sin perder lo cierto que ya había.

    Se guarda también lo que contradice al anuncio: lo quita quien la lee
    (``services/rag/ficha_vigente.py``). Sin nada que enseñar es un fallo: guardarla
    vacía diría que el pliego no pide nada.
    """
    facts = extraccion.facts
    visibles, contradichos = contradicciones({licitacion_id: facts}).get(licitacion_id, (facts, []))
    if extraccion.invalidos or extraccion.inverificables or contradichos:
        log.info(
            "fact_sheet_items_rejected",
            licitacion_id=licitacion_id,
            invalid=extraccion.invalidos,
            unverifiable=extraccion.inverificables,
            contradichos=len(contradichos),
        )
    if not _counts(visibles)[0]:
        raise ValueError("Ningún hecho leído del pliego se pudo confirmar.")
    faltan = _rescatar(sheets.get(licitacion_id), extraccion, pages)
    if rescatados := _counts(faltan)[0]:
        _anadir(facts, faltan)
        log.info("fact_sheet_hechos_rescatados", licitacion_id=licitacion_id, hechos=rescatados)
    field_count, evidence_count = _counts(facts)
    sheets.upsert(
        licitacion_id=licitacion_id,
        # `needs_review` no sale de la API: es la marca para `list_relecturas`.
        status="needs_review" if extraccion.a_releer else "extracted",
        extraction_version=pregunta_vigente().version,
        model=model,
        facts=facts.model_dump(mode="json"),
        field_count=field_count,
        evidence_count=evidence_count,
    )


def _persistir_fallo(
    sheets: TenderFactSheetsRepository,
    licitacion_id: str,
    model: str,
    exc: Exception,
    *,
    cuenta_intento: bool,
) -> None:
    """Deja la ficha ``failed`` con el detalle del error."""
    sheets.upsert(
        licitacion_id=licitacion_id,
        status="failed",
        extraction_version=pregunta_vigente().version,
        model=model,
        facts=None,
        field_count=0,
        evidence_count=0,
        error_detail=str(exc)[:2000],
        cuenta_intento=cuenta_intento,
    )


def extract_fact_sheet(
    licitacion_id: str,
    *,
    model: str = DEFAULT_MODEL,
    on_etapa: Callable[[str, str | None], None] | None = None,
    ultimo_intento: bool = True,
) -> TenderFactSheetRecord:
    """Extrae, valida citas y persiste la ficha vigente de una licitación.

    Un fallo solo suma al tope de reintentos del lote nocturno si
    ``ultimo_intento``: los que la cola va a repetir en segundos no lo agotan.
    """
    documentos = DocumentosRepository()
    sheets = TenderFactSheetsRepository()
    pages = documentos.list_pages_by_licitacion(licitacion_id)
    if on_etapa is not None:
        on_etapa("seleccionando", "Seleccionando páginas clave del pliego…")
    # Fuera del `try` a propósito: un expediente sin páginas no es una
    # extracción fallida y no debe dejar una fila `failed`.
    selected = _seleccion_general(licitacion_id, pages)
    if not selected:
        raise ValueError(_SIN_TEXTO)

    # También fuera del `try`, por la misma razón: un presupuesto LLM agotado
    # (el global lo puede agotar un tercero) no es una extracción fallida ni
    # motivo para tocar la ficha, que es dato compartido entre organizaciones.
    # `LLMBudgetExceeded` sube tal cual y la ruta lo traduce a 429.
    from llm.budget import get_budget_guard

    get_budget_guard().check()

    # Se resuelve aquí para que la fila guarde el modelo que de verdad extrajo.
    from services.modelos_llm import exige_dos_lectores, modelo_para, segundo_lector

    model = modelo_para("fichas", model)
    degradado = exige_dos_lectores("fichas", model)
    if degradado and segundo_lector("fichas", model) is None:
        # Tampoco es un fallo de la ficha: se dice antes de gastar dos llamadas.
        raise SinSegundoLectorError(
            "El modelo que lee los pliegos acierta menos que antes y no hay segundo lector "
            "que lo confirme; se reintentará cuando lo haya."
        )

    try:
        extraccion = _extraer_de_seleccion(
            pages,
            selected,
            licitacion_id=licitacion_id,
            model=model,
            on_etapa=on_etapa,
            todo_en_duda=degradado,
        )
        _persistir_extraccion(sheets, licitacion_id, model, extraccion, pages)
    except (LLMBudgetExceeded, SinSegundoLectorError):
        # Se agotó, o se quedó sin segundo lector, a mitad de la extracción:
        # tampoco es un fallo de la ficha.
        raise
    except Exception as exc:
        _persistir_fallo(sheets, licitacion_id, model, exc, cuenta_intento=ultimo_intento)
        raise

    record = ficha_vigente(sheets.get(licitacion_id))
    if record is None:  # defensa: el upsert anterior debe ser observable
        raise RuntimeError("La ficha se extrajo pero no pudo releerse")
    return record


def get_fact_sheet(licitacion_id: str) -> TenderFactSheetRecord | None:
    """Lee la ficha vigente sin invocar al proveedor LLM.

    La de una republicación confirmada es la de su canónica
    (:func:`services.dedupe.expediente_del_pliego`), y el registro lo dice: su
    ``licitacion_id`` es el del expediente del que salen los pliegos.
    """
    from services.dedupe import expediente_del_pliego

    return ficha_vigente(TenderFactSheetsRepository().get(expediente_del_pliego(licitacion_id)))


def abrir_fact_sheet(licitacion_id: str) -> TenderFactSheetRecord | None:
    """:func:`get_fact_sheet` para quien la mira en pantalla: si hace falta, pide releerla."""
    record = get_fact_sheet(licitacion_id)
    if record is not None:
        try:
            TenderFactSheetsRepository().pedir_relectura(record.licitacion_id)
        except Exception as exc:
            # Leer una ficha no puede fallar por no poder anotar que se leyó.
            log.warning("fact_sheet_relectura_sin_pedir", error=str(exc)[:200])
    return record


# ── Extracción en background (botón «Extraer ficha») ───────────────────────────


def run_background_extraction(
    licitacion_id: str,
    *,
    model: str,
    budget_subject: str | None = None,
    budget_org: str | None = None,
    on_etapa: Callable[[str, str | None], None] | None = None,
    ultimo_intento: bool = True,
    on_fallo: Callable[[Exception], None] | None = None,
) -> bool:
    """Cuerpo del BackgroundTask de ``POST …/ficha-pliego/extract-async``.

    Nunca lanza: el resultado se comunica por la fila persistida (que el
    frontend consulta por polling) y por logs. El caso «sin páginas» —el único
    en que ``extract_fact_sheet_on_demand`` falla SIN persistir— se materializa
    aquí como ``failed`` con detalle, o el polling vería un 404 mudo para
    siempre.

    El ``failed`` se guarda en la ficha que se lee después: la de la canónica
    si la licitación es una republicación (:class:`SinPaginasError` dice cuál
    se miró). Guardarlo en la del anuncio TED lo dejaría en una fila que
    ``get_fact_sheet`` nunca consulta.

    ``on_fallo`` recibe el error: sobre una ficha que se conserva, la fila no lo dice.

    Returns:
        Si un fallo, de haberlo, puede curarse repitiendo en minutos. Lo lee el
        handler de la cola (``scheduler.worker``) para no gastar reintentos en
        un expediente sin pliegos o en un modelo retirado.
    """
    from llm.budget import bind_budget_org, bind_budget_subject
    from llm.providers import LLMAuthError, LLMModelUnavailableError

    bind_budget_subject(budget_subject)
    # Sin organización el gasto del job solo alimenta el cubo global y el
    # del usuario: el tope diario por organización (C2.9) nunca lo vería.
    bind_budget_org(budget_org)
    try:
        try:
            record = extract_fact_sheet_on_demand(
                licitacion_id, model=model, on_etapa=on_etapa, ultimo_intento=ultimo_intento
            )
        except Exception as exc:
            if on_fallo is not None:
                on_fallo(exc)
            raise
    except ValidationError:
        # extract_fact_sheet ya persistió el estado failed con su detalle.
        log.warning("fact_sheet_background_validation_failed", licitacion_id=licitacion_id)
        return True
    except ValueError as exc:
        destino = exc.licitacion_id if isinstance(exc, SinPaginasError) else licitacion_id
        try:
            _persistir_fallo(
                TenderFactSheetsRepository(),
                destino,
                model,
                exc,
                # El resto ya lo guardó y lo contó `extract_fact_sheet`.
                cuenta_intento=ultimo_intento and isinstance(exc, SinPaginasError),
            )
        except Exception:
            # El contrato de esta función es «nunca lanza»: si ni el estado
            # failed puede persistirse (p.ej. la licitación no existe y la
            # FK lo rechaza — la ruta ya lo corta con 404, esto es defensa
            # en profundidad), el detalle queda en el log y nada revienta
            # el ciclo del BackgroundTask.
            log.warning(
                "fact_sheet_background_failed_upsert_failed",
                licitacion_id=licitacion_id,
                error=str(exc),
                exc_info=True,
            )
        return exc.reintentable if isinstance(exc, SinPaginasError) else True
    except Exception as exc:
        log.warning(
            "fact_sheet_background_extract_failed",
            licitacion_id=licitacion_id,
            error=str(exc),
        )
        # ``extract_fact_sheet`` ya dejó el ``failed``. Con la key o el modelo mal,
        # la misma llamada fallaría igual hasta que alguien los cambie.
        return not isinstance(exc, LLMAuthError | LLMModelUnavailableError)

    try:
        from services.tech_signal import ingest_llm_technologies

        ingest_llm_technologies(record)
    except Exception as exc:
        # La ficha ya está persistida; la señal de tecnología es aditiva.
        log.warning(
            "fact_sheet_background_tech_ingest_failed",
            licitacion_id=licitacion_id,
            error=str(exc),
        )
    return True
