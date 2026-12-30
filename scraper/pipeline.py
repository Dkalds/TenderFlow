"""Clasificación compartida del camino connector y métricas de run.

Los carriles de producción no ingieren desde aquí: ``scheduler/pipeline_runs.py``
enruta por ``PlacspAtomConnector`` / ``PlacspBulkConnector`` +
``run_connector`` (``scraper/connectors/``). Este módulo NO debe recibir
features nuevas de ingesta.

**Qué vive aquí y por qué**:

- ``_ml_classify_entry`` / ``_get_tech_clf`` / ``_apply_tech_prediction``
  y las constantes ``INCLUSION_*``: el fallback ML compartido, que consume
  ``scraper.connectors.placsp._PlacspParseCore``. Es código **vivo del camino
  connector**, no legacy; vive en este fichero por historia, no por diseño.
- ``_summarize``: métricas de run que reutiliza el bucle bulk de
  ``scheduler/pipeline_runs.py``.

**Qué se retiró en 2026-11** — ``process_daily``, el carril diario legacy.
Desde el 2026-09-28 solo lo alcanzaba el replay de la DLQ para la etiqueta
``place_live_atom``, que solo escribía él mismo: no quedaba ninguna fila en
``failed_extractions`` con esa etiqueta. ``scheduler/dlq_retry.py`` la enruta
ahora por ``PlacspAtomConnector``, como ``placsp``.

**Qué se retiró en 2026-09 (S2.1)** — ``process_month``,
``_process_month_impl``, ``update_recent`` y ``backfill``. Eran los dos
caminos bulk/backfill, y seguían siendo escritores de producción vía
``scheduler/dlq_retry.py`` (entradas ``bulk_YYYYMM``) y
``run_backfill_pipeline``. Escribían con ``upsert_licitaciones`` —sin
historial— y sin lotes, sin metadatos de documentos, sin detección de
duplicados, sin ``source_ingestion_health`` y sin las columnas de linaje
(``inclusion_reason``, ``filter_version``, ``analysis_universe``). Su
sustituto es ``PlacspBulkConnector`` + ``run_connector`` mes a mes, que ya
existía y hace las siete cosas.
"""

from __future__ import annotations

import functools
from typing import TYPE_CHECKING, Any

from config import CPV_PREFIXES_TI, CPV_PREFIXES_UNIVERSO
from db.database import Licitacion
from observability import get_logger
from scraper.codice_parser import NS, parse_entry_unfiltered

if TYPE_CHECKING:
    # Solo para anotar. El import real sigue dentro de ``_get_tech_clf``:
    # perezoso, detrás de ``ML_TECH_ENABLED`` y en el ``try`` que hace fail-open
    # la carga del modelo.
    from services.ml.tech_classifier import TechnologyClassifier

log = get_logger(__name__)

# ── ML fallback para entries sin keywords ─────────────────────────────────
# Las entradas del universo CPV (`config.CPV_PREFIXES_UNIVERSO`: 48/72/32) que
# no tienen keywords de tecnología se guardan como `cpv_ti_universe`; las TI
# (48/72) pasan además por el modelo multi-tecnología, si está encendido.

#: Población del modelo: con lo que se entrenó. La 32 (telecomunicaciones,
#: 2026-10-30) entra en el universo pero no se puntúa: el modelo no la ha visto.
_TI_PREFIXES = tuple(CPV_PREFIXES_TI)
_UNIVERSO_PREFIXES = tuple(CPV_PREFIXES_UNIVERSO)

# Motivos de inclusión que persiste el linaje (``licitaciones.inclusion_reason``).
# ``cpv_ti_universe`` es nuevo desde 2026-09: antes un expediente de CPV 48/72
# sin keyword que el modelo no aceptaba se **descartaba antes de guardarse**, y
# como la LCSP (art. 126) restringe nombrar marcas en los pliegos, eso dejaba
# fuera justo las implantaciones nuevas —«un ERP», «una plataforma de RRHH»—
# que son las oportunidades grandes. Ahora se conservan con este motivo, sin
# ``tecnologia`` (el listado por defecto no las enseña; las reglas, la búsqueda
# y el Investigador sí las ven), igual que TED guarda ya todo su CPV 48/72.
INCLUSION_KEYWORD = "keyword"
INCLUSION_ML_RESCUE = "ml_cpv_rescue"
INCLUSION_CPV_TI = "cpv_ti_universe"
#: La puerta la descartó, pero un aviso TED sin pareja enlaza el expediente
#: (``scraper.connectors.placsp.EsperadasPorTed``): TED ya lo dio por tecnología.
INCLUSION_REFERENCIA_TED = "referencia_ted"


@functools.lru_cache(maxsize=1)
def _get_tech_clf() -> TechnologyClassifier | None:
    """El TechnologyClassifier, cargado una vez por proceso. ``None`` si no lo hay.

    Para tests: ``_get_tech_clf.cache_clear()``.
    """
    from config import settings as _settings

    tech: TechnologyClassifier | None = None
    if getattr(_settings, "ML_TECH_ENABLED", False):
        try:
            from services.ml.tech_classifier import TechnologyClassifier

            TechnologyClassifier.ensure_downloaded()
            if TechnologyClassifier.is_available():
                tech = TechnologyClassifier.load()
                log.info(
                    "pipeline.tech_clf_loaded",
                    n_models=len(tech._models),
                    practices=list(getattr(_settings, "ML_TECH_GATING_PRACTICES", [])),
                )
        except Exception as exc:
            log.debug("pipeline.tech_clf_unavailable", error=str(exc))

    return tech


def _apply_tech_prediction(lic: Licitacion) -> dict[str, Any] | None:
    """Anota ``lic`` con ml_tecnologias / ml_proba_max / ml_tech_principal.

    Devuelve el dict de predicción (con ``scores`` y ``thresholds``) para que
    los llamadores puedan persistirlo en ``licitacion_tecnologia_score``.
    Si el clasificador multi-tech está deshabilitado o falla, devuelve None.
    """
    tech_clf = _get_tech_clf()
    if tech_clf is None:
        return None
    try:
        text = ((lic.titulo or "") + " " + (lic.descripcion or "")).strip()
        pred = tech_clf.predict_one(text, cpv=lic.cpv, importe=lic.importe)
    except Exception as exc:
        log.debug("pipeline.tech_predict_failed", id=lic.id_externo, error=str(exc))
        return None
    lic.ml_tecnologias = ",".join(pred["predicted"]) if pred["predicted"] else None
    lic.ml_proba_max = float(pred["max_proba"])
    lic.ml_tech_principal = pred["principal"]
    return pred


def _ml_classify_entry(entry_elem: Any) -> Licitacion | None:
    """Entradas del universo CPV (48/72/32) sin keywords: parse + anotación ML.

    Devuelve la ``Licitacion`` con ``inclusion_reason`` ya decidido, o ``None``
    sólo si la entry no es TI o no se puede parsear:

      1. Comprobación rápida de CPV — descarta lo de fuera del universo sin
         parsear.
      2. Parse completo con parse_entry_unfiltered.
      3. Se conserva como ``cpv_ti_universe``: la regla de CPV no depende de
         ningún clasificador. Si es 48/72 y el multi-tecnología reconoce una
         práctica activa, entra como ``ml_cpv_rescue``.

    ``ml_proba`` no se escribe aquí: la pone el paso ``ml_scoring`` con la
    versión activa del clasificador «es TI» (ADR-045).
    """
    from config import settings

    # 1 — Comprobación rápida de CPV antes del parse completo
    cpv_vals = entry_elem.xpath(
        "./cacext:ContractFolderStatus/cac:ProcurementProject"
        "/cac:RequiredCommodityClassification/cbc:ItemClassificationCode/text()",
        namespaces=NS,
    )
    cpv = cpv_vals[0] if cpv_vals else None
    if not cpv or not cpv.startswith(_UNIVERSO_PREFIXES):
        return None

    # 2 — Parse completo sin filtro de keywords
    lic = parse_entry_unfiltered(entry_elem)
    if lic is None:
        return None
    lic.inclusion_reason = INCLUSION_CPV_TI

    # 3 — Anotación multi-tecnología (no-op si ML_TECH_ENABLED=False), solo
    # sobre la población con la que se entrenó.
    if not cpv.startswith(_TI_PREFIXES):
        return lic
    tech_pred = _apply_tech_prediction(lic)
    if tech_pred is None:
        return lic

    # Que algo sea SAP lo dicen las keywords, el etiquetado diario y el pliego;
    # nunca este modelo.
    practices = set(settings.ML_TECH_GATING_PRACTICES or []) - {"SAP"}
    accepted_by_tech = next((t for t in tech_pred["predicted"] if t in practices), None)
    if accepted_by_tech is not None:
        lic.inclusion_reason = INCLUSION_ML_RESCUE
        log.info(
            "pipeline.ml_fallback_accepted",
            id=lic.id_externo,
            accepted_by_tech=accepted_by_tech,
            ml_tech_principal=lic.ml_tech_principal,
        )
    return lic


def _summarize(results: list[dict[str, Any]], metrics: Any) -> None:
    adj_errors_total = 0
    for r in results:
        metrics.months_attempted += 1
        if r["status"] == "ok":
            metrics.months_ok += 1
            metrics.licitaciones_nuevas += r.get("nuevas", 0)
            metrics.licitaciones_actualizadas += r.get("actualizadas", 0)
            metrics.adjudicaciones += r.get("adjudicaciones", 0)
            metrics.errores_parseo += r.get("entries_error", 0)
            adj_errors_total += r.get("adj_errors", 0)
        elif r["status"] == "no_publicado":
            metrics.months_ok += 1
        else:
            metrics.months_failed += 1
            if r["status"] == "error_descarga":
                metrics.errores_descarga += 1
    if adj_errors_total:
        metrics.notas = f"adj_persist_errors:{adj_errors_total}"
