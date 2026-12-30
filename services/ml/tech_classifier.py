"""Clasificador multi-tecnología sobre las etiquetas de ``TECHNOLOGY_KEYWORDS``.

Reemplaza el desalineado ``SAPMultiLabelClassifier`` (Cloud/Integración/RRHH/…)
por un OneVsRest cuyas etiquetas son exactamente las claves de
``TECHNOLOGY_KEYWORDS`` (SAP, SALESFORCE, ORACLE, MICROSOFT, SERVICENOW,
WORKDAY, IBM, OPENTEXT, UNIT4, META4, SOPRA, SAGE, INFOR, …).

Desde el 2026-09-14 esas claves incluyen también **categorías** (ERP, CRM,
CLOUD_INFRA, CIBERSEGURIDAD, DATOS_IA, DESARROLLO, GIS, SANIDAD_DIGITAL,
ADMIN_ELECTRONICA; ver ``config.keywords.TECH_LABEL_TIPO``). Nacen sin
positivos etiquetados, así que ``train`` las deja en el tier ``rules`` —
keywords curadas con umbral propio— hasta que el feedback humano o el
etiquetado LLM las alimente. No alteran el gating de ingesta:
``ML_TECH_GATING_PRACTICES`` sigue nombrando qué etiquetas aceptan un
expediente, y un modelo serializado antes de esa fecha conserva sus trece
labels hasta que se reentrena (``labels`` y ``_fallback_keywords`` viajan en
el pickle).

Circularidad del entrenamiento (por qué existe ``_resolver_label_column``)
--------------------------------------------------------------------------
La columna ``licitaciones.tecnologia`` la escriben los conectores
(``scraper/connectors/pscp.py:336``, ``ted.py:370``, ``regional_rss.py:141``)
llamando a ``matches_technology(titulo, descripcion)``: un regex de keywords
aplicado **al mismo texto** que después ve el modelo. Entrenar contra ella
convierte ``Y[:, j] == 1`` en una función determinista y perfectamente
aprendible del input, así que cada F1 / PR-AUC de ``per_tech`` mide cuánto
**imita** el modelo al regex, no cuánta tecnología detecta. Ese número puede
valer 0.98 con un modelo que no aporta absolutamente nada sobre las keywords.

Para romperla, :meth:`TechnologyClassifier.train` prefiere una etiqueta
**independiente del texto**, en este orden por licitación:

  1. ``tecnologia_humana`` — feedback humano (``ml_feedback`` con ``source``
     en ``FUENTES_HUMANAS``: ``revision_ti`` desde el plan de clasificación en
     tres niveles y ``human``, histórico; columnas ``tecnologia`` +
     ``tecnologias_secundarias``).
  2. ``tecnologia_llm``    — etiquetado LLM (``licitacion_tecnologia_pliego``
     con ``method IN ('llm_metadata','llm')`` y ``score`` sobre umbral).
  3. ``tecnologia``        — keywords. **Último recurso**: si el DataFrame no
     trae ninguna de las dos anteriores, el entrenamiento es circular y se
     emite ``log.warning("tech_classifier.circular_labels")``.

Si quien decide es el LLM, no ve ninguna tecnología y las keywords de esa fila
sí, la fila **no** entrena como negativo: se excluye y se cuenta como
``conflicto`` (ver :func:`_resolver_label_column`). Tampoco entrena la fila sobre
la que no se pronunció ninguna fuente (``sin_etiqueta``): que el regex no
encuentre nada no es una respuesta.

Las keywords completan el entrenamiento, no lo juzgan. Medido el 2026-12-25 con
2.095 expedientes con respuesta del LLM, 978 solo con keywords y 1.014 sin
etiqueta, 8 particiones y micro-F1 contra el LLM: quitar los ``sin_etiqueta`` y
elegir el umbral solo sobre filas juzgadas sube de 0,518 a 0,539 (±0,003), y
reajustar al final con todas las filas, a 0,547. Entrenar **solo** con lo
juzgado baja a 0,48, y restar peso a las keywords no aporta.

:func:`train_from_db` trae las tres: la base desde
``db.repositories.ml_dataset.filas_entrenamiento_tecnologia`` y las dos
independientes desde
``LicitacionRepository.etiquetas_tecnologia_no_circulares``, ambas con el SQL
en ``db/`` (ADR-022). Cuando las independientes no aportan ninguna fila el
entrenamiento sigue, pero avisa de que es circular en vez de fingir métricas
honestas. El conteo por origen viaja en ``label_sources`` hasta el registro de
entrenamientos (``data/models/tech_registry.json`` y, en CI, el step summary
del run), que es donde se lee después si un artefacto concreto se entrenó con
etiquetas humanas o con el regex.

Diseño (3 tiers según número de positivos en la etiqueta resuelta):

  * ``ml_ready``  (≥ ``ML_TECH_MIN_POS_READY``)  : LR calibrada normal,
    threshold optimizado por F1 en **validación** (clamp ``[0.30, 0.85]``).
  * ``fragile``   (≥ ``ML_TECH_MIN_POS_FRAGILE``): LR con C reducido y
    threshold conservador (precisión mínima exigida), también en validación.
  * ``rules``     (resto)                         : fallback a las keywords
    curadas de ``TECHNOLOGY_KEYWORDS`` (mismo featurizer, sin modelo), con
    umbral propio — ver :meth:`TechnologyClassifier._rules_threshold`.

Split y umbrales: train / val / test = 60 / 20 / 20, **estratificado** por
combinación de etiquetas siempre que se pueda. ``val`` y ``test`` salen solo de
las filas que juzgó una fuente independiente (las de keywords van todas a
``train``), salvo que no lleguen a ``_MIN_ROWS_FOR_SPLIT``. El umbral se elige en
``val`` y las métricas de ``per_tech`` se reportan en ``test`` **al umbral que se
sirve de verdad** (el de ``_threshold_for``, overrides de settings incluidos).
El modelo que se sirve se reajusta después con las tres partes.

``SAPClassifier`` binario y la columna ``ml_proba`` se mantienen intactos por
compatibilidad con el pipeline y dashboard existentes.

Persistencia:
    data/models/tech_classifier.pkl   (joblib, compress=3)
    data/models/tech_classifier.sha256

Uso CLI:
    python scripts/ml_clasificadores.py train-tech
"""

from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, NamedTuple, cast

from config import settings
from config.keywords import TECH_LABELS, TECHNOLOGY_KEYWORDS
from observability.logging import get_logger
from services.ml.classifier_pipeline import (
    _MARCA_CPV_TI,
    _augment_text,
    _build_multilabel_dataset,
    _keyword_fallback_score,
    _make_tech_pipeline,
    _parse_tecnologia_csv,
    preparar_texto_tecnologia,
)
from shared.model_integrity import verify_model_integrity, write_checksum

if TYPE_CHECKING:
    import numpy as np
    import pandas as pd

    # Alias local para no repetir la firma genérica de numpy en cada helper.
    # El `Any` del dtype es deliberado: la misma función recibe la matriz de
    # etiquetas (int8) y los vectores de índices (int64).
    _NDArray = np.ndarray[Any, np.dtype[Any]]

log = get_logger(__name__)

_MODEL_PATH = Path(__file__).parents[2] / "data" / "models" / "tech_classifier.pkl"
#: Registro append-only de entrenamientos del multi-tecnología. Fichero propio
#: y no el del binario: son dos modelos con métricas incomparables, y mezclar
#: sus historiales obligaría a filtrar por nombre para leer cualquiera de los
#: dos. Ver :func:`registrar_entrenamiento`.
_REGISTRY_PATH = _MODEL_PATH.parent / "tech_registry.json"
_TIER_ML_READY = "ml_ready"
_TIER_FRAGILE = "fragile"
_TIER_RULES = "rules"

# ── Resolución de la columna de etiquetas (anti-circularidad) ──────────────
_LABEL_COL_HUMAN = "tecnologia_humana"
_LABEL_COL_LLM = "tecnologia_llm"
_LABEL_COL_KEYWORDS = "tecnologia"
_LABEL_COL_RESOLVED = "tecnologia_resuelta"

#: Fuentes de etiqueta en orden de prioridad descendente: ``(columna, origen)``.
_LABEL_SOURCES: tuple[tuple[str, str], ...] = (
    (_LABEL_COL_HUMAN, "human"),
    (_LABEL_COL_LLM, "llm"),
    (_LABEL_COL_KEYWORDS, "keywords"),
)

#: Separador opcional ``TECNOLOGIA:score`` dentro de ``tecnologia_llm``.
_LLM_SCORE_SEP = ":"

#: Nº mínimo de keywords presentes para que el tier ``rules`` clasifique.
_RULES_MIN_KEYWORDS = 1

#: Por debajo de esto no hay val/test fiables y se entrena con todo.
_MIN_ROWS_FOR_SPLIT = 50

#: Tamaño mínimo de una combinación de etiquetas para estratificar por ella.
#: Se hacen dos splits encadenados, así que hace falta que sobrevivan ≥ 2
#: miembros al primero para que el segundo también pueda estratificar.
_MIN_STRATUM = 4


class LabelResolution(NamedTuple):
    """Columna de etiquetas elegida para entrenar y su procedencia.

    Attributes:
        df: DataFrame a usar (copia superficial con ``tecnologia_resuelta``
            añadida cuando hubo que resolver varias fuentes; el original si no).
        column: Nombre de la columna a pasar a ``_build_multilabel_dataset``.
            Cadena vacía si el DataFrame no trae ninguna fuente de etiqueta.
        circular: ``True`` si la etiqueta que **decide** el entrenamiento sale
            de las keywords, es decir, si el modelo imita al regex que ve el
            mismo texto. Ver :func:`_es_circular` para la regla exacta: no es
            "ninguna etiqueta independiente", es "ninguna cantidad de etiquetas
            independientes capaz de mover una tecnología al tier ``ml_ready``".
        counts: Filas resueltas por cada origen (``human``/``llm``/``keywords``/
            ``sin_etiqueta``) más ``conflicto``: el LLM no vio ninguna
            tecnología y las keywords sí. Con varias fuentes, ``sin_etiqueta``
            y ``conflicto`` quedan **excluidas** del entrenamiento y no están en
            ``df`` (ver :func:`_resolver_label_column`).
        juzgadas: Por cada fila de ``df``, si la etiqueta es del humano o del
            LLM: las únicas con las que se valida y se mide. ``None`` si el
            DataFrame no distingue fuentes.
    """

    df: pd.DataFrame
    column: str
    circular: bool
    counts: dict[str, int]
    juzgadas: list[bool] | None = None


class _Split(NamedTuple):
    """Índices de train/val/test y si el reparto salió estratificado."""

    train: _NDArray
    val: _NDArray
    test: _NDArray
    stratified: bool
    reason: str


def _suelo_etiquetas_independientes() -> int:
    """Cuántas etiquetas no circulares hacen falta para que entrenar signifique algo.

    Es ``ML_TECH_MIN_POS_READY``, el mismo número que exige ``train`` para
    promover una tecnología al tier ``ml_ready`` y el mismo que aplica el gate
    de publicación (``scheduler/jobs/tech_training_run.py``). No es un umbral
    nuevo: por debajo de él **ninguna** tecnología puede alcanzar ese tier con
    filas independientes, así que todo tier ``ml_ready`` que salga estaría
    certificado por keywords.
    """
    return int(getattr(settings, "ML_TECH_MIN_POS_READY", 50))


def _es_circular(counts: dict[str, int]) -> bool:
    """¿Decide el regex este entrenamiento?

    Regla, en dos preguntas y en este orden:

    1. **¿Hay alguna fila etiquetada por keywords?** Si no, no hay nada que
       imitar: un dataset pequeño pero enteramente humano no es circular, es
       pequeño. Confundir las dos cosas haría saltar el aviso justo cuando el
       etiquetado va bien.
    2. **¿Llegan las independientes al suelo?** Si no, las pocas que hay no
       pueden mover ninguna tecnología al tier ``ml_ready``
       (:func:`_suelo_etiquetas_independientes`), así que lo que certifique
       cualquier métrica serán las filas del regex.

    Antes bastaba **una** fila independiente para apagar el flag. Con las 33
    etiquetas humanas y ~1.400 filas de keywords de producción (2026-09-03) eso
    daba ``labels_circulares = False`` sobre un modelo que es el regex con un
    redondeo humano encima — el motivo por el que el gate de publicación no
    podía fiarse del flag y tuvo que repetir la cuenta por su cuenta.
    """
    if counts.get("keywords", 0) == 0:
        return False
    return counts.get("human", 0) + counts.get("llm", 0) < _suelo_etiquetas_independientes()


def _tiene_etiqueta(value: Any) -> bool:  # Any: celda cruda de pandas (str/None/NaN)
    """¿Esta celda constituye un pronunciamiento de su fuente?

    ``None``/``NaN`` = la fuente no se pronunció sobre esta licitación. Una
    cadena vacía **sí** es un pronunciamiento ("ninguna tecnología"), y es un
    verdadero negativo valioso: si se tratara como "sin etiqueta" el
    entrenamiento perdería justo los casos que un humano revisó y descartó.
    """
    if value is None:
        return False
    return not (isinstance(value, float) and math.isnan(value))


def _llm_min_score() -> float:
    """Umbral de score bajo el cual una etiqueta LLM no se considera fiable.

    ``ML_TECH_LLM_MIN_SCORE`` no existe todavía en ``config/settings.py``; hasta
    que exista se reutiliza ``PLIEGO_TECH_MIN_SCORE``, que es el corte con el
    que la señal LLM ya se fusiona en ``services/tech_signal.py``.
    """
    crudo: object = getattr(settings, "ML_TECH_LLM_MIN_SCORE", None)
    if crudo is None:
        crudo = getattr(settings, "PLIEGO_TECH_MIN_SCORE", 0.5)
    if isinstance(crudo, int | float | str):
        try:
            return float(crudo)
        except ValueError:
            pass
    log.warning("tech_classifier.llm_min_score_invalido", valor=repr(crudo))
    return 0.5


def _clean_llm_csv(value: Any, min_score: float) -> str:  # Any: celda cruda de pandas
    """Normaliza ``tecnologia_llm`` a un CSV simple filtrando por score.

    Acepta las dos formas que puede traer la query: ``"SAP,ORACLE"`` (ya
    filtrada por ``score >= umbral`` en SQL) y ``"SAP:0.91,ORACLE:0.42"``
    (score por tecnología). La segunda permite aplicar el criterio "score sobre
    umbral" **por tecnología**, que es la granularidad a la que la señal LLM se
    persiste en ``licitacion_tecnologia_pliego``. Las entradas sin score se
    conservan tal cual: se asume que la query ya las filtró.
    """
    out: list[str] = []
    for chunk in str(value).split(","):
        item = chunk.strip()
        if not item:
            continue
        if _LLM_SCORE_SEP in item:
            name, _, raw_score = item.partition(_LLM_SCORE_SEP)
            try:
                if float(raw_score) < min_score:
                    continue
            except ValueError:
                # Score ilegible: se conserva la etiqueta y se deja constancia.
                log.warning("tech_classifier.llm_score_invalido", item=item)
            out.append(name.strip())
        else:
            out.append(item)
    return ",".join(out)


def _keywords_con_etiqueta(value: Any) -> bool:  # Any: celda cruda de pandas
    """¿Daría la columna de keywords algún positivo en la matriz de etiquetas?

    Mismo parser que ``_build_multilabel_dataset``: una etiqueta que el modelo
    no conoce no produciría ningún positivo, así que no hay nada que el LLM
    contradiga.
    """
    return bool(_parse_tecnologia_csv(value))


def _resolver_label_column(df: pd.DataFrame) -> LabelResolution:
    """Elige la columna de etiquetas menos circular que traiga el DataFrame.

    Prioridad descendente **por licitación**: ``tecnologia_humana`` >
    ``tecnologia_llm`` > ``tecnologia``. La primera fuente que se pronuncia
    sobre una fila (ver :func:`_tiene_etiqueta`) decide **todas** las
    tecnologías de esa fila.

    La prioridad no puede aplicarse por ``(licitación, tecnología)`` con este
    formato: una columna CSV no sabe expresar "el humano no se pronunció sobre
    ORACLE" —sólo "el humano dijo SAP"—, así que mezclar el SAP humano con el
    ORACLE de keywords en la misma fila inventaría una etiqueta que nadie
    emitió. Para prioridad real por tecnología haría falta que la query trajera
    una fila por ``(licitacion, tecnologia, method)``; ver
    :func:`train_from_db`.

    **Conflicto = abstención, no negativo.** Si quien decide la fila es el LLM,
    su respuesta (ya filtrada por score) está vacía y las keywords de esa misma
    fila sí traen etiqueta, las dos fuentes se contradicen. Antes ganaba el LLM
    y la fila entrenaba como negativo de **todas** las tecnologías, incluida la
    que el regex había visto; ahora se excluye del entrenamiento y se cuenta en
    ``counts["conflicto"]``. No es etiqueta independiente ni de keywords, así
    que :func:`_es_circular` no la ve. Si el humano se pronunció, gana él y no
    hay conflicto; LLM vacío con keywords vacías sigue siendo un negativo.

    **Sin etiqueta = fuera, no negativo.** Una fila sobre la que no se pronunció
    ninguna fuente solo dice que el regex no encontró nada. El 2026-12-25 el LLM
    veía alguna familia en el 70 % de las que juzgó sin keywords, y otras
    ~26.000 entrenaban como negativas de todo. Los negativos salen de las filas
    juzgadas y de las que llevan otra tecnología.

    Returns:
        :class:`LabelResolution`. ``column`` vacío si no hay ninguna fuente.
    """
    presentes = [(col, origen) for col, origen in _LABEL_SOURCES if col in df.columns]
    if not presentes:
        return LabelResolution(df=df, column="", circular=False, counts={})

    independientes = [col for col, _ in presentes if col != _LABEL_COL_KEYWORDS]
    if not independientes:
        # Sólo keywords: el modelo aprenderá el regex que ve el mismo texto.
        n = int(sum(1 for v in df[_LABEL_COL_KEYWORDS] if _tiene_etiqueta(v)))
        log.warning(
            "tech_classifier.circular_labels",
            label_column=_LABEL_COL_KEYWORDS,
            n_filas=n,
            motivo=(
                "El DataFrame sólo trae 'tecnologia', que la escribe "
                "matches_technology() sobre el mismo titulo/descripcion que ve "
                "el modelo: las metricas per_tech miden imitacion del regex, no "
                "deteccion de tecnologia. Alimenta 'tecnologia_humana' y/o "
                "'tecnologia_llm' para romper la circularidad."
            ),
        )
        return LabelResolution(
            df=df,
            column=_LABEL_COL_KEYWORDS,
            circular=True,
            counts={
                "human": 0,
                "llm": 0,
                "keywords": n,
                "sin_etiqueta": len(df) - n,
                "conflicto": 0,
            },
        )

    min_score = _llm_min_score()
    counts: dict[str, int] = {
        "human": 0,
        "llm": 0,
        "keywords": 0,
        "sin_etiqueta": 0,
        "conflicto": 0,
    }
    # ``None`` = fila excluida: conflicto LLM/keywords o sin etiqueta (docstring).
    resueltas: list[str | None] = []
    juzgadas: list[bool] = []
    for row in df.to_dict("records"):
        for col, origen in presentes:
            raw = row.get(col)
            if not _tiene_etiqueta(raw):
                continue
            etiqueta = _clean_llm_csv(raw, min_score) if origen == "llm" else str(raw)
            if (
                origen == "llm"
                and not etiqueta
                and _keywords_con_etiqueta(row.get(_LABEL_COL_KEYWORDS))
            ):
                resueltas.append(None)
                counts["conflicto"] += 1
                break
            resueltas.append(etiqueta)
            juzgadas.append(col != _LABEL_COL_KEYWORDS)
            counts[origen] += 1
            break
        else:
            resueltas.append(None)
            counts["sin_etiqueta"] += 1

    # Las excluidas salen de verdad: ``_build_multilabel_dataset`` convierte en
    # fila de la matriz todo lo que reciba, y con la etiqueta vacía volverían a
    # ser el negativo que esto evita.
    out = df.loc[[r is not None for r in resueltas]].copy(deep=False)
    out[_LABEL_COL_RESOLVED] = [r for r in resueltas if r is not None]

    circular = _es_circular(counts)
    if circular:
        log.warning(
            "tech_classifier.circular_labels",
            label_column=_LABEL_COL_RESOLVED,
            counts=counts,
            suelo=_suelo_etiquetas_independientes(),
            motivo=(
                "Las columnas independientes existen pero no llegan al suelo de "
                "etiquetas que hace falta para mover una tecnologia al tier "
                "ml_ready: lo que decide el entrenamiento son las filas del regex."
            ),
        )
    elif counts["keywords"]:
        log.warning(
            "tech_classifier.partially_circular_labels",
            label_column=_LABEL_COL_RESOLVED,
            counts=counts,
            # Sobre las filas que entrenan: las excluidas no pesan.
            pct_keywords=round(counts["keywords"] / max(len(out), 1) * 100, 1),
        )
    else:
        log.info("tech_classifier.labels_resolved", label_column=_LABEL_COL_RESOLVED, counts=counts)
    return LabelResolution(
        df=out,
        column=_LABEL_COL_RESOLVED,
        circular=circular,
        counts=counts,
        juzgadas=juzgadas,
    )


# ── Split estratificado ───────────────────────────────────────────────────


def _stratification_key(Y: _NDArray) -> list[str]:
    """Firma de la combinación de etiquetas de cada fila (multi-label → clase)."""
    import numpy as np

    return [",".join(str(j) for j in np.flatnonzero(row)) or "__none__" for row in Y]


def _collapse_rare(keys: list[str], min_count: int) -> list[str]:
    """Agrupa en ``__rare__`` las combinaciones con menos de ``min_count`` filas.

    ``train_test_split(stratify=...)`` exige ≥ 2 miembros por clase; sin este
    colapso una sola combinación exótica (p. ej. ``SAP+WORKDAY`` una vez)
    tumbaría la estratificación de todo el dataset.
    """
    from collections import Counter

    counts = Counter(keys)
    return [k if counts[k] >= min_count else "__rare__" for k in keys]


def _split_indices(
    Y: _NDArray, *, juzgadas: list[bool] | None = None, random_state: int = 42
) -> _Split:
    """Reparte las filas en train/val/test (60/20/20) estratificando si se puede.

    Con ``juzgadas`` solo se reparten esas filas y el resto va entero a train:
    elegir el umbral o medir contra una etiqueta de keywords premia imitar al
    regex. Con menos de ``_MIN_ROWS_FOR_SPLIT`` no dan para medir y se reparten
    todas (el gate de publicación ya rechaza ese modelo por circular).

    Tres conjuntos y no dos porque el umbral por etiqueta se **elige** en uno y
    se **reporta** en otro: elegirlo y medirlo en el mismo test set devuelve el
    máximo de una muestra, no una estimación del rendimiento en producción.

    La estratificación es por combinación de etiquetas (ver
    :func:`_stratification_key`). Sin ella, una tecnología del tier ``fragile``
    con ~20 positivos reparte ~4 a validación, y basta un split desafortunado
    para que se quede sin positivos: el umbral degrada en silencio al default.
    Si ``train_test_split`` no puede estratificar se cae a un split aleatorio y
    se registra ``tech_classifier.split_not_stratified``.
    """
    import numpy as np
    from sklearn.model_selection import train_test_split

    n_rows = int(Y.shape[0])
    if juzgadas is not None and _MIN_ROWS_FOR_SPLIT <= sum(juzgadas) < n_rows:
        propias = np.flatnonzero(juzgadas)
        resto = np.setdiff1d(np.arange(n_rows), propias)
        s = _split_indices(Y[propias], random_state=random_state)
        train = np.concatenate([resto, propias[s.train]])
        return s._replace(train=train, val=propias[s.val], test=propias[s.test])
    idx = np.arange(n_rows)
    vacio = np.arange(0)
    if n_rows < _MIN_ROWS_FOR_SPLIT:
        log.warning("tech_classifier.split_skipped", n_rows=n_rows, minimo=_MIN_ROWS_FOR_SPLIT)
        return _Split(idx, vacio, vacio, False, "n_rows_insuficiente")

    estratos = np.asarray(_collapse_rare(_stratification_key(Y), _MIN_STRATUM))
    try:
        trainval, test = train_test_split(
            idx, test_size=0.2, random_state=random_state, stratify=estratos
        )
        train, val = train_test_split(
            trainval, test_size=0.25, random_state=random_state, stratify=estratos[trainval]
        )
        return _Split(train, val, test, True, "")
    except ValueError as exc:
        log.warning(
            "tech_classifier.split_not_stratified",
            n_rows=n_rows,
            error=str(exc),
            impacto="los umbrales de las etiquetas con pocos positivos pueden degradar al default",
        )
        trainval, test = train_test_split(idx, test_size=0.2, random_state=random_state)
        train, val = train_test_split(trainval, test_size=0.25, random_state=random_state)
        return _Split(train, val, test, False, f"stratify_failed: {exc.__class__.__name__}")


@dataclass(frozen=True)
class _TrainConfig:
    """Umbrales y regularización leídos de ``settings`` una sola vez al entrenar."""

    min_ready: int
    min_fragile: int
    fragile_c: float
    fragile_min_precision: float
    default_threshold: float

    @classmethod
    def desde_settings(cls) -> _TrainConfig:
        return cls(
            min_ready=int(getattr(settings, "ML_TECH_MIN_POS_READY", 50)),
            min_fragile=int(getattr(settings, "ML_TECH_MIN_POS_FRAGILE", 20)),
            fragile_c=float(getattr(settings, "ML_TECH_FRAGILE_C", 0.3)),
            fragile_min_precision=float(getattr(settings, "ML_TECH_FRAGILE_MIN_PRECISION", 0.70)),
            default_threshold=float(getattr(settings, "ML_TECH_DEFAULT_THRESHOLD", 0.50)),
        )


def _resolver_entrenamiento_etiquetas(
    df: pd.DataFrame, label_column: str | None
) -> LabelResolution | None:
    """Resuelve la columna de etiquetas (explícita o automática); ``None`` si falta."""
    if label_column is not None:
        if label_column not in df.columns:
            return None
        circular = label_column == _LABEL_COL_KEYWORDS
        if circular:
            log.warning(
                "tech_classifier.circular_labels",
                label_column=label_column,
                motivo="label_column='tecnologia' es la salida de matches_technology()",
            )
        return LabelResolution(df=df, column=label_column, circular=circular, counts={})
    resolution = _resolver_label_column(df)
    return resolution if resolution.column else None


def _elegir_umbral_val(
    proba_val: _NDArray | None,
    y_val: _NDArray,
    *,
    tier: str,
    cfg: _TrainConfig,
    label: str,
) -> tuple[float, float | None]:
    """Elige el umbral óptimo sobre validación (nunca sobre test) y devuelve ``(thr, f1_val)``."""
    import numpy as np
    from sklearn.metrics import f1_score, precision_recall_curve

    chosen_threshold = cfg.default_threshold
    if proba_val is None or len(y_val) == 0 or len(set(y_val)) < 2:
        log.warning(
            "tech_classifier.threshold_sin_validacion",
            label=label,
            n_val=len(y_val),
            threshold=chosen_threshold,
        )
        return chosen_threshold, None

    precisions, recalls, thr = precision_recall_curve(y_val, proba_val)
    if len(thr) > 0:
        p_arr = precisions[:-1]
        r_arr = recalls[:-1]
        f1_vals = 2 * p_arr * r_arr / (p_arr + r_arr + 1e-9)
        if tier == _TIER_FRAGILE:
            # Priorizar precisión sobre recall en tier frágil
            valid = p_arr >= cfg.fragile_min_precision
            if valid.any():
                f1_vals[~valid] = -1.0
                best = int(np.argmax(f1_vals))
            else:
                best = int(np.argmax(p_arr))
        else:
            best = int(np.argmax(f1_vals))
        chosen_threshold = float(thr[best])
    # Clamping — 0.85 cap evita thresholds sobreajustados en datos con
    # separación perfecta donde precision_recall_curve sólo evalúa
    # probabilidades observadas (sin candidatos en el gap).
    chosen_threshold = max(0.30, min(0.85, chosen_threshold))
    f1_val = float(f1_score(y_val, (proba_val >= chosen_threshold).astype(int), zero_division=0))
    return chosen_threshold, f1_val


class TechnologyClassifier:
    """OneVsRest multi-label sobre las etiquetas de ``TECHNOLOGY_KEYWORDS``.

    No hereda de ni reemplaza a ``SAPClassifier``: convive con él. El
    pipeline puede consultar ambos (binario para ``ml_proba``, multi-label
    para ``ml_tecnologias`` / ``ml_proba_max`` / ``ml_tech_principal``).
    """

    def __init__(self) -> None:
        self.labels: list[str] = list(TECH_LABELS)
        # Modelos por tecnología (sólo para tiers ml_ready y fragile).
        self._models: dict[str, Any] = {}
        # Threshold individual aprendido para cada modelo. El tier rules usa
        # el suyo propio (``_rules_threshold``), no ML_TECH_DEFAULT_THRESHOLD.
        self._thresholds: dict[str, float] = {}
        self._tier: dict[str, str] = {}
        self._fallback_keywords: dict[str, list[str]] = dict(TECHNOLOGY_KEYWORDS)
        self._trained = False
        self.metadata: dict[str, Any] = {}

    # ── Entrenamiento ─────────────────────────────────────────────────────

    def train(self, df: pd.DataFrame, *, label_column: str | None = None) -> dict[str, Any]:
        """Entrena un binario calibrado por tecnología.

        Args:
            df: DataFrame con ``titulo``, ``descripcion`` y al menos una fuente
                de etiquetas. Para que el entrenamiento **no sea circular** debe
                traer ``tecnologia_humana`` (feedback humano) y/o
                ``tecnologia_llm`` (etiquetado LLM, admite ``"SAP:0.9,…"``);
                ``tecnologia`` (keywords) es el último recurso y dispara un
                WARNING porque la escribe el mismo regex que ve el texto.
                Opcionalmente: ``cpv`` e ``importe``.
            label_column: Fuerza la columna de etiquetas y salta la resolución
                automática. Pasar ``"tecnologia"`` es explícitamente circular y
                también avisa.

        Returns:
            Métricas globales y desglose ``per_tech``. Las de ``per_tech`` son
            del **test set** al umbral que se sirve de verdad; el umbral se
            eligió en validación. Si no hay positivos suficientes para ningún
            tier ML, devuelve ``{"error": "no_ml_techs"}``.
        """
        import numpy as np

        resolution = _resolver_entrenamiento_etiquetas(df, label_column)
        if resolution is None:
            return {"error": "missing_tecnologia_column"}

        texts, Y, positives = _build_multilabel_dataset(
            resolution.df, self.labels, label_column=resolution.column
        )
        n_rows = len(texts)
        if n_rows < 20:
            return {"error": "insufficient_data", "n_samples": n_rows}

        cfg = _TrainConfig.desde_settings()
        split = _split_indices(Y, juzgadas=resolution.juzgadas, random_state=42)
        X_train = [texts[i] for i in split.train]
        X_val = [texts[i] for i in split.val]
        X_test = [texts[i] for i in split.test]
        Y_test = (
            Y[split.test] if len(split.test) else np.zeros((0, len(self.labels)), dtype=np.int8)
        )
        # Predicciones en test de TODAS las etiquetas (tier rules incluido) al
        # umbral servido: es lo que alimenta el micro/macro-F1 global.
        Y_pred_test = np.zeros_like(Y_test)

        per_tech: dict[str, dict[str, object]] = {}
        ml_ready_f1s: list[float] = []
        for j, label in enumerate(self.labels):
            y_pred_col, entry = self._entrenar_etiqueta(
                label,
                n_pos=positives[j],
                y=Y[:, j],
                split=split,
                X=texts,
                X_train=X_train,
                X_val=X_val,
                X_test=X_test,
                cfg=cfg,
            )
            if y_pred_col is not None:
                Y_pred_test[:, j] = y_pred_col
            per_tech[label] = entry
            f1_etiqueta = entry.get("f1")
            if entry.get("tier") == _TIER_ML_READY and isinstance(f1_etiqueta, int | float):
                ml_ready_f1s.append(float(f1_etiqueta))

        self._trained = True
        return self._compilar_metricas_entrenamiento(
            resolution=resolution,
            split=split,
            n_rows=n_rows,
            Y_test=Y_test,
            Y_pred_test=Y_pred_test,
            per_tech=per_tech,
            ml_ready_f1s=ml_ready_f1s,
        )

    # ── Helpers de entrenamiento ──────────────────────────────────────────

    def _evaluar_tier_rules(
        self,
        label: str,
        *,
        n_pos: int,
        motivo: str,
        X_test: list[str],
        y_test: _NDArray,
    ) -> tuple[_NDArray | None, dict[str, object]]:
        """Asigna ``label`` al tier ``rules`` y evalúa su fallback en test."""
        import numpy as np

        self._tier[label] = _TIER_RULES
        self._thresholds[label] = self._rules_threshold(label)
        served = self._threshold_for(label)
        kws = self._fallback_keywords.get(label, [])
        y_pred: _NDArray | None = None
        if X_test:
            y_pred = np.array(
                [1 if _keyword_fallback_score(t, kws) >= served else 0 for t in X_test],
                dtype=np.int8,
            )
        entry: dict[str, object] = {
            "tier": _TIER_RULES,
            "n_positive": n_pos,
            "threshold": round(served, 4),
            "note": motivo,
            **self._test_scores(y_test, y_pred),
        }
        return y_pred, entry

    def _entrenar_etiqueta(
        self,
        label: str,
        *,
        n_pos: int,
        y: _NDArray,
        split: _Split,
        X: list[str],
        X_train: list[str],
        X_val: list[str],
        X_test: list[str],
        cfg: _TrainConfig,
    ) -> tuple[_NDArray | None, dict[str, object]]:
        """Entrena, calibra umbral y evalúa una etiqueta (o la degrada a ``rules``)."""
        import numpy as np
        from sklearn.metrics import average_precision_score

        y_train = y[split.train]
        y_val = y[split.val] if len(split.val) else np.array([], dtype=np.int8)
        y_test = y[split.test] if len(split.test) else np.array([], dtype=np.int8)

        fragile = n_pos < cfg.min_ready
        tier = _TIER_FRAGILE if fragile else _TIER_ML_READY
        if n_pos < cfg.min_fragile:
            return self._evaluar_tier_rules(
                label, n_pos=n_pos, motivo="fallback_keywords", X_test=X_test, y_test=y_test
            )
        if len(set(y_train)) < 2:
            return self._evaluar_tier_rules(
                label, n_pos=n_pos, motivo="train_single_class", X_test=X_test, y_test=y_test
            )

        try:
            pipe = _make_tech_pipeline(fragile=fragile, fragile_c=cfg.fragile_c)
            pipe.fit(X_train, y_train)
        except Exception as exc:
            log.warning("tech_classifier.fit_failed", label=label, tier=tier, error=str(exc))
            return self._evaluar_tier_rules(
                label,
                n_pos=n_pos,
                motivo=f"fit_failed: {exc.__class__.__name__}",
                X_test=X_test,
                y_test=y_test,
            )

        cv_f1_mean, cv_f1_std = self._cv_f1(
            X_train,
            y_train,
            n_pos=n_pos,
            fragile=fragile,
            fragile_c=cfg.fragile_c,
            label=label,
        )
        proba_val = pipe.predict_proba(X_val)[:, 1] if len(y_val) and len(set(y_val)) >= 2 else None
        chosen_threshold, f1_val = _elegir_umbral_val(
            proba_val, y_val, tier=tier, cfg=cfg, label=label
        )

        self._models[label] = pipe
        self._thresholds[label] = chosen_threshold
        self._tier[label] = tier
        # El umbral SERVIDO puede no ser el elegido: ML_TECH_THRESHOLDS tiene
        # prioridad en predicción, así que reportar métricas del elegido sería
        # describir un modelo que no se está sirviendo.
        served = self._threshold_for(label)

        pr_auc: float | None = None
        y_pred: _NDArray | None = None
        if X_test:
            proba_test = pipe.predict_proba(X_test)[:, 1]
            y_pred = (proba_test >= served).astype(int)
            if len(set(y_test)) >= 2:
                try:
                    pr_auc = float(average_precision_score(y_test, proba_test))
                except ValueError as exc:  # test degenerado
                    log.warning("tech_classifier.pr_auc_failed", label=label, error=str(exc))
            # Lo servido aprende también de validación y test, que con
            # ``juzgadas`` son el 40 % de las etiquetas del LLM. Umbral y
            # métricas son los del ajuste de arriba, que no vio esas filas.
            self._models[label] = _make_tech_pipeline(fragile=fragile, fragile_c=cfg.fragile_c)
            self._models[label].fit(X, y)

        entry: dict[str, object] = {
            "tier": tier,
            "n_positive": n_pos,
            "threshold": round(served, 4),
            "threshold_tuned_on_val": round(chosen_threshold, 4),
            "threshold_overridden": abs(served - chosen_threshold) > 1e-9,
            "pr_auc": round(pr_auc, 4) if pr_auc is not None else None,
            # Diagnósticos que NO corresponden al umbral servido: el CV usa
            # el 0.5 implícito de `predict()` y f1_val es optimista porque
            # el umbral se eligió justo sobre esas filas.
            "f1_cv_mean": round(cv_f1_mean, 4) if cv_f1_mean is not None else None,
            "f1_cv_std": round(cv_f1_std, 4) if cv_f1_std is not None else None,
            "f1_val_tuning": round(f1_val, 4) if f1_val is not None else None,
            **self._test_scores(y_test, y_pred),
        }
        return y_pred, entry

    def _compilar_metricas_entrenamiento(
        self,
        *,
        resolution: LabelResolution,
        split: _Split,
        n_rows: int,
        Y_test: _NDArray,
        Y_pred_test: _NDArray,
        per_tech: dict[str, dict[str, object]],
        ml_ready_f1s: list[float],
    ) -> dict[str, Any]:
        """Consolida métricas globales, rellena ``self.metadata`` y registra el resumen."""
        n_models = len(self._models)
        n_rules = sum(1 for t in self._tier.values() if t == _TIER_RULES)
        if n_models == 0:
            return {
                "error": "no_ml_techs",
                "per_tech": per_tech,
                "n_samples": n_rows,
                "label_column": resolution.column,
                "labels_circulares": resolution.circular,
                # También en el camino de error: el registro tiene que poder
                # decir con qué etiquetas se intentó, o el rechazo no informa.
                "label_source_counts": dict(resolution.counts),
                "label_sources": dict(resolution.counts),
            }

        # None y no 0.0 cuando no hay nada medido (sin test set, o sin ninguna
        # etiqueta ml_ready): un 0.0 se lee como "el modelo es pésimo" cuando lo
        # que pasa es que no hay medición.
        macro_f1_ml_ready = float(sum(ml_ready_f1s) / len(ml_ready_f1s)) if ml_ready_f1s else None
        globales = self._global_scores(Y_test, Y_pred_test)
        metrics: dict[str, Any] = {
            # Renombrada: promedia SÓLO las etiquetas del tier con más
            # positivos —un promedio de los aprobados—. La métrica global es
            # macro_f1_all_labels / micro_f1_all_labels.
            "macro_f1_ml_ready_only": (
                round(macro_f1_ml_ready, 4) if macro_f1_ml_ready is not None else None
            ),
            **globales,
            "n_models": n_models,
            "n_rules_fallback": n_rules,
            "n_train": len(split.train),
            "n_val": len(split.val),
            "n_test": len(split.test),
            "n_samples": n_rows,
            "label_column": resolution.column,
            "labels_circulares": resolution.circular,
            # Dos nombres para el mismo conteo, a propósito y acotado:
            # ``label_source_counts`` es el que ya lee el gate de
            # ``scheduler/jobs/tech_training_run.py`` y no se renombra desde
            # aquí; ``label_sources`` es el nombre con el que el conteo viaja
            # al registro de entrenamientos y al step summary del workflow.
            "label_source_counts": dict(resolution.counts),
            "label_sources": dict(resolution.counts),
            "split_estratificado": split.stratified,
            "per_tech": per_tech,
        }
        self.metadata = {
            **{k: v for k, v in metrics.items() if k != "per_tech"},
            "trained_at": datetime.now(UTC).isoformat(),
            "labels": list(self.labels),
            "thresholds": dict(self._thresholds),
            "tier": dict(self._tier),
        }
        log.info(
            "tech_classifier.trained",
            macro_f1_ml_ready_only=metrics["macro_f1_ml_ready_only"],
            macro_f1_all_labels=metrics["macro_f1_all_labels"],
            micro_f1_all_labels=metrics["micro_f1_all_labels"],
            labels_circulares=resolution.circular,
            n_models=n_models,
            n_rules_fallback=n_rules,
        )
        return metrics

    def _cv_f1(
        self,
        X_train: list[str],
        y_train: _NDArray,
        *,
        n_pos: int,
        fragile: bool,
        fragile_c: float,
        label: str,
    ) -> tuple[float | None, float | None]:
        """F1 por cross-validation en train. Diagnóstico, no la métrica servida.

        ``cross_val_score(scoring="f1")`` llama a ``predict()``, así que mide el
        umbral 0.5 implícito de sklearn — no el que se sirve. Se reporta aparte
        (``f1_cv_mean``) precisamente para que no se confunda con ``f1``.
        """
        import numpy as np
        from sklearn.model_selection import (
            RepeatedStratifiedKFold,
            StratifiedKFold,
            cross_val_score,
        )

        if len(set(y_train)) < 2:
            return None, None
        splitter: Any
        if n_pos >= 30:
            splitter = StratifiedKFold(n_splits=3, shuffle=True, random_state=42)
        elif n_pos >= 15:
            splitter = RepeatedStratifiedKFold(n_splits=2, n_repeats=3, random_state=42)
        else:
            return None, None
        try:
            scores = cross_val_score(
                _make_tech_pipeline(fragile=fragile, fragile_c=fragile_c),
                X_train,
                y_train,
                cv=splitter,
                scoring="f1",
            )
        except Exception as exc:
            log.warning("tech_classifier.cv_failed", label=label, error=str(exc))
            return None, None
        mean = float(np.mean(scores))
        std = float(np.std(scores))
        log.info(
            "tech_classifier.cv_f1", label=label, cv_f1_mean=round(mean, 4), cv_f1_std=round(std, 4)
        )
        return mean, std

    @staticmethod
    def _test_scores(y_test: _NDArray, y_pred: _NDArray | None) -> dict[str, Any]:
        """P/R/F1 en test al umbral servido, o ``None`` si no hay test set.

        ``support`` es el nº de positivos de la etiqueta en test: sin él, un
        F1 de 0.0 no distingue "el modelo falla" de "no había nada que acertar".
        """
        from sklearn.metrics import f1_score, precision_score, recall_score

        if y_pred is None or len(y_test) == 0:
            return {"f1": None, "precision": None, "recall": None, "support_test": 0}
        return {
            "f1": round(float(f1_score(y_test, y_pred, zero_division=0)), 4),
            "precision": round(float(precision_score(y_test, y_pred, zero_division=0)), 4),
            "recall": round(float(recall_score(y_test, y_pred, zero_division=0)), 4),
            "support_test": int(y_test.sum()),
        }

    def _global_scores(self, Y_test: _NDArray, Y_pred_test: _NDArray) -> dict[str, Any]:
        """Micro-F1 y macro-F1 sobre **todas** las etiquetas, rules incluidas.

        ``macro_f1_ml_ready_only`` promedia sólo el tier con más positivos, que
        son justo las etiquetas fáciles: es un promedio de los aprobados y
        sobreestima el sistema. Estas dos cifras cubren el universo entero,
        cada etiqueta con el score que de verdad se sirve para ella (modelo o
        keywords), que es la única forma de que el número describa lo que el
        usuario recibe.
        """
        import numpy as np
        from sklearn.metrics import f1_score

        if Y_test.shape[0] == 0:
            return {
                "micro_f1_all_labels": None,
                "macro_f1_all_labels": None,
                "macro_f1_labels_con_soporte": None,
                "n_labels": len(self.labels),
                "n_labels_sin_soporte_en_test": len(self.labels),
            }
        soporte = Y_test.sum(axis=0)
        con_soporte = np.flatnonzero(soporte > 0)
        macro_con_soporte = (
            float(
                f1_score(
                    Y_test[:, con_soporte],
                    Y_pred_test[:, con_soporte],
                    average="macro",
                    zero_division=0,
                )
            )
            if len(con_soporte)
            else None
        )
        return {
            "micro_f1_all_labels": round(
                float(f1_score(Y_test, Y_pred_test, average="micro", zero_division=0)), 4
            ),
            "macro_f1_all_labels": round(
                float(f1_score(Y_test, Y_pred_test, average="macro", zero_division=0)), 4
            ),
            "macro_f1_labels_con_soporte": (
                round(macro_con_soporte, 4) if macro_con_soporte is not None else None
            ),
            "n_labels": len(self.labels),
            "n_labels_sin_soporte_en_test": int((soporte == 0).sum()),
        }

    # ── Predicción ────────────────────────────────────────────────────────

    def _score_one(self, augmented_text: str) -> dict[str, float]:
        """Calcula score por tecnología (modelo o fallback rules)."""
        scores: dict[str, float] = {}
        for label in self.labels:
            tier = self._tier.get(label, _TIER_RULES)
            if tier == _TIER_RULES:
                scores[label] = _keyword_fallback_score(
                    augmented_text, self._fallback_keywords.get(label, [])
                )
            else:
                pipe = self._models.get(label)
                if pipe is None:
                    scores[label] = 0.0
                    continue
                try:
                    scores[label] = float(pipe.predict_proba([augmented_text])[0][1])
                except Exception:
                    # Sin esto, un pipeline roto puntúa 0.0 y es indistinguible
                    # de «esta tecnología no aparece en el texto».
                    log.warning("tech_classifier_predict_failed", label=label, exc_info=True)
                    scores[label] = 0.0
        return scores

    def _corroborar(
        self, scores: dict[str, float], thresholds: dict[str, float], augmented_text: str
    ) -> dict[str, float]:
        """Anula la predicción del modelo que no sostiene nada del texto ni el CPV.

        Los modelos de los tiers ML aprendieron de etiquetas de keywords
        (``labels_circulares``) sobre la población 48/72; fuera de ella
        extrapolan. Medido el 2026-10-31 tras rehacer la tabla entera
        (``etiquetas-tecnologia.yml``): con la CPV 32 recién entrada en el
        universo, el modelo ponía CLOUD_INFRA o CIBERSEGURIDAD a «Telèfon digital
        de sobretaula», «LLOGUER GRUA O SUPORT CÀMERA» o «Instal·lació 3 antenes»,
        y en la muestra de 100 eran la mayoría de las etiquetas sin respaldo en
        el título.

        Una etiqueta de un tier ML que pasaría su umbral se queda si el texto
        trae alguna keyword suya (las ambiguas, con la regla de
        ``_keyword_fallback_score``) o el CPV es 48/72; si no, su score pasa a 0 y
        no se persiste. El tier ``rules`` ya es keywords y no se toca. Solo se
        mira lo que pasaría el umbral: es lo único que llega a etiqueta, y
        comprobar keywords en todo lo demás costaría el grueso del precompute.
        """
        if _MARCA_CPV_TI in augmented_text.split():
            return scores
        out = dict(scores)
        for label, score in scores.items():
            if self._tier.get(label, _TIER_RULES) == _TIER_RULES or score < thresholds[label]:
                continue
            if _keyword_fallback_score(augmented_text, self._fallback_keywords.get(label, [])) <= 0:
                out[label] = 0.0
        return out

    def _rules_threshold(self, label: str) -> float:
        """Umbral del tier ``rules``, con la semántica que el score sí tiene.

        ``_keyword_fallback_score`` devuelve la **fracción** de keywords del
        label presentes en el texto, no una probabilidad: con las ~30 keywords
        de ORACLE, un texto que diga "Oracle Fusion" saca 2/30 = 0.07.
        Compararlo contra ``ML_TECH_DEFAULT_THRESHOLD`` (0.50) exigía que el
        texto contuviera la mitad del vocabulario de la tecnología —
        inalcanzable en la práctica: el tier ``rules`` no clasificaba nada.

        El umbral correcto para "al menos ``k`` keywords presentes" es
        ``(k - 0.5) / n_keywords``: cae estrictamente entre ``(k-1)/n`` y
        ``k/n``, así que no depende de la igualdad exacta de dos divisiones en
        coma flotante. Con el default ``k = 1`` la regla es "al menos una
        keyword", que es exactamente lo que hace ``matches_technology``.

        Se ajusta el umbral en vez de normalizar el score porque el score se
        persiste tal cual en ``licitacion_tecnologia_score.probabilidad``:
        renormalizarlo reescribiría el significado de datos ya escritos y de
        los cortes que otras superficies aplican sobre ellos.
        """
        kws = self._fallback_keywords.get(label, [])
        if not kws:
            return float(getattr(settings, "ML_TECH_DEFAULT_THRESHOLD", 0.50))
        try:
            k = int(getattr(settings, "ML_TECH_RULES_MIN_KEYWORDS", _RULES_MIN_KEYWORDS))
        except (TypeError, ValueError):
            k = _RULES_MIN_KEYWORDS
        k = max(1, min(k, len(kws)))
        return (k - 0.5) / len(kws)

    def _threshold_for(self, label: str) -> float:
        overrides = getattr(settings, "ML_TECH_THRESHOLDS", {}) or {}
        if label in overrides:
            try:
                return float(overrides[label])
            except (TypeError, ValueError):
                pass
        stored = self._thresholds.get(label)
        if stored is not None:
            return float(stored)
        # Sin umbral aprendido: el default de settings es una probabilidad y no
        # significa nada frente a una fracción de keywords (ver _rules_threshold).
        if self._tier.get(label, _TIER_RULES) == _TIER_RULES and self._fallback_keywords.get(label):
            return self._rules_threshold(label)
        return float(getattr(settings, "ML_TECH_DEFAULT_THRESHOLD", 0.50))

    def predict_one(
        self,
        text: str,
        *,
        cpv: str | None = None,
        importe: float | None = None,
    ) -> dict[str, Any]:
        """Devuelve scores, etiquetas predichas, principal y máximo.

        Los scores de las etiquetas en tier ``rules`` son fracciones de
        keywords, no probabilidades, y se comparan contra su propio umbral
        (ver :meth:`_rules_threshold`): no son comparables con los de los
        tiers ML aunque compartan el rango ``[0, 1]``.

        Returns:
            ``{"scores": {label: prob}, "predicted": [label, ...],
               "principal": label_or_none, "max_proba": float,
               "thresholds": {label: thr}, "low_confidence_techs": [label, ...]}``
        """
        if not self._trained:
            raise RuntimeError("TechnologyClassifier no entrenado.")
        augmented = _augment_text(preparar_texto_tecnologia(text), cpv=cpv, importe=importe)
        thresholds = {lbl: self._threshold_for(lbl) for lbl in self.labels}
        scores = self._corroborar(self._score_one(augmented), thresholds, augmented)
        predicted = [lbl for lbl in self.labels if scores.get(lbl, 0.0) >= thresholds[lbl]]
        predicted.sort(key=lambda lbl: scores.get(lbl, 0.0), reverse=True)
        if predicted:
            principal: str | None = predicted[0]
            max_proba = scores.get(predicted[0], 0.0)
        else:
            principal = None
            # max sobre todos los labels (informativo aunque no pase threshold)
            max_proba = max(scores.values()) if scores else 0.0
        low_conf = [lbl for lbl in predicted if self._tier.get(lbl) == _TIER_FRAGILE]
        return {
            "scores": scores,
            "predicted": predicted,
            "principal": principal,
            "max_proba": float(max_proba),
            "thresholds": thresholds,
            "low_confidence_techs": low_conf,
        }

    def predict_batch(
        self,
        items: list[dict[str, Any]],
    ) -> list[dict[str, Any]]:
        """Versión vectorizada de ``predict_one``.

        Args:
            items: Lista de dicts con ``text`` (obligatorio), ``cpv`` y
                ``importe`` opcionales.
        """
        if not self._trained:
            raise RuntimeError("TechnologyClassifier no entrenado.")
        if not items:
            return []

        augmented = [
            _augment_text(
                preparar_texto_tecnologia(str(item.get("text", "") or "")),
                cpv=item.get("cpv"),
                importe=item.get("importe"),
            )
            for item in items
        ]

        # Score por label en batch (más eficiente que llamadas individuales)
        n = len(augmented)
        per_label_scores: dict[str, list[float]] = {}
        for label in self.labels:
            tier = self._tier.get(label, _TIER_RULES)
            kws = self._fallback_keywords.get(label, [])
            if tier == _TIER_RULES:
                per_label_scores[label] = [_keyword_fallback_score(t, kws) for t in augmented]
            else:
                pipe = self._models.get(label)
                if pipe is None:
                    per_label_scores[label] = [0.0] * n
                    continue
                try:
                    proba = pipe.predict_proba(augmented)
                    per_label_scores[label] = [float(p[1]) for p in proba]
                except Exception:
                    log.warning(
                        "tech_classifier_predict_batch_failed", label=label, n=n, exc_info=True
                    )
                    per_label_scores[label] = [0.0] * n

        thresholds = {lbl: self._threshold_for(lbl) for lbl in self.labels}
        results: list[dict[str, Any]] = []
        for i in range(n):
            scores = self._corroborar(
                {lbl: per_label_scores[lbl][i] for lbl in self.labels}, thresholds, augmented[i]
            )
            predicted = sorted(
                (lbl for lbl in self.labels if scores[lbl] >= thresholds[lbl]),
                key=lambda lbl: scores[lbl],
                reverse=True,
            )
            if predicted:
                principal: str | None = predicted[0]
                max_proba = scores[predicted[0]]
            else:
                principal = None
                max_proba = max(scores.values()) if scores else 0.0
            low_conf = [lbl for lbl in predicted if self._tier.get(lbl) == _TIER_FRAGILE]
            results.append(
                {
                    "scores": scores,
                    "predicted": predicted,
                    "principal": principal,
                    "max_proba": float(max_proba),
                    "thresholds": thresholds,
                    "low_confidence_techs": low_conf,
                }
            )
        return results

    # ── Persistencia ──────────────────────────────────────────────────────

    def save(self, path: Path | None = None) -> Path:
        """Persiste el modelo con joblib + checksum SHA256."""
        import joblib

        target = path or _MODEL_PATH
        target.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(self, target, compress=3)
        sha256 = write_checksum(target)
        log.info(
            "tech_classifier.saved",
            path=str(target),
            sha256=sha256[:16],
            n_models=len(self._models),
        )
        return target

    @classmethod
    def load(cls, path: Path | None = None) -> TechnologyClassifier:
        """Carga un modelo serializado con joblib. Lanza FileNotFoundError si no existe.

        Verifica la integridad del fichero (pin out-of-band ML_TECH_MODEL_SHA256
        y/o checksum co-ubicado .sha256) antes de deserializar — ver
        ``shared.model_integrity`` para el razonamiento completo.
        """
        import joblib

        target = path or _MODEL_PATH
        if not target.exists():
            raise FileNotFoundError(f"TechnologyClassifier no encontrado: {target}")

        verify_model_integrity(
            target,
            pinned_sha256=str(getattr(settings, "ML_TECH_MODEL_SHA256", "") or ""),
            pin_setting_name="ML_TECH_MODEL_SHA256",
            model_label="tech_classifier",
            env=str(getattr(settings, "ENV", "dev")),
        )

        obj = joblib.load(target)
        # Aceptar instancias re-importadas vía __main__
        if type(obj).__name__ != cls.__name__:
            raise TypeError(f"El archivo no contiene un TechnologyClassifier: {type(obj)}")
        # ``cast`` y no ``isinstance``: la comprobación es por nombre, justo para
        # admitir la clase re-importada, y mypy no la puede estrechar.
        clf = cast(TechnologyClassifier, obj)
        # Sus palabras viajan en el pickle: sin esto, las apagadas seguirían etiquetando.
        from services.tecnologias_diccionario import apagados

        for (tec, kw), donde in apagados().items():
            if donde == "todo":
                clf._fallback_keywords[tec] = [
                    k for k in clf._fallback_keywords.get(tec, []) if k.lower() != kw
                ]
        return clf

    @classmethod
    def ensure_downloaded(
        cls,
        path: Path | None = None,
        repo: str = "Dkalds/TenderFlow",
        asset_name: str = "tech_classifier.pkl",
    ) -> bool:
        """Descarga el modelo de la última Release si no está en disco.

        Gemela de ``SAPClassifier.ensure_downloaded``, y por el mismo motivo:
        ``data/models/`` es efímero en los runners de Actions. Su ausencia era
        el agujero más ancho del subsistema — sin este método,
        ``precompute_ml_tecnologias`` no tenía forma alguna de conseguir el
        artefacto y salía ``no_model`` en **todas** las pasadas de
        ``scrape-daily.yml``, no solo desde el 2026-07-27.

        Quien publica el asset es ``.github/workflows/ml-entrenar.yml`` (modelo
        ``tecnologias``), en *latest*. Se busca como el SAP: tag fijo, luego
        *latest* y luego las recientes (``locate_release_asset``), así que una
        *latest* que deja de serlo porque otra Release se publica después no
        deja al clasificador sin modelo.

        Returns:
            True si el modelo está disponible (ya existía o se descargó).
            False si no se pudo resolver — el caller degrada a reglas.
        """
        from services.ml.model_artifacts import ensure_release_asset_downloaded

        return ensure_release_asset_downloaded(
            path or _MODEL_PATH,
            repo=repo,
            asset_name=asset_name,
            pinned_sha256=str(getattr(settings, "ML_TECH_MODEL_SHA256", "") or ""),
            pin_setting_name="ML_TECH_MODEL_SHA256",
            log_prefix="tech_classifier",
            logger=log,
        )

    @classmethod
    def is_available(cls, path: Path | None = None) -> bool:
        """True si existe un modelo entrenado **en disco**, sin tocar la red.

        Mismo contrato que ``SAPClassifier.is_available``: barato porque lo
        llaman el ingest y la API. Para un runner efímero, :meth:`resolve_artifact`.
        """
        return (path or _MODEL_PATH).exists()

    @classmethod
    def resolve_artifact(cls) -> Path | None:
        """Artefacto servible, bajándolo de la Release si hace falta.

        Hoy nadie registra versiones de ``tech_classifier`` en
        ``model_versions``, así que el primer canal devuelve ``None``. Va por él
        igualmente para que el día que se registre una versión no haya que
        descubrir que este camino no la miraba.

        El tercer canal —:meth:`ensure_downloaded`, el asset de la Release por
        nombre— es el que trae el artefacto sin registro. Lo sube
        ``.github/workflows/ml-entrenar.yml`` (modelo ``tecnologias``) a la Release *latest* cuando el gate
        de etiquetas no circulares lo deja pasar; la primera vez fue el
        2026-09-27. Mientras siga publicado, llamar aquí sin el fichero en disco
        lo descarga de GitHub, así que un test que llegue hasta este método sin
        mocks sale a la red.
        """
        from services.ml.model_artifacts import resolve_servable_artifact

        artefacto = resolve_servable_artifact("tech_classifier", _MODEL_PATH)
        if artefacto is not None:
            return artefacto
        return _MODEL_PATH if cls.ensure_downloaded() else None


# ── Entrenamiento desde la BD ─────────────────────────────────────────────


def train_from_db(
    *,
    etiquetas_precargadas: Mapping[str, Mapping[str, str | None]] | None = None,
) -> dict[str, Any]:
    """Carga ``licitaciones`` desde la BD y entrena el ``TechnologyClassifier``.

    Persiste el modelo en ``data/models/tech_classifier.pkl`` si tiene al
    menos un tier ML entrenado.

    Si el llamante ya consultó las etiquetas no circulares (p. ej. el gate de
    ``scheduler/jobs/tech_training_run.py``), puede pasarlas en
    ``etiquetas_precargadas`` para evitar ejecutar esa consulta dos veces.

    **Etiquetas no circulares.** La columna ``tecnologia`` la escriben los
    conectores con ``matches_technology()`` sobre el mismo
    ``titulo``/``descripcion`` que después ve el modelo: entrenar contra ella
    es enseñarle a reproducir un regex que ya tenemos. Por eso, además de la
    query base, se traen las dos fuentes independientes vía
    ``LicitacionRepository.etiquetas_tecnologia_no_circulares()`` (el SQL vive
    en ``db/``, ADR-022) y se pasan como columnas ``tecnologia_humana`` y
    ``tecnologia_llm``, que ``_resolver_label_column`` prioriza sobre las
    keywords. Si ninguna aporta datos, ``train()`` sigue funcionando pero emite
    ``tech_classifier.circular_labels``: el entrenamiento es circular y sus
    métricas no significan lo que parecen.

    **Población acotada (S6.1).** La query base es la misma que la del
    clasificador binario (``filas_entrenamiento_tecnologia``): las fuentes cuyo
    conector filtró por señal tecnológica antes de persistir. El motivo, con el
    dato que lo sostiene, está junto al predicado en ``db/``.

    El parámetro ``db_path`` y el fallback ``sqlite3.connect()`` se retiraron
    con ADR-021: ningún llamador pasaba una ruta, y ese fallback fue el
    vehículo de un bug real —hasta ADR-020 la condición era
    ``is_turso_backend()``, que devolvía ``False`` con Postgres activo, así que
    la función leía siempre un fichero SQLite local vacío en vez de los datos
    reales. Con un solo motor la clase de bug desaparece.
    """
    import pandas as pd

    from db.repositories.ml_dataset import filas_entrenamiento_tecnologia

    df = pd.DataFrame(filas_entrenamiento_tecnologia())

    # Etiquetas independientes del regex. Si la consulta falla el
    # entrenamiento sigue (degradando a circular, con su warning), pero no se
    # cae: es una mejora de la etiqueta, no un requisito para entrenar.
    externas: Mapping[str, Mapping[str, str | None]]
    if etiquetas_precargadas is not None:
        externas = etiquetas_precargadas
    else:
        try:
            from db.repositories.licitaciones import LicitacionRepository

            externas = LicitacionRepository().etiquetas_tecnologia_no_circulares()
        except Exception as exc:
            log.warning("tech_classifier.etiquetas_externas_fallidas", error=str(exc))
            externas = {}

    if externas and not df.empty:
        for columna in (_LABEL_COL_HUMAN, _LABEL_COL_LLM):
            df[columna] = [
                externas.get(str(ident), {}).get(columna) for ident in df["id_externo"].tolist()
            ]

    log.info(
        "tech_classifier.train_from_db.loaded",
        n_rows=len(df),
        n_etiquetas_externas=len(externas),
    )
    clf = TechnologyClassifier()
    metrics = clf.train(df)
    registrar_entrenamiento(metrics)
    if "error" not in metrics:
        clf.save()
    return metrics


def registrar_entrenamiento(metrics: dict[str, Any], path: Path | None = None) -> Path:
    """Anota el entrenamiento en el registro append-only del multi-tecnología.

    Existe porque este modelo **no** se registra en ``model_versions`` —su
    ``load`` no consulta el registry, así que una fila ``is_active`` allí sería
    un metadato decorativo (ver ``scheduler/jobs/tech_training_run.py``)— y sin
    ningún registro no queda rastro de con qué etiquetas se entrenó cada
    artefacto publicado. Lo que interesa auditar es exactamente eso:
    ``label_sources``, el conteo por origen de la etiqueta.

    Comparte mecanismo (no fichero) con el registro del binario:
    ``services.ml.classifier_training._append_to_registry``.

    **Dónde vive de verdad cada entrada.** ``data/models/`` está en
    ``.gitignore`` y el runner es efímero, así que en CI el fichero arranca
    vacío y contiene una sola entrada: la del run. El histórico solo se acumula
    en local. Lo que persiste del run es el **step summary**, donde
    ``ml-entrenar.yml`` (modelo ``tecnologias``) vuelca esta entrada — por eso la entrada tiene que ser
    autosuficiente (fecha, columna elegida, conteo por origen) y no un delta
    contra la anterior.
    """
    from services.ml.classifier_training import _append_to_registry

    entrada: dict[str, Any] = {
        "trained_at": datetime.now(UTC).isoformat(),
        "modelo": "tech_classifier",
        "label_sources": dict(metrics.get("label_sources") or {}),
        "label_column": metrics.get("label_column"),
        "labels_circulares": metrics.get("labels_circulares"),
        "n_samples": metrics.get("n_samples"),
        "n_models": metrics.get("n_models"),
        "macro_f1_all_labels": metrics.get("macro_f1_all_labels"),
        "error": metrics.get("error"),
    }
    return _append_to_registry(entrada, path=path or _REGISTRY_PATH)
