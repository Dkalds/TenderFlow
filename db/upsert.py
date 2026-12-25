"""Dataclasses de dominio y operaciones de escritura sobre la BD.

Contiene los modelos ``Licitacion`` y ``Adjudicacion``, las constantes SQL
pre-computadas, y todas las funciones de upsert, historial y FTS.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import asdict, dataclass, field, fields
from typing import TYPE_CHECKING, Any, Literal, TypeAlias

from config import HISTORY_TRACKED_FIELDS
from db.connection import connect, connect_read, now_utc_iso
from db.dlq import record_failure
from db.fechas_ts import LIC_COLUMNAS_UPSERT, sombra, sombras_presentes, valores_lic
from db.nucleo_tipado import COLUMNAS_SOMBRA, sombras_disponibles, valores_sombra
from observability.logging import get_logger
from observability.runtime_metrics import (
    placsp_colision_expediente_total,
    upsert_rows_dropped_total,
)
from shared.identidad_placsp import descomponer_clave_placsp
from shared.normalization import normalize_company, normalize_nif
from shared.numeric import values_equal

if TYPE_CHECKING:
    from db.connection import _PgConnAdapter

_log = get_logger(__name__)


def _constraint_exc_types() -> tuple[type[BaseException], ...]:
    """Excepciones que representan una violación de constraint.

    psycopg3 señala las violaciones con ``psycopg.errors.IntegrityError``, que
    **no** deriva de ``ValueError``. Sin incluirla, el ``except`` de
    ``replace_adjudicaciones`` no la capturaba y una sola fila inválida
    abortaba el lote entero de la licitación en vez de irse a la DLQ — con la
    transacción ya envenenada por Postgres. La suite no lo veía porque corría
    sobre SQLite (ADR-018).
    """
    types: list[type[BaseException]] = []
    try:
        import psycopg

        types.append(psycopg.errors.IntegrityError)
    except ImportError:  # pragma: no cover - psycopg es dependencia dura
        pass
    return tuple(types)


_CONSTRAINT_EXC: tuple[type[BaseException], ...] = _constraint_exc_types()


def _classify_integrity_error(exc: BaseException) -> str:
    """Clasifica una constraint violation por el mensaje del motor.

    Returns "unique" | "check" | "fk" | "notnull" | "other".

    Se usa para distinguir un dedup intra-XML legítimo (UNIQUE) de una pérdida
    real de datos (CHECK/FK/NOT NULL) que debe ir a la DLQ.

    Los mensajes de SQLite y de Postgres son estables y parte de su contrato
    público, pero **no coinciden**: donde SQLite dice ``NOT NULL constraint
    failed``, Postgres dice ``violates not-null constraint`` (con guion). Sin
    contemplar ambas grafías, una violación de NOT NULL en Postgres se
    clasificaba como ``other``.
    """
    msg = str(exc).lower()
    if "unique" in msg:
        return "unique"
    if "check" in msg:
        return "check"
    if "foreign key" in msg:
        return "fk"
    if "not null" in msg or "not-null" in msg:
        return "notnull"
    return "other"


def _earliest_iso_date(a: str | None, b: str | None) -> str | None:
    """Devuelve la fecha ISO (YYYY-MM-DD) más temprana, ignorando nulos.

    Las fechas ISO ordenan lexicográficamente igual que cronológicamente, así
    que ``min`` sobre strings es correcto. Se usa para que ``fecha_publicacion``
    conserve el primer anuncio del expediente y no retroceda/avance cuando una
    fase posterior (adjudicación, formalización) trae la fecha de SU anuncio.

    Los dos lados se comparan y se devuelven **como día** (:func:`_dia_iso`).
    Hasta el 2026-10-25 el parser CODICE guardaba el ``<updated>`` completo
    (``2026-05-22T10:11:12.155+02:00``) cuando el aviso no traía
    ``ValidNoticeInfo``, y quedan ~400 filas PLACSP así. Comparando el texto tal
    cual, ese timestamp solo cedía ante una fecha del **mismo** día (prefijo más
    corto); con cualquier versión posterior se conservaba para siempre, y la
    reingesta que debe corregirlo (runbook ``reingesta-unica-placsp.md``) no lo
    corregía.
    """
    if a is None:
        return None if b is None else _dia_iso(b)
    if b is None:
        return _dia_iso(a)
    a, b = _dia_iso(a), _dia_iso(b)
    return a if a <= b else b


def _dia_iso(valor: str) -> str:
    """``YYYY-MM-DD`` de un timestamp ISO (``…T…`` o ``… …``); el resto, intacto.

    Solo recorta lo que **es** una fecha ISO con hora: un texto en otro formato
    se devuelve tal cual, como ``shared.dates.to_iso_date``, para que el CHECK
    de la columna lo siga atrapando en vez de esconderlo aquí.
    """
    if len(valor) > 10 and valor[4] == "-" and valor[7] == "-" and valor[10] in "T ":
        return valor[:10]
    return valor


# ---------------------------------------------------------------------------
# Dataclasses de dominio
# ---------------------------------------------------------------------------


@dataclass
class Adjudicacion:
    licitacion_id: str
    nombre: str
    nif: str | None = None
    provincia: str | None = None
    ccaa: str | None = None
    nuts_code: str | None = None
    importe_adjudicado: float | None = None
    importe_pagable: float | None = None
    fecha_adjudicacion: str | None = None
    es_pyme: int | None = None  # 0/1/None
    n_ofertas_recibidas: int | None = None
    oferta_minima: float | None = None
    oferta_maxima: float | None = None
    result_code: str | None = None
    result_description: str | None = None
    # FK a lotes.id (v65_lotes). None = expediente sin lote parseado (lote
    # único implícito) -- nunca lo pone el parser directamente, lo resuelve
    # replace_lotes_batch() a partir de lote_numero_raw antes de persistir.
    lote_id: int | None = None
    fecha_extraccion: str = field(default_factory=now_utc_iso)
    # Referencia de lote tal como la publica CODICE (p.ej. "1", "Lote 3").
    # NO es una columna de `adjudicaciones` -- se resuelve a lote_id antes de
    # insertar (mismo motivo que DocumentoReferencia no es 1:1 con su tabla:
    # el parser conoce el número natural del lote, no el id autoincrement
    # real que la BD le asigna). Excluido de _ADJ_KEYS explícitamente.
    lote_numero_raw: str | None = None


@dataclass
class Lote:
    licitacion_id: str
    numero: str
    titulo: str | None = None
    cpv: str | None = None
    importe: float | None = None
    fecha_limite: str | None = None
    fecha_extraccion: str = field(default_factory=now_utc_iso)


# ── Condiciones oficiales del expediente (v148) ──────────────────────────────
#
# Lo que CODICE publica en `cac:TenderingTerms`, del expediente y de cada lote:
# criterios de adjudicación, garantías exigidas y requisitos de solvencia. Los
# tres viajan colgados de `Licitacion.condiciones` (parse-only, como
# `organo_dir3`) y los escribe el mismo upsert que escribe la licitación, en su
# transacción: así cualquier camino que ingiera CODICE los persiste sin que
# cada conector tenga que acordarse.
#
# Ninguno lleva `licitacion_id` ni `fecha_extraccion`: el primero lo pone el
# upsert desde la licitación que los trae, y el segundo es la hora de la
# escritura, no salida del parseo (el golden del parser compara este árbol y
# una hora lo haría fallar cada segundo).
#
# `lote_numero` es el `cbc:ID` del lote tal como se publica, o `None` para el
# nivel de expediente. No es un FK a `lotes.id`: `replace_lotes` reasigna esos
# ids en cada re-ingesta, y la clave estable del lote es su número (el mismo
# razonamiento que v110 y v140).

#: Clases de requisito de `cac:TendererQualificationRequest`.
ClaseSolvencia = Literal["tecnica", "economica", "clasificacion"]


@dataclass
class CriterioAdjudicacion:
    """Un criterio de `cac:AwardingTerms`, con el peso tal como se publica.

    ``peso`` es el `cbc:WeightNumeric` crudo; ``peso_pct`` lo expresa sobre 100
    solo cuando la suma de los criterios raíz de su ámbito declara la escala
    (la regla de `parse_peso_precio`). Un subcriterio (``padre_orden`` no nulo)
    reparte el peso de su padre, así que su ``peso_pct`` es siempre ``None``.
    """

    orden: int
    lote_numero: str | None = None
    padre_orden: int | None = None
    descripcion: str | None = None
    peso: float | None = None
    peso_pct: float | None = None
    #: Inferido de la descripción o del tipo con la misma regla que alimenta
    #: `peso_precio_pct`; no es un campo de CODICE.
    es_precio: bool = False
    #: Códigos crudos de las listas de CODICE, sin traducir (ver el parser).
    tipo_codigo: str | None = None
    subtipo_codigo: str | None = None
    nota: str | None = None


@dataclass
class GarantiaExigida:
    """Una `cac:RequiredFinancialGuarantee`.

    ``porcentaje`` es el `cbc:AmountRate` tal cual —«5» para el 5 %, que es la
    lectura que se asume y que `scripts/medir_terminos_codice.py` permite
    comprobar contra el feed—; ``importe`` es `cbc:LiabilityAmount`.
    """

    orden: int
    lote_numero: str | None = None
    tipo_codigo: str | None = None
    porcentaje: float | None = None
    importe: float | None = None
    moneda: str | None = None
    descripcion: str | None = None


@dataclass
class RequisitoSolvencia:
    """Un requisito de `cac:TendererQualificationRequest`.

    ``clase`` dice de qué elemento sale: técnica (`TechnicalEvaluationCriteria`),
    económica (`FinancialEvaluationCriteria`) o clasificación empresarial
    (`RequiredBusinessClassificationScheme/ClassificationCategory`, cuyo
    `CodeValue` va en ``tipo_codigo``).
    """

    orden: int
    clase: ClaseSolvencia
    lote_numero: str | None = None
    tipo_codigo: str | None = None
    descripcion: str | None = None
    umbral_importe: float | None = None
    moneda: str | None = None


@dataclass
class CondicionesCodice:
    """Las tres familias de un expediente, de todos sus ámbitos a la vez.

    Una lista vacía significa «el anuncio no lo trae», nunca «bórralo»: la fase
    de adjudicación deja de publicar `cac:TenderingTerms` igual que deja de
    publicar el plazo, y el upsert solo reemplaza una familia cuando la nueva
    versión trae al menos una fila de ella (ver `_replace_condiciones`).
    """

    criterios: list[CriterioAdjudicacion] = field(default_factory=list)
    garantias: list[GarantiaExigida] = field(default_factory=list)
    solvencia: list[RequisitoSolvencia] = field(default_factory=list)


@dataclass
class CondicionesDeAviso:
    """Lo que se lee aparte de un aviso ya ingerido (``guardar_condiciones_de_avisos``)."""

    id_externo: str
    condiciones: CondicionesCodice
    lotes: list[Lote] = field(default_factory=list)
    #: Código CODICE, como `Licitacion.procedimiento`.
    procedimiento: str | None = None
    peso_precio_pct: float | None = None


@dataclass
class Licitacion:
    id_externo: str
    titulo: str
    descripcion: str | None = None
    organo_contratacion: str | None = None
    # `importe` es el ALIAS de la base sin IVA cuando la hay, y el importe con
    # IVA cuando la fuente solo publica ese. Se conserva con ese nombre porque
    # lo consumen el frontend, los exports, el scoring y varias vistas
    # materializadas: renombrarlo a cambio de un nombre mejor no compra nada.
    #
    # Lo que faltaba, y es lo que arregla C1.1 (ADR-032, D21), es que la fila
    # dijera DE QUÉ BASE es ese número. `bajas` calculaba
    # `(importe - adjudicado) / importe` mezclando las dos, así que una baja del
    # 21 % podía ser exactamente el IVA.
    importe: float | None = None
    #: `cbc:TaxExclusiveAmount`. La base de comparación: `bajas`, `pricing` y
    #: `scoring` leen ESTA y excluyen las filas que no la tienen.
    importe_base_sin_iva: float | None = None
    #: `cbc:TotalAmount`.
    importe_con_iva: float | None = None
    #: `cbc:EstimatedOverallContractAmount` — incluye prórrogas y
    #: modificaciones. Es el número con el que la Ley 9/2017 determina el
    #: procedimiento, y no se extraía en absoluto.
    valor_estimado: float | None = None
    #: `sin_iva` | `con_iva` | `desconocido`. `None` = la fuente no publicó
    #: importe. `desconocido` es el histórico anterior a v113, que no se puede
    #: reinterpretar sin volver a parsear el CODICE original.
    importe_tipo: str | None = None
    moneda: str = "EUR"
    cpv: str | None = None
    tipo_contrato: str | None = None
    estado: str | None = None
    fecha_publicacion: str | None = None
    fecha_limite: str | None = None
    url: str | None = None
    raw_keywords: str | None = None
    provincia: str | None = None
    ccaa: str | None = None
    nuts_code: str | None = None
    duracion_valor: float | None = None
    duracion_unidad: str | None = None  # ANN/MON/DAY
    fecha_inicio: str | None = None
    fecha_fin: str | None = None
    prorroga_descripcion: str | None = None
    ml_proba: float | None = None
    tecnologia: str | None = None  # SAP, SALESFORCE, ORACLE, MICROSOFT, etc.
    # Multi-tech ML (poblado por services.ml.tech_classifier). ml_proba se mantiene
    # como P(SAP) por compatibilidad; estos campos son aditivos.
    ml_tecnologias: str | None = None  # CSV ordenado por probabilidad
    ml_proba_max: float | None = None
    ml_tech_principal: str | None = None
    # Linaje de inclusión: separa el dato observado del universo de análisis.
    filter_version: str | None = None
    classifier_model_version: str | None = None
    inclusion_reason: str | None = None
    analysis_universe: str | None = None
    fecha_actualizacion_fuente: str | None = None
    # Drivers de la baja publicados en `cac:TenderingProcess` /
    # `cac:AwardingTerms` (v85). `procedimiento` y `tramitacion` son el CÓDIGO
    # CODICE crudo, no su etiqueta (ver `_tendering_process_codes`);
    # `peso_precio_pct` va en % sobre 100 y solo se rellena cuando la escala de
    # los pesos publicados es deducible (ver `parse_peso_precio`).
    procedimiento: str | None = None
    tramitacion: str | None = None
    peso_precio_pct: float | None = None
    #: `cbc-place-ext:NoticeTypeCode` de cada `ValidNoticeInfo` (v138): los
    #: códigos CODICE crudos, distintos y ordenados, en CSV —
    #: `"DOC_CD,DOC_CN,DOC_PIN_RTL"`—. Dice qué anuncios tuvo el expediente;
    #: `DOC_PIN*` es el anuncio de información previa (spike T5).
    tipos_anuncio: str | None = None
    #: Acuerdo marco, SDA, contrato basado en uno de ellos o ninguno (v178):
    #: un valor de ``shared.sistema_contratacion.SistemaContratacion``,
    #: normalizado entre fuentes. ``None`` = la fuente no lo dice.
    sistema_contratacion: str | None = None
    #: El marco del que cuelga un contrato basado, como ``id_externo`` del
    #: expediente del marco (v178): ``ted:649072-2024``. Solo lo rellena la
    #: fuente que lo publica como dato; PLACSP no lo hace. Puede no existir en
    #: ``licitaciones``: el marco no es de TI, o es anterior a lo ingerido.
    marco_ref: str | None = None
    # Fuente de ingesta (ADR-009): 'placsp', 'ted', 'pscp'… Las fuentes
    # nuevas namespacean ademas su id_externo como "{fuente}:{id_natural}".
    fuente: str = "placsp"
    #: Identificador del órgano en la plataforma de origen (`ID_PLATAFORMA` de
    #: PLACSP, con `NIF`/`DIR3` de respaldo; `ID_OC_PLAT` en agregadas), tal
    #: como entra en la clave acotada por órgano de `shared/identidad_placsp.py`
    #: (v163, fase A del RFC de identidad PLACSP). Lo rellena el parser CODICE;
    #: el resto de caminos lo dejan a `None` y el upsert no pisa lo que haya.
    organo_ref_fuente: str | None = None
    #: Código DIR3 del órgano, **parse-only** (C1.2). No es columna de
    #: `licitaciones`: el DIR3 vive en el maestro `organos` (v114), que es
    #: donde identifica a la entidad. Viaja aquí para que la resolución del
    #: órgano lo tenga sin volver a abrir el XML, igual que
    #: `Adjudicacion.lote_numero_raw`.
    organo_dir3: str | None = None
    #: Criterios, garantías y solvencia de `cac:TenderingTerms` (v148),
    #: **parse-only**: viven en sus tres tablas, no en `licitaciones`. `None`
    #: = el camino que construyó la licitación no lee CODICE (TED, PSCP…), y
    #: entonces el upsert no toca lo que hubiera.
    condiciones: CondicionesCodice | None = None
    fecha_extraccion: str = field(default_factory=now_utc_iso)
    #: Primer avistamiento del expediente (v100): solo entra en el INSERT
    #: (``_LIC_INSERT_ONLY_FIELDS``), así que una re-ingesta no lo mueve. Sin
    #: valor explícito, el upsert pone la hora de la escritura, ya dentro de su
    #: transacción, y no la del parseo: ``run_connector`` parsea un lote entero
    #: (con fetches de red y reintentos) antes de escribirlo, y una fila que
    #: commitea con una hora vieja caería bajo el cursor del aviso de
    #: «publicación nueva» (``services/avisos_outbox.py``) que ya pasó por ahí.
    primera_extraccion: str | None = None


@dataclass
class DocumentoReferencia:
    """Referencia a un adjunto (pliego) de una licitación, extraída del CODICE.

    Plan Pliegos+RAG (F6): metadatos puros del parser — sin ``licitacion_id``
    (se resuelve en el punto de persistencia, junto al resto del batch) ni
    ``status``/``texto`` (los gestiona ``db/repositories/documentos.py`` tras
    la descarga/extracción, F7-F8). No es un dataclass SQL-mapeado 1:1 como
    ``Licitacion``/``Adjudicacion`` — ``documentos`` tiene columnas que el
    parser nunca conoce (``sha256``, ``storage_key``…).
    """

    tipo: str  # legal | technical | additional | acta
    uri: str
    filename: str | None = None
    # ``cbc:DocumentHash`` del CODICE: hash del contenido publicado, y la única
    # identidad del adjunto que sobrevive a la rotación del token de la ``uri``
    # (v88). Opcional porque una fuente que no sea PLACSP puede no traerlo.
    source_hash: str | None = None


# ---------------------------------------------------------------------------
# Fragmentos SQL pre-computados (evitan recálculo por fila)
# ---------------------------------------------------------------------------

# `organo_dir3` y `condiciones` son parse-only (ver sus docstrings): nunca son
# columnas de `licitaciones`, así que se excluyen de las columnas del INSERT.
# Mismo patrón que `lote_numero_raw` en `Adjudicacion`.
_LIC_PARSE_ONLY_FIELDS = frozenset({"organo_dir3", "condiciones"})
_LIC_KEYS = tuple(f.name for f in fields(Licitacion) if f.name not in _LIC_PARSE_ONLY_FIELDS)
_LIC_COLS = ", ".join(_LIC_KEYS)
_LIC_PLACEHOLDERS = ", ".join("%s" for _ in _LIC_KEYS)

# Campos donde una re-ingesta que no trae el dato NO debe borrar un valor ya
# conocido. El caso original es fecha_limite: el nodo CODICE que la publica
# (TenderingProcess/TenderSubmissionDeadlinePeriod) puede desaparecer cuando
# el expediente avanza a fase ADJ/RES, y sin COALESCE esa re-ingesta legítima
# (misma licitación, estado más reciente) nulearía un plazo ya conocido.
#
# procedimiento/tramitacion/peso_precio_pct (v85) cuelgan de esos mismos dos
# bloques del anuncio de licitación (`cac:TenderingProcess` y
# `cac:AwardingTerms`) y desaparecen con ellos, así que heredan el problema
# entero. Sin COALESCE la pérdida no sería uniforme sino sesgada: se cebaría
# justo con los expedientes ya adjudicados, que son los únicos que el modelo
# de baja puede usar para entrenar. La cobertura medida saldría alta sobre el
# feed y baja sobre el dataset.
#
# Las cuatro columnas de LINAJE (2026-09) entran por el mismo motivo, pero el
# caso es más agudo: el linaje no lo publica la fuente, lo *decide el camino de
# ingesta*. `filter_version`, `inclusion_reason` y `analysis_universe` solo los
# escriben los caminos que conocen el concepto (el conector PLACSP vía
# `_PlacspParseCore`, TED, los RSS regionales…); cualquier otro camino que
# reingiera el mismo expediente construye la `Licitacion` con los defaults
# `None` y, sin COALESCE, BORRABA el linaje ya escrito. `licitaciones` acababa
# con filas cuyo motivo de inclusión desaparecía sin que nadie hubiera
# reevaluado nada -- y `analysis_universe` es justo la columna que separa «lo
# observado» de «el universo de análisis», así que perderla no degrada un dato
# accesorio: invalida el denominador de las métricas.
# `classifier_model_version` va con ellas porque responde a la misma pregunta
# (con qué versión se decidió esto) y la nulea el mismo tipo de re-ingesta.
#
# Las cuatro columnas ML (2026-09-14) entran por un motivo distinto: un
# conector NUNCA las calcula. `ml_proba` la escribe el scoring SAP
# (`guardar_ml_proba`, desde `services/ml/classifier_training.py::precompute_ml_proba`) y
# las tres de tecnología, desde `v136` (T3), las deriva el trigger
# `trg_lts_derivar_ml` de `licitacion_tecnologia_score`, que es donde escriben
# `precompute_ml_tecnologias` y el merge de la señal de pliego. La
# `Licitacion` que construye un conector las trae a `None` porque no tiene
# opinión, no porque quiera borrarlas -- y sin COALESCE cada pasada del ATOM
# (cada 4 h, reenviando los mismos expedientes) las nuleaba, y
# `tech_signal_merge` tenía que barrer la tabla entera para curarlas a ciegas.
# La única ruta que las trae no nulas desde la ingesta es
# `scraper/pipeline.py::_apply_tech_prediction` (clasificador cargado en el
# proceso), y ese valor explícito sí gana. Quien necesite VACIAR un score viejo
# lo hace por su camino (`limpiar_ml_proba_fuera_de_poblacion` con UPDATE;
# `precompute_ml_tecnologias` borrando filas de score, y el trigger deriva),
# nunca a través del upsert de ingesta.
_LIC_COALESCE_UPDATE_FIELDS = frozenset(
    {
        "fecha_limite",
        "procedimiento",
        "tramitacion",
        "peso_precio_pct",
        # `tipos_anuncio` (v138): solo lo lee el parser CODICE. Cualquier camino
        # que construya la `Licitacion` sin leer `ValidNoticeInfo` la trae a
        # `None` por no saberlo, no porque el expediente haya dejado de tener
        # sus anuncios. Un valor no nulo sí pisa, como en el resto de este set.
        "tipos_anuncio",
        # `sistema_contratacion` (v178): cuelga de `cac:TenderingProcess`, como
        # `procedimiento`, y un camino que no lo lee no sabe si el expediente
        # dejó de ser un marco.
        "sistema_contratacion",
        "marco_ref",
        # ── Linaje de inclusión ──
        "filter_version",
        "classifier_model_version",
        "inclusion_reason",
        "analysis_universe",
        # ── Columnas ML: las escriben los pasos ML, nunca un conector ──
        "ml_proba",
        "ml_tecnologias",
        "ml_proba_max",
        "ml_tech_principal",
        # ── Órgano de la fuente (v163): solo lo lee el parser CODICE ──
        # Es el mapa viejo → nuevo de la re-key del RFC de identidad PLACSP:
        # un camino que no lo conoce (TED, el reintento de la DLQ con una
        # `Licitacion` reconstruida…) no puede borrarlo.
        "organo_ref_fuente",
    }
)

# Columnas que solo se escriben en el INSERT: quedan FUERA del `DO UPDATE SET`,
# así que conservan para siempre el valor de la primera ingesta aunque la
# re-ingesta traiga uno distinto (COALESCE no bastaría: un valor no nulo nuevo
# pisaría al viejo).
#
# `primera_extraccion` (v100) es la fecha en que el expediente se vio por
# primera vez, distinta de `fecha_extraccion`, que es la de la última pasada. Si
# el UPDATE la escribiera volvería a moverse en cada pasada; con COALESCE, una
# fila que la tiene a NULL (ingerida antes de que el upsert la escribiera)
# recibiría la fecha de hoy y el aviso de «publicación nueva» la re-notificaría.
# Esas filas las rellena una migración, no la ingesta.
_LIC_INSERT_ONLY_FIELDS: frozenset[str] = frozenset({"primera_extraccion"})

_LIC_UPDATES = ", ".join(
    f"{k}=COALESCE(excluded.{k}, licitaciones.{k})"
    if k in _LIC_COALESCE_UPDATE_FIELDS
    else f"{k}=excluded.{k}"
    for k in _LIC_KEYS
    if k != "id_externo" and k not in _LIC_INSERT_ONLY_FIELDS
)

# ── Escritura dual del núcleo tipado (T2, v133) ──
# Las cuatro sombras de `db/nucleo_tipado.py` se escriben en el mismo INSERT
# que sus columnas viejas, con el valor traducido en Python ANTES de que
# Postgres lo meta en la vieja: para `importe_num` eso es el `float` intacto
# del conector, no lo que queda de él tras pasar por `real`.
#
# La regla del UPDATE de cada sombra es la de su columna vieja, no una propia.
# Para `fecha_limite` (COALESCE) no basta con `COALESCE` en la sombra: si la
# reingesta trae un texto no nulo pero no ISO, la vieja se actualiza y un
# COALESCE en la sombra conservaría la fecha anterior — la sombra dejaría de
# describir a su columna. Se decide por la vieja: si la vieja se conserva, la
# sombra también.
_LIC_SOMBRA_KEYS = tuple(sombra for sombra, _ in COLUMNAS_SOMBRA)
_LIC_SOMBRA_UPDATES = ", ".join(
    f"{sombra}=CASE WHEN excluded.{vieja} IS NULL THEN licitaciones.{sombra} "
    f"ELSE excluded.{sombra} END"
    if vieja in _LIC_COALESCE_UPDATE_FIELDS
    else f"{sombra}=excluded.{sombra}"
    for sombra, vieja in COLUMNAS_SOMBRA
)


# ── Escritura dual de las fechas de v163 (fase 1 de «fechas a timestamptz») ──
# Mismo contrato que las sombras de v133: valor traducido en Python con la
# gemela de `nucleo_iso_a_timestamptz`, y la regla del UPDATE de su columna
# vieja. Se pregunta al catálogo por separado de v133: son dos migraciones y
# producción puede tener una sin la otra.
_LIC_FECHAS_TS_PARES = tuple((sombra(col), col) for col in LIC_COLUMNAS_UPSERT)
_LIC_FECHAS_TS_KEYS = tuple(s for s, _ in _LIC_FECHAS_TS_PARES)
_LIC_FECHAS_TS_UPDATES = ", ".join(
    f"{s}=CASE WHEN excluded.{vieja} IS NULL THEN licitaciones.{s} ELSE excluded.{s} END"
    if vieja in _LIC_COALESCE_UPDATE_FIELDS
    else f"{s}=excluded.{s}"
    for s, vieja in _LIC_FECHAS_TS_PARES
    if vieja not in _LIC_INSERT_ONLY_FIELDS
)


def _sql_upsert_licitaciones(*, con_sombras: bool, con_fechas_ts: bool = False) -> str:
    """El ``INSERT ... ON CONFLICT`` de licitaciones, con o sin las sombras."""
    if not con_sombras and not con_fechas_ts:
        return (
            f"INSERT INTO licitaciones ({_LIC_COLS}) VALUES ({_LIC_PLACEHOLDERS}) "
            f"ON CONFLICT(id_externo) DO UPDATE SET {_LIC_UPDATES}"
        )
    claves: tuple[str, ...] = _LIC_KEYS
    updates = [_LIC_UPDATES]
    if con_sombras:
        claves = (*claves, *_LIC_SOMBRA_KEYS)
        updates.append(_LIC_SOMBRA_UPDATES)
    if con_fechas_ts:
        claves = (*claves, *_LIC_FECHAS_TS_KEYS)
        updates.append(_LIC_FECHAS_TS_UPDATES)
    cols = ", ".join(claves)
    placeholders = ", ".join("%s" for _ in claves)
    return (
        f"INSERT INTO licitaciones ({cols}) VALUES ({placeholders}) "
        f"ON CONFLICT(id_externo) DO UPDATE SET {', '.join(updates)}"
    )


def _con_sombras(c: _PgConnAdapter) -> bool:
    """¿Escribe este chunk las sombras? Se pregunta al catálogo cada vez.

    Sin caché a propósito: es una consulta por cada 500 filas, despreciable
    frente al ``executemany`` que la sigue, y a cambio el proceso empieza a
    escribir las sombras en cuanto ``v133`` se aplica y **deja** de escribirlas
    si se revierte, sin reinicio en ninguno de los dos sentidos. Con una caché
    del «sí», un ``downgrade`` dejaría la ingesta fallando hasta reiniciar cada
    escritor.
    """
    return sombras_disponibles(c)


def _con_fechas_ts(c: _PgConnAdapter) -> bool:
    """¿Escribe este chunk las sombras de ``v159``? Sin caché, como ``_con_sombras``."""
    return sombras_presentes(c, "licitaciones", LIC_COLUMNAS_UPSERT)


def _fila_licitacion(
    data: dict[str, Any], *, con_sombras: bool, con_fechas_ts: bool = False
) -> list[object]:
    fila = [data[k] for k in _LIC_KEYS]
    if con_sombras:
        fila.extend(valores_sombra(data))
    if con_fechas_ts:
        fila.extend(valores_lic(data))
    return fila


# lote_numero_raw es parse-only (ver docstring de Adjudicacion): nunca es
# columna de `adjudicaciones`, así que se excluye de las columnas del INSERT.
_ADJ_KEYS = tuple(f.name for f in fields(Adjudicacion) if f.name != "lote_numero_raw")
# `primera_extraccion` (v185) y `empresa_id` no salen del parseo: los pone
# `_dedup_adj_rows` desde la fila que borra el reemplazo. Una fila nueva entra
# sin empresa y con su `fecha_extraccion`; al enlazarla, `db.empresas` le pone
# la hora del enlace, que es cuando la vigilancia de esa empresa puede verla.
# `nombre_normalizado` y `nif_normalizado` (v191) son la clave de la cola de
# revisión de empresas: con ellas el healthcheck cuenta en SQL lo que está en
# revisión, sin traer a Python cada identidad sin resolver.
_ADJ_COLS = ", ".join(
    (*_ADJ_KEYS, "primera_extraccion", "empresa_id", "nombre_normalizado", "nif_normalizado")
)
_ADJ_PLACEHOLDERS = ", ".join("%s" for _ in range(len(_ADJ_KEYS) + 4))
# Lo que devuelve el DELETE del reemplazo para conservar `primera_extraccion` y
# el enlace. El COALESCE cubre las filas que escribió el código anterior a v185.
_ADJ_BORRADAS_RETURNING = (
    "RETURNING licitacion_id, lote_id, nif, importe_adjudicado, "
    "COALESCE(primera_extraccion, fecha_extraccion), empresa_id"
)
# Una fila de ese RETURNING, y la clave de deduplicado (`_clave_adj`) que sale de ella.
_AdjBorrada: TypeAlias = tuple[str, int | None, str | None, float | None, str | None, int | None]
# Lo que se conserva de la fila borrada: ``(primera_extraccion, empresa_id)``.
_Conservado: TypeAlias = tuple[str | None, int | None]
_ClaveAdj: TypeAlias = (
    tuple[str, int, str | None, float | None] | tuple[str, str | None, float | None]
)

_LOTE_KEYS = tuple(f.name for f in fields(Lote))
_LOTE_COLS = ", ".join(_LOTE_KEYS)
_LOTE_PLACEHOLDERS = ", ".join("%s" for _ in _LOTE_KEYS)

_HISTORY_SELECT_COLS = (
    "id_externo, titulo, descripcion, organo_contratacion, importe, "
    "estado, fecha_fin, fecha_inicio, duracion_valor, duracion_unidad, fecha_limite"
)


# ── Condiciones oficiales (v148) ─────────────────────────────────────────────
#
# Tabla, atributo de `CondicionesCodice` y columnas (las del dataclass, en su
# orden) de cada familia. `licitacion_id` y `fecha_extraccion` las pone la
# escritura: el dataclass no las lleva (ver su comentario).
_FAMILIAS_CONDICIONES: tuple[tuple[str, str, tuple[str, ...]], ...] = (
    (
        "licitacion_criterios_adjudicacion",
        "criterios",
        tuple(f.name for f in fields(CriterioAdjudicacion)),
    ),
    ("licitacion_garantias", "garantias", tuple(f.name for f in fields(GarantiaExigida))),
    ("licitacion_solvencia", "solvencia", tuple(f.name for f in fields(RequisitoSolvencia))),
)

_SQL_CONDICIONES_DISPONIBLES = (
    "SELECT count(*) FROM unnest(%s::text[]) AS t(nombre) WHERE to_regclass(t.nombre) IS NOT NULL"
)


def _condiciones_disponibles(c: _PgConnAdapter) -> bool:
    """¿Existen las tres tablas de v148? Se pregunta al catálogo en cada chunk.

    Mismo motivo y misma falta de caché que `_con_sombras`: el código puede
    llegar a producción antes que la migración, y un `INSERT` contra una tabla
    que no existe tumbaría la transacción entera —licitaciones incluidas—.
    """
    tablas = [tabla for tabla, _, _ in _FAMILIAS_CONDICIONES]
    fila = c.execute(_SQL_CONDICIONES_DISPONIBLES, (tablas,)).fetchone()
    return fila is not None and int(fila[0]) == len(tablas)


def _replace_condiciones(
    c: _PgConnAdapter, lics: Iterable[Licitacion | CondicionesDeAviso]
) -> None:
    """Reemplaza, por familia, las condiciones de las licitaciones que las traen.

    Va dentro de la transacción del upsert de licitaciones y **después** de su
    `INSERT`, porque las tres tablas llevan FK a `licitaciones`. Reglas:

    - Una familia se reemplaza entera (`DELETE` + `INSERT`) cuando la versión
      nueva trae al menos una fila de ella: una corrección del órgano sustituye
      a lo anterior y re-ingerir lo mismo deja lo mismo (invariante 2).
    - Una familia vacía, o `condiciones=None`, no toca nada: la fase de
      adjudicación deja de publicar `cac:TenderingTerms` como deja de publicar
      el plazo (el mismo razonamiento que `_LIC_COALESCE_UPDATE_FIELDS`), y un
      camino que no lee CODICE no tiene opinión. El precio de la regla: si un
      órgano retira una familia entera en una corrección, la versión anterior
      se queda.
    - Si el lote trae dos versiones del mismo expediente, gana la última que
      trae filas de esa familia, como gana la última en el `ON CONFLICT`.
    - Una fila con `(lote_numero, orden)` repetido se descarta: el parser no las
      produce, pero la unicidad de v148 convertiría una en el fallo del chunk.
    """
    por_familia: dict[str, dict[str, list[Any]]] = {t: {} for t, _, _ in _FAMILIAS_CONDICIONES}
    for lic in lics:
        if lic.condiciones is None:
            continue
        for tabla, atributo, _ in _FAMILIAS_CONDICIONES:
            filas = getattr(lic.condiciones, atributo)
            if filas:
                por_familia[tabla][lic.id_externo] = filas
    if not any(por_familia.values()):
        return
    if not _condiciones_disponibles(c):
        _log.warning("condiciones_codice_sin_tablas", detalle="v148 sin aplicar")
        return

    ahora = now_utc_iso()
    for tabla, _, columnas in _FAMILIAS_CONDICIONES:
        por_lic = por_familia[tabla]
        if not por_lic:
            continue
        ids = list(por_lic)
        for i in range(0, len(ids), 500):
            c.execute(f"DELETE FROM {tabla} WHERE licitacion_id = ANY(%s)", (ids[i : i + 500],))
        filas_sql: list[list[Any]] = []
        for licitacion_id, filas in por_lic.items():
            vistas: set[tuple[str | None, int]] = set()
            for fila in filas:
                clave = (fila.lote_numero, fila.orden)
                if clave in vistas:
                    continue
                vistas.add(clave)
                datos = asdict(fila)
                filas_sql.append([licitacion_id, *(datos[k] for k in columnas), ahora])
        nombres = ", ".join(("licitacion_id", *columnas, "fecha_extraccion"))
        marcadores = ", ".join("%s" for _ in range(len(columnas) + 2))
        # Nombres de tabla y columna salen de constantes de este módulo.
        c.executemany(f"INSERT INTO {tabla} ({nombres}) VALUES ({marcadores})", filas_sql)


# ---------------------------------------------------------------------------
# Operaciones de escritura
# ---------------------------------------------------------------------------


def upsert_licitaciones(items: Iterable[Licitacion]) -> tuple[int, int]:
    """Inserta o actualiza licitaciones. Devuelve (nuevas, actualizadas)."""
    batch = list(items)
    if not batch:
        return 0, 0

    with connect() as c:
        # Bulk SELECT para determinar qué IDs ya existen — evita N+1.
        # Particionado en grupos de 500 para respetar SQLITE_MAX_VARIABLE_NUMBER.
        existing_pub: dict[str, str | None] = {}
        existing_organo: dict[str, str | None] = {}
        _CHUNK = 500
        for i in range(0, len(batch), _CHUNK):
            chunk = batch[i : i + _CHUNK]
            placeholders = ", ".join("%s" for _ in chunk)
            chunk_ids = [lic.id_externo for lic in chunk]
            rows = c.execute(
                f"SELECT id_externo, fecha_publicacion, organo_ref_fuente FROM licitaciones "
                f"WHERE id_externo IN ({placeholders})",
                chunk_ids,
            ).fetchall()
            existing_pub.update((row[0], row[1]) for row in rows)
            existing_organo.update((row[0], row[2]) for row in rows)

        con_sombras = _con_sombras(c)
        con_fechas_ts = _con_fechas_ts(c)
        lic_rows: list[list[Any]] = []
        ahora = now_utc_iso()
        for lic in batch:
            data = asdict(lic)
            data["primera_extraccion"] = data["primera_extraccion"] or ahora
            if lic.id_externo in existing_pub:
                # No sobrescribir con una fecha de publicación posterior (fase
                # de adjudicación/formalización): conservar el primer anuncio.
                data["fecha_publicacion"] = _earliest_iso_date(
                    existing_pub[lic.id_externo], data["fecha_publicacion"]
                )
                _detectar_colision_de_organo(lic, existing_organo.get(lic.id_externo))
            lic_rows.append(
                _fila_licitacion(data, con_sombras=con_sombras, con_fechas_ts=con_fechas_ts)
            )

        # Un único executemany en vez de un execute por fila: contra una BD
        # remota lo que domina es el round trip, no el coste del INSERT
        # (psycopg3 agrupa el executemany en un solo viaje). Column names come
        # from dataclass fields (controlled code) — safe.
        if lic_rows:
            c.executemany(
                _sql_upsert_licitaciones(con_sombras=con_sombras, con_fechas_ts=con_fechas_ts),
                lic_rows,
            )
        _replace_condiciones(c, batch)

    existing_ids = set(existing_pub)
    nuevas = sum(1 for lic in batch if lic.id_externo not in existing_ids)
    actualizadas = len(batch) - nuevas
    return nuevas, actualizadas


def _detectar_colision_de_organo(lic: Licitacion, organo_guardado: str | None) -> None:
    """Cuenta una fila PLACSP que otro órgano está a punto de pisar (fase A del RFC).

    Con la clave vieja (``ContractFolderID`` sin órgano) la pisada es silenciosa:
    el ``ON CONFLICT`` de abajo la ejecuta igual. Lo que cambia en la fase A es
    que, si la fila guardada ya dice de qué órgano era (``organo_ref_fuente``,
    v163) y la entrada trae otro, queda rastro: un log con los dos órganos y un
    contador. No se rechaza la escritura —perder la nueva en vez de la vieja no
    es mejor— ni se bifurca la clave —escribir ``placsp:<órgano>:<exp>`` sobre
    una base sin re-key partiría cada expediente republicado en dos filas—. El
    contador es la medida en vivo de lo que la fase B tiene que recuperar.

    Solo compara órganos **conocidos**: la fila anterior a v163 tiene ``NULL`` y
    el primer refresco se lo pone sin que eso sea una colisión.
    """
    nuevo = lic.organo_ref_fuente
    if not nuevo or not organo_guardado or nuevo == organo_guardado:
        return
    if descomponer_clave_placsp(lic.id_externo) is not None:
        # Clave ya acotada por órgano: el órgano está en el id y no puede
        # discrepar salvo que alguien construyera mal la clave. Se loguea igual.
        _log.error(
            "placsp_clave_acotada_con_otro_organo",
            id_externo=lic.id_externo,
            organo_guardado=organo_guardado,
            organo_nuevo=nuevo,
        )
        return
    placsp_colision_expediente_total.labels(fuente=lic.fuente).inc()
    _log.warning(
        "placsp_colision_de_expediente",
        id_externo=lic.id_externo,
        fuente=lic.fuente,
        organo_guardado=organo_guardado,
        organo_nuevo=nuevo,
        organo_contratacion=lic.organo_contratacion,
    )


def _clave_adj(
    licitacion_id: str, lote_id: int | None, nif: str | None, importe: float | None
) -> _ClaveAdj:
    """Clave de deduplicado de una adjudicación: ver :func:`_dedup_adj_rows`."""
    if lote_id is not None:
        return (licitacion_id, lote_id, nif, importe)
    return (licitacion_id, nif, importe)


def _primeras_extracciones(borradas: Iterable[_AdjBorrada]) -> dict[_ClaveAdj, _Conservado]:
    """``(primera_extraccion, empresa_id)`` de las filas que borró el reemplazo, por clave.

    Si varias comparten clave (alguna con NIF o importe ``NULL``, que la BD no
    deduplica) se queda la ``primera_extraccion`` más antigua, el instante en
    que se vio la primera, y la primera empresa enlazada que aparezca. Sin el
    enlace, cada reingesta dejaba la fila sin empresa hasta que la resolución
    de entidades la volvía a enlazar.
    """
    conservado: dict[_ClaveAdj, _Conservado] = {}
    for lic_id, lote_id, nif, importe, primera, empresa_id in borradas:
        clave = _clave_adj(lic_id, lote_id, nif, importe)
        prev_primera, prev_empresa = conservado.get(clave, (None, None))
        if prev_primera is None or (primera is not None and primera < prev_primera):
            prev_primera = primera
        conservado[clave] = (prev_primera, prev_empresa if prev_empresa is not None else empresa_id)
    return conservado


def _dedup_adj_rows(
    licitacion_id: str,
    adjs: Iterable[Adjudicacion],
    primeras: dict[_ClaveAdj, _Conservado],
) -> list[tuple[Adjudicacion, list[Any]]]:
    """Deduplica en memoria replicando las dos unique parciales de la BD
    (v65_lotes: ``..._sin_lote`` y ``..._lic_lote_nif_importe``).

    ``replace_*`` borra antes todas las filas de la licitación, así que el único
    conflicto UNIQUE posible es intra-batch: deduplicar aquí es equivalente a
    dejar que lo rechace el motor, y permite contar ``persisted`` sin depender
    del ``rowcount`` de ``executemany`` (poco fiable entre drivers).

    La clave incluye ``lote_id`` solo cuando se conoce: dos adjudicaciones a
    la misma empresa por el mismo importe en LOTES DISTINTOS no deben
    deduplicarse entre sí (es la corrección del bug de pérdida de filas
    multi-lote), pero dos filas sin lote resuelto (``lote_id is None``) siguen
    protegidas por ``(licitacion_id, nif, importe_adjudicado)`` como antes.

    SQL trata NULL como distinto de NULL, así que una clave con cualquier
    componente NULL nunca conflictúa: esas filas **no** se deduplican, o se
    perderían adjudicaciones sin NIF que la BD sí acepta.

    La misma clave recupera de ``primeras`` (:func:`_primeras_extracciones`)
    la ``primera_extraccion`` y la ``empresa_id`` de la fila borrada. Sin la
    primera, cada reingesta haría pasar por nueva una adjudicación ya avisada
    (v185); sin la segunda, la fila perdería su enlace. Una fila sin gemela
    borrada es nueva: entra sin empresa y con su ``fecha_extraccion`` (la hora
    del parseo), que el enlace con la empresa sustituye después.
    """
    seen: set[tuple[Any, ...]] = set()
    out: list[tuple[Adjudicacion, list[Any]]] = []
    for adj in adjs:
        data = asdict(adj)
        key = _clave_adj(
            data["licitacion_id"], data["lote_id"], data["nif"], data["importe_adjudicado"]
        )
        if None not in key:
            if key in seen:
                _log.debug("adj_dedup_unique", licitacion_id=licitacion_id, nif=adj.nif)
                continue
            seen.add(key)
        primera, empresa_id = primeras.get(key, (None, None))
        out.append(
            (
                adj,
                [
                    *(data[k] for k in _ADJ_KEYS),
                    primera or data["fecha_extraccion"],
                    empresa_id,
                    normalize_company(adj.nombre),
                    normalize_nif(adj.nif),
                ],
            )
        )
    return out


def _insert_adj_rowwise(
    c: _PgConnAdapter,
    licitacion_id: str,
    rows: list[tuple[Adjudicacion, list[Any]]],
    failures: list[tuple[BaseException, str]],
) -> tuple[int, int]:
    """Inserta fila a fila aislando cada intento. Devuelve ``(persisted, dropped)``.

    Camino lento: sólo se recorre cuando el ``executemany`` del lote falló por
    una violación real de constraint, para identificar **qué** fila la causó y
    enrutarla a la DLQ. Un fallo no-constraint se propaga.
    """
    persisted = 0
    dropped = 0
    for adj, vals in rows:
        # SAVEPOINT por fila: Postgres invalida la transacción al primer fallo
        # de constraint, así que el INSERT directo tumbaría el resto del lote.
        c.execute("SAVEPOINT adj_sp")
        try:
            c.execute(
                f"INSERT INTO adjudicaciones ({_ADJ_COLS}) VALUES ({_ADJ_PLACEHOLDERS})",
                vals,
            )
            c.execute("RELEASE SAVEPOINT adj_sp")
            persisted += 1
        except _CONSTRAINT_EXC as exc:
            c.execute("ROLLBACK TO SAVEPOINT adj_sp")
            c.execute("RELEASE SAVEPOINT adj_sp")
            # Solo constraint violations; cualquier otra IntegrityError se
            # propaga para no tragarnos bugs genuinos.
            if "constraint" not in str(exc).lower():
                raise
            kind = _classify_integrity_error(exc)
            if kind == "unique":
                _log.debug("adj_dedup_unique", licitacion_id=licitacion_id, nif=adj.nif)
            else:
                # La métrica la sube el llamador tras el COMMIT: aquí el
                # descarte aún puede deshacerse con su licitación.
                dropped += 1
                _log.warning(
                    "upsert_row_dropped",
                    table="adjudicaciones",
                    licitacion_id=licitacion_id,
                    nif=adj.nif,
                    constraint=kind,
                )
                failures.append((exc, f"{licitacion_id}:{adj.nif}:{adj.importe_adjudicado}"))
    return persisted, dropped


def _try_insert_adj_batch(c: _PgConnAdapter, rows: list[list[Any]]) -> bool:
    """Intenta insertar todas las filas en un solo ``executemany``.

    Devuelve ``True`` si el lote entró limpio. Si alguna fila viola una
    constraint, deshace el intento (``ROLLBACK TO SAVEPOINT``, que conserva el
    ``DELETE`` previo) y devuelve ``False`` para que el llamador recorra el
    camino fila a fila y aísle la culpable.
    """
    if not rows:
        return True
    c.execute("SAVEPOINT adj_batch")
    try:
        c.executemany(
            f"INSERT INTO adjudicaciones ({_ADJ_COLS}) VALUES ({_ADJ_PLACEHOLDERS}) "
            "ON CONFLICT DO NOTHING",
            rows,
        )
    except _CONSTRAINT_EXC:
        c.execute("ROLLBACK TO SAVEPOINT adj_batch")
        c.execute("RELEASE SAVEPOINT adj_batch")
        return False
    c.execute("RELEASE SAVEPOINT adj_batch")
    return True


def replace_adjudicaciones(
    licitacion_id: str,
    items: Iterable[Adjudicacion],
    *,
    run_id: str | None = None,
    fuente: str = "unknown",
) -> tuple[int, int]:
    """Reemplaza todas las adjudicaciones de una licitación (idempotente).

    El lote entra con un único ``executemany``. Si alguna fila viola una
    constraint real (CHECK/FK/NOT NULL) el intento se deshace y se reintenta
    fila a fila para aislar la culpable: esa fila NO aborta el resto, se enruta
    a la DLQ vía record_failure con scope="adjudicacion" y
    payload_ref="{licitacion_id}:{nif}:{importe_adjudicado}" para replay
    dirigido por dlq_retry.py. Un duplicado intra-lote sobre
    UNIQUE(licitacion_id, nif, importe_adjudicado) se deduplica antes de
    escribir, sin DLQ ni métrica.

    Returns:
        Tuple of (persisted, dropped) — persistidas realmente y violaciones
        enrutadas a la DLQ. Los dedups UNIQUE NO se cuentan en dropped
        (son intencionales del patrón DELETE-then-insert).
    """
    failures: list[tuple[BaseException, str]] = []
    with connect() as c:
        borradas = c.execute(
            f"DELETE FROM adjudicaciones WHERE licitacion_id = %s {_ADJ_BORRADAS_RETURNING}",
            [licitacion_id],
        ).fetchall()
        rows = _dedup_adj_rows(licitacion_id, items, _primeras_extracciones(borradas))
        if _try_insert_adj_batch(c, [vals for _, vals in rows]):
            persisted, dropped = len(rows), 0
        else:
            persisted, dropped = _insert_adj_rowwise(c, licitacion_id, rows, failures)
    upsert_rows_dropped_total.labels(table="adjudicaciones").inc(dropped)
    # Persistir failures fuera de la transacción del upsert para no
    # interferir con su lock; record_failure es best-effort.
    for caught_exc, payload_ref in failures:
        record_failure(run_id, fuente, caught_exc, scope="adjudicacion", payload_ref=payload_ref)
    return persisted, dropped


def replace_adjudicaciones_batch(
    adj_por_lic: dict[str, list[Adjudicacion]],
    *,
    run_id: str | None = None,
    fuente: str = "unknown",
) -> tuple[int, int, int]:
    """Reemplaza adjudicaciones para múltiples licitaciones en una sola transacción.

    Camino rápido: un ``DELETE`` por chunk de licitaciones y **un solo
    ``executemany``** para todas las filas del lote, sin importar cuántas
    licitaciones traiga. Contra una BD remota lo que domina es el round trip,
    así que el coste pasa de O(filas) viajes a O(1).

    Si el lote choca con una constraint real se deshace y se reprocesa
    licitación a licitación (y dentro de cada una, fila a fila) para aislar la
    culpable: sólo se paga el coste del camino lento cuando hay algo que
    aislar. Los duplicados intra-lote se deduplican antes de escribir; las
    violaciones reales se enrutan a la DLQ con scope="adjudicacion".

    Returns:
        Tuple of (persisted, dropped, failed) — inserciones reales,
        violaciones de constraint enrutadas a la DLQ (sin contar dedups
        UNIQUE), y licitaciones con excepción no-IntegrityError (raras:
        connection, lock, etc.).
    """
    persisted = 0
    dropped = 0
    failed = 0
    failures: list[tuple[BaseException, str]] = []
    with connect() as c:
        lic_ids = list(adj_por_lic)
        # El camino lento vuelve aquí para que una licitación que falle conserve
        # sus adjudicaciones anteriores, como en `replace_adjudicaciones`.
        c.execute("SAVEPOINT adj_delete")
        # DELETE agrupado, particionado para respetar el límite de parámetros
        # por sentencia (SQLITE_MAX_VARIABLE_NUMBER).
        _CHUNK = 500
        borradas: list[_AdjBorrada] = []
        for i in range(0, len(lic_ids), _CHUNK):
            id_chunk = lic_ids[i : i + _CHUNK]
            placeholders = ", ".join("%s" for _ in id_chunk)
            borradas += c.execute(
                f"DELETE FROM adjudicaciones WHERE licitacion_id IN ({placeholders}) "
                f"{_ADJ_BORRADAS_RETURNING}",
                id_chunk,
            ).fetchall()

        # El camino lento reutiliza estas filas: su DELETE por licitación vuelve
        # a borrar exactamente lo que deshizo el ROLLBACK de `adj_delete`.
        primeras = _primeras_extracciones(borradas)
        grupos = [
            (lic_id, _dedup_adj_rows(lic_id, adjs, primeras))
            for lic_id, adjs in adj_por_lic.items()
        ]
        todas = [vals for _, rows in grupos for _, vals in rows]

        if _try_insert_adj_batch(c, todas):
            persisted = len(todas)
        else:
            c.execute("ROLLBACK TO SAVEPOINT adj_delete")
            for lic_id, rows in grupos:
                # SAVEPOINT por licitación: un error que no es de constraint
                # aborta la transacción en Postgres, y sin él las siguientes
                # fallaban en cadena y el commit final deshacía todo en silencio
                # mientras `persisted` contaba filas que no llegaban a la BD.
                c.execute("SAVEPOINT adj_lic")
                n_failures = len(failures)
                try:
                    c.execute("DELETE FROM adjudicaciones WHERE licitacion_id = %s", [lic_id])
                    p, d = _insert_adj_rowwise(c, lic_id, rows, failures)
                except Exception:
                    c.execute("ROLLBACK TO SAVEPOINT adj_lic")
                    c.execute("RELEASE SAVEPOINT adj_lic")
                    # Lo de esta licitación se deshizo: tampoco va a la DLQ.
                    del failures[n_failures:]
                    # `failures` recoge el detalle para record_failure, pero solo
                    # en el camino por lotes; aquí el contador subía sin dejar
                    # ninguna traza de qué expediente falló ni por qué.
                    _log.warning(
                        "adjudicaciones_rowwise_failed", licitacion_id=lic_id, exc_info=True
                    )
                    failed += 1
                    continue
                c.execute("RELEASE SAVEPOINT adj_lic")
                persisted += p
                dropped += d
    upsert_rows_dropped_total.labels(table="adjudicaciones").inc(dropped)
    # Persistir failures fuera de la transacción del upsert (best-effort).
    for caught_exc, payload_ref in failures:
        record_failure(run_id, fuente, caught_exc, scope="adjudicacion", payload_ref=payload_ref)
    return persisted, dropped, failed


_LOTE_ACTUALIZAR = ", ".join(
    f"{k} = EXCLUDED.{k}" for k in _LOTE_KEYS if k not in ("licitacion_id", "numero")
)

# Lotes que la fuente ya no publica: los de las licitaciones del lote de
# escritura cuyo `(licitacion_id, numero)` no viene en él. Tres parámetros:
# las licitaciones y los pares que se conservan, como dos arrays paralelos.
_LOTES_RETIRADOS_SQL = (
    "SELECT l.id FROM lotes l WHERE l.licitacion_id = ANY(%s) AND NOT EXISTS ("
    "  SELECT 1 FROM unnest(%s::text[], %s::text[]) AS k(lic, num)"
    "  WHERE k.lic = l.licitacion_id AND k.num = l.numero"
    ")"
)

# Filas por sentencia del upsert multi-fila: ~8 parámetros por lote deja muy
# lejos el tope de 65 535 de Postgres.
_LOTES_POR_SENTENCIA = 500


def replace_lotes(licitacion_id: str, items: Iterable[Lote]) -> dict[str, int]:
    """Deja los lotes de una licitación como los publica la fuente (idempotente).

    Upsert por ``(licitacion_id, numero)``: un lote que sigue publicándose
    **conserva su id**. Hasta 2026-10 esto era un DELETE-then-insert, y la FK
    ``adjudicaciones.lote_id`` es ``ON DELETE SET NULL``: mientras ninguna
    adjudicación tenía lote no pasaba nada, pero en cuanto el parser lo
    resolvió, reingerir un expediente donde la misma empresa ganó dos lotes
    por el mismo importe dejaba las dos filas a NULL a la vez y chocaban con
    ``uq_adjudicaciones_lic_nif_importe_sin_lote``, tumbando el lote de
    escritura entero (bulk del 2026-10-17, los tres meses en error).

    Un lote que la fuente deja de publicar se borra **con sus adjudicaciones**:
    ponerlas a NULL puede chocar con esa misma unique, y si el expediente sigue
    trayendo adjudicaciones el llamador las reescribe en el mismo ciclo.

    Devuelve el mapeo ``numero -> id`` para que el llamador resuelva
    ``Adjudicacion.lote_id`` a partir de ``lote_numero_raw``.
    """
    return replace_lotes_batch({licitacion_id: list(items)})[licitacion_id]


def replace_lotes_batch(lotes_por_lic: dict[str, list[Lote]]) -> dict[str, dict[str, int]]:
    """Aplica :func:`replace_lotes` a varias licitaciones en una transacción.

    Devuelve ``{licitacion_id: {numero: lote_id}}`` —con una entrada, vacía si
    no tiene lotes, por cada licitación pedida— para resolver adjudicaciones.

    Hasta 2026-10 era un bucle de ``replace_lotes``: una transacción por
    licitación con dos ``DELETE`` y un ``INSERT … RETURNING`` por lote, cientos
    de viajes a la BD por flush de ingesta. Ahora son dos ``DELETE`` para todo
    el lote de escritura y un upsert multi-fila por cada
    :data:`_LOTES_POR_SENTENCIA` lotes. Si la misma licitación trae dos veces
    el mismo número, gana el último, como en el bucle de antes.
    """
    mapping: dict[str, dict[str, int]] = {lic: {} for lic in lotes_por_lic}
    if not mapping:
        return mapping

    # Último por (licitación, número): dos filas con la misma clave en un mismo
    # `INSERT … ON CONFLICT DO UPDATE` hacen fallar la sentencia entera.
    ultimos: dict[tuple[str, str], Lote] = {}
    for licitacion_id, items in lotes_por_lic.items():
        for lote in items:
            ultimos[(licitacion_id, lote.numero)] = lote
    claves_lic = [lic for lic, _ in ultimos]
    claves_num = [num for _, num in ultimos]
    retirados = [list(mapping), claves_lic, claves_num]

    with connect() as c:
        c.execute(
            "DELETE FROM adjudicaciones WHERE lote_id IN (" + _LOTES_RETIRADOS_SQL + ")",
            retirados,
        )
        c.execute("DELETE FROM lotes WHERE id IN (" + _LOTES_RETIRADOS_SQL + ")", retirados)

        filas = list(ultimos.items())
        for inicio in range(0, len(filas), _LOTES_POR_SENTENCIA):
            tanda = filas[inicio : inicio + _LOTES_POR_SENTENCIA]
            valores: list[object] = []
            for (licitacion_id, _numero), lote in tanda:
                data = asdict(lote)
                # La licitación sale de la clave del dict, como hacía
                # `replace_lotes(licitacion_id, …)` con su argumento.
                data["licitacion_id"] = licitacion_id
                valores.extend(data[k] for k in _LOTE_KEYS)
            sql = (
                f"INSERT INTO lotes ({_LOTE_COLS}) VALUES "
                + ", ".join(f"({_LOTE_PLACEHOLDERS})" for _ in tanda)
                + " ON CONFLICT (licitacion_id, numero) DO UPDATE SET "
                + _LOTE_ACTUALIZAR
                + " RETURNING licitacion_id, numero, id"
            )
            for licitacion_id, numero, lote_id in c.execute(sql, valores).fetchall():
                mapping[str(licitacion_id)][str(numero)] = int(lote_id)
    return mapping


def guardar_condiciones_de_avisos(avisos: list[CondicionesDeAviso]) -> None:
    """Guarda lo leído del XML de avisos que ya están en ``licitaciones``. Idempotente.

    Las mismas reglas que el upsert: cada familia se reemplaza entera si el
    aviso la trae, y un campo que no trae no borra el guardado. Los lotes solo
    se tocan si los hay. ``procedimiento`` se escribe el último: es la marca de
    «ya leído» (:func:`db.repositories.condiciones_oficiales.ted_sin_condiciones_leidas`),
    y un fallo a medias tiene que volver a intentarse.
    """
    if not avisos:
        return
    replace_lotes_batch({a.id_externo: a.lotes for a in avisos if a.lotes})
    with connect() as c:
        _replace_condiciones(c, avisos)
        c.executemany(
            "UPDATE licitaciones SET procedimiento = COALESCE(%s, procedimiento), "
            "peso_precio_pct = COALESCE(%s, peso_precio_pct) WHERE id_externo = %s",
            [(a.procedimiento, a.peso_precio_pct, a.id_externo) for a in avisos],
        )


def estimar_filas(c: _PgConnAdapter, tabla: str) -> int | None:
    """Estimación de filas del planner (``pg_class.reltuples``), o None si no sirve.

    Un ``COUNT(*)`` exacto sobre ``licitaciones`` es un seq scan: en agosto de
    2026, con 1,3 M filas, tardaba 19,5 s y acabó cruzando el
    ``statement_timeout`` de 30 s (``DB_STATEMENT_TIMEOUT_MS``), matando al
    healthcheck post-run del scraper con ``QueryCanceled``. Para un número de
    resumen o de vigilancia la estimación que mantiene autovacuum/ANALYZE
    sobra, y es O(1).

    Devuelve None cuando la estimación no es utilizable: ``-1`` (tabla nunca
    analizada, PG>=14), ``0`` (recién creada o realmente vacía) o tabla
    inexistente — ``to_regclass`` devuelve NULL y la consulta no da filas. El
    caller decide si cuenta exacto, que en esos casos es barato.
    """
    fila = c.execute(
        "SELECT reltuples::bigint FROM pg_class WHERE oid = to_regclass(%s)", (tabla,)
    ).fetchone()
    if not fila or fila[0] is None:
        return None
    estimado = int(fila[0])
    return estimado if estimado > 0 else None


def count_licitaciones(*, estimado: bool = False) -> int:
    """Devuelve el número total de licitaciones en la BD.

    Con ``estimado=True`` acepta la estimación del planner y sólo cuenta exacto
    si no la hay — ver ``estimar_filas``. Úsalo en logs de resumen y métricas,
    donde el orden de magnitud basta y un seq scan de 20 s puede tumbar el
    proceso que lo pide.
    """
    with connect() as c:
        if estimado:
            aproximado = estimar_filas(c, "licitaciones")
            if aproximado is not None:
                return aproximado
        row = c.execute("SELECT COUNT(*) FROM licitaciones").fetchone()
        return int(row[0])


# ---------------------------------------------------------------------------
# Cursor helpers (ingestion_cursors)
# ---------------------------------------------------------------------------


def get_cursor(source: str) -> dict[str, Any] | None:
    """Devuelve el cursor para una fuente de ingesta, o None si no existe."""
    with connect() as c:
        row = c.execute(
            "SELECT source, last_seen_updated, last_entry_id, etag, "
            "last_modified, updated_at "
            "FROM ingestion_cursors WHERE source = %s",
            [source],
        ).fetchone()
    if row is None:
        return None
    return {
        "source": row[0],
        "last_seen_updated": row[1],
        "last_entry_id": row[2],
        "etag": row[3],
        "last_modified": row[4],
        "updated_at": row[5],
    }


def set_cursor(
    source: str,
    *,
    last_seen_updated: str | None = None,
    last_entry_id: str | None = None,
    etag: str | None = None,
    last_modified: str | None = None,
) -> None:
    """Crea o actualiza el cursor de una fuente de ingesta."""
    now = now_utc_iso()
    with connect() as c:
        c.execute(
            "INSERT INTO ingestion_cursors "
            "(source, last_seen_updated, last_entry_id, etag, last_modified, updated_at) "
            "VALUES (%s, %s, %s, %s, %s, %s) "
            "ON CONFLICT(source) DO UPDATE SET "
            "last_seen_updated = excluded.last_seen_updated, "
            "last_entry_id = excluded.last_entry_id, "
            "etag = excluded.etag, "
            "last_modified = excluded.last_modified, "
            "updated_at = excluded.updated_at",
            (source, last_seen_updated, last_entry_id, etag, last_modified, now),
        )


# ---------------------------------------------------------------------------
# Upsert con historial de cambios
# ---------------------------------------------------------------------------


@dataclass
class UpsertResult:
    inserted: list[str]
    modified: list[str]
    unchanged: list[str]

    @property
    def nuevas(self) -> int:
        return len(self.inserted)

    @property
    def actualizadas(self) -> int:
        return len(self.modified) + len(self.unchanged)

    def merge(self, other: UpsertResult) -> None:
        """Acumula resultados de otro UpsertResult en este."""
        self.inserted.extend(other.inserted)
        self.modified.extend(other.modified)
        self.unchanged.extend(other.unchanged)


def _upsert_chunk(
    chunk: list[Licitacion],
    source: str,
) -> UpsertResult:
    """Procesa un chunk de licitaciones en una sola transacción."""
    result = UpsertResult(inserted=[], modified=[], unchanged=[])

    col_names = [c.strip() for c in _HISTORY_SELECT_COLS.split(",")]
    with connect() as c:
        placeholders = ", ".join("%s" for _ in chunk)
        ids = [lic.id_externo for lic in chunk]
        # fecha_publicacion y organo_ref_fuente se piden como columnas extra al
        # final (fuera de col_names) para conservar el primer anuncio y detectar
        # la colisión de órgano sin alterar el snapshot de historial (que solo
        # cubre _HISTORY_SELECT_COLS).
        existing_rows = c.execute(
            f"SELECT {_HISTORY_SELECT_COLS}, fecha_publicacion, organo_ref_fuente "
            f"FROM licitaciones WHERE id_externo IN ({placeholders})",
            ids,
        ).fetchall()
        existing: dict[str, dict[str, Any]] = {
            row[0]: dict(zip(col_names, row, strict=False)) for row in existing_rows
        }
        existing_pub: dict[str, str | None] = {row[0]: row[-2] for row in existing_rows}
        existing_organo: dict[str, str | None] = {row[0]: row[-1] for row in existing_rows}

        con_sombras = _con_sombras(c)
        con_fechas_ts = _con_fechas_ts(c)
        lic_rows: list[list[Any]] = []
        history_rows: list[tuple[str, str, str, str, str]] = []
        ahora = now_utc_iso()

        for lic in chunk:
            data = asdict(lic)
            data["primera_extraccion"] = data["primera_extraccion"] or ahora
            if lic.id_externo in existing_pub:
                # No sobrescribir con una fecha de publicación posterior (fase
                # de adjudicación/formalización): conservar el primer anuncio.
                data["fecha_publicacion"] = _earliest_iso_date(
                    existing_pub[lic.id_externo], data["fecha_publicacion"]
                )
                _detectar_colision_de_organo(lic, existing_organo[lic.id_externo])
            lic_rows.append(
                _fila_licitacion(data, con_sombras=con_sombras, con_fechas_ts=con_fechas_ts)
            )
            old_record = existing.get(lic.id_externo)

            if old_record is not None:
                # `values_equal` y no `!=`: un expediente no reingerido desde
                # v156 guarda el float4 de cuando `importe` (y `duracion_valor`)
                # eran `real`, y no es igual al float8 que trae el conector. Con
                # igualdad exacta, cada re-ingesta de un expediente intacto
                # marcaba "importe cambió" y escribía historial basura (medido
                # el 2026-08-16: 1.785 filas de TED en 8 días). Compara contra
                # la fila viva: `FLOAT_REL_TOL` (1e-7). Ver shared/numeric.py.
                changed: list[str] = [
                    field_name
                    for field_name in HISTORY_TRACKED_FIELDS
                    if not values_equal(old_record.get(field_name), data.get(field_name))
                ]

                if changed:
                    snapshot = json.dumps(old_record, ensure_ascii=False, default=str)
                    if len(snapshot) > 50_000:
                        snapshot = snapshot[:50_000] + "...(truncado)"
                    history_rows.append(
                        (
                            lic.id_externo,
                            now_utc_iso(),
                            source,
                            snapshot,
                            ",".join(changed),
                        )
                    )
                    result.modified.append(lic.id_externo)
                else:
                    result.unchanged.append(lic.id_externo)
            else:
                result.inserted.append(lic.id_externo)

        # Dos executemany (historial + licitaciones) en vez de hasta 2N execute.
        # El orden importa: el snapshot de historial debe escribirse con el
        # estado *anterior*, que se leyó arriba en `existing`, así que basta con
        # que ambos vayan en la misma transacción.
        if history_rows:
            c.executemany(
                "INSERT INTO licitaciones_history "
                "(id_externo, captured_at, source, snapshot_json, changed_fields) "
                "VALUES (%s, %s, %s, %s, %s)",
                history_rows,
            )
        if lic_rows:
            c.executemany(
                _sql_upsert_licitaciones(con_sombras=con_sombras, con_fechas_ts=con_fechas_ts),
                lic_rows,
            )
        # v148: en la misma transacción, después de las licitaciones (FK).
        _replace_condiciones(c, chunk)

    return result


def upsert_licitaciones_with_history(
    items: Iterable[Licitacion],
    source: str,
    *,
    chunk_size: int = 500,
) -> UpsertResult:
    """Inserta/actualiza licitaciones y registra cambios en licitaciones_history.

    Compara campos clave (HISTORY_TRACKED_FIELDS) con el registro existente.
    Si hay diff, guarda un snapshot del estado *anterior* en licitaciones_history.

    **Troceado y atomicidad.** El batch se divide en chunks de ``chunk_size``
    elementos y cada chunk corre en su propia transacción. La justificación
    original hablaba de «liberar el write lock entre chunks» de SQLite, motor
    retirado en ADR-021; en Postgres no hay write lock global que liberar y el
    motivo válido es otro:

    - **Acotar el tamaño de transacción.** Un backfill mensual mete decenas de
      miles de filas; una sola transacción acumularía todo ese trabajo en un
      snapshot, hincharía el WAL y retrasaría el vacuum de las versiones
      muertas que el propio UPDATE va dejando.
    - **Acotar la duración de los locks de fila.** Cada `ON CONFLICT DO UPDATE`
      toma un lock sobre la fila afectada hasta el COMMIT. Con el batch entero
      en una transacción, esos locks viven lo que dure el batch y chocan con el
      resto de writers (el `replace_adjudicaciones_batch` de otro conector, las
      escrituras del carril diario), que es exactamente el modo de fallo que
      hizo falta cubrir con reintentos en ``scraper/connectors/base.py``.

    Consecuencia que hay que tener presente: **el batch NO es atómico entre
    chunks**. Si el chunk 7 de 20 falla, los seis anteriores ya están
    commiteados y los trece siguientes no se ejecutan. Lo que cubre ese estado
    parcial no es una transacción sino la **idempotencia** del upsert más el
    reintento del lote completo en
    ``scraper/connectors/base.py::run_connector._flush``: reintenta
    ``_flush_once()`` entero (licitaciones + lotes + adjudicaciones + docs) y
    **difiere la acumulación de contadores al intento que finalmente tiene
    éxito**, así que repetir los chunks ya escritos no duplica filas ni
    infla ``nuevas``/``actualizadas``. Un caller que no pase por
    ``run_connector`` no tiene esa red: para él, un fallo a mitad deja el batch
    a medio escribir y su reparación es volver a ejecutar la ingesta (que es
    segura, por lo mismo).
    """
    result = UpsertResult(inserted=[], modified=[], unchanged=[])

    batch = list(items)
    if not batch:
        return result

    for i in range(0, len(batch), chunk_size):
        chunk = batch[i : i + chunk_size]
        chunk_result = _upsert_chunk(chunk, source)
        result.merge(chunk_result)

    return result


# ---------------------------------------------------------------------------
# Full-text search
# ---------------------------------------------------------------------------


_fts_confirmado = False


def fts_available() -> bool:
    """True si la columna ``search_vector`` existe (búsqueda de texto completo).

    Una vez vista se recuerda en el proceso: la columna existe desde hace
    decenas de migraciones y ninguna la quita, y esta comprobación corría en
    cada búsqueda con ``q`` —una transacción de escritura contra
    ``information_schema``—. Un ``False`` no se recuerda: sigue preguntando
    hasta que la migración la cree.
    """
    global _fts_confirmado
    if _fts_confirmado:
        return True
    with connect_read() as c:
        row = c.execute(
            "SELECT 1 FROM information_schema.columns "
            "WHERE table_name='licitaciones' AND column_name='search_vector' LIMIT 1"
        ).fetchone()
    _fts_confirmado = row is not None
    return _fts_confirmado
