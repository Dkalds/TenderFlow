"""Modelo de retención de renovaciones (Fase 6.2 v1, RFC 20260611-2).

``HistGradientBoostingClassifier`` + calibración isotónica (patrón
``ml_classifier``) sobre los pares etiquetados de ``retencion_labels``.
Output de negocio: "riesgo de cambio de manos" (= 1 - P(retención)) en la
vista Renovaciones.

Métricas de validación temporal: PR-AUC, Brier score y ECE. Criterios de
activación del RFC: PR-AUC > prevalencia + 0.15 absoluto y ECE < 0.08, o por
debajo de lo que daría el azar si la muestra es pequeña (:func:`_ece_por_azar`).
Como en el modelo de baja, la versión se registra siempre y la activa
``scheduler.jobs.ml_vigilancia`` con el artefacto ya publicado.

Baseline y dispersión (S6.4)
----------------------------
v1 se registró sin **ninguna** métrica de baseline: ``pr_auc`` 0.2453 sobre
prevalencia 0.1099 y nadie podía decir si eso era bueno (backlog P2). Aquí el
baseline es explícito, ``pr_auc_baseline``, y es el mejor de dos rankings sin
modelo: al azar, cuyo PR-AUC esperado es la prevalencia, y por antigüedad de la
relación (:func:`_pr_auc_ranking_antiguedad`). El segundo gatea desde el
2026-12-26: la v10 sacaba 0,808 frente a 0,642 al azar, pero la antigüedad sola
ya daba 0,748.

Y como el gate compara la mejora contra su propio error de medición, hace
falta una dispersión. El modelo no hace folds —valida sobre el último tramo
temporal— así que se mide el PR-AUC por **bloques contiguos** de esa ventana
(:func:`_pr_auc_por_bloques`): mismo papel que la desviación entre folds de
``baja_model``, calculado sobre lo que hay.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Sequence
from pathlib import Path
from typing import TYPE_CHECKING, Any

from observability.logging import get_logger
from services.ml.retencion_labels import FEATURE_COLUMNS_RETENCION, ParRetencion

if TYPE_CHECKING:
    import numpy as np
    import numpy.typing as npt

log = get_logger(__name__)

MODEL_NAME = "retencion_model"
MIN_TRAIN_SAMPLES = 150
# Ruta BASE del artefacto: `entrenar` publica `<stem>-<sha256[:12]>.pkl` en el
# mismo directorio (como `baja_model`); `save()`/`load()` sin ruta la usan tal
# cual para el uso local.
_MODEL_PATH = Path(__file__).parents[2] / "data" / "models" / "retencion_model.pkl"
PR_AUC_MARGEN = 0.15
ECE_MAX = 0.08
#: Bloques contiguos en los que se parte la ventana de validación para estimar
#: la dispersión del PR-AUC. Tres, como los folds por defecto de ``baja_model``
#: (``ML_BAJA_FOLDS``): con menos, la desviación se calcula sobre dos números;
#: con más, cada bloque se queda sin positivos y mide ruido de muestreo.
_BLOQUES_DISPERSION = 3
#: Bajo esto un bloque no da un PR-AUC interpretable (hace falta al menos un
#: positivo y un negativo, y unas cuantas filas para que no sea anecdótico).
_MIN_FILAS_BLOQUE = 20


def _matriz(
    pares: list[ParRetencion], columnas: Sequence[str] = FEATURE_COLUMNS_RETENCION
) -> npt.NDArray[np.float64]:
    import numpy as np

    X = np.full((len(pares), len(columnas)), np.nan, dtype=np.float64)
    for i, par in enumerate(pares):
        for j, col in enumerate(columnas):
            valor = par.features.get(col)
            if valor is not None:
                X[i, j] = float(valor)
    return X


def _ece(y_true: npt.NDArray[np.float64], y_prob: npt.NDArray[np.float64], bins: int = 10) -> float:
    """Expected Calibration Error con bins equiespaciados."""

    total = len(y_true)
    if total == 0:
        return 0.0
    ece = 0.0
    for b in range(bins):
        lo, hi = b / bins, (b + 1) / bins
        mask = (y_prob >= lo) & (y_prob < hi if b < bins - 1 else y_prob <= hi)
        if not mask.any():
            continue
        ece += abs(float(y_prob[mask].mean()) - float(y_true[mask].mean())) * (mask.sum() / total)
    return ece


def _ece_por_azar(y_prob: npt.NDArray[np.float64], sorteos: int = 1000) -> float:
    """El ECE que un modelo **bien calibrado** solo supera 1 de cada 20 veces.

    El ECE nunca baja de cero, así que con pocas filas el ruido de muestreo lo
    infla: con unas 100, un modelo perfecto pasa a menudo de :data:`ECE_MAX`. Se
    sortean desenlaces con las propias probabilidades predichas y se mide. Con
    106 filas sale ~0,14, y desde unas 350 vuelve a mandar :data:`ECE_MAX`.

    El precio es dejar pasar errores moderados: con 106 filas, a un modelo que
    se pasa 10 puntos en todo lo rechaza menos de la mitad de las veces, y a uno
    que se pasa 20, casi siempre (simulado).
    """
    import numpy as np

    rng = np.random.default_rng(42)
    simulados = [
        _ece((rng.random(len(y_prob)) < y_prob).astype(np.float64), y_prob) for _ in range(sorteos)
    ]
    return float(np.quantile(simulados, 0.95))


def _pr_auc_por_bloques(
    y_true: npt.NDArray[np.float64],
    y_prob: npt.NDArray[np.float64],
    *,
    bloques: int = _BLOQUES_DISPERSION,
) -> tuple[float | None, list[float]]:
    """Desviación típica del PR-AUC entre bloques contiguos de validación.

    Los bloques son contiguos y **no** aleatorios porque la validación es
    temporal: partir al azar mezclaría meses y mediría una dispersión que la
    serie no tiene. Cada bloque necesita las dos clases y un mínimo de filas;
    con menos de dos bloques utilizables no hay desviación que calcular y se
    devuelve ``None`` — que el gate trata como "no se puede distinguir del
    ruido", no como cero.

    Returns:
        ``(desviacion, valores_por_bloque)``.
    """
    import numpy as np
    from sklearn.metrics import average_precision_score

    n = len(y_true)
    tamano = n // bloques
    if tamano < _MIN_FILAS_BLOQUE:
        return None, []

    valores: list[float] = []
    for i in range(bloques):
        # El último bloque se lleva el resto de la división entera.
        fin = n if i == bloques - 1 else (i + 1) * tamano
        yt = y_true[i * tamano : fin]
        yp = y_prob[i * tamano : fin]
        if len(set(yt.tolist())) < 2:
            continue
        valores.append(float(average_precision_score(yt, yp)))

    if len(valores) < 2:
        return None, valores
    return float(np.std(valores)), valores


def _pr_auc_ranking_antiguedad(
    pares: list[ParRetencion], y_true: npt.NDArray[np.float64]
) -> float | None:
    """PR-AUC de ordenar por ``antiguedad_relacion_meses``, sin modelo.

    Es el segundo rival que nombraba el backlog, más exigente que la
    prevalencia: la heurística de una línea «cuanto más larga la relación
    órgano-empresa, más probable que la renueve». Un modelo que no la supera no
    aporta nada que no se pueda servir con un ``ORDER BY``.

    Gatea cuando supera a la prevalencia (``pr_auc_baseline`` es el mejor de los
    dos). Hasta el 2026-12-26 solo se registraba.

    Las filas sin antigüedad van al fondo del ranking (el rival no sabe nada
    de ellas). Sin ninguna antigüedad en la ventana, o sin las dos clases,
    devuelve ``None`` en vez de un número que no mide nada.
    """
    import numpy as np
    from sklearn.metrics import average_precision_score

    if len(set(y_true.tolist())) < 2:
        return None
    crudos = [par.features.get("antiguedad_relacion_meses") for par in pares]
    observados = [float(v) for v in crudos if v is not None]
    if not observados:
        return None
    suelo = min(observados) - 1.0
    puntuacion = np.array([float(v) if v is not None else suelo for v in crudos], dtype=np.float64)
    return float(average_precision_score(y_true, puntuacion))


class RetencionModel:
    """Clasificador calibrado + metadata."""

    def __init__(self, clf: Any, metadata: dict[str, Any]) -> None:
        self.clf = clf
        self.metadata = metadata

    def predict_proba_retencion(self, pares: list[ParRetencion]) -> list[float]:
        if not pares:
            return []
        # Las columnas con las que se entrenó este artefacto, no las de hoy: al
        # añadir features, la versión activa se sigue sirviendo hasta que se
        # reentrene.
        proba = self.clf.predict_proba(_matriz(pares, self.metadata["feature_columns"]))[:, 1]
        return [float(p) for p in proba]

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
    def load(cls, path: Path | None = None) -> RetencionModel:
        """Carga un modelo serializado con joblib. Lanza FileNotFoundError si no existe.

        Verifica la integridad del fichero (pin out-of-band
        ML_RETENCION_MODEL_SHA256 y/o checksum co-ubicado .sha256) antes de
        deserializar — ver ``shared.model_integrity`` para el razonamiento
        completo: joblib.load ejecuta código arbitrario, así que un .pkl
        manipulado es RCE.

        Lanza ``ArtefactoIncompatible`` si el fichero es íntegro pero esta
        versión de las librerías no sabe leerlo.
        """
        from config import settings
        from shared.model_integrity import deserializar_verificado, verify_model_integrity

        target = path or _MODEL_PATH
        if not target.exists():
            raise FileNotFoundError(f"No existe el modelo en {target}")

        verify_model_integrity(
            target,
            pinned_sha256=str(getattr(settings, "ML_RETENCION_MODEL_SHA256", "") or ""),
            pin_setting_name="ML_RETENCION_MODEL_SHA256",
            model_label=MODEL_NAME,
            env=str(getattr(settings, "ENV", "dev")),
        )

        obj = deserializar_verificado(target)
        if not isinstance(obj, cls):
            raise TypeError(f"El archivo {target} no contiene un RetencionModel")
        return obj


def _conocidos_antes(previos: list[ParRetencion], valid: list[ParRetencion]) -> list[ParRetencion]:
    """Los pares previos cuyo desenlace ya se sabía al empezar la validación.

    Vencer antes no basta: la sucesora puede llegar 18 meses después, y varios
    contratos del mismo órgano y CPV-4 comparten sucesora. Sin quitarlos, el
    mismo desenlace está a los dos lados y la métrica sale inflada (2026-12-25,
    314 pares cerrados: PR-AUC 0,63 con ellos y 0,51 sin ellos; parte de la
    caída es entrenar con 192 pares en vez de 251).

    Sigue siendo algo optimista: en producción se entrena con ventanas ya
    cerradas, y aquí con desenlaces de hasta la víspera. Exigir también la
    ventana cerrada dejaría el train casi vacío.
    """
    desde = valid[0].fecha_fin
    sucesoras = {p.sucesor_id for p in valid}
    return [p for p in previos if p.fecha_sucesor < desde and p.sucesor_id not in sucesoras]


def _comparar_con_activa(
    train: list[ParRetencion], valid: list[ParRetencion], pr_auc: float
) -> dict[str, float | int | str | None]:
    """PR-AUC del candidato frente a la receta activa, sobre los mismos pares.

    La versión activa se guardó reajustada con todos los pares que había, así que
    ya vio casi toda esta validación y ganaría siempre. Se compara su receta:
    hiperparámetros y columnas, ajustada con el mismo ``train``. Una mejora de 0
    es la misma receta con pares más recientes, y vale para sustituirla.
    """
    from sklearn.base import clone
    from sklearn.metrics import average_precision_score

    from db.model_registry import get_active
    from services.ml.model_artifacts import resolve_active_artifact
    from shared.model_integrity import ArtefactoIncompatible

    try:
        activa = get_active(MODEL_NAME)
        if not activa:
            return {}
        artefacto = resolve_active_artifact(MODEL_NAME)
        if artefacto is None:
            return {"comparacion_activa": "artefacto_irresoluble"}
        modelo = RetencionModel.load(artefacto)
        columnas = modelo.metadata["feature_columns"]
        receta = clone(modelo.clf).fit(_matriz(train, columnas), [p.label for p in train])
        proba = receta.predict_proba(_matriz(valid, columnas))[:, 1]
        pr_auc_activa = float(average_precision_score([p.label for p in valid], proba))
    except ArtefactoIncompatible as exc:
        log.warning("retencion_model_comparacion_activa_incompatible", error=str(exc))
        return {"comparacion_activa": "artefacto_incompatible"}
    except Exception as exc:  # no tumba el entrenamiento; sin comparación no se activa
        log.warning("retencion_model_comparacion_activa_error", error=str(exc))
        return {"comparacion_activa": f"error: {type(exc).__name__}"}
    return {
        "version_activa": int(activa["version"]),
        "pr_auc_activa": round(pr_auc_activa, 4),
        "mejora_sobre_activa": round(pr_auc - pr_auc_activa, 5),
    }


def entrenar(
    *,
    valid_fraccion: float = 0.2,
    activar: bool = False,
    model_path: Path | None = None,
) -> dict[str, Any]:
    """Entrena, valida temporalmente (último 20% por vencimiento) y registra.

    La validación solo aprende de lo que se sabía al empezar su tramo
    (:func:`_conocidos_antes`). Lo que se guarda es esa misma receta reajustada
    con todos los pares, como en ``baja_model.entrenar``: si no, el modelo
    servido ignoraría justo los más recientes.

    No activa nada salvo que se pida con ``activar``: ver ``baja_model.entrenar``.

    ``model_path`` fija el directorio y el prefijo del artefacto; el registrado
    (y ``resumen["path"]``) es ``<stem>-<sha256[:12]>.pkl``, como en
    ``baja_model.entrenar``.
    """
    import numpy as np
    from sklearn.calibration import CalibratedClassifierCV
    from sklearn.ensemble import HistGradientBoostingClassifier
    from sklearn.metrics import average_precision_score, brier_score_loss

    from services.ml.promotion import huella_dataset
    from services.ml.retencion_labels import construir_pares

    pares = construir_pares()
    if len(pares) < MIN_TRAIN_SAMPLES:
        log.warning("retencion_model_insufficient_data", n=len(pares), min=MIN_TRAIN_SAMPLES)
        return {"status": "datos_insuficientes", "n": len(pares)}

    k = int(len(pares) * (1 - valid_fraccion))
    valid = pares[k:]  # construir_pares ya ordena por fecha_fin
    train = _conocidos_antes(pares[:k], valid)
    y_valid = np.array([float(p.label) for p in valid])
    # La calibración parte el train en 3: cada parte necesita las dos clases.
    if min(Counter({0: 0, 1: 0} | Counter(p.label for p in train)).values()) < 3 or len(valid) < 20:
        return {"status": "datos_insuficientes", "n": len(pares)}

    def ajustar(muestra: list[ParRetencion]) -> CalibratedClassifierCV:
        base = HistGradientBoostingClassifier(
            max_iter=300, learning_rate=0.06, max_depth=6, min_samples_leaf=20, random_state=42
        )
        clf = CalibratedClassifierCV(base, method="isotonic", cv=3)
        return clf.fit(_matriz(muestra), np.array([p.label for p in muestra]))

    proba = ajustar(train).predict_proba(_matriz(valid))[:, 1]
    prevalencia = float(y_valid.mean())
    pr_auc = float(average_precision_score(y_valid, proba))
    ece = _ece(y_valid, proba)
    ece_max = max(ECE_MAX, _ece_por_azar(proba))
    dispersion, pr_auc_bloques = _pr_auc_por_bloques(y_valid, proba)
    pr_auc_antiguedad = _pr_auc_ranking_antiguedad(valid, y_valid)
    baseline = max(prevalencia, pr_auc_antiguedad or 0.0)
    metricas: dict[str, Any] = {
        "pr_auc": round(pr_auc, 4),
        "prevalencia": round(prevalencia, 4),
        # El rival del gate: el mejor de `prevalencia` y el de abajo.
        "pr_auc_baseline": round(baseline, 4),
        "pr_auc_baseline_antiguedad": (
            round(pr_auc_antiguedad, 4) if pr_auc_antiguedad is not None else None
        ),
        "pr_auc_std_folds": round(dispersion, 5) if dispersion is not None else None,
        "pr_auc_por_bloque": [round(v, 4) for v in pr_auc_bloques],
        "brier": round(float(brier_score_loss(y_valid, proba)), 5),
        "ece": round(ece, 5),
        "ece_max": round(ece_max, 5),
        "n_train": len(train),
        "n_valid": len(valid),
        # Vencimientos, no fechas de sucesora.
        "valid_desde": valid[0].fecha_fin,
        "valid_hasta": valid[-1].fecha_fin,
        # Ver `services.ml.promotion.huella_dataset`: dos versiones solo se
        # comparan si vieron los mismos pares.
        "dataset_sha256": huella_dataset([(p.licitacion_id, p.sucesor_id, p.label) for p in pares]),
        "n_pares": len(pares),
    }
    comparacion = _comparar_con_activa(train, valid, pr_auc)
    metricas.update(comparacion)

    # Gate de promoción (S6.4): los dos criterios del RFC entran como motivos
    # extra y el gate añade la comparación contra la dispersión.
    from services.ml.promotion import evaluar_promocion_predictiva

    motivos_rfc: list[str] = []
    if float(comparacion.get("mejora_sobre_activa") or 0.0) < 0:
        motivos_rfc.append(
            f"pr_auc {pr_auc:.4f} peor que la receta activa "
            f"v{comparacion['version_activa']} ({comparacion['pr_auc_activa']})"
        )
    if pr_auc <= prevalencia + PR_AUC_MARGEN:
        motivos_rfc.append(
            f"pr_auc {pr_auc:.4f} <= prevalencia {prevalencia:.4f} + {PR_AUC_MARGEN} "
            "(criterio RFC 20260611-2)"
        )
    if ece >= ece_max:
        motivos_rfc.append(
            f"ece {ece:.5f} >= {ece_max:.5f}: las probabilidades no están calibradas"
        )

    decision = evaluar_promocion_predictiva(
        metrica=pr_auc,
        baseline=baseline,
        dispersion=dispersion,
        nombre_metrica="pr_auc",
        mejor_es_mayor=True,
        motivos_extra=motivos_rfc,
    )
    metricas.update(decision.as_dict())
    cumple = decision.promocionable

    modelo = RetencionModel(
        ajustar(pares),
        metadata={"feature_columns": list(FEATURE_COLUMNS_RETENCION), "metrics": metricas},
    )
    # Nombre por contenido, por lo mismo que en `baja_model.entrenar`: el
    # asset de la versión activa no puede quedar pisado por el de la nueva.
    from services.ml.model_artifacts import rename_to_content_address

    path, sha256 = rename_to_content_address(modelo.save(model_path))

    from db.model_registry import register_version

    version = register_version(
        name=MODEL_NAME,
        path=str(path),
        sha256=sha256,
        metrics=metricas,
        n_samples=len(pares),
        activate=activar,
        # Mismo cambio que en `baja_model`: la nota lleva el número que decidió.
        notes=decision.promotion_reason,
    )
    log.info("retencion_model_trained", version=version, activado=activar, **metricas)
    return {
        "status": "ok",
        "version": version,
        "activado": activar,
        "cumple_criterios": cumple,
        "path": str(path),
        **metricas,
    }
