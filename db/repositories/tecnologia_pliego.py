"""Repository para ``licitacion_tecnologia_pliego`` y la escritura del merge
hacia ``licitaciones``/``licitacion_tecnologia_score`` (TID251: todo el SQL
nuevo de la señal de tecnología por pliego vive aquí, aunque el merge toque
tablas que otros repos también leen -- ``licitacion_tecnologia_pliego`` es la
tabla que esta feature posee).

Plan "categorización alimentada por los pliegos" (2026-08-04): la señal
(keywords o LLM) vive en tabla propia para que ningún paso que reescriba
``licitaciones.ml_*`` (``precompute_ml_tecnologias``, una limpieza manual) la
pierda: el merge la vuelve a aplicar allí donde el resumen ya no la refleja.
``db/upsert.py`` dejó de nulear esas columnas en cada re-scrape el 2026-09-14
(están en ``_LIC_COALESCE_UPDATE_FIELDS``), así que la pasada sin ids de
``list_signals_for_merge`` ya no barre la tabla: acota a lo pendiente o
perdido.

Desde ``v136`` (T3 del plan v2, 2026-09-18) el merge **solo escribe filas de
``licitacion_tecnologia_score``**: ``ml_tecnologias``/``ml_proba_max``/
``ml_tech_principal`` las deriva el trigger ``trg_lts_derivar_ml`` de esa tabla.
Este fichero dejó de ser el sitio donde «los dos lados se escribían desde el
mismo sitio», que es lo que convertía la duplicidad en diseño.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Iterable, Mapping
from typing import Any, NamedTuple, TypedDict

from db.connection import _PgConnAdapter
from db.database import connect, connect_read, now_utc_iso
from db.repositories.base import rows_to_dicts, typed_rows
from db.repositories.documentos import TIPOS_PLIEGO
from db.repositories.examen_nivel1 import TUNE_CON_PLIEGO_SQL
from db.repositories.feedback import FUENTES_HUMANAS
from db.sql_fragments import UNIVERSOS_RETIRADOS
from observability.logging import get_logger

log = get_logger(__name__)

# Sentinel persistido cuando una licitación se puntuó y no dio ninguna
# tecnología por encima del mínimo de hits: sin esta fila, la consulta de
# "pendientes de señal" volvería a seleccionarla en cada corrida para
# siempre (a diferencia de tender_fact_sheets, esta tabla no tiene una fila
# por licitación -- es multi-fila por tecnología). score=0 la deja fuera de
# cualquier merge (PLIEGO_TECH_MIN_SCORE nunca es <= 0) y de las lecturas
# para el endpoint, que la filtran explícitamente.
#
# Público: cualquier lectura de la tabla tiene que excluirlo, y duplicar el
# literal en otro repo es la forma de que un día uno de los dos se olvide.
NO_SIGNAL_SENTINEL = "__no_signal__"
_NO_SIGNAL_SENTINEL = NO_SIGNAL_SENTINEL

# Sentinel del etiquetado por LLM cuando el modelo **sí** afirmó tecnologías
# pero ninguna traía una cita que aparezca en el texto que se le mandó
# (``services.llm_tech_labeling``). Como el anterior, marca la licitación como
# procesada para su ``signal_version`` y con score 0 se queda fuera del merge;
# a diferencia de él, NO dice «ninguna tecnología»: el entrenamiento lo trata
# como fuente que no se pronunció. Guardar ``NO_SIGNAL_SENTINEL`` en su lugar
# convertiría una etiqueta inverificable en un negativo falso.
SIN_EVIDENCIA_SENTINEL = "__sin_evidencia__"

# Marcadores del nivel 1 («¿es TI?», plan de clasificación en tres niveles).
# Viven DENTRO de ``method='llm_metadata'`` -- junto a las familias, como una
# fila más de ``scores`` -- y no en un ``method`` propio: la CHECK
# ``ck_lic_tec_pliego_method`` de la tabla (``v81``) solo admite
# ``'keywords','llm','llm_metadata'`` y hasta F5 no hay migraciones
# (AGENTS.md), así que un ``method`` nuevo (p. ej. ``'llm_es_ti'``) revienta
# cada INSERT con ``CheckViolation`` -- la fila de familias nunca llegaría a
# escribirse y la licitación se reintentaría (y facturaría) en cada corrida.
# Con score 0 nunca pasan el umbral del merge ni el de ningún agregado
# (``PLIEGO_TECH_MIN_SCORE`` nunca es <= 0). La confianza viaja en
# ``evidence_json``. Ver ``TecnologiaPliegoRepository.upsert_signals`` para
# cómo conviven con las familias en la misma fila de ``scores``/misma
# llamada, y ``LicitacionRepository.etiquetas_tecnologia_no_circulares`` para
# cómo un lector los distingue de una tecnología real.
ES_TI_SENTINEL = "__es_ti__"
NO_ES_TI_SENTINEL = "__no_es_ti__"

#: Filas que marcan «procesada» y no son una tecnología. Toda lectura que
#: exponga o agregue tecnologías excluye las cuatro.
SENTINELS: tuple[str, ...] = (
    NO_SIGNAL_SENTINEL,
    SIN_EVIDENCIA_SENTINEL,
    ES_TI_SENTINEL,
    NO_ES_TI_SENTINEL,
)


# Licitaciones cuya respuesta vigente del LLM (``llm_metadata``) dice «no es
# TI»: sus palabras clave del pliego no se funden. El pliego administrativo de
# cualquier contrato nombra «licitación electrónica», «firma electrónica» o
# «copias de seguridad», y el 2026-11-09 eso dejaba 114 licitaciones que el
# LLM descartó (placas solares, obras) con cuatro tecnologías TI cada una.
# Misma versión vigente que ``respuestas_llm_vigentes``, y ``__sin_evidencia__``
# en esa versión anula el marcador (:func:`_respuesta_desde_filas_vigentes`).
# Correlacionada con la licitación de fuera: va por el prefijo de la PK
# ``(licitacion_id, …)`` en vez de ordenar las ~10.000 filas ``llm_metadata``
# en cada merge por ids (uno por ficha del pliego).
def _vetada_por_llm_sql(licitacion_id: str) -> str:
    """Condición SQL «el LLM vigente dice no TI» para la columna dada (un
    alias fijo del código, nunca un dato)."""
    return (
        "(SELECT bool_or(m.tecnologia = '" + NO_ES_TI_SENTINEL + "') "
        "AND NOT bool_or(m.tecnologia = '" + SIN_EVIDENCIA_SENTINEL + "') "
        "FROM licitacion_tecnologia_pliego m "
        f"WHERE m.licitacion_id = {licitacion_id} AND m.method = 'llm_metadata' "
        "AND m.signal_version = ("
        "  SELECT m2.signal_version FROM licitacion_tecnologia_pliego m2 "
        f"  WHERE m2.licitacion_id = {licitacion_id} AND m2.method = 'llm_metadata' "
        "  ORDER BY m2.computed_at DESC, m2.signal_version DESC LIMIT 1"
        ")) IS TRUE"
    )


def confirmada_sql(licitacion_id: str, tecnologia: str) -> str:
    """Condición SQL «la última revisión humana la nombra», de principal o entre las
    secundarias (array JSON). Las dos columnas son alias fijos del código; su único
    parámetro es ``FUENTES_HUMANAS``."""
    return (
        "EXISTS (SELECT 1 FROM ("
        "  SELECT f.tecnologia, f.tecnologias_secundarias FROM ml_feedback f"
        f"  WHERE f.expediente = {licitacion_id} AND f.source = ANY(%s)"
        "  ORDER BY f.created_at DESC, f.id DESC LIMIT 1) h"
        f"  WHERE upper(h.tecnologia) = {tecnologia}"
        f"  OR strpos(upper(h.tecnologias_secundarias), '\"' || {tecnologia} || '\"') > 0)"
    )


def bloquear_licitaciones(conn: _PgConnAdapter, ids: Iterable[str]) -> None:
    """Reserva las licitaciones de un lote antes de leer o escribir sus scores.

    Sin esto, dos escritores a la vez derivan cada uno el resumen sin ver las filas
    del otro, y el segundo borra las etiquetas del primero. En orden, para que dos
    lotes que se solapan se esperen y no se bloqueen entre sí.
    """
    conn.execute(
        "SELECT 1 FROM licitaciones WHERE id_externo = ANY(%s) "
        "ORDER BY id_externo FOR NO KEY UPDATE",
        (list(ids),),
    )


def guardar_scores(
    conn: _PgConnAdapter,
    filas: Iterable[tuple[str, str, float, float]],
    *,
    vaciadas: Iterable[str] = (),
) -> None:
    """Upsert en bloque de ``(licitacion_id, tecnologia, probabilidad, umbral)`` y su resumen.

    ``app.lts_en_lote`` (``v244``) calla el trigger de ``v136`` en lo que queda de
    transacción, y el resumen de todo el lote se deriva aquí de una vez: fila a fila
    recalculaba veintiuna veces el de cada licitación. ``vaciadas`` son las que
    perdieron filas antes en esta transacción. Quien llama ya las tiene todas
    reservadas con :func:`bloquear_licitaciones`. No escribe las que ya no existen ni
    las retiradas del radar: la etiqueta las devolvería.
    """
    # ON CONFLICT no admite dos veces la misma clave en una sentencia: gana la última.
    unicas = list({fila[:2]: fila for fila in filas}.values())
    conn.execute("SET LOCAL app.lts_en_lote = 'on'")
    if unicas:
        conn.execute(
            "INSERT INTO licitacion_tecnologia_score "
            "(licitacion_id, tecnologia, probabilidad, threshold_aplicado, computed_at) "
            "SELECT f.licitacion_id, f.tecnologia, f.probabilidad, f.umbral, %s "
            "FROM unnest(%s::text[], %s::text[], %s::real[], %s::real[]) "
            "AS f(licitacion_id, tecnologia, probabilidad, umbral) "
            "JOIN licitaciones l ON l.id_externo = f.licitacion_id "
            "WHERE l.analysis_universe IS NULL OR l.analysis_universe <> ALL(%s) "
            "ON CONFLICT(licitacion_id, tecnologia) DO UPDATE SET "
            "probabilidad=excluded.probabilidad, "
            "threshold_aplicado=excluded.threshold_aplicado, "
            "computed_at=excluded.computed_at",
            # `computed_at` es texto ISO (v151): un `NOW()` llevaría espacio en vez de `T`.
            (
                now_utc_iso(),
                *(list(columna) for columna in zip(*unicas, strict=True)),
                list(UNIVERSOS_RETIRADOS),
            ),
        )
    conn.execute("SELECT lts_derivar_ml(%s)", ([*vaciadas, *(f[0] for f in unicas)],))


class TechSignal(NamedTuple):
    """Señal detectada para una tecnología: score + evidencia (una de las dos)."""

    score: float
    matched_terms: list[str] | None = None
    evidence: list[dict[str, Any]] | None = None


class RespuestaLlmVigente(TypedDict):
    """La respuesta vigente del LLM para una licitación, tal como la lee
    :meth:`TecnologiaPliegoRepository.respuestas_llm_vigentes`: el nivel 1
    (``None`` si no se pronunció) y las etiquetas afirmadas, ordenadas.

    ``nombradas`` son todas las que mencionó, también con poca confianza o con
    una cita que no se pudo verificar: no bastan para etiquetar, pero callarlas
    y dudarlas no es lo mismo."""

    es_ti: bool | None
    familias: list[str]
    nombradas: list[str]


class SenalPliego(TypedDict):
    """Una fila de :meth:`TecnologiaPliegoRepository.list_for_licitacion`.

    Las fechas son texto ISO y ``matched_terms``/``evidence_json`` JSON sin
    parsear, como están en la tabla.
    """

    tecnologia: str
    method: str
    score: float
    matched_terms: str | None
    evidence_json: str | None
    signal_version: str
    computed_at: str
    merged_at: str | None


class LicitacionPorEtiquetar(TypedDict):
    """La metadata del anuncio con la que el LLM clasifica una licitación."""

    id_externo: str
    titulo: str | None
    descripcion: str | None
    cpv: str | None
    importe: float | None
    organo_contratacion: str | None
    estado: str | None
    fecha_publicacion: str | None


class SenalParaMerge(TypedDict):
    """Una fila de :meth:`TecnologiaPliegoRepository.list_signals_for_merge`."""

    licitacion_id: str
    tecnologia: str
    method: str
    score: float
    matched_terms: str | None
    evidence_json: str | None
    signal_version: str
    merged_at: str | None


class MergeOutcome(NamedTuple):
    """Salida de ``merge_many_with_lock``: lo escrito y lo que falló.

    Ambos van por ``licitacion_id`` para que el llamador pueda emitir los
    eventos de auditoría solo de lo que realmente se persistió y contar los
    fallos sin volver a la BD.
    """

    results: dict[str, dict[str, Any]]
    errors: dict[str, str]


# Licitaciones por transacción del merge por lotes. Acota el tamaño de los
# ``executemany`` y el tiempo que el lote nocturno retiene el lock frente al
# camino incremental de ``pliegos.yml``; el ahorro de viajes ya está hecho a
# partir de unas pocas decenas. Ver ``merge_many_with_lock``.
_MERGE_CHUNK_SIZE = 200

# Clave del advisory lock que serializa el merge consigo mismo. Antes era una
# por licitación (``tenderflow.tech_signal_merge.<id>``); ver el docstring de
# ``merge_many_with_lock`` para por qué ahora es una sola.
_MERGE_LOCK_KEY = "tenderflow.tech_signal_merge"

# ── Muestra estratificada de F2 (spec §3.2, plan de clasificación en tres
# niveles) ───────────────────────────────────────────────────────────────
#
# Clave de estrato: fuente x CPV (48/72/otros) x idioma (proxy por ``ccaa``) x
# si tiene keyword x banda del modelo actual, unidos con ``|`` (p.ej.
# ``pscp|48|ca|kw|alta``). Una sola constante SQL para que
# ``tamanos_estratos_muestra`` y ``list_muestra_pending_llm_signal``
# particionen exactamente igual -- dos copias del mismo CASE divergirían
# tarde o temprano. El regex de CPV es el estilo de
# ``db.repositories.revision_ti._CPV_TI_SQL``; ``ILIKE`` (no ``=``) por si
# ``ccaa`` llega alguna vez en otra capitalización -- en producción (medido
# 2026-09-28) solo se ha visto «Cataluña», pero es texto libre de scraper.
#
# SIN ``%`` literal, bajo ningún concepto: esta constante se empalma dentro
# de las dos consultas de ``list_muestra_pending_llm_signal``/
# ``tamanos_estratos_muestra``, y la primera se ejecuta con un dict de
# parámetros (``c.execute(sql, {...})``). psycopg tokeniza el texto entero en
# busca de placeholders (``%s``/``%b``/``%t``/``%(nombre)s``) antes de mandar
# nada a la red; un ``%`` suelto (p.ej. de un ``LIKE 'placsp%'``) no calza
# ninguna forma reconocida y psycopg 3 lanza ``ProgrammingError`` en el
# primer ``execute`` con quotas no vacías -- lo mismo que ADR-018 documentó
# para ``db/repositories/extraction_runs.py`` (ahí se resolvió escapando a
# ``%%``; aquí, al no hacer falta ``LIKE``, se quita el ``%`` del todo con
# ``starts_with``, que de paso deja de tratar el ``_`` de ``bulk_`` como
# comodín de un carácter).
_ESTRATO_MUESTRA_SQL = (
    "("
    "CASE WHEN l.fuente = 'pscp' THEN 'pscp' "
    "WHEN l.fuente = 'ted' THEN 'ted' "
    "WHEN starts_with(l.fuente, 'placsp') OR starts_with(l.fuente, 'bulk_') THEN 'placsp' "
    "ELSE 'otras' END"
    " || '|' || "
    "CASE WHEN coalesce(l.cpv, '') ~ '(^|[^0-9])48[0-9]{6}' THEN '48' "
    "WHEN coalesce(l.cpv, '') ~ '(^|[^0-9])72[0-9]{6}' THEN '72' "
    "ELSE 'otros' END"
    " || '|' || "
    "CASE WHEN l.ccaa ILIKE 'Cataluña' OR l.ccaa ILIKE 'Baleares' "
    "OR l.ccaa ILIKE 'Comunidad Valenciana' OR l.ccaa ILIKE 'C. Valenciana' THEN 'ca' "
    "WHEN l.ccaa ILIKE 'País Vasco' OR l.ccaa ILIKE 'Navarra' THEN 'eu' "
    "WHEN l.ccaa ILIKE 'Galicia' THEN 'gl' "
    "ELSE 'es' END"
    " || '|' || "
    "CASE WHEN coalesce(l.tecnologia, '') <> '' THEN 'kw' ELSE 'sin_kw' END"
    " || '|' || "
    "CASE WHEN l.ml_proba IS NULL THEN 'sin_modelo' "
    "WHEN l.ml_proba < 0.3 THEN 'baja' "
    "WHEN l.ml_proba <= 0.7 THEN 'media' "
    "ELSE 'alta' END"
    ")"
)

# Las dos consultas de la muestra recorren ``licitaciones`` entera (872 MB de
# heap, ~5-15 s medidos en producción) para rankear/agrupar TODAS las filas:
# muy por encima del ``DB_STATEMENT_TIMEOUT_MS`` general (30 s). Son
# manuales y puntuales -- nada del camino diario las llama -- así que se les
# da un techo propio y generoso en vez de tocar el ajuste global.
_MUESTRA_STATEMENT_TIMEOUT_MS = 120_000


def _filas_a_escribir(
    scores: dict[str, TechSignal], *, sin_evidencia: bool
) -> dict[str, TechSignal]:
    """Qué filas persiste ``upsert_signals`` para una corrida: ``scores`` tal
    cual -- familias y, si el llamador lo metió ahí, el marcador de nivel 1
    (``ES_TI_SENTINEL``/``NO_ES_TI_SENTINEL``) -- más el sentinel que
    corresponda cuando hace falta uno. Pura a propósito: es la pieza que
    decide qué se escribe, separada de cómo se escribe, y se puede probar
    sin BD.

    ``sin_evidencia`` añade ``SIN_EVIDENCIA_SENTINEL`` **además** de lo que
    ya traiga ``scores``: el marcador de nivel 1, si lo hay, no lo tapa --
    son respuestas independientes (una sobre si las familias sostuvieron su
    cita, otra sobre si el contrato es TI). Sin ``sin_evidencia`` y con
    ``scores`` vacío del todo (ni familias ni marcador) se añade
    ``NO_SIGNAL_SENTINEL``: el comportamiento heredado de "esta licitación
    no tiene nada que reportar". Con cualquier fila ya presente, familia o
    marcador, no hace falta ``NO_SIGNAL_SENTINEL`` y no se añade.
    """
    filas = dict(scores)
    if sin_evidencia:
        filas[SIN_EVIDENCIA_SENTINEL] = TechSignal(score=0.0)
    elif not filas:
        filas[_NO_SIGNAL_SENTINEL] = TechSignal(score=0.0)
    return filas


def etiqueta_vetada_por_llm(
    tecnologia: str,
    respuesta: RespuestaLlmVigente | None,
    keywords: str | None,
    humana: str | None,
) -> bool:
    """¿Descarta la respuesta vigente del LLM una etiqueta del clasificador?

    Los dos leen el mismo anuncio y el clasificador aprende del LLM, así que en
    desacuerdo manda el LLM: en una «no TI» sobra toda etiqueta; en el resto, la
    que no nombró, salvo que también la vieran las palabras clave del anuncio
    (``keywords``, el CSV de ``licitaciones.tecnologia``), donde son dos fuentes
    contra una. Sin respuesta, o con una sin evidencia, no veta nada, y nunca lo
    que confirmó una persona (``humana``, el CSV de
    ``LicitacionRepository.familias_humanas``). El 2026-12-25 eran 209 y 253
    etiquetas vigentes.
    """
    if respuesta is None or (respuesta["es_ti"] is None and not respuesta["familias"]):
        return False
    if tecnologia in respuesta["nombradas"] or tecnologia in (humana or "").split(","):
        return False
    return respuesta["es_ti"] is False or tecnologia not in (keywords or "").split(",")


def _respuesta_desde_filas_vigentes(
    filas: list[tuple[str, float]], *, min_score: float
) -> RespuestaLlmVigente:
    """Post-procesa las filas ``(tecnologia, score)`` de la versión vigente
    de ``llm_metadata`` de UNA licitación en la respuesta que compara
    :func:`services.ml.acuerdo_llm.medir_acuerdo`. Pura -- sin BD -- para
    poder probarla sin Postgres; es la pieza que
    :meth:`TecnologiaPliegoRepository.respuestas_llm_vigentes` aplica por
    licitación.

    Regla de ``SIN_EVIDENCIA_SENTINEL``: si esa versión lo trae, el LLM no
    se pronunció en NINGÚN nivel para esta llamada -- ``es_ti`` sale
    ``None`` y ``familias`` queda vacía, aunque la misma versión también
    traiga el marcador de nivel 1 o una familia con score suficiente. Es la
    misma regla que ``LicitacionRepository.etiquetas_tecnologia_no_circulares``
    aplica para las etiquetas de entrenamiento del clasificador: el informe
    de acuerdo certifica las etiquetas que el entrenamiento usa de verdad, y
    ``scheduler/jobs/llm_tech_labeling.py`` no escribe feedback para las
    licitaciones ``sin_evidencia`` (las excluye de ``clasificadas``) -- si
    esta función las contara igual, certificaría un acuerdo sobre etiquetas
    que el entrenamiento nunca usa. ``_filas_a_escribir`` documenta que el
    marcador "no tapa" a ``sin_evidencia`` desde el punto de vista de quién
    escribe (son respuestas independientes ahí); esta función no puede
    apoyarse en que hoy nunca convivan con una familia real -- por diseño,
    pueden.

    Sin ``SIN_EVIDENCIA_SENTINEL``: ``es_ti`` sale del marcador
    (``ES_TI_SENTINEL``/``NO_ES_TI_SENTINEL``, ``None`` si ninguno está en
    ``filas``); ``familias``, de las filas no-sentinel con
    ``score >= min_score``, ordenadas.
    """
    tecnologias_presentes = {tecnologia for tecnologia, _score in filas}
    if SIN_EVIDENCIA_SENTINEL in tecnologias_presentes:
        return {"es_ti": None, "familias": [], "nombradas": []}

    es_ti: bool | None = None
    familias: list[str] = []
    nombradas = sorted(tecnologias_presentes - set(SENTINELS))
    for tecnologia, score in filas:
        if tecnologia == ES_TI_SENTINEL:
            es_ti = True
        elif tecnologia == NO_ES_TI_SENTINEL:
            es_ti = False
        elif tecnologia not in SENTINELS and score >= min_score:
            familias.append(tecnologia)
    return {"es_ti": es_ti, "familias": sorted(familias), "nombradas": nombradas}


def es_ti_de_version_vigente(tecnologias: Iterable[str]) -> bool | None:
    """El ``es_ti`` del LLM a partir de las ``tecnologia`` de su versión vigente
    de ``llm_metadata``, con la regla de :func:`_respuesta_desde_filas_vigentes`
    (``__sin_evidencia__`` = no se pronunció). Es la que lee el modelo de nivel
    1 (``db.repositories.ml_dataset.filas_etiquetadas_nivel1``): el informe de
    acuerdo certifica justo las etiquetas que ese entrenamiento usa.
    """
    filas = [(str(t), 0.0) for t in tecnologias]
    return _respuesta_desde_filas_vigentes(filas, min_score=float("inf"))["es_ti"]


class TecnologiaPliegoRepository:
    def upsert_signals(
        self,
        licitacion_id: str,
        *,
        method: str,
        signal_version: str,
        scores: dict[str, TechSignal],
        sin_evidencia: bool = False,
    ) -> int:
        """Upsert de las señales ``method`` vigentes de una licitación.

        ``ON CONFLICT ... DO UPDATE`` preserva ``merged_at`` de una fila ya
        fusionada (no está en el SET), así que una re-puntuación que
        redetecta la misma tecnología a un score distinto NO reabre su
        ventana de "pendiente de fusionar" ni duplica el evento de auditoría
        en ``domain_events`` -- un DELETE+INSERT ciego rompía esto porque el
        INSERT siempre deja ``merged_at`` en NULL. Solo se borran las
        tecnologías que esta corrida YA NO detecta, para no acumular
        obsoletas.

        ``scores`` puede traer, además de las familias, el marcador de nivel
        1 (``ES_TI_SENTINEL``/``NO_ES_TI_SENTINEL``, plan de clasificación en
        tres niveles) que ``scheduler/jobs/llm_tech_labeling.py`` mete en el
        mismo dict antes de llamar: viven en este ``method`` porque la CHECK
        ``ck_lic_tec_pliego_method`` no admite uno propio sin migración
        (F5), y el DELETE de arriba borra por ``method`` -- familias y
        marcador tienen que ir en la MISMA llamada o la del marcador
        borraría la de familias (o al revés). Ver :func:`_filas_a_escribir`
        para el resto de vacío/``sin_evidencia``.
        """
        now = now_utc_iso()
        filas = _filas_a_escribir(scores, sin_evidencia=sin_evidencia)
        techs = list(filas.keys())
        rows: list[tuple[str, str, str, float, str | None, str | None, str, str]] = [
            (
                licitacion_id,
                tech,
                method,
                signal.score,
                json.dumps(signal.matched_terms, ensure_ascii=False)
                if signal.matched_terms is not None
                else None,
                json.dumps(signal.evidence, ensure_ascii=False)
                if signal.evidence is not None
                else None,
                signal_version,
                now,
            )
            for tech, signal in filas.items()
        ]

        with connect() as c:
            placeholders = ",".join("%s" for _ in techs)
            c.execute(
                "DELETE FROM licitacion_tecnologia_pliego "
                f"WHERE licitacion_id = %s AND method = %s AND tecnologia NOT IN ({placeholders})",
                (licitacion_id, method, *techs),
            )
            c.executemany(
                "INSERT INTO licitacion_tecnologia_pliego "
                "(licitacion_id, tecnologia, method, score, matched_terms, "
                "evidence_json, signal_version, computed_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s) "
                "ON CONFLICT(licitacion_id, tecnologia, method) DO UPDATE SET "
                "score=excluded.score, matched_terms=excluded.matched_terms, "
                "evidence_json=excluded.evidence_json, signal_version=excluded.signal_version, "
                "computed_at=excluded.computed_at",
                rows,
            )
        return len(scores)

    def list_licitaciones_pending_signal(
        self, *, signal_version: str, method: str = "keywords", limit: int = 500
    ) -> list[str]:
        """Licitaciones con al menos un documento ``extracted`` y sin señal
        ``method`` vigente (inexistente o de una ``signal_version`` distinta
        -- un bump del filtro de keywords reprocesa el universo), o con un
        documento extraído después de su señal. La cola de descarga baja el
        PCAP y el PPT antes que los anexos, y un documento llega también bajo
        demanda o con una rectificación: sin esto, la señal se quedaba con lo
        que hubiera la primera noche.

        Primero lo que no se ha puntuado nunca, luego lo que tiene un documento más nuevo que
        su señal y al final el repaso, por la señal más antigua: repasarlo todo son semanas, y
        lo que acaba de entrar no puede esperar detrás."""
        with connect_read() as c:
            rows = c.execute(
                "WITH senal AS ("
                "  SELECT licitacion_id, max(computed_at) AS computed_at "
                "  FROM licitacion_tecnologia_pliego WHERE method = %s GROUP BY licitacion_id"
                ") "
                "SELECT d.licitacion_id FROM documentos d LEFT JOIN senal s USING (licitacion_id) "
                # Un acta extraída no es pliego: no da señal tecnológica (spec
                # de las puntuaciones del acta, §3.3).
                "WHERE d.status = 'extracted' AND d.tipo <> 'acta' AND d.retirado_at IS NULL "
                "AND NOT EXISTS ("
                "  SELECT 1 FROM licitacion_tecnologia_pliego p "
                "  WHERE p.licitacion_id = d.licitacion_id AND p.method = %s "
                "  AND p.signal_version = %s "
                # Texto ISO de now_utc_iso() en los dos lados: se comparan como texto.
                "  AND p.computed_at >= coalesce(d.fetched_at, '')"
                ") "
                "GROUP BY d.licitacion_id, s.computed_at "
                "ORDER BY s.computed_at IS NOT NULL, "
                "  coalesce(max(d.fetched_at), '') <= s.computed_at, "
                "  s.computed_at, d.licitacion_id LIMIT %s",
                (method, method, signal_version, max(1, min(int(limit), 2000))),
            ).fetchall()
            return [str(row[0]) for row in rows]

    def heredar_version(
        self, *, vieja: str, nueva: str, quitadas: Iterable[tuple[str, str]]
    ) -> int:
        """Da por vigente la señal ``keywords`` a la que quitar esas palabras no le cambia nada.

        ``quitadas``: ``(tecnologia, palabra en minúsculas)``. Solo queda por volver a puntuar
        lo que las lleva en ``matched_terms``. No se entera de una tecnología que no llegó al
        mínimo por casar la palabra quitada y que llegaría con otra más corta.
        """
        pares = list(quitadas)
        with connect() as c:
            cur = c.execute(
                "UPDATE licitacion_tecnologia_pliego p SET signal_version = %s "
                "WHERE p.method = 'keywords' AND p.signal_version = %s AND NOT EXISTS ("
                "  SELECT 1 FROM licitacion_tecnologia_pliego q "
                "  JOIN unnest(%s::text[], %s::text[]) AS u(tecnologia, palabra) "
                "    ON u.tecnologia = q.tecnologia "
                "    AND jsonb_exists(q.matched_terms::jsonb, u.palabra) "
                "  WHERE q.licitacion_id = p.licitacion_id AND q.method = 'keywords')",
                (nueva, vieja, [t for t, _ in pares], [k for _, k in pares]),
            )
            return int(cur.rowcount or 0)

    def licitaciones_con_senal_obsoleta(
        self,
        *,
        signal_version: str,
        min_score: float,
        shard: int = 0,
        shards: int = 1,
        limit: int = 500,
    ) -> list[str]:
        """Licitaciones con alguna señal ``keywords`` fundible de otra versión.

        Fundible = ``score >= min_score``: las únicas señales viejas que pueden
        haber dejado etiquetas en ``licitacion_tecnologia_score``. Es el lote
        que ``scripts/medir_etiquetas_tecnologia.py recalcular`` re-puntúa
        antes de rehacer esa tabla; el resto de pendientes las re-puntúa el
        cron de ``pliegos.yml`` sin prisa. ``shard``/``shards`` reparten el
        trabajo entre jobs en paralelo por hash del id.
        """
        with connect_read() as c:
            rows = c.execute(
                "SELECT DISTINCT p.licitacion_id FROM licitacion_tecnologia_pliego p "
                "WHERE p.method = 'keywords' AND p.signal_version <> %s "
                "AND p.score >= %s AND p.tecnologia <> ALL(%s) "
                "AND mod(hashtext(p.licitacion_id)::bigint + 2147483648, %s) = %s "
                "ORDER BY p.licitacion_id LIMIT %s",
                (
                    signal_version,
                    min_score,
                    list(SENTINELS),
                    max(1, int(shards)),
                    int(shard),
                    max(1, min(int(limit), 2000)),
                ),
            ).fetchall()
            return [str(row[0]) for row in rows]

    def list_metadata_pending_llm_signal(
        self,
        *,
        prefijo_version: str,
        method: str = "llm_metadata",
        limit: int = 200,
        solo_examen: bool = False,
    ) -> list[LicitacionPorEtiquetar]:
        """Licitaciones sin señal ``method`` vigente, con la metadata que basta
        para clasificarlas.

        A diferencia de ``list_licitaciones_pending_signal``, no exige
        documentos: el etiquetado por LLM sobre metadata solo lee el anuncio,
        así que el universo es toda la tabla ``licitaciones``. Devuelve las
        filas completas (no solo los ids) para que el job no haga un N+1
        contra el repo de licitaciones.

        Las más recientes primero: el valor de negocio está en el flujo
        entrante, y el backlog histórico se drena por detrás lote a lote.

        Pendiente = sin fila de este ``method`` cuya ``signal_version`` empiece por
        ``prefijo_version`` (la pregunta, sin el modelo que respondió), incluidos
        los sentinels -- una licitación que el LLM ya declaró "sin tecnología"
        (``NO_SIGNAL_SENTINEL``) o cuyas etiquetas no sostuvieron su cita
        (``SIN_EVIDENCIA_SENTINEL``) cuenta como procesada y no se reintenta
        hasta que cambie la pregunta.

        Con ``solo_examen``, solo las del examen de «¿es TI?» que juzgan a estas mismas
        etiquetas (ADR-045).
        """
        del_examen = f"{TUNE_CON_PLIEGO_SQL} AND " if solo_examen else ""
        with connect_read() as c:
            cur = c.execute(
                "SELECT l.id_externo, l.titulo, l.descripcion, l.cpv, l.importe, "
                "l.organo_contratacion, l.estado, l.fecha_publicacion "
                "FROM licitaciones l "
                f"WHERE {del_examen}NOT EXISTS ("
                "  SELECT 1 FROM licitacion_tecnologia_pliego p "
                "  WHERE p.licitacion_id = l.id_externo AND p.method = %s "
                "  AND starts_with(p.signal_version, %s)"
                ") "
                "ORDER BY l.fecha_publicacion DESC NULLS LAST, l.id_externo "
                "LIMIT %s",
                (method, prefijo_version, max(1, min(int(limit), 5000))),
            )
            return typed_rows(LicitacionPorEtiquetar, rows_to_dicts(cur))

    def tamanos_estratos_muestra(self) -> dict[str, int]:
        """Tamaño de cada estrato de la muestra F2 (spec §3.2) sobre TODA
        ``licitaciones`` -- entrada de :func:`services.ml.muestra_estratificada.
        repartir_cuotas`. Manual y puntual: nada del camino diario la llama.
        Ver :data:`_MUESTRA_STATEMENT_TIMEOUT_MS` para el porqué del techo.
        """
        with connect_read(statement_timeout_ms=_MUESTRA_STATEMENT_TIMEOUT_MS) as c:
            cur = c.execute(
                f"SELECT {_ESTRATO_MUESTRA_SQL} AS estrato, count(*) FROM licitaciones l GROUP BY 1"
            )
            return {str(fila[0]): int(fila[1]) for fila in cur.fetchall()}

    def list_muestra_pending_llm_signal(
        self,
        *,
        cuotas: Mapping[str, int],
        semilla: str,
        prefijo_version: str,
        method: str = "llm_metadata",
    ) -> list[LicitacionPorEtiquetar]:
        """La muestra estratificada de F2 (spec §3.2), acotada a lo pendiente.

        Selección determinista dentro de cada estrato: ``row_number() OVER
        (PARTITION BY estrato ORDER BY md5(id_externo || semilla))``, cortada
        en la cuota de ese estrato (``cuotas``, calculada por
        :func:`services.ml.muestra_estratificada.repartir_cuotas` sobre
        :meth:`tamanos_estratos_muestra`). Con la misma ``semilla`` el
        universo seleccionado es siempre el mismo, así que relanzar esta
        función tras un corte (presupuesto, error de red) continúa sobre el
        mismo conjunto en vez de sortear uno nuevo.

        Lo ya respondido se descarta **después** de rankear, no antes: si se
        excluyera antes, un estrato ya parcialmente procesado dejaría entrar
        licitaciones nuevas al hueco libre y el universo de la muestra se
        movería corrida a corrida. Aquí, en cambio, cada corrida solo reduce
        lo pendiente del mismo conjunto fijo -- es lo que hace resumible el
        drenado manual.

        Barrido acotado a lo necesario: la CTE ``claves`` solo lee el id y las
        columnas que la clave de estrato usa (fuente, cpv, ccaa, tecnologia,
        ml_proba); el ``JOIN`` contra ``licitaciones`` para traer
        ``titulo``/``descripcion`` va DESPUÉS de rankear y cortar por cuota,
        así que solo toca las (pocas) filas ya seleccionadas -- nunca la tabla
        entera. Aun así, el ``row_number()`` recorre toda ``licitaciones`` una
        vez (no hay forma de rankear sin hacerlo); de ahí el techo generoso de
        :data:`_MUESTRA_STATEMENT_TIMEOUT_MS`.

        Devuelve la MISMA forma de fila que :meth:`list_metadata_pending_llm_signal`,
        para que el bucle del job no tenga que distinguir de dónde vino el
        lote. Orden determinista: estrato y luego rango.
        """
        if not cuotas:
            return []
        with connect_read(statement_timeout_ms=_MUESTRA_STATEMENT_TIMEOUT_MS) as c:
            cur = c.execute(
                "WITH claves AS ("
                f"  SELECT l.id_externo, {_ESTRATO_MUESTRA_SQL} AS estrato "
                "  FROM licitaciones l"
                "), cupos AS ("
                "  SELECT * FROM unnest(%(estratos)s::text[], %(cuotas)s::int[]) "
                "  AS u(estrato, cuota)"
                "), rankeadas AS ("
                "  SELECT k.id_externo, k.estrato, "
                "         row_number() OVER ("
                "           PARTITION BY k.estrato ORDER BY md5(k.id_externo || %(semilla)s)"
                "         ) AS rango "
                "  FROM claves k"
                "), seleccionadas AS ("
                "  SELECT r.id_externo, r.estrato, r.rango "
                "  FROM rankeadas r "
                "  JOIN cupos q ON q.estrato = r.estrato "
                "  WHERE r.rango <= q.cuota"
                ") "
                "SELECT l.id_externo, l.titulo, l.descripcion, l.cpv, l.importe, "
                "l.organo_contratacion, l.estado, l.fecha_publicacion "
                "FROM seleccionadas s "
                "JOIN licitaciones l ON l.id_externo = s.id_externo "
                "WHERE NOT EXISTS ("
                "  SELECT 1 FROM licitacion_tecnologia_pliego p "
                "  WHERE p.licitacion_id = l.id_externo AND p.method = %(method)s "
                "  AND starts_with(p.signal_version, %(prefijo_version)s)"
                ") "
                "ORDER BY s.estrato, s.rango",
                {
                    "estratos": list(cuotas.keys()),
                    "cuotas": [int(v) for v in cuotas.values()],
                    "semilla": semilla,
                    "method": method,
                    "prefijo_version": prefijo_version,
                },
            )
            return typed_rows(LicitacionPorEtiquetar, rows_to_dicts(cur))

    def list_signals_for_merge(
        self, *, min_score: float, licitacion_ids: list[str] | None = None
    ) -> list[SenalParaMerge]:
        """Filas de señal candidatas al merge (``score >= min_score``).

        Con ``licitacion_ids``, cubre exactamente esas licitaciones (tras
        puntuar un lote nuevo: el llamador ya decidió el lote). Sin acotar,
        cubre solo las licitaciones que **necesitan** el merge, no todas:

        - con alguna señal aún sin ``merged_at`` (primera fusión), o
        - cuyo resumen ML (``ml_tecnologias``/``ml_proba_max``/
          ``ml_tech_principal``) está a NULL o no contiene la tecnología de
          la señal -- el resumen perdió lo que ya se fusionó (un
          ``precompute_ml_tecnologias(force=True)``, una limpieza manual) y
          hay que repararlo, o
        - donde lo que el LLM leyó en el anuncio pesa menos que su score: el mismo
          ``force=True`` deja la etiqueta, porque también la pone el clasificador,
          pero con el peso de este, y de él sale la principal.
          shortcut: no mira el peso de las palabras del pliego ni el de la ficha,
          hacerlo si se ve una principal mal elegida por eso.

        Hasta 2026-09-14 era un barrido de toda la tabla cada 4 h, porque
        ``db/upsert.py`` nuleaba las columnas ML en cada re-ingesta y este
        merge era lo que las curaba; con las columnas protegidas por COALESCE
        la pasada sin ids no tiene nada que sanar en la inmensa mayoría de
        las corridas, y este predicado es lo que lo hace visible (ver
        ``licitaciones_reparadas`` en ``services.tech_signal.merge_doc_signals``).

        Devuelve TODAS las filas (``score >= min_score``) de cada licitación
        candidata, no solo la fila pendiente: el merge recalcula el resumen
        de la licitación entera, y con una fila de menos daría un CSV distinto
        al del barrido completo. Un solo viaje a la BD en ambos caminos.

        Los ``SENTINELS`` se excluyen explícitamente en los dos caminos, y no
        solo por su score 0: un ``PLIEGO_TECH_MIN_SCORE=0`` por entorno
        bastaría para fusionar ``__es_ti__`` en ``ml_tecnologias``.

        Tampoco entran, por los dos caminos, las palabras clave de una
        licitación que el LLM declaró «no TI» (:func:`_vetada_por_llm_sql`). En el
        camino sin ids es lo que evita que la pasada de cada 4 h vea esa señal
        fuera del resumen y la «repare» sin fin; deshacer lo que ya se fundió
        antes de la respuesta es cosa de
        :meth:`licitaciones_con_etiquetas_vetadas`.
        """
        sentinels = list(SENTINELS)
        params: list[object] = [min_score, sentinels]
        if licitacion_ids:
            placeholders = ",".join("%s" for _ in licitacion_ids)
            extra = f" AND p.licitacion_id IN ({placeholders})"
            params.extend(licitacion_ids)
        else:
            # ``string_to_array`` y no ``LIKE``: la pertenencia al CSV es
            # exacta (``SAP`` no "está" en ``SAP_BW``) y no hay comodines que
            # escapar. Con ``ml_tecnologias`` a NULL el ``= ANY`` da NULL y la
            # rama ``IS NULL`` anterior ya la ha seleccionado.
            extra = (
                " AND p.licitacion_id IN ("
                "  SELECT q.licitacion_id FROM licitacion_tecnologia_pliego q"
                "  JOIN licitaciones l ON l.id_externo = q.licitacion_id"
                "  WHERE q.score >= %s AND q.tecnologia <> ALL(%s)"
                "  AND NOT (q.method = 'keywords' AND "
                + _vetada_por_llm_sql("q.licitacion_id")
                + ")"
                "  AND ("
                "    q.merged_at IS NULL"
                "    OR l.ml_tecnologias IS NULL"
                "    OR l.ml_proba_max IS NULL"
                "    OR l.ml_tech_principal IS NULL"
                "    OR NOT (q.tecnologia = ANY(string_to_array(l.ml_tecnologias, ',')))"
                # ``::real`` como la columna: sin él, 0.95 nunca llegaría a 0.95.
                "    OR (q.method = 'llm_metadata' AND EXISTS ("
                "      SELECT 1 FROM licitacion_tecnologia_score s"
                "      WHERE s.licitacion_id = q.licitacion_id AND s.tecnologia = q.tecnologia"
                "      AND s.probabilidad < q.score::real))"
                "  )"
                ")"
            )
            params.extend([min_score, sentinels])
        with connect_read() as c:
            cur = c.execute(
                "SELECT p.licitacion_id, p.tecnologia, p.method, p.score, p.matched_terms, "
                "p.evidence_json, p.signal_version, p.merged_at "
                "FROM licitacion_tecnologia_pliego p "
                f"WHERE p.score >= %s AND p.tecnologia <> ALL(%s){extra} "
                "AND NOT (p.method = 'keywords' AND "
                + _vetada_por_llm_sql("p.licitacion_id")
                + ") ORDER BY p.licitacion_id",
                params,
            )
            return typed_rows(SenalParaMerge, rows_to_dicts(cur))

    def licitaciones_con_etiquetas_vetadas(self, *, min_score: float) -> list[str]:
        """Licitaciones que llevan en ``ml_tecnologias`` una tecnología que la
        respuesta vigente del LLM descarta (:func:`etiqueta_vetada_por_llm`) y
        que ninguna señal del pliego sostiene.

        El merge no borra nunca, y lo habitual es que el clasificador y las
        palabras clave del pliego lleguen antes que el LLM. Las que salen aquí
        hay que volver a puntuarlas (``precompute_ml_tecnologias`` aplica el
        mismo veto) y fundir de nuevo
        (``services.tech_signal.deshacer_etiquetas_vetadas``).

        Una tecnología que otra señal del pliego (la ficha, el propio LLM)
        también sostiene no cuenta: el merge la repone, y la licitación
        volvería a salir en cada pasada. Las palabras clave del pliego la
        sostienen salvo en una «no TI», igual que en
        :meth:`list_signals_for_merge`.
        """
        sentinels = list(SENTINELS)
        with connect_read() as c:
            cur = c.execute(
                "WITH vigente AS ("
                "  SELECT DISTINCT ON (licitacion_id) licitacion_id, signal_version"
                "  FROM licitacion_tecnologia_pliego WHERE method = 'llm_metadata'"
                "  ORDER BY licitacion_id, computed_at DESC, signal_version DESC"
                "), respuesta AS ("
                "  SELECT p.licitacion_id, bool_or(p.tecnologia = %s) AS no_ti,"
                "         array_agg(p.tecnologia)"
                "           FILTER (WHERE p.tecnologia <> ALL(%s)) AS nombradas"
                "  FROM vigente v JOIN licitacion_tecnologia_pliego p"
                "    ON p.licitacion_id = v.licitacion_id AND p.method = 'llm_metadata'"
                "   AND p.signal_version = v.signal_version"
                "  GROUP BY p.licitacion_id"
                "  HAVING NOT bool_or(p.tecnologia = %s)"
                "     AND bool_or(p.tecnologia = ANY(%s)"
                "                 OR (p.score >= %s AND p.tecnologia <> ALL(%s)))"
                ") "
                "SELECT DISTINCT r.licitacion_id FROM respuesta r "
                "JOIN licitaciones l ON l.id_externo = r.licitacion_id "
                "CROSS JOIN LATERAL unnest(string_to_array(l.ml_tecnologias, ',')) AS t(tecnologia) "
                "WHERE t.tecnologia <> ALL(COALESCE(r.nombradas, '{}')) "
                "AND (r.no_ti"
                "     OR t.tecnologia <> ALL(string_to_array(COALESCE(l.tecnologia, ''), ','))) "
                "AND NOT EXISTS (SELECT 1 FROM licitacion_tecnologia_pliego o "
                "  WHERE o.licitacion_id = r.licitacion_id AND o.tecnologia = t.tecnologia "
                "  AND o.score >= %s AND (o.method <> 'keywords' OR NOT r.no_ti)) "
                f"AND NOT {confirmada_sql('r.licitacion_id', 't.tecnologia')} "
                "ORDER BY r.licitacion_id",
                (
                    NO_ES_TI_SENTINEL,
                    sentinels,
                    SIN_EVIDENCIA_SENTINEL,
                    [ES_TI_SENTINEL, NO_ES_TI_SENTINEL],
                    min_score,
                    sentinels,
                    min_score,
                    list(FUENTES_HUMANAS),
                ),
            )
            return [str(row[0]) for row in cur.fetchall()]

    def licitaciones_con_etiquetas_sin_senal(self, *, min_score: float, limite: int) -> list[str]:
        """Licitaciones con una etiqueta que puso el pliego y que, al volver a puntuarlo,
        ya no sostiene ninguna señal: su palabra se apagó, el documento cambió o la ficha
        se releyó (``llm``) y ya no la nombra.

        Lo que puso el pliego lleva su mínimo como umbral. Un modelo puede usar el mismo,
        y por eso solo cuentan las filas anteriores a la última lectura del pliego: rehacer
        una la saca de aquí, la deje como estaba o no.

        ``MATERIALIZED`` porque Postgres espera muchas menos filas con ese umbral de las
        que hay y, para no ordenarlas, recorría por índice los millones de la tabla.
        """
        with connect_read() as c:
            filas = c.execute(
                "WITH s AS MATERIALIZED ("
                "  SELECT licitacion_id, tecnologia, computed_at FROM licitacion_tecnologia_score "
                "  WHERE threshold_aplicado = %s::real AND probabilidad >= threshold_aplicado) "
                "SELECT DISTINCT s.licitacion_id FROM s "
                "WHERE EXISTS (SELECT 1 FROM licitacion_tecnologia_pliego k "
                "  WHERE k.licitacion_id = s.licitacion_id AND k.method IN ('keywords', 'llm') "
                "  AND k.computed_at > s.computed_at) "
                "AND NOT EXISTS (SELECT 1 FROM licitacion_tecnologia_pliego p "
                "  WHERE p.licitacion_id = s.licitacion_id AND p.tecnologia = s.tecnologia "
                "  AND p.score >= %s) "
                f"AND NOT {confirmada_sql('s.licitacion_id', 's.tecnologia')} "
                "ORDER BY s.licitacion_id LIMIT %s",
                (min_score, min_score, list(FUENTES_HUMANAS), limite),
            ).fetchall()
        return [str(f[0]) for f in filas]

    def posibles_sin_mencion(
        self,
        tecnologia: str,
        *,
        mencion: str,
        max_paginas: int,
        limite: int,
        licitacion_ids: list[str] | None = None,
    ) -> dict[str, str]:
        """``{licitacion: anuncio}`` de las que no nombran ``tecnologia`` en ningún sitio.

        ``mencion`` es una regex amplia y el anuncio, el título, la descripción y los lotes.
        Sin ``licitacion_ids`` se miran las que llevan la etiqueta, cada día otras. Todo lo
        que deja en duda el texto las saca: sin pliego técnico leído, con otro documento del
        pliego sin leer o sin páginas, con una pasada por OCR, sin una letra, o con el
        documento cortado por su tope de páginas.
        """
        with connect_read(statement_timeout_ms=_MUESTRA_STATEMENT_TIMEOUT_MS) as c:
            filas = c.execute(
                "WITH c AS MATERIALIZED ("
                "  SELECT l.id_externo, a.anuncio FROM licitaciones l "
                "  CROSS JOIN LATERAL (SELECT concat_ws(E'\\n', l.titulo, l.descripcion, ("
                "    SELECT string_agg(o.titulo, E'\\n') FROM lotes o "
                "    WHERE o.licitacion_id = l.id_externo)) AS anuncio) a "
                "  WHERE CASE WHEN %(ids)s::text[] IS NULL "
                "    THEN %(tec)s = ANY(string_to_array(l.ml_tecnologias, ',')) "
                "    ELSE l.id_externo = ANY(%(ids)s) END "
                "  AND a.anuncio !~* %(mencion)s "
                "  AND EXISTS (SELECT 1 FROM documentos d WHERE d.licitacion_id = l.id_externo "
                "    AND d.tipo = 'technical' AND d.retirado_at IS NULL) "
                "  AND NOT EXISTS (SELECT 1 FROM documentos d WHERE d.licitacion_id = l.id_externo "
                "    AND d.tipo = ANY(%(tipos)s) AND d.retirado_at IS NULL "
                "    AND d.status <> 'extracted') "
                "  ORDER BY md5(l.id_externo || current_date::text) LIMIT %(limite)s"
                ") "
                "SELECT c.id_externo, c.anuncio FROM c WHERE NOT EXISTS ("
                "  SELECT 1 FROM documentos d "
                "  LEFT JOIN documento_pages dp ON dp.documento_id = d.id "
                "  WHERE d.licitacion_id = c.id_externo AND d.tipo = ANY(%(tipos)s) "
                "  AND d.retirado_at IS NULL AND (dp.documento_id IS NULL OR dp.ocr OR dp.page_number >= %(max_paginas)s "
                "    OR dp.texto !~ '[[:alpha:]]' OR dp.texto ~* %(mencion)s))",
                {
                    "ids": licitacion_ids,
                    "tec": tecnologia,
                    "mencion": mencion,
                    "tipos": list(TIPOS_PLIEGO),
                    "limite": limite,
                    "max_paginas": max_paginas,
                },
            ).fetchall()
        return {str(i): str(anuncio) for i, anuncio in filas}

    def anular_senales_llm(self, tecnologia: str, licitacion_ids: list[str]) -> None:
        """Deja a cero lo que dijo un modelo de ``tecnologia``: el merge no la repone."""
        with connect() as c:
            c.execute(
                "UPDATE licitacion_tecnologia_pliego SET score = 0 "
                "WHERE licitacion_id = ANY(%s) AND tecnologia = %s AND method <> 'keywords'",
                (licitacion_ids, tecnologia),
            )

    def stamp_merged(self, rows: list[tuple[str, str, str]], *, merged_at: str) -> None:
        """Marca ``merged_at`` la primera vez. Sirve para dos cosas: dedupe
        del evento de auditoría (una fila estampada no reemite) y, desde
        2026-09-14, primera mitad del predicado de candidatas de
        ``list_signals_for_merge`` sin ids (una fila sin estampar siempre
        entra). No decide si el merge se aplica: para una licitación
        seleccionada el merge recalcula siempre, estampada o no."""
        if not rows:
            return
        with connect() as c:
            c.executemany(
                "UPDATE licitacion_tecnologia_pliego SET merged_at = %s "
                "WHERE licitacion_id = %s AND tecnologia = %s AND method = %s "
                "AND merged_at IS NULL",
                [(merged_at, lic, tech, method) for (lic, tech, method) in rows],
            )

    def list_for_licitacion(self, licitacion_id: str) -> list[SenalPliego]:
        """Señales (todas, cualquier score) de una licitación para el
        endpoint de detalle -- excluye los sentinels (``SENTINELS``): la ruta
        crea una entrada por cada fila que recibe."""
        with connect_read() as c:
            cur = c.execute(
                "SELECT tecnologia, method, score, matched_terms, evidence_json, "
                "signal_version, computed_at, merged_at "
                "FROM licitacion_tecnologia_pliego "
                "WHERE licitacion_id = %s AND tecnologia <> ALL(%s) "
                "ORDER BY score DESC",
                (licitacion_id, list(SENTINELS)),
            )
            return typed_rows(SenalPliego, rows_to_dicts(cur))

    def respuestas_llm_vigentes(self, licitacion_ids: list[str]) -> dict[str, RespuestaLlmVigente]:
        """La respuesta vigente del LLM (nivel 1 + familias) por licitación,
        para el informe de acuerdo LLM↔humanos (Tarea 6, spec §3.5 --
        ``services.ml.acuerdo_llm.medir_acuerdo``).

        Vigente = las filas de la versión más reciente (por ``computed_at``,
        con ``signal_version`` como desempate) de ``method='llm_metadata'``
        de cada licitación -- misma ventana ``FIRST_VALUE ... OVER
        (PARTITION BY licitacion_id, method ...)`` que
        ``LicitacionRepository.etiquetas_tecnologia_no_circulares``: un
        backfill o un escritor nuevo bastan para que convivan dos versiones,
        y la lectura no se apoya en que ``upsert_signals`` ya haya limpiado
        la vieja. El marcador de nivel 1 (``ES_TI_SENTINEL``/
        ``NO_ES_TI_SENTINEL``) es una fila más de esa misma versión (ver el
        docstring de :meth:`upsert_signals`).

        Args:
            licitacion_ids: Expedientes a consultar. Los que no tengan
                ninguna fila ``llm_metadata`` no aparecen en el resultado --
                ausencia, no un negativo: el LLM no se pronunció sobre ellos.

        Returns:
            ``{licitacion_id: RespuestaLlmVigente}``.
            ``es_ti`` sale del marcador (``None`` si la versión vigente no lo
            trae). ``familias``, de las filas no-sentinel de esa versión con
            ``score >= settings.PLIEGO_TECH_MIN_SCORE``, ordenadas. ``es_ti``
            también es ``None`` (y ``familias`` queda vacía) cuando esa
            versión trae ``SIN_EVIDENCIA_SENTINEL``, aunque también traiga el
            marcador o una familia con score suficiente: misma regla que
            ``LicitacionRepository.etiquetas_tecnologia_no_circulares`` --
            ver :func:`_respuesta_desde_filas_vigentes` para el porqué.
        """
        from config import settings

        if not licitacion_ids:
            return {}

        with connect_read() as c:
            cur = c.execute(
                "SELECT licitacion_id, tecnologia, score FROM ("
                "  SELECT p.licitacion_id, p.tecnologia, p.score, p.signal_version, "
                "         FIRST_VALUE(p.signal_version) OVER ("
                "           PARTITION BY p.licitacion_id, p.method "
                "           ORDER BY p.computed_at DESC, p.signal_version DESC"
                "         ) AS version_vigente "
                "  FROM licitacion_tecnologia_pliego p "
                "  WHERE p.method = 'llm_metadata' AND p.licitacion_id = ANY(%s)"
                ") vigentes "
                "WHERE signal_version = version_vigente",
                (list(licitacion_ids),),
            )
            filas = cur.fetchall()

        min_score = settings.PLIEGO_TECH_MIN_SCORE
        por_licitacion: dict[str, list[tuple[str, float]]] = {}
        for licitacion_id, tecnologia, score in filas:
            por_licitacion.setdefault(str(licitacion_id), []).append(
                (str(tecnologia), float(score))
            )

        return {
            licitacion_id: _respuesta_desde_filas_vigentes(filas_lic, min_score=min_score)
            for licitacion_id, filas_lic in por_licitacion.items()
        }

    def merge_many_with_lock(
        self,
        licitacion_ids: list[str],
        compute: Callable[[str, dict[str, Any]], dict[str, Any] | None],
        *,
        chunk_size: int = _MERGE_CHUNK_SIZE,
    ) -> MergeOutcome:
        """Read-modify-write atómico del merge para un lote de licitaciones,
        serializado por un advisory lock transaccional (mismo patrón que
        ``db/audit.py::_serialize_audit_chain_write``).

        Sin el lock, leer el estado actual y escribir el resultado en dos
        transacciones separadas es una carrera de lost-update real: el paso
        ``tech_signal_merge`` corre cada 4h vía ``scrape-daily.yml``
        (``concurrency.group: scrape``) y también, para lotes recién
        puntuados, vía ``pliegos.yml`` (``concurrency.group: pliegos``,
        cron nocturno) -- grupos de concurrencia distintos, así que GitHub
        Actions no serializa ambos workflows entre sí, y si se solapan sobre
        la misma licitación uno puede pisar la escritura del otro con datos
        ya obsoletos.

        **Por lotes, no de una en una.** Hasta 2026-09 esto era
        ``merge_with_lock`` y abría una transacción por licitación: lock, dos
        SELECT, UPDATE, INSERT y COMMIT, o sea ~6 viajes secuenciales a
        Postgres por fila. Con las 1.085 licitaciones con señal vigente eso
        son ~6.500 idas y vueltas contra Supabase a ~127 ms cada una: 14 de
        los 20 minutos del step "Cierre de la pasada" de ``scrape-daily.yml``,
        que expiraba dejando sin correr todo lo que va detrás (``dlq_retry``,
        ``anomaly_checks``, ``retention_cleanup``, ``drift_checks``...). No
        era coste de BD -- ambas búsquedas van por índice (``licitaciones_pkey``
        e ``idx_lts_lic``)-- sino latencia pura, el mismo defecto que ya se
        corrigió en ``db/connection.py::connect_read``. Ahora son ~6 viajes
        por CHUNK.

        El lock pasa a ser **uno para toda la feature** en vez de uno por
        licitación: tomar N locks en una sola sentencia no garantiza el orden
        de adquisición (dos lotes con conjuntos distintos podrían
        interbloquearse) y además cuentan contra ``max_locks_per_transaction``.
        Con la sección crítica reducida a milisegundos por chunk, serializar
        merge contra merge no cuesta nada, y los dos únicos caminos que lo
        toman son jobs por lotes.

        ``compute`` es lógica de dominio pura (sin I/O) que recibe
        ``(licitacion_id, {"predicted": set[str], "scores": dict[str, float],
        "thresholds": dict[str, float]})`` -- el estado actual de
        ``licitaciones.ml_tecnologias`` + ``licitacion_tecnologia_score`` -- y
        devuelve el resultado a escribir, o ``None`` para no escribir nada de
        esa licitación. Lo que se escribe son filas de score
        (``pliego_scores`` y ``adopted_scores``); el resumen lo deriva el
        trigger de ``v136``.

        Fail-open por licitación: una excepción de ``compute`` (dato
        inconsistente) descarta solo esa licitación y el resto del chunk se
        escribe igual. Un fallo de BD revierte su chunk entero y se reporta
        como error de cada licitación del chunk; los siguientes se intentan
        igualmente.
        """
        results: dict[str, dict[str, Any]] = {}
        errors: dict[str, str] = {}
        # Orden estable y sin duplicados: el mismo lote produce los mismos
        # chunks en cada corrida, así que un fallo de BD siempre se lleva el
        # mismo grupo y no rota entre pasadas.
        ordenados = sorted(set(licitacion_ids))
        for start in range(0, len(ordenados), chunk_size):
            chunk = ordenados[start : start + chunk_size]
            try:
                chunk_results, chunk_errors = self._merge_chunk(chunk, compute)
            except Exception as exc:
                # ``exc_info``: el dict de errores solo se queda con el str, y
                # eso es justo lo que hizo indiagnosticable el KeyError que
                # este rediseño arregla (``error: "'SAP'"`` sin traza). El
                # traceback solo existe aquí.
                log.warning(
                    "tech_signal_merge_chunk_failed",
                    n_licitaciones=len(chunk),
                    primera=chunk[0],
                    exc_info=True,
                )
                errors.update(dict.fromkeys(chunk, f"{type(exc).__name__}: {exc}"))
                continue
            results.update(chunk_results)
            errors.update(chunk_errors)
        return MergeOutcome(results=results, errors=errors)

    def _merge_chunk(
        self,
        chunk: list[str],
        compute: Callable[[str, dict[str, Any]], dict[str, Any] | None],
    ) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
        """Una transacción del merge por lotes: lock, lectura del estado de
        todo el chunk, cálculo en memoria y escritura agrupada. Ver
        ``merge_many_with_lock`` para el porqué del lote y del lock."""
        results: dict[str, dict[str, Any]] = {}
        errors: dict[str, str] = {}
        with connect() as c:
            c.execute("SELECT pg_advisory_xact_lock(hashtext(%s))", (_MERGE_LOCK_KEY,))
            bloquear_licitaciones(c, chunk)
            lic_rows = c.execute(
                "SELECT id_externo, ml_tecnologias, analysis_universe FROM licitaciones "
                "WHERE id_externo = ANY(%s)",
                (chunk,),
            ).fetchall()
            # Una etiqueta las devolvería al radar.
            retiradas = {str(row[0]) for row in lic_rows if row[2] in UNIVERSOS_RETIRADOS}
            score_rows = c.execute(
                "SELECT licitacion_id, tecnologia, probabilidad, threshold_aplicado "
                "FROM licitacion_tecnologia_score WHERE licitacion_id = ANY(%s)",
                (chunk,),
            ).fetchall()

            predicted: dict[str, set[str]] = {}
            for row in lic_rows:
                raw = str(row[1]) if row[1] else ""
                predicted[str(row[0])] = {t for t in raw.split(",") if t}
            scores: dict[str, dict[str, float]] = {}
            thresholds: dict[str, dict[str, float]] = {}
            for row in score_rows:
                scores.setdefault(str(row[0]), {})[str(row[1])] = float(row[2])
                thresholds.setdefault(str(row[0]), {})[str(row[1])] = float(row[3])

            score_params: list[tuple[str, str, float, float]] = []
            for licitacion_id in chunk:
                # Una licitación inexistente se descarta aquí y no en la BD:
                # ``licitacion_tecnologia_score`` tiene FK contra
                # ``licitaciones.id_externo``, así que su INSERT reventaría la
                # transacción y se llevaría por delante al chunk ENTERO. La
                # comprobación es gratis (``lic_rows`` ya está leído) y el
                # resultado es el mismo que daba la versión de una en una: esa
                # licitación cuenta como error y las demás se escriben.
                if licitacion_id not in predicted:
                    errors[licitacion_id] = "licitacion_id sin fila en licitaciones"
                    continue
                if licitacion_id in retiradas:
                    continue
                state: dict[str, Any] = {
                    "predicted": predicted[licitacion_id],
                    "scores": scores.get(licitacion_id, {}),
                    "thresholds": thresholds.get(licitacion_id, {}),
                }
                try:
                    result = compute(licitacion_id, state)
                except Exception as exc:
                    log.warning(
                        "tech_signal_merge_failed",
                        licitacion_id=licitacion_id,
                        exc_info=True,
                    )
                    errors[licitacion_id] = f"{type(exc).__name__}: {exc}"
                    continue
                if result is None:
                    continue
                results[licitacion_id] = result
                score_params.extend(
                    (licitacion_id, tech, proba, result["threshold_aplicado"])
                    for tech, proba in result["pliego_scores"]
                )
                # Adoptadas: predichas en el CSV y no en la tabla. Umbral igual
                # a su score = «predicha a este score» (ver _build_merge_result).
                score_params.extend(
                    (licitacion_id, tech, proba, proba)
                    for tech, proba in result.get("adopted_scores", [])
                )

            # Ningún UPDATE de licitaciones: el resumen ml_* lo deriva
            # ``lts_derivar_ml`` a partir de estas filas (T3, «una sola
            # verdad»). ``result`` sigue trayendo el resumen que va a escribir,
            # para el log y los tests de paridad.
            if score_params:
                guardar_scores(c, score_params)
        return results, errors
