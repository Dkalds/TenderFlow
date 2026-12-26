"""Modelo de baja ganadora — regresión cuantílica p10/p50/p90 (Fase 6.1).

Tres ``HistGradientBoostingRegressor`` con pérdida cuantílica: la predicción
de negocio es un **intervalo** ("baja esperada 12-18%, mediana 15%"), no un
punto — un punto sin incertidumbre invita a sobreconfianza en pujas.

El target es la baja **agregada por expediente** (una fila por licitación),
la misma magnitud que sirve ``predicciones_baja`` y que mide
``services.ml.calibration`` — ver ``db.repositories.ml_dataset``.

Validación **rolling-origin**: varios cortes temporales sucesivos en vez de un
único holdout de seis meses, cuyo resultado dependía de que ese semestre
concreto fuera representativo. El criterio de activación usa la media entre
folds. Baseline a batir: la media histórica suavizada del segmento
(``baja_media_organo_cpv4`` → ``baja_media_cpv4`` → ``baja_media_organo`` →
media global del train), que es lo que sirve ``baja_de_referencia``. Se compara
además con pérdida pinball en q=0.5 para las dos, porque el MAE lo minimiza la
mediana y enfrentar un p50 contra una *media* favorece al modelo.

Los folds se cortan por la fecha de **adjudicación**, que es cuando la etiqueta
pasa a ser observable. No contradice el ancla temporal único de
``services.ml.features`` —las features se siguen mirando desde la publicación,
en entrenamiento y en scoring—: son dos preguntas distintas. El ancla dice
"¿qué se sabía del mercado al publicar esta licitación?"; el corte del fold dice
"¿qué filas tenían ya resultado conocido en este instante?". Cortar el train por
publicación respondía a la segunda con la primera y le daba al modelo bajas que
todavía no habían ocurrido.

Validación y calibración usan solo expedientes **abiertos al publicarse**
(:func:`_abiertas_al_publicar`), que son los que se puntúan. El train los usa
todos: los publicados ya adjudicados no describen lo que se sirve, pero quitarlos
no mejora el error (medido el 2026-12-25 sobre una muestra del 37 % de los pares,
igual que bajarles el peso o añadir más medias históricas de competencia; lo que
sí ayudaría, el número de ofertas del propio expediente, no existe al predecir).

**Criterio de honestidad del RFC**: si el MAE(p50) no mejora el baseline ≥10%
relativo, la versión se registra pero NO se activa, y el serving sigue siendo
el baseline.

**Y el criterio que faltaba (S6.4)**: además de la mejora relativa, la mejora
**absoluta** tiene que superar la dispersión de ``mae_p50`` entre folds
(``services.ml.promotion.evaluar_promocion_predictiva``). Con v2 esa cuenta
salía 0.005 contra 0.0129: una mejora dos veces y media menor que su propio
error de medición. El motivo, con su número, queda en
``model_versions.notes`` como ``promotion_reason``.

Los intervalos se **conformalizan** (split-CQR asimétrico, un offset por
extremo) sobre un bloque temporal que el ajuste no vio: cada cola del 10 % pasa
a cumplirse por construcción en vez de depender de que los tres cuantiles
salgan bien calibrados por su cuenta. Por lado y no simétrico porque el target
tiene masa en 0 (adjudicar al presupuesto): ver
:func:`_offsets_conformal_por_lado` y :func:`motivos_cobertura`.

Además del intervalo, un clasificador auxiliar estima **P(sin baja)**
(:data:`UMBRAL_SIN_BAJA`), que en la práctica es la probabilidad de que solo
se presente un licitador. Solo se sirve si bate a la prevalencia en Brier.

El **baseline** (:func:`predecir_baseline`, lo que se sirve mientras no haya
versión activa) se conformaliza igual, pero contra los pares
predicción↔realidad que él mismo generó en producción — ver
:func:`offset_conformal_baseline`. Su ±40% relativo original no tenía ninguna
garantía de cobertura pese a servirse como "p10-p90"; medido sobre 406 pares
cubría el 24%, no el 80%.

Registro en ``model_versions`` (name="baja_model") con métricas completas;
activación manual vía ``db.model_registry.activate_version`` o automática si
``ML_PRED_AUTO_ACTIVATE=true`` y se cumplen los criterios.
"""

from __future__ import annotations

import math
import random
from collections import Counter
from collections.abc import Mapping
from dataclasses import dataclass, replace
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any, TypedDict

from observability.logging import get_logger
from services.ml.features import (
    CATEGORICAL_COLUMNS,
    FEATURE_COLUMNS,
    FilaDataset,
    _fecha_dt,
    construir_dataset_baja,
    fecha_valida,
)
from services.ml.promotion import huella_dataset

if TYPE_CHECKING:
    import numpy as np
    import numpy.typing as npt
    from sklearn.ensemble import HistGradientBoostingClassifier, HistGradientBoostingRegressor

    from services.ml.promotion import DecisionPredictiva

log = get_logger(__name__)

MODEL_NAME = "baja_model"
#: El modelo **por lote** (backlog P2): misma arquitectura, entrenado sobre
#: ``construir_dataset_baja(por_lote=True)``. Nombre y artefacto propios para
#: que registrarlo o activarlo no toque nunca la versión agregada que se sirve.
MODEL_NAME_LOTE = "baja_model_lote"
QUANTILES = (0.10, 0.50, 0.90)
MIN_TRAIN_SAMPLES = 200
_MIN_VALID_SAMPLES = 30
# Rutas BASE de los artefactos. `entrenar` no publica aquí sino en
# `<stem>-<sha256[:12]>.pkl` del mismo directorio (ver `rename_to_content_address`
# en services/ml/model_artifacts.py); `save()`/`load()` sin ruta siguen usándolas tal
# cual para el uso local.
_MODEL_PATH = Path(__file__).parents[2] / "data" / "models" / "baja_model.pkl"
_MODEL_PATH_LOTE = Path(__file__).parents[2] / "data" / "models" / "baja_model_lote.pkl"
# Tope físico del target: una baja real vive en [0, 1); el clip evita que
# outliers residuales empujen predicciones absurdas.
_BAJA_MAX = 0.95
# Semiancho relativo del intervalo del baseline antes de conformalizar (la
# heurística original: ±40% de la mediana). No es una cobertura, es una
# *forma*: lo que la convierte en un intervalo del 80% es el offset conformal.
_BASELINE_ANCHO_RELATIVO = 0.4
# Fracción de bajas realizadas negativas a partir de la cual el offset simétrico
# deja de ser inocuo: por encima, la cobertura se está comprando estirando el
# extremo superior porque el inferior no puede bajar de 0. Ver
# :func:`offset_conformal_baseline`.
_FRACCION_NEGATIVA_TOLERADA = 0.05
# Criterios de activación (acceptance del RFC).
MEJORA_MINIMA_RELATIVA = 0.10
# Cobertura nominal del intervalo servido (p10..p90).
_COBERTURA_NOMINAL = 0.80
# Lo que cada extremo puede dejar fuera: un 10 % por debajo de p10 y otro por
# encima de p90. El gate lo juzga **por lado** y con su tolerancia, no sobre la
# cobertura total: el RFC pedía cobertura en (0,75, 0,85), y con una masa de
# bajas exactamente 0 hasta el intervalo de los cuantiles verdaderos cubre más
# del 80 % (los ceros caen sobre p10 = 0, ni dentro holgado ni fuera). Eso
# rechazó la v5 (cobertura 0,875) con una mejora del 15 %. Ver
# :func:`motivos_cobertura`.
_COLA_NOMINAL = (1.0 - _COBERTURA_NOMINAL) / 2
_TOLERANCIA_COLA = 0.05
# Por debajo de este umbral la baja cuenta como "sin baja": adjudicado al
# presupuesto (redondeo incluido). En PLACSP es el 28 % de los pares, casi
# siempre con un único licitador.
UMBRAL_SIN_BAJA = 0.0005

_BASELINE_FALLBACK = ("baja_media_organo_cpv4", "baja_media_cpv4", "baja_media_organo")

# Techo de cardinalidad de una categórica nativa: HistGradientBoosting rechaza
# cualquier columna con más de ``max_bins`` (255) valores distintos.
MAX_CATEGORIAS = 255
# Bucket de cola larga cuando una columna supera el techo. El sentinel no puede
# colisionar con un valor real (CPV, CCAA, tipo de contrato…).
CATEGORIA_OTRAS = "__otras__"

# Hiperparámetros de partida (los que estuvieron fijos desde la Fase 6.1).
_ValorHiper = int | float | None


class _Hiper(TypedDict):
    max_iter: int
    learning_rate: float
    max_depth: int | None
    min_samples_leaf: int
    l2_regularization: float


_HIPER_BASE: _Hiper = {
    "max_iter": 300,
    "learning_rate": 0.06,
    "max_depth": 6,
    "min_samples_leaf": 30,
    "l2_regularization": 0.0,
}
# Rejilla de la búsqueda aleatoria. Se explora solo con q=0.5 y los ganadores
# se reutilizan en p10/p90: triplicar la búsqueda para afinar las colas no
# compensa en un reentrenamiento mensual.
_REJILLA: dict[str, list[_ValorHiper]] = {
    "max_iter": [200, 300, 500],
    "learning_rate": [0.03, 0.06, 0.10],
    "max_depth": [4, 6, 8, None],
    "min_samples_leaf": [15, 30, 60],
    "l2_regularization": [0.0, 0.1, 1.0],
}


class FeatureSchemaMismatch(RuntimeError):
    """El artefacto se entrenó con otro conjunto (u orden) de columnas.

    ``BajaModel.predict`` construye la matriz con el ``FEATURE_COLUMNS`` del
    módulo, no con el que vio el ajuste. Si el ``.pkl`` activo es anterior a un
    cambio de features, sus árboles reciben columnas distintas en las mismas
    posiciones y devuelven números sin significado, en silencio. El serving
    trata esta excepción degradando al baseline (``services.ml.scoring``).
    """


@dataclass
class Prediccion:
    licitacion_id: str
    p10: float
    p50: float
    p90: float
    #: ``None`` = predicción del expediente entero (ver ``FilaDataset``).
    lote_numero: str | None = None
    #: P(baja < :data:`UMBRAL_SIN_BAJA`): adjudicar al presupuesto. ``None`` si
    #: el artefacto no lo trae o su clasificador no batió a la prevalencia.
    prob_sin_baja: float | None = None


def _aprender_categorias(filas: list[FilaDataset], col: str) -> dict[str, int]:
    """Mapa valor→ordinal de una columna categórica, acotado a ``MAX_CATEGORIAS``.

    ``HistGradientBoostingRegressor`` rechaza una categórica nativa con más de
    ``max_bins`` (255) valores distintos. En agosto de 2026 ``cpv4`` alcanzó
    1061 códigos y ``entrenar()`` empezó a morir con ``ValueError`` en cada
    pasada de la pipeline. El fallo era invisible desde CI —
    ``_run_post_ingestion_steps`` se traga la excepción y el run sale verde,
    con un email como único aviso — así que el modelo de baja se quedó
    congelado en su última versión mientras el scoring seguía sirviéndola.

    Se conservan los ``MAX_CATEGORIAS - 1`` valores más frecuentes y el resto
    cae en ``CATEGORIA_OTRAS``: la cola larga de CPV son códigos con un puñado
    de observaciones cada uno, sin señal propia para un árbol, y ``cpv2`` ya
    aporta la división gruesa. Lo mismo vale para ``organo`` y ``provincia``,
    que entraron después con cardinalidad alta por naturaleza. El orden es
    determinista (frecuencia desc, valor asc) para que dos entrenamientos sobre
    el mismo dataset den el mismo mapa.
    """
    frecuencias = Counter(str(f.features[col]) for f in filas)
    if len(frecuencias) <= MAX_CATEGORIAS:
        return {v: i for i, v in enumerate(sorted(frecuencias))}

    conservados = sorted(
        sorted(frecuencias, key=lambda v: (-frecuencias[v], v))[: MAX_CATEGORIAS - 1]
    )
    log.info(
        "baja_model_categorias_agrupadas",
        columna=col,
        distintos=len(frecuencias),
        conservados=len(conservados),
    )
    mapa = {v: i for i, v in enumerate(conservados)}
    mapa[CATEGORIA_OTRAS] = len(conservados)
    return mapa


def _codificar(
    filas: list[FilaDataset], categorias: dict[str, dict[str, int]] | None = None
) -> tuple[npt.NDArray[np.float64], dict[str, dict[str, int]]]:
    """Matriz numérica: categóricas por ordinal aprendido en train.

    Un valor no visto en entrenamiento va al bucket de cola larga si la columna
    se agrupó (``CATEGORIA_OTRAS``) y a ``-1`` si no. ``-1`` es una categoría
    desconocida para el ``OrdinalEncoder`` interno de sklearn, que la mapea a
    NaN → se trata como faltante. Los modelos serializados antes de que
    existiera el bucket no lo tienen en su mapa y conservan el comportamiento
    anterior sin reentrenar.
    """
    import numpy as np

    aprender = categorias is None
    cats: dict[str, dict[str, int]] = categorias if categorias is not None else {}
    if aprender:
        for col in CATEGORICAL_COLUMNS:
            cats[col] = _aprender_categorias(filas, col)

    X = np.full((len(filas), len(FEATURE_COLUMNS)), np.nan, dtype=np.float64)
    for i, fila in enumerate(filas):
        for j, col in enumerate(FEATURE_COLUMNS):
            valor = fila.features.get(col)
            if col in CATEGORICAL_COLUMNS:
                mapa = cats.get(col, {})
                X[i, j] = float(mapa.get(str(valor), mapa.get(CATEGORIA_OTRAS, -1)))
            elif valor is not None:
                X[i, j] = float(valor)
    return X, cats


def _columnas_observadas(X: npt.NDArray[np.float64]) -> tuple[list[bool], list[str]]:
    """``(máscara, nombres descartados)`` de las columnas con algún valor.

    ``HistGradientBoostingRegressor`` no admite una columna numérica **entera**
    a NaN: su binning intenta calcular los cortes sobre cero valores distintos
    y muere con ``ValueError: window shape cannot be larger than input array
    shape``, un mensaje que no dice nada del dato que lo provoca. El caso no es
    hipotético: basta con que una feature del segmento —``hhi_segmento``,
    ``plazo_dias``, cualquier agregado histórico— no tenga ni una observación
    en el corte que se está ajustando.

    Descartarla antes de ajustar es lo correcto además de lo que evita el
    crash: una columna sin un solo valor no aporta ningún split, así que el
    modelo resultante es el mismo. Lo que no puede pasar es que el
    entrenamiento **dependa** de que ninguna llegue vacía.
    """
    import numpy as np

    if X.shape[0] == 0:
        return [True] * X.shape[1], []
    observadas = ~np.all(np.isnan(X), axis=0)
    mask = [bool(v) for v in observadas]
    descartadas = [col for col, keep in zip(FEATURE_COLUMNS, mask, strict=True) if not keep]
    return mask, descartadas


def _aplicar_mascara(X: npt.NDArray[np.float64], mask: list[bool]) -> npt.NDArray[np.float64]:
    """Subconjunto de columnas de ``X`` según ``mask`` (sin copia si sobra todo)."""
    import numpy as np

    if all(mask):
        return X
    return X[:, np.array(mask, dtype=bool)]


def _filtrar(valores: list[bool], mask: list[bool]) -> list[bool]:
    """Aplica ``mask`` a una lista paralela a ``FEATURE_COLUMNS`` (p. ej. cat_mask)."""
    return [v for v, keep in zip(valores, mask, strict=True) if keep]


def _baseline(fila: FilaDataset, media_global: float) -> float:
    for col in _BASELINE_FALLBACK:
        valor = fila.features.get(col)
        if valor is not None:
            return float(valor)
    return media_global


def _pesos_recencia(filas: list[FilaDataset], halflife_meses: float) -> npt.NDArray[np.float64]:
    """Pesos que decaen con la antigüedad (vida media en meses).

    El drift de bajas está monitorizado (``services.ml.drift``) pero el ajuste
    trataba una adjudicación de hace cinco años igual que la del mes pasado.
    ``halflife_meses <= 0`` desactiva el decaimiento (pesos uniformes).
    """
    import numpy as np

    if halflife_meses <= 0 or not filas:
        return np.ones(len(filas), dtype=np.float64)
    fin = max(_fecha_dt(f.fecha) for f in filas)
    edades = np.array([(fin - _fecha_dt(f.fecha)).days / 30.0 for f in filas], dtype=np.float64)
    return np.power(0.5, edades / halflife_meses)


class BajaModel:
    """Tres regresores cuantílicos + codificación de categóricas + metadata."""

    def __init__(
        self,
        modelos: dict[float, Any],
        categorias: dict[str, dict[str, int]],
        metadata: dict[str, Any],
        clasificador_sin_baja: HistGradientBoostingClassifier | None = None,
    ) -> None:
        self.modelos = modelos
        self.categorias = categorias
        self.metadata = metadata
        self.clasificador_sin_baja = clasificador_sin_baja

    @property
    def offsets_conformal(self) -> tuple[float, float]:
        """``(inferior, superior)``: corrección de cada extremo aprendida en calibración.

        Los artefactos anteriores al offset por lado guardan uno solo,
        simétrico (``conformal_offset``), que vale para los dos.
        """
        simetrico = float(self.metadata.get("conformal_offset") or 0.0)
        return (
            float(self.metadata.get("conformal_offset_inf", simetrico) or 0.0),
            float(self.metadata.get("conformal_offset_sup", simetrico) or 0.0),
        )

    def _prob_sin_baja(self, X: npt.NDArray[np.float64]) -> list[float | None]:
        # getattr: los .pkl anteriores al clasificador no tienen el atributo.
        clf = getattr(self, "clasificador_sin_baja", None)
        if clf is None or not self.metadata.get("prob_sin_baja_util"):
            return [None] * X.shape[0]
        return [float(p) for p in clf.predict_proba(X)[:, 1]]

    def verificar_features(self) -> None:
        """Comprueba que el artefacto se entrenó con las columnas actuales.

        Falla cerrado: un ``.pkl`` sin ``feature_columns`` en su metadata no se
        puede validar, y servir predicciones de un layout equivocado es peor
        que no servirlas (mismo criterio que el MISMATCH de sha256 en
        ``shared.model_integrity``).
        """
        registradas = self.metadata.get("feature_columns")
        if registradas is None:
            raise FeatureSchemaMismatch(
                f"El artefacto de {MODEL_NAME} no registra feature_columns; "
                "no se puede verificar contra el layout actual"
            )
        if tuple(registradas) != tuple(FEATURE_COLUMNS):
            faltan = sorted(set(FEATURE_COLUMNS) - set(registradas))
            sobran = sorted(set(registradas) - set(FEATURE_COLUMNS))
            raise FeatureSchemaMismatch(
                f"El artefacto de {MODEL_NAME} se entrenó con otras columnas "
                f"(faltan={faltan}, sobran={sobran}, n={len(registradas)} vs "
                f"{len(FEATURE_COLUMNS)}): reentrená antes de servirlo"
            )

    @property
    def mascara_features(self) -> list[bool]:
        """Columnas de :data:`FEATURE_COLUMNS` que el ajuste llegó a ver.

        Las que estaban **enteras a NaN** en el train se descartan antes de
        ajustar (:func:`_columnas_observadas`), así que la matriz de predicción
        tiene que recortarse igual o los árboles recibirían otras columnas en
        las mismas posiciones. Los artefactos anteriores a este cambio no
        registran la lista: para ellos la máscara es "todas", que es
        exactamente lo que hacían.
        """
        usadas = self.metadata.get("feature_columns_usadas")
        if not usadas:
            return [True] * len(FEATURE_COLUMNS)
        conjunto = {str(col) for col in usadas}
        return [col in conjunto for col in FEATURE_COLUMNS]

    def predict(self, filas: list[FilaDataset]) -> list[Prediccion]:
        if not filas:
            return []
        self.verificar_features()
        X_completa, _ = _codificar(filas, self.categorias)
        X = _aplicar_mascara(X_completa, self.mascara_features)
        por_quantil = {q: self.modelos[q].predict(X) for q in QUANTILES}
        offset_inf, offset_sup = self.offsets_conformal
        probs = self._prob_sin_baja(X)
        out: list[Prediccion] = []
        for i, fila in enumerate(filas):
            crudos = {q: float(por_quantil[q][i]) for q in QUANTILES}
            # Cada offset ensancha (o estrecha, si sobraba anchura) su extremo;
            # la mediana no se toca.
            ajustados = (crudos[0.10] - offset_inf, crudos[0.50], crudos[0.90] + offset_sup)
            # Monotonicidad: los tres fits son independientes y pueden cruzarse.
            p10, p50, p90 = sorted(min(max(v, 0.0), _BAJA_MAX) for v in ajustados)
            out.append(
                Prediccion(
                    licitacion_id=fila.licitacion_id,
                    p10=p10,
                    p50=p50,
                    p90=p90,
                    lote_numero=fila.lote_numero,
                    prob_sin_baja=probs[i],
                )
            )
        return out

    def save(self, path: Path | None = None) -> Path:
        """Serializa el modelo con joblib + checksum SHA256 co-ubicado."""
        import joblib

        from shared.model_integrity import write_checksum

        target = path or _MODEL_PATH
        target.parent.mkdir(parents=True, exist_ok=True)
        joblib.dump(self, target, compress=3)
        write_checksum(target)
        return target

    @classmethod
    def load(cls, path: Path | None = None, *, por_lote: bool = False) -> BajaModel:
        """Carga un modelo serializado con joblib. Lanza FileNotFoundError si no existe.

        Verifica la integridad del fichero (pin out-of-band ML_BAJA_MODEL_SHA256
        y/o checksum co-ubicado .sha256) antes de deserializar — ver
        ``shared.model_integrity`` para el razonamiento completo: joblib.load
        ejecuta código arbitrario, así que un .pkl manipulado es RCE.

        ``por_lote=True`` carga el modelo por lote contra **su** pin
        (``ML_BAJA_LOTE_MODEL_SHA256``): con un pin compartido, fijar el del
        agregado haría imposible cargar el otro, y viceversa.

        Lanza ``ArtefactoIncompatible`` si el fichero es íntegro pero esta
        versión de las librerías no sabe leerlo.
        """
        from config import settings
        from shared.model_integrity import deserializar_verificado, verify_model_integrity

        target = path or (_MODEL_PATH_LOTE if por_lote else _MODEL_PATH)
        if not target.exists():
            raise FileNotFoundError(f"No existe el modelo en {target}")

        pin = "ML_BAJA_LOTE_MODEL_SHA256" if por_lote else "ML_BAJA_MODEL_SHA256"
        verify_model_integrity(
            target,
            pinned_sha256=str(getattr(settings, pin, "") or ""),
            pin_setting_name=pin,
            model_label=MODEL_NAME_LOTE if por_lote else MODEL_NAME,
            env=str(getattr(settings, "ENV", "dev")),
        )

        obj = deserializar_verificado(target)
        if not isinstance(obj, cls):
            raise TypeError(f"El archivo {target} no contiene un BajaModel")
        return obj


def _fechas_adjudicacion(hasta: str | None = None, *, por_lote: bool = False) -> dict[str, str]:
    """``licitacion_id`` → fecha de adjudicación (``YYYY-MM-DD``) del expediente.

    ``FilaDataset`` solo lleva el ancla de features —la publicación, acotada a
    no superar la adjudicación (``db.repositories.ml_dataset``)—, y los cortes
    temporales necesitan además el instante en el que la **etiqueta** pasó a ser
    observable. Sale del mismo repositorio y con el mismo filtro ``hasta`` que
    el dataset, así que ambas lecturas describen la misma población; el precio
    es una ejecución extra de la query agregada por entrenamiento (mensual).

    Lo natural sería que ``construir_dataset_baja`` devolviera esa fecha en la
    propia fila; eso es un cambio en ``services.ml.features``, fuera del alcance
    de este arreglo.

    ``por_lote=True`` lee el dataset por lote y se queda con la **última**
    adjudicación de cada expediente. El mapa sigue indexado por expediente
    (``_fecha_label`` busca por ``licitacion_id``), y quedarse con la máxima es
    el lado seguro: un lote adjudicado antes solo puede ver su corte retrasado,
    nunca adelantado a antes de conocerse su etiqueta.
    """
    from db.repositories.ml_dataset import MlDatasetRepository

    repo = MlDatasetRepository()
    if not por_lote:
        return {
            str(row["id_externo"]): str(row["fecha_adjudicacion"])[:10]
            for row in repo.pares_baja_agregada(hasta)
            if row.get("fecha_adjudicacion")
        }
    fechas: dict[str, str] = {}
    for row in repo.pares_baja_por_lote(hasta):
        if not row.get("fecha_adjudicacion"):
            continue
        clave, fecha = str(row["id_externo"]), str(row["fecha_adjudicacion"])[:10]
        fechas[clave] = max(fechas.get(clave, fecha), fecha)
    return fechas


def _fecha_label(fila: FilaDataset, fechas_label: Mapping[str, str]) -> datetime:
    """Instante en el que la etiqueta de ``fila`` pasó a ser observable.

    Es la fecha de adjudicación: la baja no existe antes de ella. Sin entrada en
    el mapa se cae al ancla de la fila, que es lo único disponible (y nunca
    posterior a la adjudicación, así que el fallback solo puede adelantar el
    corte, no retrasarlo).
    """
    return _fecha_dt(fechas_label.get(fila.licitacion_id) or fila.fecha)


def _abiertas_al_publicar(
    filas: list[FilaDataset], fechas_label: Mapping[str, str]
) -> list[FilaDataset]:
    """Las filas que el batch habría puntuado: aún sin adjudicar al publicarse.

    Dos de cada tres expedientes del dataset aparecen publicados ya adjudicados
    (negociados, menores, anuncios de formalización). Su baja media es la mitad
    que la de los que se publican abiertos, y el scoring no los ve nunca. Sirven
    para entrenar, pero medir o calibrar con ellos describe otra población: el
    intervalo salía bien calibrado aquí y dejaba fuera por arriba un 16 % en
    producción, con un 10 % nominal.
    """
    return [f for f in filas if _fecha_label(f, fechas_label) > _fecha_dt(f.fecha)]


def filtrar_fechas_invalidas(filas: list[FilaDataset]) -> tuple[list[FilaDataset], int]:
    """Descarta las filas cuya fecha no es parseable. Devuelve ``(filas, n)``.

    Las columnas de fecha son TEXT y la fuente cuela formatos que no son ISO
    (``'19-12-10'`` reventó el reentrenamiento mensual del 2026-09-01 dentro de
    :func:`_folds_rolling`). El parseo de :func:`_fecha_dt` es estricto **a
    propósito** —una fecha inventada mueve un corte temporal y con él la
    métrica—, pero abortar el entrenamiento entero por una fila es la reacción
    equivocada: el coste de perderla es una observación, y el de no entrenar es
    un mes sin modelo.

    Cada descarte se loguea con su id y su valor crudo, y el conteo viaja a las
    métricas del entrenamiento (``n_descartadas_fecha_invalida``): un descarte
    silencioso que crezca sin que nadie lo vea sería el mismo problema en
    versión lenta.
    """
    validas: list[FilaDataset] = []
    descartadas = 0
    for fila in filas:
        if fecha_valida(fila.fecha):
            validas.append(fila)
            continue
        descartadas += 1
        log.warning(
            "ml_dataset_fecha_invalida",
            licitacion_id=fila.licitacion_id,
            fecha=fila.fecha,
            campo="fecha_anchor",
        )
    return validas, descartadas


def sanear_fechas_label(fechas_label: Mapping[str, str]) -> tuple[dict[str, str], int]:
    """Quita del mapa de fechas de etiqueta las que no parsean.

    Mismo criterio que :func:`filtrar_fechas_invalidas`, pero aquí la fila **no
    se pierde**: sin entrada en el mapa, :func:`_fecha_label` cae al ancla de
    la fila, que es una fecha válida y nunca posterior a la adjudicación. Es
    justo el origen más probable de la basura, porque ``fecha_adjudicacion``
    llega cruda de ``adjudicaciones`` (TEXT, sin CHECK).
    """
    limpio: dict[str, str] = {}
    invalidas = 0
    for licitacion_id, fecha in fechas_label.items():
        if fecha_valida(fecha):
            limpio[licitacion_id] = fecha
            continue
        invalidas += 1
        log.warning(
            "ml_dataset_fecha_invalida",
            licitacion_id=licitacion_id,
            fecha=fecha,
            campo="fecha_adjudicacion",
        )
    return limpio, invalidas


def _split_temporal(
    filas: list[FilaDataset], valid_meses: int, fechas_label: Mapping[str, str]
) -> tuple[list[FilaDataset], list[FilaDataset]]:
    """Entrena hasta T, valida T..T+valid_meses (las filas llegan ordenadas).

    Mismo criterio asimétrico que :func:`_folds_rolling`: el train se filtra por
    la fecha en la que la etiqueta pasó a ser observable y el valid por el ancla
    de features, solo con filas de la población servida.
    """
    corte = _fecha_dt(filas[-1].fecha) - timedelta(days=valid_meses * 30)
    train = [f for f in filas if _fecha_label(f, fechas_label) < corte]
    valid = _abiertas_al_publicar([f for f in filas if _fecha_dt(f.fecha) >= corte], fechas_label)
    if len(train) < MIN_TRAIN_SAMPLES // 2 or len(valid) < _MIN_VALID_SAMPLES:
        # Histórico corto: split temporal 80/20 manteniendo el orden, con el
        # mismo embargo sobre el train (las filas aún sin adjudicar en el corte
        # no pueden entrenar). Valida con todas las filas, también las ya
        # adjudicadas al publicarse: el gate lo ve y no promociona
        # (`_resumir_y_decidir`). Si el embargo lo vacía —todas las etiquetas del
        # 80% inicial llegaron después del corte— se conserva el split sin
        # filtrar y se deja constancia: un train vacío no es un modelo peor,
        # es ningún modelo.
        k = int(len(filas) * 0.8)
        train, valid = filas[:k], filas[k:]
        if valid:
            corte_80 = _fecha_dt(valid[0].fecha)
            embargado = [f for f in train if _fecha_label(f, fechas_label) < corte_80]
            if embargado:
                train = embargado
            else:
                log.warning("baja_model_split_80_20_sin_embargo", n_train=len(train))
    return train, valid


def _folds_rolling(
    filas: list[FilaDataset],
    valid_meses: int,
    n_folds: int,
    fechas_label: Mapping[str, str],
) -> list[tuple[list[FilaDataset], list[FilaDataset]]]:
    """Cortes sucesivos con ventana de train expansiva (rolling origin).

    El fold más antiguo entrena con menos historia y valida el bloque
    siguiente; el más reciente entrena con todo menos el último bloque. Si el
    histórico no da para ningún fold válido, cae al split único de
    :func:`_split_temporal`, que es el comportamiento anterior.

    Los dos lados del corte usan fechas **distintas**, y es el arreglo de un bug
    real: el train son las filas cuya etiqueta ya era observable en el corte
    (``fecha_adjudicacion < inicio``) y el valid las publicadas en el bloque
    siguiente (``inicio <= ancla < límite``). Hasta 2026-08 los dos lados
    cortaban por el ancla —la publicación— y, como el ancla siempre precede a
    la adjudicación, el train se llevaba filas adjudicadas después del corte:
    el modelo veía en cada fold etiquetas que en ese instante no existían y la
    métrica describía un entrenamiento irrealizable en producción.

    Consecuencia buscada: las filas publicadas antes del corte pero adjudicadas
    después no caen en ningún lado de ese fold. No son train (su baja todavía no
    se conocía) ni test (ya estaban publicadas cuando empieza el bloque); son la
    banda de embargo que el rolling origin necesita para ser honesto. Del valid
    salen además las que se publicaron ya adjudicadas
    (:func:`_abiertas_al_publicar`).
    """
    fin = _fecha_dt(filas[-1].fecha)
    ancho = timedelta(days=valid_meses * 30)
    folds: list[tuple[list[FilaDataset], list[FilaDataset]]] = []
    for k in range(n_folds, 0, -1):
        inicio = fin - ancho * k
        limite = fin - ancho * (k - 1)
        train = [f for f in filas if _fecha_label(f, fechas_label) < inicio]
        valid = _abiertas_al_publicar(
            [f for f in filas if inicio <= _fecha_dt(f.fecha) < limite], fechas_label
        )
        if len(train) >= MIN_TRAIN_SAMPLES // 2 and len(valid) >= _MIN_VALID_SAMPLES:
            folds.append((train, valid))
    return folds or [_split_temporal(filas, valid_meses, fechas_label)]


def _a_hiper(crudo: Mapping[str, object]) -> _Hiper:
    """Extrae los cinco hiperparámetros tipados desde un mapeo genérico."""
    max_iter = crudo.get("max_iter")
    learning_rate = crudo.get("learning_rate")
    max_depth = crudo.get("max_depth")
    min_samples_leaf = crudo.get("min_samples_leaf")
    l2_regularization = crudo.get("l2_regularization")
    return {
        "max_iter": (
            int(max_iter) if isinstance(max_iter, int | float) else _HIPER_BASE["max_iter"]
        ),
        "learning_rate": (
            float(learning_rate)
            if isinstance(learning_rate, int | float)
            else _HIPER_BASE["learning_rate"]
        ),
        "max_depth": int(max_depth) if isinstance(max_depth, int | float) else None,
        "min_samples_leaf": (
            int(min_samples_leaf)
            if isinstance(min_samples_leaf, int | float)
            else _HIPER_BASE["min_samples_leaf"]
        ),
        "l2_regularization": (
            float(l2_regularization)
            if isinstance(l2_regularization, int | float)
            else _HIPER_BASE["l2_regularization"]
        ),
    }


def _fit_quantil(
    q: float,
    X: npt.NDArray[np.float64],
    y: npt.NDArray[np.float64],
    pesos: npt.NDArray[np.float64],
    cat_mask: list[bool],
    hiper: Mapping[str, object],
) -> HistGradientBoostingRegressor:
    from sklearn.ensemble import HistGradientBoostingRegressor

    est = HistGradientBoostingRegressor(
        loss="quantile",
        quantile=q,
        categorical_features=cat_mask,
        random_state=42,
        **_a_hiper(hiper),
    )
    est.fit(X, y, sample_weight=pesos)
    return est


def _fit_sin_baja(
    X: npt.NDArray[np.float64],
    y: npt.NDArray[np.float64],
    pesos: npt.NDArray[np.float64],
    cat_mask: list[bool],
) -> HistGradientBoostingClassifier | None:
    """Clasificador de P(baja < :data:`UMBRAL_SIN_BAJA`); ``None`` con una sola clase.

    Hiperparámetros fijos (los de partida del regresor): es un modelo auxiliar
    y su utilidad se juzga contra la prevalencia, no se tunea.
    """
    import numpy as np
    from sklearn.ensemble import HistGradientBoostingClassifier

    etiqueta = (y < UMBRAL_SIN_BAJA).astype(np.int64)
    if len(np.unique(etiqueta)) < 2:
        return None
    est = HistGradientBoostingClassifier(
        categorical_features=cat_mask,
        random_state=42,
        **_HIPER_BASE,
    )
    est.fit(X, etiqueta, sample_weight=pesos)
    return est


def _combinaciones(n: int, semilla: int = 42) -> list[_Hiper]:
    """``n`` combinaciones distintas de :data:`_REJILLA`, más la base.

    Determinista: dos entrenamientos sobre el mismo dataset exploran las mismas
    combinaciones y eligen la misma.
    """
    # S311: muestreo de hiperparámetros, no criptografía. La semilla fija es un
    # requisito aquí — dos entrenamientos del mismo dataset deben explorar lo
    # mismo y elegir lo mismo.
    rng = random.Random(semilla)  # noqa: S311
    combos: list[_Hiper] = [_HIPER_BASE.copy()]
    vistas = {tuple(sorted(_HIPER_BASE.items(), key=lambda kv: kv[0]))}
    intentos = 0
    while len(combos) <= n and intentos < n * 20:
        intentos += 1
        combo = _a_hiper({k: rng.choice(v) for k, v in sorted(_REJILLA.items())})
        clave = tuple(sorted(combo.items(), key=lambda kv: kv[0]))
        if clave in vistas:
            continue
        vistas.add(clave)
        combos.append(combo)
    return combos


def _y_de(filas: list[FilaDataset]) -> npt.NDArray[np.float64]:
    import numpy as np

    return np.array([min(float(f.baja or 0.0), _BAJA_MAX) for f in filas], dtype=np.float64)


@dataclass(frozen=True)
class _FoldCodificado:
    """Matrices, targets, pesos y máscara de categóricas de un fold ya codificados."""

    X_train: npt.NDArray[np.float64]
    y_train: npt.NDArray[np.float64]
    pesos_train: npt.NDArray[np.float64]
    X_valid: npt.NDArray[np.float64]
    y_valid: npt.NDArray[np.float64]
    cat_mask: list[bool]


def _codificar_fold(
    train: list[FilaDataset],
    valid: list[FilaDataset],
    cat_mask: list[bool],
    halflife: float,
) -> _FoldCodificado:
    """Codifica un fold una sola vez para reutilizarlo en búsqueda y evaluación."""
    X_tr_completa, cats = _codificar(train)
    X_va_completa, _ = _codificar(valid, cats)
    # La máscara sale del train de ESTE fold: un fold antiguo puede no
    # tener observaciones de una feature que el más reciente sí tiene.
    mask, _ = _columnas_observadas(X_tr_completa)
    return _FoldCodificado(
        X_train=_aplicar_mascara(X_tr_completa, mask),
        y_train=_y_de(train),
        pesos_train=_pesos_recencia(train, halflife),
        X_valid=_aplicar_mascara(X_va_completa, mask),
        y_valid=_y_de(valid),
        cat_mask=_filtrar(cat_mask, mask),
    )


def _buscar_hiper(
    folds: list[tuple[list[FilaDataset], list[FilaDataset]]],
    cat_mask: list[bool],
    n_combos: int,
    halflife: float,
) -> tuple[_Hiper, int]:
    """Elige hiperparámetros por pinball(q=0.5) medio sobre los folds.

    Antes no había búsqueda: los cuatro valores estaban fijos en el código para
    los tres cuantiles. Se explora solo q=0.5 y el ganador se reutiliza en las
    colas. ``n_combos <= 0`` devuelve la base sin ajustar nada.
    """
    import numpy as np
    from sklearn.metrics import mean_pinball_loss

    if n_combos <= 0:
        return _HIPER_BASE.copy(), 0

    folds_codificados = [
        _codificar_fold(train, valid, cat_mask, halflife) for train, valid in folds
    ]
    combos = _combinaciones(n_combos)
    mejor: _Hiper = _HIPER_BASE.copy()
    mejor_perdida = math.inf
    for combo in combos:
        perdidas: list[float] = []
        for fold in folds_codificados:
            est = _fit_quantil(
                0.50,
                fold.X_train,
                fold.y_train,
                fold.pesos_train,
                fold.cat_mask,
                combo,
            )
            pred = np.clip(est.predict(fold.X_valid), 0.0, _BAJA_MAX)
            perdidas.append(float(mean_pinball_loss(fold.y_valid, pred, alpha=0.50)))
        media = sum(perdidas) / len(perdidas)
        if media < mejor_perdida:
            mejor_perdida, mejor = media, combo
    log.info("baja_model_hiper_elegidos", **mejor, pinball_p50=round(mejor_perdida, 5))
    return mejor, len(combos)


def _offsets_conformal_por_lado(
    p10: npt.NDArray[np.float64],
    p90: npt.NDArray[np.float64],
    y: npt.NDArray[np.float64],
    cola: float = _COLA_NOMINAL,
) -> tuple[float, float]:
    """``(inferior, superior)``: split-CQR asimétrico (Romano et al., §6).

    El offset simétrico corta el máximo de los dos scores por un único
    cuantil. Con bajas exactamente 0 —el 28 % de PLACSP— y ``p10`` clipado a
    0, esos pares dan score 0 justo donde cae el cuantil del 80 %: el offset se
    quedaba clavado en 0,0 (las cinco versiones registradas) y el extremo
    superior no se podía estrechar. Por lado, cada extremo garantiza su cola
    (``P(y < p10') <= cola`` y ``P(y > p90') <= cola``) y el superior, cuyos
    scores no empatan, se ajusta de verdad.
    """
    if len(y) < _MIN_VALID_SAMPLES:
        return 0.0, 0.0
    return (
        _cuantil_conformal(p10 - y, 1.0 - cola),
        _cuantil_conformal(y - p90, 1.0 - cola),
    )


def motivos_cobertura(metricas: Mapping[str, float]) -> list[str]:
    """Motivos de rechazo del intervalo, juzgado por lado y con empates.

    Un ``p_q`` está calibrado si ``P(y < p_q) <= q <= P(y <= p_q)``: con una
    masa de probabilidad en el extremo (bajas = 0 sobre ``p10`` = 0) la
    igualdad estricta no existe, y la cobertura total no distingue un intervalo
    que falla 0 % por abajo y 20 % por arriba de uno centrado. Cada lado debe
    dejar fuera como mucho la cola nominal más la tolerancia, y contando los
    empates, al menos la cola menos la tolerancia.
    """
    techo, suelo = _COLA_NOMINAL + _TOLERANCIA_COLA, _COLA_NOMINAL - _TOLERANCIA_COLA
    motivos: list[str] = []
    for lado, estricto, con_empates in (
        ("inferior", "fallo_inferior", "fallo_inferior_con_empates"),
        ("superior", "fallo_superior", "fallo_superior_con_empates"),
    ):
        if metricas[estricto] > techo:
            motivos.append(f"cola {lado} {metricas[estricto]:.4f} > {techo:.2f}")
        if metricas[con_empates] < suelo:
            motivos.append(
                f"cola {lado} con empates {metricas[con_empates]:.4f} < {suelo:.2f}: "
                "intervalo más ancho de lo que dice"
            )
    return motivos


def _cuantil_conformal(scores: npt.NDArray[np.float64], cobertura: float) -> float:
    """Cuantil ``⌈(n+1)·cobertura⌉/n`` de los scores de conformidad.

    Extraído para que el modelo y el baseline usen literalmente la misma regla:
    lo que cambia entre los dos es cómo se construye el score, no el nivel al
    que se corta.
    """
    import numpy as np

    n = len(scores)
    nivel = min(1.0, math.ceil((n + 1) * cobertura) / n)
    return float(np.quantile(scores, nivel, method="higher"))


def _metricas_fold(
    modelos: Mapping[float, HistGradientBoostingRegressor],
    valid: list[FilaDataset],
    X_valid: npt.NDArray[np.float64],
    media_global: float,
    mediana_train: float,
    offsets: tuple[float, float],
    clasificador: HistGradientBoostingClassifier | None = None,
    prevalencia_sin_baja: float = 0.0,
) -> dict[str, float]:
    import numpy as np
    from sklearn.metrics import brier_score_loss, mean_absolute_error, mean_pinball_loss

    y = _y_de(valid)
    pred = {q: np.clip(modelos[q].predict(X_valid), 0.0, _BAJA_MAX) for q in QUANTILES}
    p10 = np.clip(
        np.minimum(pred[0.10], np.minimum(pred[0.50], pred[0.90])) - offsets[0], 0.0, _BAJA_MAX
    )
    p90 = np.clip(
        np.maximum(pred[0.90], np.maximum(pred[0.50], pred[0.10])) + offsets[1], 0.0, _BAJA_MAX
    )
    sin_baja = (y < UMBRAL_SIN_BAJA).astype(np.int64)
    prob = (
        clasificador.predict_proba(X_valid)[:, 1]
        if clasificador is not None
        else np.full(len(y), prevalencia_sin_baja, dtype=np.float64)
    )

    baseline = np.array([_baseline(f, media_global) for f in valid], dtype=np.float64)
    mae_p50 = float(mean_absolute_error(y, pred[0.50]))
    mae_baseline = float(mean_absolute_error(y, baseline))
    return {
        "mae_p50": mae_p50,
        "mae_baseline": mae_baseline,
        "mejora_relativa": (1.0 - mae_p50 / mae_baseline) if mae_baseline > 0 else 0.0,
        # Misma pérdida para modelo y baseline: el MAE lo minimiza la mediana,
        # así que enfrentar un p50 contra una media inclina la comparación.
        "pinball_p50": float(mean_pinball_loss(y, pred[0.50], alpha=0.50)),
        "pinball_p50_baseline": float(mean_pinball_loss(y, baseline, alpha=0.50)),
        # Suelo de cordura: predecir siempre la mediana del train. La mediana
        # sale del TRAIN, no del valid, para no mirar el target que se evalúa.
        "mae_mediana_constante": float(
            mean_absolute_error(y, np.full(len(y), mediana_train, dtype=np.float64))
        ),
        "pinball_p10": float(mean_pinball_loss(y, pred[0.10], alpha=0.10)),
        "pinball_p90": float(mean_pinball_loss(y, pred[0.90], alpha=0.90)),
        "cobertura_intervalo_80": float(np.mean((y >= p10) & (y <= p90))),
        "fallo_inferior": float(np.mean(y < p10)),
        "fallo_inferior_con_empates": float(np.mean(y <= p10)),
        "fallo_superior": float(np.mean(y > p90)),
        "fallo_superior_con_empates": float(np.mean(y >= p90)),
        "prevalencia_sin_baja": float(sin_baja.mean()),
        # El clasificador frente a predecir siempre la prevalencia del train.
        "brier_sin_baja": float(brier_score_loss(sin_baja, prob, pos_label=1)),
        "brier_sin_baja_constante": float(
            brier_score_loss(
                sin_baja, np.full(len(y), prevalencia_sin_baja, dtype=np.float64), pos_label=1
            )
        ),
    }


_CLAVES_MEDIA_FOLD: tuple[str, ...] = (
    "mae_p50",
    "mae_baseline",
    "mejora_relativa",
    "pinball_p10",
    "pinball_p50",
    "pinball_p50_baseline",
    "pinball_p90",
    "mae_mediana_constante",
    "cobertura_intervalo_80",
    "fallo_inferior",
    "fallo_inferior_con_empates",
    "fallo_superior",
    "fallo_superior_con_empates",
    "prevalencia_sin_baja",
    "brier_sin_baja",
    "brier_sin_baja_constante",
)


@dataclass(frozen=True)
class _DatasetPreparado:
    """Dataset filtrado listo para cortes temporales, con sus descartes contados."""

    filas: list[FilaDataset]
    descartadas_negativas: int
    descartadas_fecha: int


@dataclass(frozen=True)
class _ConfigEntrenamiento:
    """Parámetros de entrenamiento leídos de ``settings`` una sola vez."""

    halflife: float
    n_folds: int
    n_combos: int
    usar_conformal: bool


@dataclass(frozen=True)
class _AjusteFinal:
    """Modelo final ajustado y sus artefactos de calibración conformal."""

    train_final: list[FilaDataset]
    calibracion: list[FilaDataset]
    modelos: dict[float, HistGradientBoostingRegressor]
    clasificador: HistGradientBoostingClassifier | None
    categorias: dict[str, dict[str, int]]
    mask_features: list[bool]
    features_usadas: list[str]
    features_descartadas: list[str]
    offsets: tuple[float, float]
    media_global: float
    mediana_train: float
    prevalencia_train: float


def _preparar_dataset(*, hasta: str | None, por_lote: bool) -> _DatasetPreparado:
    """Construye el dataset y descarta fechas no parseables y bajas negativas."""
    filas_todas, _ = (
        construir_dataset_baja(hasta=hasta, por_lote=True)
        if por_lote
        else construir_dataset_baja(hasta=hasta)
    )
    # Una fila con fecha no parseable no puede caer en ningún lado de un corte
    # temporal; se descarta con log en vez de abortar el entrenamiento (ver
    # `filtrar_fechas_invalidas`).
    filas_fechables, descartadas_fecha = filtrar_fechas_invalidas(filas_todas)
    # Una baja negativa (adjudicado por encima del presupuesto: modificados o
    # errores de fuente) sobrevivía en `y` porque el clip solo tenía techo,
    # mientras `predict` acota a [0, _BAJA_MAX]: esas filas tiraban de los tres
    # ajustes hacia una región que el modelo no puede predecir.
    filas = [f for f in filas_fechables if (f.baja or 0.0) >= 0.0]
    return _DatasetPreparado(
        filas=filas,
        descartadas_negativas=len(filas_fechables) - len(filas),
        descartadas_fecha=descartadas_fecha,
    )


def _separar_calibracion(
    train_final: list[FilaDataset],
    valid_final: list[FilaDataset],
    *,
    valid_meses: int,
    fechas_label: Mapping[str, str],
    usar_conformal: bool,
) -> tuple[list[FilaDataset], list[FilaDataset]]:
    """Separa el bloque de calibración inmediatamente anterior al último fold.

    El ajuste final no lo ve, así que el offset conformal y la cobertura
    reportada no se miden sobre los mismos datos. Usa el mismo criterio
    asimétrico que los folds (etiqueta observable < corte en ajuste;
    publicación >= corte en calibración) y la misma población servida.
    """
    if not usar_conformal or len(train_final) < MIN_TRAIN_SAMPLES:
        return train_final, []
    corte_cal = _fecha_dt(valid_final[0].fecha) - timedelta(days=valid_meses * 30)
    ajuste = [f for f in train_final if _fecha_label(f, fechas_label) < corte_cal]
    candidata = _abiertas_al_publicar(
        [f for f in train_final if _fecha_dt(f.fecha) >= corte_cal], fechas_label
    )
    if len(ajuste) >= MIN_TRAIN_SAMPLES and len(candidata) >= _MIN_VALID_SAMPLES:
        return ajuste, candidata
    return train_final, []


def _ajustar(
    train_ajuste: list[FilaDataset],
    *,
    cat_mask: list[bool],
    hiper: Mapping[str, object],
    halflife: float,
) -> _AjusteFinal:
    """Ajusta los tres cuantiles y el clasificador auxiliar, sin conformalizar."""
    import numpy as np

    X_train_completa, categorias = _codificar(train_ajuste)
    # Cobertura de features: una columna sin un solo valor observado en el
    # train no se puede binear y tumbaba el ajuste entero. Se descarta aquí,
    # se registra en la metadata del modelo (para que `predict` recorte igual)
    # y se reporta en las métricas.
    mask_features, features_descartadas = _columnas_observadas(X_train_completa)
    if features_descartadas:
        log.warning(
            "baja_model_features_sin_cobertura",
            descartadas=features_descartadas,
            n_train=len(train_ajuste),
        )
    features_usadas = [
        col for col, keep in zip(FEATURE_COLUMNS, mask_features, strict=True) if keep
    ]
    X_train = _aplicar_mascara(X_train_completa, mask_features)
    cat_mask_usadas = _filtrar(cat_mask, mask_features)
    y_train = _y_de(train_ajuste)
    pesos = _pesos_recencia(train_ajuste, halflife)
    modelos: dict[float, HistGradientBoostingRegressor] = {
        q: _fit_quantil(q, X_train, y_train, pesos, cat_mask_usadas, hiper) for q in QUANTILES
    }
    clasificador = _fit_sin_baja(X_train, y_train, pesos, cat_mask_usadas)

    return _AjusteFinal(
        train_final=train_ajuste,
        calibracion=[],
        modelos=modelos,
        clasificador=clasificador,
        categorias=categorias,
        mask_features=mask_features,
        features_usadas=features_usadas,
        features_descartadas=features_descartadas,
        offsets=(0.0, 0.0),
        media_global=float(y_train.mean()),
        mediana_train=float(np.median(y_train)),
        prevalencia_train=float(np.mean(y_train < UMBRAL_SIN_BAJA)),
    )


def _ajustar_y_calibrar(
    train_final: list[FilaDataset],
    valid_final: list[FilaDataset],
    *,
    cat_mask: list[bool],
    hiper: Mapping[str, object],
    halflife: float,
    valid_meses: int,
    fechas_label: Mapping[str, str],
    usar_conformal: bool,
) -> _AjusteFinal:
    """:func:`_ajustar` más los offsets conformales, sobre un bloque que no vio."""
    import numpy as np

    train_ajuste, calibracion = _separar_calibracion(
        train_final,
        valid_final,
        valid_meses=valid_meses,
        fechas_label=fechas_label,
        usar_conformal=usar_conformal,
    )
    ajuste = _ajustar(train_ajuste, cat_mask=cat_mask, hiper=hiper, halflife=halflife)
    if not calibracion:
        return ajuste
    X_cal_completa, _ = _codificar(calibracion, ajuste.categorias)
    X_cal = _aplicar_mascara(X_cal_completa, ajuste.mask_features)
    pred_cal = {q: np.clip(ajuste.modelos[q].predict(X_cal), 0.0, _BAJA_MAX) for q in QUANTILES}
    offsets = _offsets_conformal_por_lado(
        np.minimum(pred_cal[0.10], pred_cal[0.50]),
        np.maximum(pred_cal[0.90], pred_cal[0.50]),
        _y_de(calibracion),
    )
    return replace(ajuste, calibracion=calibracion, offsets=offsets)


def _evaluar_folds(
    folds: list[tuple[list[FilaDataset], list[FilaDataset]]],
    ajuste: _AjusteFinal,
    *,
    cat_mask: list[bool],
    hiper: Mapping[str, object],
    halflife: float,
) -> list[dict[str, float]]:
    """Métricas rolling-origin por fold; el último usa el ajuste conformalizado.

    Miden la receta (features, hiperparámetros, offsets), no el objeto que se
    guarda: ese se reajusta después con todo lo adjudicado (:func:`entrenar`) y
    ya no queda dato con el que medirlo.
    """
    import numpy as np

    por_fold: list[dict[str, float]] = []
    ultimo = len(folds) - 1
    for i, (train, valid) in enumerate(folds):
        if i == ultimo:
            X_va_completa, _ = _codificar(valid, ajuste.categorias)
            X_va = _aplicar_mascara(X_va_completa, ajuste.mask_features)
            por_fold.append(
                _metricas_fold(
                    ajuste.modelos,
                    valid,
                    X_va,
                    ajuste.media_global,
                    ajuste.mediana_train,
                    ajuste.offsets,
                    ajuste.clasificador,
                    ajuste.prevalencia_train,
                )
            )
            continue
        fold = _codificar_fold(train, valid, cat_mask, halflife)
        modelos_f = {
            q: _fit_quantil(q, fold.X_train, fold.y_train, fold.pesos_train, fold.cat_mask, hiper)
            for q in QUANTILES
        }
        por_fold.append(
            _metricas_fold(
                modelos_f,
                valid,
                fold.X_valid,
                float(fold.y_train.mean()),
                float(np.median(fold.y_train)),
                ajuste.offsets,
                _fit_sin_baja(fold.X_train, fold.y_train, fold.pesos_train, fold.cat_mask),
                float(np.mean(fold.y_train < UMBRAL_SIN_BAJA)),
            )
        )
    return por_fold


def _resumir_y_decidir(
    *,
    prep: _DatasetPreparado,
    fechas_label_invalidas: int,
    ajuste: _AjusteFinal,
    valid_final: list[FilaDataset],
    por_fold: list[dict[str, float]],
    hiper: _Hiper,
    n_explorados: int,
    halflife: float,
    comparacion: Mapping[str, float | int | str | None],
    fechas_label: Mapping[str, str],
) -> tuple[dict[str, object], DecisionPredictiva, bool]:
    """Agrega métricas entre folds y aplica el gate, comparación con la activa incluida."""
    from services.ml.promotion import evaluar_promocion_predictiva

    def _media(clave: str) -> float:
        return round(sum(f[clave] for f in por_fold) / len(por_fold), 5)

    def _desv(clave: str) -> float:
        valores = [f[clave] for f in por_fold]
        m = sum(valores) / len(valores)
        return round(math.sqrt(sum((v - m) ** 2 for v in valores) / len(valores)), 5)

    medias = {clave: _media(clave) for clave in _CLAVES_MEDIA_FOLD}
    mae_p50_std = _desv("mae_p50")
    cobertura_std = _desv("cobertura_intervalo_80")
    mejora = medias["mejora_relativa"]
    # P(sin baja) solo se sirve si bate a la prevalencia en la media de folds:
    # una probabilidad peor que la constante engaña más que no darla. No
    # gatea el intervalo: es una salida aparte.
    prob_util = (
        ajuste.clasificador is not None
        and medias["brier_sin_baja"] < medias["brier_sin_baja_constante"]
    )
    n_valid_servida = len(_abiertas_al_publicar(valid_final, fechas_label))
    metricas: dict[str, object] = {
        **medias,
        "prob_sin_baja_util": prob_util,
        "mae_p50_std_folds": mae_p50_std,
        "cobertura_std_folds": cobertura_std,
        "n_folds": len(por_fold),
        "n_train": len(ajuste.train_final),
        "n_valid": len(valid_final),
        # Filas con las que se reajusta el modelo que se sirve; `n_train` es el
        # train del ajuste que se midió.
        "n_train_servido": len(prep.filas),
        "n_calibracion": len(ajuste.calibracion),
        "n_descartadas_negativas": prep.descartadas_negativas,
        # Filas que no entraron por tener una fecha que no parsea, y entradas
        # del mapa de fechas de adjudicación ignoradas por lo mismo. Un
        # descarte silencioso creciendo sin que nadie lo mire sería el mismo
        # problema que abortaba el entrenamiento, solo que en diferido.
        "n_descartadas_fecha_invalida": prep.descartadas_fecha,
        "n_fechas_label_invalidas": fechas_label_invalidas,
        # Features que llegaron enteras a NaN al train final y quedaron fuera
        # del ajuste (ver `_columnas_observadas`).
        "features_descartadas_sin_cobertura": ajuste.features_descartadas,
        "n_features_usadas": len(ajuste.features_usadas),
        "conformal_offset_inf": round(ajuste.offsets[0], 5),
        "conformal_offset_sup": round(ajuste.offsets[1], 5),
        "hiper": hiper,
        "hiper_explorados": n_explorados,
        "halflife_meses": halflife,
        "valid_desde": valid_final[0].fecha,
        "valid_hasta": valid_final[-1].fecha,
        # Cardinalidad efectiva por columna categórica: es la métrica que se
        # acercó al techo de 255 sin que nadie la mirara hasta que reventó.
        "categorias": {col: len(ajuste.categorias[col]) for col in CATEGORICAL_COLUMNS},
        "dataset_sha256": huella_dataset(
            [
                (f.licitacion_id, f.lote_numero, f.fecha, round(float(f.baja or 0.0), 6))
                for f in prep.filas
            ]
        ),
        "n_dataset": len(prep.filas),
        "n_por_fuente": dict(Counter(str(f.features.get("fuente")) for f in prep.filas)),
        **comparacion,
    }

    # Gate de promoción (S6.4). Los dos criterios del RFC —mejora relativa y
    # cobertura en rango— siguen siendo condición necesaria y entran como
    # `motivos_extra`; lo que añade `evaluar_promocion_predictiva` es la
    # comparación que faltaba: la mejora absoluta contra la dispersión de
    # `mae_p50` entre folds. Sin ella, v2 mejoraba 0.005 con una dispersión de
    # 0.0129 y "mejora un 3,3%" sonaba a resultado.
    motivos_rfc: list[str] = []
    mejora_activa = comparacion.get("mejora_sobre_activa")
    mae_activa = comparacion.get("mae_p50_activa")
    if isinstance(mejora_activa, int | float) and mejora_activa <= 0:
        mae_activa_fmt = (
            f"{mae_activa:.5f}" if isinstance(mae_activa, int | float) else str(mae_activa)
        )
        motivos_rfc.append(
            f"no mejora a la versión activa sobre los mismos expedientes "
            f"(mae_p50 {comparacion.get('mae_p50_candidato')} vs {mae_activa_fmt})"
        )
    sin_comparar = comparacion.get("comparacion_activa")
    if isinstance(sin_comparar, str) and sin_comparar.startswith(("error", "solo ")):
        motivos_rfc.append(f"no se pudo comparar con la versión activa ({sin_comparar})")
    if n_valid_servida < len(valid_final):
        motivos_rfc.append(
            f"validación fuera de la población servida: solo {n_valid_servida} de "
            f"{len(valid_final)} expedientes estaban abiertos al publicarse"
        )
    if mejora < MEJORA_MINIMA_RELATIVA:
        motivos_rfc.append(
            f"mejora relativa {mejora:.4f} < {MEJORA_MINIMA_RELATIVA} (criterio RFC 20260611-2)"
        )
    motivos_rfc.extend(motivos_cobertura(medias))

    decision = evaluar_promocion_predictiva(
        metrica=medias["mae_p50"],
        baseline=medias["mae_baseline"],
        dispersion=mae_p50_std,
        nombre_metrica="mae_p50",
        mejor_es_mayor=False,
        motivos_extra=motivos_rfc,
    )
    metricas.update(decision.as_dict())
    return metricas, decision, prob_util


def _guardar_y_registrar(
    *,
    nombre_modelo: str,
    por_lote: bool,
    model_path: Path | None,
    ajuste: _AjusteFinal,
    metricas: dict[str, object],
    decision: DecisionPredictiva,
    prob_util: bool,
    activar: bool,
    entrenado_hasta: str,
) -> dict[str, object]:
    """Serializa el artefacto con nombre por contenido y registra la versión."""
    from db.model_registry import register_version
    from services.ml.model_artifacts import rename_to_content_address

    modelo = BajaModel(
        ajuste.modelos,
        ajuste.categorias,
        metadata={
            # Layout completo con el que se construyó la matriz (lo verifica
            # `verificar_features` contra FEATURE_COLUMNS).
            "feature_columns": list(FEATURE_COLUMNS),
            # Subconjunto que el ajuste llegó a ver: `predict` recorta por él.
            "feature_columns_usadas": ajuste.features_usadas,
            "feature_columns_descartadas": ajuste.features_descartadas,
            "conformal_offset_inf": ajuste.offsets[0],
            "conformal_offset_sup": ajuste.offsets[1],
            "prob_sin_baja_util": prob_util,
            "metrics": metricas,
            # Granularidad del target: un artefacto por lote servido como
            # agregado (o al revés) predeciría otra magnitud sin error visible.
            "granularidad": "lote" if por_lote else "expediente",
            # Ninguna adjudicación hasta este día sirve para medir este
            # artefacto: las vio todas (`_comparar_con_activa`).
            "entrenado_hasta": entrenado_hasta,
        },
        clasificador_sin_baja=ajuste.clasificador,
    )
    # Nombre por contenido: con la ruta fija, el reentrenamiento pisaba en la
    # Release (`--clobber`) el asset de la versión activa y `ml-scoring` caía
    # con `ModelArtifactMismatch` hasta que alguien activara la nueva.
    path, sha256 = rename_to_content_address(modelo.save(model_path))

    version = register_version(
        name=nombre_modelo,
        path=str(path),
        sha256=sha256,
        metrics=metricas,
        n_samples=len(ajuste.train_final),
        activate=activar,
        # La nota **es** el motivo, con su número. Antes decía "NO bate
        # baseline — no activar" para cualquier rechazo, así que quien miraba
        # `model_versions` tenía que recalcular a mano por qué.
        # Si no hubo comparación con la activa también se dice: v8 pasó el gate
        # sin compararse y nada en el registro lo delataba.
        notes=decision.promotion_reason
        + (
            f"; sin comparar con la activa: {metricas['comparacion_activa']}"
            if metricas.get("comparacion_activa")
            else ""
        ),
    )
    cumple = decision.promocionable
    log.info(
        "baja_model_trained",
        modelo=nombre_modelo,
        version=version,
        activado=activar,
        cumple_criterios=cumple,
        **{k: v for k, v in metricas.items() if isinstance(v, int | float)},
    )
    return {
        "status": "ok",
        "version": version,
        "activado": activar,
        "cumple_criterios": cumple,
        "path": str(path),
        **metricas,
    }


def entrenar(
    *,
    hasta: str | None = None,
    valid_meses: int = 6,
    activar: bool | None = None,
    model_path: Path | None = None,
    por_lote: bool = False,
) -> dict[str, Any]:
    """Entrena p10/p50/p90, valida contra el baseline y registra la versión.

    Secuencia: filtra el target, elige hiperparámetros y mide con
    rolling-origin, ajusta el modelo final, **conformaliza** el intervalo sobre
    un bloque que el ajuste no vio y reporta la media de métricas entre folds.
    Lo que se guarda es esa misma receta **reajustada con todas las filas**: sin
    ello el modelo servido no conocía el último año de adjudicaciones (el bloque
    de validación más el de calibración). Los offsets se conservan, porque solo
    se pueden aprender fuera de muestra.

    ``activar=None`` aplica la política del RFC: solo activa si
    ``ML_PRED_AUTO_ACTIVATE`` está encendido Y el modelo bate el baseline ≥10%
    relativo en MAE Y cada extremo del intervalo deja fuera su 10 % con ±5
    puntos de tolerancia (:func:`motivos_cobertura`).
    Devuelve el resumen con métricas (clave ``activado``).

    ``por_lote=True`` entrena el modelo **por lote** sobre
    ``construir_dataset_baja(por_lote=True)`` y lo registra como
    :data:`MODEL_NAME_LOTE`, con su propio artefacto. Las métricas que reporta
    son por lote y **no** son comparables con las del agregado (otra unidad,
    otro denominador): la comparación que decide si sustituirlo la hace
    ``scripts/comparar_baja_por_lote.py`` sobre los mismos pares.

    ``model_path`` fija el directorio y el prefijo del artefacto, no su nombre
    final: se publica como ``<stem>-<sha256[:12]>.pkl`` (con su ``.sha256``),
    y esa ruta es la que se registra y la que devuelve ``resumen["path"]``.
    """
    from config import settings

    nombre_modelo = MODEL_NAME_LOTE if por_lote else MODEL_NAME
    if model_path is None and por_lote:
        model_path = _MODEL_PATH_LOTE

    prep = _preparar_dataset(hasta=hasta, por_lote=por_lote)
    if len(prep.filas) < MIN_TRAIN_SAMPLES:
        log.warning("baja_model_insufficient_data", n=len(prep.filas), min=MIN_TRAIN_SAMPLES)
        return {"status": "datos_insuficientes", "n": len(prep.filas)}

    cfg = _ConfigEntrenamiento(
        halflife=float(getattr(settings, "ML_BAJA_HALFLIFE_MESES", 18.0)),
        n_folds=int(getattr(settings, "ML_BAJA_FOLDS", 3)),
        n_combos=int(getattr(settings, "ML_BAJA_SEARCH_COMBOS", 8)),
        usar_conformal=bool(getattr(settings, "ML_BAJA_CONFORMAL", True)),
    )
    cat_mask = [col in CATEGORICAL_COLUMNS for col in FEATURE_COLUMNS]
    # Cuándo pasó a ser observable la etiqueta de cada fila: sin esto los folds
    # se cortan por la publicación y el train ve bajas del futuro.
    fechas_label, fechas_label_invalidas = sanear_fechas_label(
        _fechas_adjudicacion(hasta, por_lote=True) if por_lote else _fechas_adjudicacion(hasta)
    )
    folds = _folds_rolling(prep.filas, valid_meses, cfg.n_folds, fechas_label)
    hiper, n_explorados = _buscar_hiper(folds, cat_mask, cfg.n_combos, cfg.halflife)

    train_final, valid_final = folds[-1]
    ajuste = _ajustar_y_calibrar(
        train_final,
        valid_final,
        cat_mask=cat_mask,
        hiper=hiper,
        halflife=cfg.halflife,
        valid_meses=valid_meses,
        fechas_label=fechas_label,
        usar_conformal=cfg.usar_conformal,
    )
    por_fold = _evaluar_folds(
        folds,
        ajuste,
        cat_mask=cat_mask,
        hiper=hiper,
        halflife=cfg.halflife,
    )
    comparacion = _comparar_con_activa(
        nombre_modelo,
        valid_final,
        por_fold[-1]["mae_p50"],
        filas=prep.filas,
        fechas_label=fechas_label,
        cat_mask=cat_mask,
        hiper=hiper,
        halflife=cfg.halflife,
    )
    metricas, decision, prob_util = _resumir_y_decidir(
        prep=prep,
        fechas_label_invalidas=fechas_label_invalidas,
        ajuste=ajuste,
        valid_final=valid_final,
        por_fold=por_fold,
        hiper=hiper,
        n_explorados=n_explorados,
        halflife=cfg.halflife,
        comparacion=comparacion,
        fechas_label=fechas_label,
    )
    if activar is None:
        activar = bool(getattr(settings, "ML_PRED_AUTO_ACTIVATE", False)) and decision.promocionable

    servido = replace(
        _ajustar(prep.filas, cat_mask=cat_mask, hiper=hiper, halflife=cfg.halflife),
        offsets=ajuste.offsets,
    )
    return _guardar_y_registrar(
        nombre_modelo=nombre_modelo,
        por_lote=por_lote,
        model_path=model_path,
        ajuste=servido,
        metricas=metricas,
        decision=decision,
        prob_util=prob_util,
        activar=bool(activar),
        entrenado_hasta=(hasta or date.today().isoformat())[:10],
    )


def _mae_p50(p50: list[float], filas: list[FilaDataset]) -> float:
    """MAE de unos p50 (acotados como al servir) contra la baja realizada."""
    acotados = (min(max(v, 0.0), _BAJA_MAX) for v in p50)
    return sum(abs(p - float(y)) for p, y in zip(acotados, _y_de(filas), strict=True)) / len(filas)


def _comparar_con_activa(
    nombre_modelo: str,
    valid: list[FilaDataset],
    mae_candidato: float,
    *,
    filas: list[FilaDataset],
    fechas_label: Mapping[str, str],
    cat_mask: list[bool],
    hiper: Mapping[str, object],
    halflife: float,
) -> dict[str, float | int | str | None]:
    """MAE de la versión activa y del candidato sobre los **mismos** expedientes.

    El gate comparaba cada versión contra el baseline, y cada una con sus
    propios folds: un candidato podía pasar siendo peor que lo que ya se sirve.

    Una activa que se reajustó con todo su histórico (``entrenado_hasta``) ya
    vio casi todo el bloque de validación del candidato, así que ahí ganaría
    siempre. Se mide entonces sobre lo adjudicado después de aquel día, y contra
    el candidato ajustado con lo que se sabía hasta aquel día: con el mismo dato
    a los dos lados, la diferencia es de receta. Las activas anteriores no
    llevan la marca y se miden en el bloque de validación, que no vieron.

    Una activa que esta instalación no puede servir —sin artefacto, de otro
    layout de features o de otra versión de scikit-learn— no se compara y no
    bloquea: lo que se está sirviendo es el baseline, contra el que el gate ya
    mide. Un fallo inesperado (``error: …``) o muy pocas adjudicaciones nuevas
    (``solo N pares…``) sí bloquean, porque la activa puede estar sirviéndose
    bien: lo segundo se arregla solo al reentrenar más tarde.
    """
    from db.model_registry import get_active
    from services.ml.model_artifacts import resolve_active_artifact
    from shared.model_integrity import ArtefactoIncompatible

    try:
        activa = get_active(nombre_modelo)
        if not activa:
            return {}
        artefacto = resolve_active_artifact(nombre_modelo)
        if artefacto is None:
            return {"comparacion_activa": "artefacto_irresoluble"}
        modelo = BajaModel.load(artefacto, por_lote=nombre_modelo == MODEL_NAME_LOTE)
        modelo.verificar_features()
        entrenado_hasta = str(modelo.metadata.get("entrenado_hasta") or "")
        if entrenado_hasta:
            corte = _fecha_dt(entrenado_hasta)
            valid = [
                f
                for f in _abiertas_al_publicar(filas, fechas_label)
                if _fecha_label(f, fechas_label) > corte
            ]
            if len(valid) < _MIN_VALID_SAMPLES:
                return {
                    "version_activa": int(activa["version"]),
                    "comparacion_activa": f"solo {len(valid)} pares posteriores a la activa",
                }
            fold = _codificar_fold(
                [f for f in filas if _fecha_label(f, fechas_label) <= corte],
                valid,
                cat_mask,
                halflife,
            )
            est = _fit_quantil(
                0.50, fold.X_train, fold.y_train, fold.pesos_train, fold.cat_mask, hiper
            )
            mae_candidato = _mae_p50(est.predict(fold.X_valid).tolist(), valid)
        mae_activa = _mae_p50([p.p50 for p in modelo.predict(valid)], valid)
    except FeatureSchemaMismatch:
        return {"comparacion_activa": "otro_layout_de_features"}
    except ArtefactoIncompatible as exc:
        log.warning("baja_model_comparacion_activa_incompatible", error=str(exc))
        return {"comparacion_activa": "artefacto_incompatible"}
    except Exception as exc:  # no tumba el entrenamiento; bloquea la promoción
        log.warning("baja_model_comparacion_activa_error", error=str(exc))
        return {"comparacion_activa": f"error: {type(exc).__name__}"}
    return {
        "version_activa": int(activa["version"]),
        "n_comparacion_activa": len(valid),
        "mae_p50_activa": round(mae_activa, 5),
        "mae_p50_candidato": round(mae_candidato, 5),
        "mejora_sobre_activa": round(1.0 - mae_candidato / mae_activa, 5) if mae_activa else None,
    }


def intervalo_baseline(p50: float, offset: float = 0.0) -> tuple[float, float]:
    """Intervalo del baseline alrededor de ``p50``, con corrección conformal.

    Punto único donde vive la regla del ±40%: la usan el serving
    (:func:`predecir_baseline`) y la calibración
    (:func:`offset_conformal_baseline`). Medir el score de conformidad contra
    una anchura distinta de la que se sirve daría un offset que no corrige lo
    que se está sirviendo, así que las dos entran por aquí.

    ``offset`` ensancha ambos extremos (o los estrecha, si es negativo). La
    mediana no se toca — es exactamente lo que permite reconstruir el intervalo
    *crudo* de una fila ya servida a partir de su ``p50`` almacenado, y por
    tanto recalcular el offset cada noche sin acumularlo sobre sí mismo. El
    ``min``/``max`` final mantiene ``p10 <= p50 <= p90`` incluso con un offset
    lo bastante negativo como para cruzar los extremos.
    """
    ancho = p50 * _BASELINE_ANCHO_RELATIVO + offset
    p10 = min(max(p50 - ancho, 0.0), p50)
    p90 = max(min(p50 + ancho, _BAJA_MAX), p50)
    return p10, p90


def offset_conformal_baseline(pares: list[tuple[float, float]]) -> float:
    """Corrección split-conformal para que el intervalo del baseline cubra el 80%.

    ``pares`` son ``(p50_servido, baja_realizada)`` ya resueltos
    (``MlDatasetRepository.pares_baseline_resueltos``, que los mide con la misma
    regla de denominador que el target). El score se calcula contra el intervalo
    crudo reconstruido desde ``p50``, no contra el que se guardó: así la
    corrección es idempotente y converge en vez de congelarse.

    Mismo cuantil que el del modelo (:func:`_cuantil_conformal`) sobre el
    score simétrico de Romano, ``max(p10 - y, y - p90)``: un baseline
    que dice "p10-p90" tiene que ganarse ese nombre igual que se lo gana el
    modelo. Devuelve ``0.0`` con menos de :data:`_MIN_VALID_SAMPLES` pares —
    sin muestra suficiente la corrección sería ruido, y ensanchar por ruido
    engaña tanto como no ensanchar.

    Validez: split-conformal supone intercambiabilidad, y aquí los pares son
    adjudicaciones pasadas frente a licitaciones abiertas. Es el mismo supuesto
    —y la misma exposición al drift— que la conformalización del modelo sobre
    un bloque temporal held-out; ``services.ml.drift`` es lo que vigila que
    siga siendo razonable.
    """
    import numpy as np

    if len(pares) < _MIN_VALID_SAMPLES:
        return 0.0

    crudos = [intervalo_baseline(p50) for p50, _ in pares]
    lo = np.array([c[0] for c in crudos], dtype=np.float64)
    hi = np.array([c[1] for c in crudos], dtype=np.float64)
    y = np.array([realizada for _, realizada in pares], dtype=np.float64)

    # Score de Romano: cuánto hay que sumar a cada extremo para meter el punto.
    scores = np.maximum(lo - y, y - hi)
    # ...salvo que ningún offset pueda meterlo. ``intervalo_baseline`` clipa a
    # [0, _BAJA_MAX], mientras que la baja realizada que mide el closed-loop
    # admite valores **negativos** (sobrecoste: se adjudica por encima del
    # presupuesto, hasta la tolerancia de ``db.repositories.ml_dataset``). Esos
    # pares quedan fuera por mucho que se ensanche, y contarlos como si un
    # offset mayor fuera a capturarlos es lo que hace que el cuantil se quede
    # corto: la cobertura servida aterrizaría por debajo de la nominal.
    alcanzable = (y >= 0.0) & (y <= _BAJA_MAX)
    scores = np.where(alcanzable, scores, np.inf)

    offset = _cuantil_conformal(scores, _COBERTURA_NOMINAL)
    if not math.isfinite(offset):
        # Ni ensanchando al máximo se alcanza la nominal sin permitir p10 < 0.
        # Se sirve entonces el offset más pequeño que captura todos los pares
        # capturables -- la cobertura máxima alcanzable bajo este contrato, sin
        # inflar el intervalo más allá de eso, que no compraría ni un par más.
        # El hueco contra la nominal lo reporta el monitor de calibración, que
        # es la lectura correcta: fingir un 80% imposible sería peor.
        finitos = scores[np.isfinite(scores)]
        offset = float(finitos.max()) if finitos.size else 0.0

    n_bajo_cero = int((y < 0.0).sum())
    servidos = [intervalo_baseline(p50, offset) for p50, _ in pares]
    cubierto = (y >= np.array([lo for lo, _ in servidos])) & (
        y <= np.array([hi for _, hi in servidos])
    )

    # Este evento es el que hace falta para decidir si ``p10`` debe poder ser
    # negativo, y por eso se emite siempre, no solo cuando algo falla.
    #
    # El offset es **simétrico** (Romano et al., igual que el del modelo), pero
    # el extremo inferior está clipado a 0 mientras que la baja realizada puede
    # ser negativa. Cuando eso pasa, la cobertura se compra estirando solo el
    # extremo superior: se alcanza el 80% nominal, sí, pero ``p90`` acaba muy
    # por encima del percentil 90 real y deja de significar lo que dice. Es una
    # degradación distinta de la que arregla este offset y no se puede resolver
    # sin decidir si el contrato admite ``p10 < 0`` -- decisión de producto,
    # no del monitor.
    evento = {
        "n": len(pares),
        "offset": offset,
        "cobertura_calibracion": float(cubierto.mean()),
        "cobertura_nominal": _COBERTURA_NOMINAL,
        "cobertura_maxima_con_p10_no_negativo": float(alcanzable.mean()),
        "n_realizada_negativa": n_bajo_cero,
    }
    if n_bajo_cero / len(pares) > _FRACCION_NEGATIVA_TOLERADA:
        log.warning("baja_baseline_conformal_asimetria_por_clip", **evento)
    else:
        log.info("baja_baseline_conformal", **evento)
    return offset


def predecir_baseline(
    filas: list[FilaDataset], media_global: float = 0.12, offset: float = 0.0
) -> list[Prediccion]:
    """Serving honesto cuando no hay modelo activo: la media del segmento como
    p50 y el intervalo del ±40% relativo **conformalizado** con ``offset``.

    Con ``offset=0.0`` sale la heurística original, que no tiene ninguna
    garantía de cobertura: llamar p10/p90 a sus extremos prometía un 80% que
    nadie había medido. ``offset`` es lo que :func:`offset_conformal_baseline`
    calcula sobre pares ya resueltos y lo que convierte esa forma en un
    intervalo del 80% de verdad.
    """
    out: list[Prediccion] = []
    for fila in filas:
        p50 = min(max(_baseline(fila, media_global), 0.0), _BAJA_MAX)
        p10, p90 = intervalo_baseline(p50, offset)
        out.append(
            Prediccion(
                licitacion_id=fila.licitacion_id,
                p10=p10,
                p50=p50,
                p90=p90,
                lote_numero=fila.lote_numero,
            )
        )
    return out
