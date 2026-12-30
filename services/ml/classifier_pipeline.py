"""Construcción del pipeline sklearn y utilidades de features para el clasificador SAP.

Contiene:
  - ``_make_pipeline()`` — FeatureUnion(TF-IDF word + char_wb) + MaxAbsScaler + CalibratedLR
  - ``_augment_text()`` — añade tokens estructurales (CPV, importe) al texto
  - ``build_dataset_rows()`` — filas del dataset **en el orden del DataFrame**
  - ``_expected_calibration_error()`` — ECE con bins equi-anchos
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from sklearn.base import BaseEstimator, TransformerMixin

from config.keywords import TECH_LABELS, es_ambigua, patron_de_keyword
from observability.logging import get_logger
from shared.texto import sin_tildes

if TYPE_CHECKING:
    import pandas as pd

log = get_logger(__name__)

_VALID_LABELS: frozenset[str] = frozenset(TECH_LABELS)


class SentenceEmbeddingTransformer(BaseEstimator, TransformerMixin):  # type: ignore[misc]  # sklearn no trae py.typed: sus bases son Any
    """Wraps sentence-transformers to produce dense embeddings for sklearn pipelines.

    Requires: pip install sentence-transformers (optional dependency).
    """

    def __init__(self, model_name: str | None = None, batch_size: int = 64):
        # El default estaba hardcodeado a MiniLM-**L6**-v2 mientras
        # ``settings.EMBEDDING_MODEL`` (y ``services.embeddings``) usan
        # **L12**-v2: dos modelos de embeddings distintos conviviendo en el
        # mismo repo, y el de este pipeline no se podía cambiar por config.
        from config import settings

        self.model_name = model_name or str(settings.EMBEDDING_MODEL)
        self.batch_size = batch_size
        self._model = None

    def fit(self, X: Any, y: Any = None) -> SentenceEmbeddingTransformer:
        return self

    def transform(self, X: Any) -> Any:
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.model_name)
        texts = list(X) if not isinstance(X, list) else X
        assert self._model is not None
        return self._model.encode(texts, batch_size=self.batch_size, show_progress_bar=False)


def _make_pipeline(*, calibrate: bool = True, embeddings: bool = False) -> Any:
    """Construye el pipeline sklearn con FeatureUnion + LogReg.

    Args:
        calibrate: Si True (default), envuelve el clasificador en
            ``CalibratedClassifierCV`` para obtener probabilidades calibradas.
            Si False, usa LogisticRegression directamente: más rápido para CV, y
            obligatorio cuando la calibración la aplica una capa externa (la
            doble calibración degrada las probabilidades).
        embeddings: Suma ``SentenceEmbeddingTransformer`` al TF-IDF word + char.
    """
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import FeatureUnion, Pipeline
    from sklearn.preprocessing import MaxAbsScaler

    feature_union = FeatureUnion(
        [
            (
                "word",
                TfidfVectorizer(
                    analyzer="word",
                    ngram_range=(1, 2),
                    max_features=20_000,
                    sublinear_tf=True,
                    min_df=2,
                    strip_accents="unicode",
                ),
            ),
            (
                "char",
                TfidfVectorizer(
                    analyzer="char_wb",
                    ngram_range=(2, 4),
                    max_features=15_000,
                    sublinear_tf=True,
                    min_df=2,
                ),
            ),
            *([("embeddings", SentenceEmbeddingTransformer())] if embeddings else []),
        ]
    )
    base_lr = LogisticRegression(
        C=1.0,
        max_iter=500,
        class_weight="balanced",
        solver="lbfgs",
        random_state=42,
    )
    clf_step: Any
    if calibrate:
        from sklearn.calibration import CalibratedClassifierCV

        clf_step = CalibratedClassifierCV(base_lr, cv=5, method="sigmoid")
    else:
        clf_step = base_lr

    return Pipeline(
        [
            ("features", feature_union),
            ("scaler", MaxAbsScaler()),
            ("clf", clf_step),
        ]
    )


def _tune_pipeline(X: list[str], y: list[int]) -> tuple[Any, dict[str, Any]]:
    """Run RandomizedSearchCV to find best hyperparameters.

    Returns (best_pipeline, best_params).
    """
    from sklearn.model_selection import RandomizedSearchCV

    param_distributions = {
        "clf__estimator__C": [0.01, 0.1, 0.5, 1.0, 5.0, 10.0],
        "features__word__max_features": [10000, 15000, 20000, 30000],
        "features__char__max_features": [10000, 15000, 20000],
        "features__word__ngram_range": [(1, 1), (1, 2), (1, 3)],
        "features__word__min_df": [1, 2, 3],
    }
    search = RandomizedSearchCV(
        _make_pipeline(),
        param_distributions=param_distributions,
        scoring="f1",
        n_iter=20,
        cv=3,
        random_state=42,
        n_jobs=-1,
    )
    search.fit(X, y)
    return search.best_estimator_, search.best_params_


#: Token que :func:`_augment_text` añade cuando el CPV es 48/72. Lo lee también
#: :func:`_keyword_fallback_score` para corroborar las keywords ambiguas.
_MARCA_CPV_TI = "CPV_TI"


def _augment_text(
    text: str,
    *,
    cpv: str | None = None,
    importe: float | None = None,
    organo: str | None = None,
) -> str:
    """Añade tokens estructurales al texto para mejorar la discriminación.

    CPV: Los códigos 48xxx/72xxx son señal TI fuerte → token "CPV_TI".
         Cualquier otro CPV → token "CPV_NO_TI".
    Importe: Se codifica en rangos logarítmicos (k€) como tokens especiales, más
         un bucket fino (decil log) para mayor resolución que los 5 rangos.
    Órgano: Hash estable del órgano de contratación a un bucket → token
         "ORG_<bucket>". Captura que ciertos órganos compran SAP de forma
         recurrente. Solo se emite si se pasa ``organo`` (los call sites lo
         propagan según ``ML_USE_ORGANO_FEATURE`` para evitar skew train/serve).

    Estos tokens son reconocidos por el TF-IDF word vectorizer como features
    adicionales sin cambiar la API de predict().
    """
    parts = [text]
    if cpv:
        cpv_clean = cpv.strip()[:8]
        if cpv_clean.startswith(("48", "72")):
            parts.append(f"{_MARCA_CPV_TI} {_MARCA_CPV_TI}")  # duplicado para mayor peso
        else:
            parts.append("CPV_NO_TI")
        # Enriched CPV taxonomy: division (2 digits) and group (4 digits)
        if len(cpv_clean) >= 2:
            parts.append(f"CPV2_{cpv_clean[:2]}")
        if len(cpv_clean) >= 4:
            parts.append(f"CPV4_{cpv_clean[:4]}")
    if importe and importe > 0:
        import math

        log_imp = math.log10(max(importe, 1))
        if log_imp < 4:  # < 10k€
            parts.append("IMPORTE_XS")
        elif log_imp < 5:  # 10k-100k€
            parts.append("IMPORTE_S")
        elif log_imp < 6:  # 100k-1M€
            parts.append("IMPORTE_M")
        elif log_imp < 7:  # 1M-10M€
            parts.append("IMPORTE_L")
        else:  # > 10M€
            parts.append("IMPORTE_XL")
        # Bucket fino: log10*10 redondeado → granularidad de 0.1 en log10
        # (~25% de importe), más informativo que los 5 rangos gruesos.
        parts.append(f"IMP_{round(log_imp * 10)}")
    if organo:
        import hashlib

        # Normalización robusta: minúsculas, sin acentos, solo alfanumérico.
        stripped = sin_tildes(organo.lower())
        org_norm = " ".join("".join(ch if ch.isalnum() else " " for ch in stripped).split())
        if org_norm:
            digest = hashlib.sha256(org_norm.encode("utf-8")).digest()
            bucket = int.from_bytes(digest[:4], "big") % 4096
            parts.append(f"ORG_{bucket} ORG_{bucket}")  # duplicado para mayor peso
    return " ".join(parts)


#: Longitud a partir de la que ``titulo + descripcion`` deja de contar como corto.
_MIN_TEXT_LEN = 10
#: Fracción mínima de la clase minoritaria para entrenar.
_MIN_MINORITY_PCT = 0.05


def validate_training_data(df: pd.DataFrame) -> None:
    """Valida calidad del DataFrame antes del entrenamiento.

    Raises:
        ValueError: Si la clase minoritaria no llega a ``_MIN_MINORITY_PCT``.
    """
    import pandas as pd  # runtime: las ramas de abajo construyen Series

    n_rows = len(df)
    log.info("validate_training_data.start", n_rows=n_rows)

    # ── Text length check ──────────────────────────────────────────────
    titulo = df["titulo"].fillna("") if "titulo" in df.columns else pd.Series("", index=df.index)
    desc = (
        df["descripcion"].fillna("")
        if "descripcion" in df.columns
        else pd.Series("", index=df.index)
    )
    combined = (titulo + " " + desc).str.strip() if n_rows > 0 else pd.Series(dtype=str)
    if n_rows > 0:
        lengths = combined.str.len()
        n_short = int((lengths <= _MIN_TEXT_LEN).sum())
        if n_short > 0:
            log.warning(
                "validate_training_data.short_texts",
                n_short=n_short,
                pct=round(n_short / n_rows * 100, 1),
                min_text_len=_MIN_TEXT_LEN,
            )
        mean_len = float(lengths.mean())
    else:
        mean_len = 0.0

    # ── Duplicate ID check ─────────────────────────────────────────────
    for id_col in ("id", "id_externo"):
        if id_col in df.columns:
            n_dup = int(df[id_col].dropna().duplicated().sum())
            if n_dup > 0:
                log.warning(
                    "validate_training_data.duplicate_ids",
                    column=id_col,
                    n_duplicates=n_dup,
                )

    # ── Null percentage ────────────────────────────────────────────────
    pct_nulls = (
        float(df[["titulo", "descripcion"]].isnull().mean().mean() * 100) if n_rows > 0 else 0.0
    )

    # ── Label distribution ─────────────────────────────────────────────
    if "es_relevante" in df.columns:
        vals = df["es_relevante"].value_counts(normalize=True)
        minority_pct = float(vals.min()) if len(vals) >= 2 else 0.0
        log.info(
            "validate_training_data.label_dist",
            distribution=vals.to_dict(),
            minority_pct=round(minority_pct, 4),
        )
        if len(vals) >= 2 and minority_pct < _MIN_MINORITY_PCT:
            raise ValueError(
                f"Minority class is only {minority_pct:.1%} of data "
                f"(minimum {_MIN_MINORITY_PCT:.1%}). Dataset too imbalanced."
            )

    log.info(
        "validate_training_data.summary",
        total_rows=n_rows,
        mean_text_len=round(mean_len, 1),
        pct_nulls=round(pct_nulls, 1),
    )


@dataclass(frozen=True)
class DatasetRow:
    """Una fila del dataset, con todo lo que el split necesita para no filtrar.

    El antiguo ``_build_dataset`` devolvía solo ``(texts, labels)`` concatenando el bloque
    de positivos y luego el de negativos, lo que destruía el orden del
    DataFrame y dejaba el split temporal de ``SAPClassifier.train`` sin nada
    que cortar (ver el docstring de :func:`build_dataset_rows`). Esta fila
    transporta además la fecha y la clave de grupo, para que el split se pueda
    hacer por tiempo y por expediente en vez de por posición.
    """

    text: str
    label: int
    weight: float
    fecha: str | None
    grupo: str
    # ¿CPV 48/72? Es la población sobre la que el modelo decide de verdad en
    # producción, así que las métricas restringidas a ella son las que hay
    # que mirar (``f1_ti`` / ``pr_auc_ti``).
    cpv_ti: bool = False


def _clave_grupo(titulo: str, descripcion: str) -> str:
    """Clave de agrupación de licitaciones que son la *misma* convocatoria.

    Un expediente aparece varias veces en la BD: un anuncio por lote, las
    prórrogas, y las republicaciones con distinto ``id_externo`` y un título
    casi idéntico. Con un split aleatorio esas casi-duplicadas caen a ambos
    lados y el modelo "acierta" en test lo que ya memorizó en train, inflando
    F1 y PR-AUC. Agrupándolas, ninguna convocatoria puede estar en los dos
    lados del corte.

    La normalización quita acentos, mayúsculas, puntuación y **dígitos** —
    que es justo lo que distingue "Lote 3" de "Lote 7" o el año de la
    prórroga— y colapsa espacios. Es la misma que ``clave_convocatoria_sql``
    (``db.repositories.ml_dataset``), con la que se aparta la reserva del examen.
    """
    import hashlib

    base = f"{titulo} {descripcion}".strip()
    stripped = sin_tildes(base.lower())
    solo_letras = "".join(ch if "a" <= ch <= "z" else " " for ch in stripped)
    norm = " ".join(solo_letras.split())[:120]
    if not norm:
        # Sin texto no hay forma de agrupar: cada fila es su propio grupo.
        return f"vacio-{hashlib.sha256(base.encode('utf-8')).hexdigest()[:16]}"
    return norm


def _fecha_clave(valor: object) -> str | None:
    """Normaliza ``fecha_publicacion`` a ``YYYY-MM-DD`` (o ``None`` si no sirve).

    Las columnas de fecha son TEXT y admiten basura; comparar strings de
    longitud distinta ordenaría mal, así que se recorta a la fecha ISO.
    """
    if valor is None:
        return None
    texto = str(valor).strip()
    if len(texto) < 10:
        return None
    fecha = texto[:10]
    if fecha[4] != "-" or fecha[7] != "-":
        return None
    return fecha


def build_dataset_rows(df: pd.DataFrame) -> list[DatasetRow]:
    """Construye las filas del dataset **preservando el orden del DataFrame**.

    Fuentes de etiqueta (prioridad descendente):
      1. ``es_relevante`` cuando está presente para esa fila — es la etiqueta
         ya resuelta por el caller (``train_from_db``, vía
         ``etiquetar_dataset_sap``, mezcla ahí keywords y feedback humano,
         con el humano ganando).
      2. ``raw_keywords`` no vacío → positivo, solo para las filas sin
         ``es_relevante``.

    .. note:: Por qué ya no se hace ``es_relevante | raw_keywords``

        La versión anterior recomputaba la prioridad con un ``OR``, lo que
        revertía a positivo cualquier fila que hubiera hecho match de
        keywords — incluidas las que un humano acababa de marcar como **no
        relevantes**. El feedback negativo es el único capaz de corregir los
        falsos positivos del filtro de keywords, así que descartarlo fijaba el
        techo del modelo en "reproducir el filtro" en toda la zona
        ``keyword=True``. Ahora, donde hay etiqueta explícita, esa etiqueta
        manda; el ``OR`` solo se aplica a las filas que no la tienen.

    Negativos: todo lo que no sale positivo, submuestreado a un máximo de 2x
    positivos (semilla fija). El submuestreo elige *qué* negativos entran pero
    **no reordena**: las filas se emiten en el orden original del DataFrame.
    """
    import numpy as np
    import pandas as pd

    from config import settings

    validate_training_data(df)

    # ── Máscara de positivos ───────────────────────────────────────────────
    mask_kw = (
        df["raw_keywords"].notna() & (df["raw_keywords"] != "")
        if "raw_keywords" in df.columns
        else None
    )

    if "es_relevante" in df.columns:
        relevante = df["es_relevante"]
        explicita = relevante.notna()
        # ``to_numeric`` antes de ``fillna``: sobre una columna object,
        # ``fillna(0).astype(float)`` avisa de downcasting implícito.
        pos_relevante = pd.to_numeric(relevante, errors="coerce").fillna(0).astype(bool)
        if mask_kw is not None:
            # Donde hay etiqueta explícita manda ella (incluido un 0 que
            # contradice a las keywords); donde no, se cae a las keywords.
            mask_pos = pos_relevante.where(explicita, mask_kw).astype(bool)
        else:
            mask_pos = pos_relevante
    elif mask_kw is not None:
        mask_pos = mask_kw
    else:
        return []

    # ``mask_pos`` conserva el índice del df; se recorre por posición.
    pos_flags = [bool(v) for v in mask_pos.to_numpy()]

    neg_positions = [i for i, es_pos in enumerate(pos_flags) if not es_pos]
    n_pos = len(pos_flags) - len(neg_positions)

    # Balancear: máx. 2x positivos en negativos. Se eligen posiciones, no se
    # reordena nada: el orden del DataFrame se preserva al emitir.
    max_neg = min(len(neg_positions), n_pos * 2)
    if max_neg < len(neg_positions):
        rng = np.random.default_rng(42)
        elegidos = rng.choice(len(neg_positions), max_neg, replace=False)
        neg_seleccionados = {neg_positions[i] for i in elegidos}
    else:
        neg_seleccionados = set(neg_positions)

    selected_positions = [
        i for i, es_pos in enumerate(pos_flags) if es_pos or i in neg_seleccionados
    ]
    if not selected_positions:
        return []

    columnas = ["titulo", "descripcion", "cpv", "importe", "fecha_publicacion"]
    if settings.ML_USE_ORGANO_FEATURE:
        columnas.append("organo_contratacion")
    records = df.iloc[selected_positions][[c for c in columnas if c in df.columns]].to_dict(
        "records"
    )

    filas: list[DatasetRow] = []
    for i, row in zip(selected_positions, records, strict=True):
        es_pos = pos_flags[i]
        titulo = str(row.get("titulo") or "")
        desc = str(row.get("descripcion") or "")
        cpv = str(row.get("cpv") or "")
        importe = row.get("importe")
        cpv_ti = cpv.strip().startswith(("48", "72"))
        filas.append(
            DatasetRow(
                text=_augment_text(
                    f"{titulo} {desc}".strip(),
                    cpv=cpv,
                    importe=float(importe) if importe else None,
                    organo=str(row.get("organo_contratacion") or ""),
                ),
                label=int(es_pos),
                # PU learning: un negativo con CPV TI y sin keywords podría ser una
                # licitación SAP no detectada por el filtro → "unlabeled", no
                # negativo de confianza plena.
                weight=settings.ML_PU_UNLABELED_WEIGHT if cpv_ti and not es_pos else 1.0,
                fecha=_fecha_clave(row.get("fecha_publicacion")),
                grupo=_clave_grupo(titulo, desc),
                cpv_ti=cpv_ti,
            )
        )
    return filas


@dataclass(frozen=True)
class DatasetSplit:
    """Partición train/test del dataset, con la estrategia que la produjo."""

    train: list[int]
    test: list[int]
    strategy: str  # "temporal" | "grouped_random"
    fecha_corte: str | None
    descartadas_por_grupo: int


class TemporalSplitImposible(RuntimeError):
    """Hay fechas pero no admiten un corte temporal con ambas clases a los dos lados.

    No se degrada a un split aleatorio: un split aleatorio sobre datos
    temporales no es un *fallback*, es **otra métrica** —mide interpolación,
    no predicción de licitaciones futuras— y publicarla bajo los mismos
    nombres (``f1``, ``pr_auc``) es lo que hacía que las cifras del registry
    no significaran lo que decían.
    """


_TEST_SHARE = 0.20
_MIN_TEST_ROWS = 10
# Un "grupo" que se lleva más de esta fracción del dataset no es un expediente:
# es la normalización de :func:`_clave_grupo` colapsando de más (p. ej. cientos
# de anuncios cuyo título solo difiere en un número de expediente). Tratarlo
# como una unidad indivisible dejaría el corte temporal sin salida, así que sus
# filas vuelven a agruparse individualmente y se avisa.
_MAX_GROUP_SHARE = 0.25


def _grupos_efectivos(filas: list[DatasetRow]) -> list[str]:
    """Claves de grupo, deshaciendo los colapsos patológicos de la normalización.

    :func:`_clave_grupo` quita los dígitos, que es lo que hace que "Lote 3" y
    "Lote 7" del mismo expediente compartan clave. El efecto secundario es que
    un corpus donde muchos títulos solo se diferencian en un número puede
    acabar con un único grupo gigante — y un grupo indivisible que se lleva
    medio dataset no deja hacer ningún corte. Por encima de
    ``_MAX_GROUP_SHARE`` se asume que la clave no identifica un expediente y
    esas filas se desagrupan.
    """
    from collections import Counter

    claves = [f.grupo for f in filas]
    tope = max(1, int(len(filas) * _MAX_GROUP_SHARE))
    sobredimensionados = {g for g, c in Counter(claves).items() if c > tope}
    if not sobredimensionados:
        return claves
    log.warning(
        "split_dataset.grupos_sobredimensionados",
        n_grupos=len(sobredimensionados),
        tope=tope,
        n_filas=len(filas),
        hint=(
            "La clave de grupo colapsa demasiadas licitaciones distintas; "
            "esas filas se tratan como grupos individuales para el split."
        ),
    )
    return [f"{g}#{i}" if g in sobredimensionados else g for i, g in enumerate(claves)]


def split_dataset_rows(filas: list[DatasetRow], *, seed: int = 42) -> DatasetSplit:
    """Parte las filas en train/test sin fuga temporal ni de grupo.

    **Temporal** (cuando hay fechas): se busca la fecha de corte que deja
    ~20% de filas después. ``train`` son las filas con fecha ≤ corte y
    ``test`` las posteriores **cuyo grupo no aparece antes del corte**. Las
    filas posteriores al corte que pertenecen a un grupo ya visto en train se
    **descartan**: dejarlas en test filtraría el expediente y dejarlas en
    train filtraría el futuro.

    **Agrupado aleatorio** (cuando no hay ninguna fecha): ``GroupShuffleSplit``
    sobre la clave de grupo. No hay información temporal que respetar, pero sí
    hay que impedir que lotes y republicaciones del mismo expediente caigan a
    los dos lados.

    Raises:
        TemporalSplitImposible: si hay fechas pero ningún corte deja las dos
            clases a ambos lados con suficientes filas en test.
    """
    n = len(filas)
    if n == 0:
        return DatasetSplit([], [], "grouped_random", None, 0)

    grupos = _grupos_efectivos(filas)
    datadas = [(i, f.fecha) for i, f in enumerate(filas) if f.fecha is not None]

    # ── Sin ninguna fecha: split agrupado aleatorio ───────────────────────
    if not datadas:
        from sklearn.model_selection import GroupShuffleSplit

        etiquetas = [f.label for f in filas]
        splitter = GroupShuffleSplit(n_splits=1, test_size=_TEST_SHARE, random_state=seed)
        train_idx, test_idx = next(splitter.split(range(n), etiquetas, groups=grupos))
        log.info(
            "split_dataset.grouped_random",
            n_train=len(train_idx),
            n_test=len(test_idx),
            n_grupos=len(set(grupos)),
        )
        return DatasetSplit(
            [int(i) for i in train_idx], [int(i) for i in test_idx], "grouped_random", None, 0
        )

    # ── Con fechas: corte temporal por fecha, no por posición ─────────────
    # Las filas sin fecha no pueden situarse a un lado del corte: se descartan
    # del split temporal en vez de asumir que son antiguas.
    n_datadas = len(datadas)

    # Fecha mínima de cada grupo, para la regla de grupo.
    primera_fecha_grupo: dict[str, str] = {}
    for i, fecha in datadas:
        primera_fecha_grupo[grupos[i]] = min(fecha, primera_fecha_grupo.get(grupos[i], fecha))

    # Se prueban los cortes por cercanía al 20% objetivo hasta dar con uno
    # válido: el más cercano puede dejar una sola clase en test.
    por_cercania = sorted(
        sorted({fecha for _, fecha in datadas}),
        key=lambda c: abs(sum(fecha > c for _, fecha in datadas) / n_datadas - _TEST_SHARE),
    )
    for corte in por_cercania:
        train = [i for i, fecha in datadas if fecha <= corte]
        test = [i for i, _ in datadas if primera_fecha_grupo[grupos[i]] > corte]
        descartadas = n_datadas - len(train) - len(test)
        if len(test) < _MIN_TEST_ROWS or any(
            len({filas[i].label for i in lado}) < 2 for lado in (train, test)
        ):
            continue
        log.info(
            "split_dataset.temporal",
            fecha_corte=corte,
            n_train=len(train),
            n_test=len(test),
            descartadas_por_grupo=descartadas,
            n_sin_fecha=n - n_datadas,
        )
        return DatasetSplit(train, test, "temporal", corte, descartadas)

    raise TemporalSplitImposible(
        f"Ningún corte temporal deja las dos clases a ambos lados con >= {_MIN_TEST_ROWS} "
        f"filas en test (n={n}, con fecha={n_datadas}, "
        f"positivos={sum(1 for f in filas if f.label == 1)})."
    )


def _expected_calibration_error(y_true: Any, y_proba: Any, n_bins: int = 10) -> float:
    """Expected Calibration Error con bins equi-anchos.

    Mide la diferencia ponderada entre confianza media y accuracy real
    en cada bin. ECE=0 → calibración perfecta; ECE alto → mal calibrado.
    """
    import numpy as np

    y_true_arr = np.asarray(y_true)
    y_proba_arr = np.asarray(y_proba)
    if len(y_true_arr) == 0:
        return 0.0
    bins = np.linspace(0.0, 1.0, n_bins + 1)
    bin_idx = np.digitize(y_proba_arr, bins[1:-1])
    ece = 0.0
    n = len(y_true_arr)
    for b in range(n_bins):
        mask = bin_idx == b
        if not mask.any():
            continue
        conf = float(y_proba_arr[mask].mean())
        acc = float(y_true_arr[mask].mean())
        ece += (mask.sum() / n) * abs(conf - acc)
    return float(ece)


# ---------------------------------------------------------------------------
# Multi-label support (technology classifier)
# ---------------------------------------------------------------------------

# Stopwords de dominio: boilerplate frecuente en pliegos de licitaciones del SP
# que aporta cero señal técnica y diluye el TF-IDF. Se combinan con stopwords
# castellanas estándar (cargadas dinámicamente vía sklearn en _make_tech_pipeline).
SPANISH_PROCUREMENT_STOPWORDS: list[str] = [
    "sociedad",
    "anonima",
    "anónima",
    "limitada",
    "sl",
    "sa",
    "sau",
    "presupuesto",
    "base",
    "licitacion",
    "licitación",
    "valor",
    "estimado",
    "iva",
    "euros",
    "eur",
    "pliego",
    "pliegos",
    "clausulas",
    "cláusulas",
    "lote",
    "lotes",
    "expediente",
    "expedientes",
    "adjudicatario",
    "adjudicación",
    "adjudicacion",
    "contrato",
    "contratacion",
    "contratación",
    "objeto",
    "prescripciones",
    "tecnicas",
    "técnicas",
    "administrativas",
    "particulares",
    "organo",
    "órgano",
    "contratante",
    "procedimiento",
    "abierto",
    "restringido",
    "negociado",
    "anuncio",
    "publicacion",
    "publicación",
    "documento",
    "documentacion",
    "documentación",
    "memoria",
    "informe",
    "expediente",
    "ley",
    "real",
    "decreto",
    "articulo",
    "artículo",
    "boletin",
    "boletín",
    "oficial",
    "estado",
    "doue",
]


def _make_tech_pipeline(*, fragile: bool = False, fragile_c: float = 0.3) -> Any:
    """Pipeline para una sola tecnología (binario, OneVsRest-friendly).

    Args:
        fragile: Si True usa regularización más fuerte (C bajo) para tier
            con pocos positivos (20-49 ejemplos).
        fragile_c: Valor de C para tier frágil.

    Returns:
        sklearn Pipeline calibrado (TF-IDF word + MaxAbsScaler + CalibratedLR).
    """
    from sklearn.calibration import CalibratedClassifierCV
    from sklearn.feature_extraction.text import TfidfVectorizer
    from sklearn.linear_model import LogisticRegression
    from sklearn.pipeline import Pipeline
    from sklearn.preprocessing import MaxAbsScaler

    # Para reconocimiento de proveedores (SAP, Oracle, Salesforce…) los word
    # n-grams son suficientes: son nombres propios que aparecen como tokens
    # completos. El char_wb se omite porque en textos largos de licitaciones
    # genera vocabularios enormes y ralentiza drásticamente el entrenamiento.
    vectorizer = TfidfVectorizer(
        analyzer="word",
        ngram_range=(1, 2),
        max_features=15_000,
        sublinear_tf=True,
        min_df=2,
        strip_accents="unicode",
        stop_words=SPANISH_PROCUREMENT_STOPWORDS,
    )
    base_lr = LogisticRegression(
        C=fragile_c if fragile else 1.0,
        max_iter=300,
        class_weight="balanced",
        solver="lbfgs",
        random_state=42,
    )
    return Pipeline(
        [
            ("features", vectorizer),
            ("scaler", MaxAbsScaler()),
            ("clf", CalibratedClassifierCV(base_lr, cv=3, method="sigmoid")),
        ]
    )


def _parse_tecnologia_csv(value: Any) -> list[str]:
    """Normaliza el valor CSV de la columna ``tecnologia`` a una lista de labels.

    Tolera None, NaN, strings vacíos, espacios y mayúsculas inconsistentes:
    lo que no es una etiqueta conocida se descarta.
    """
    partes = (p.strip().upper() for p in str(value).split(","))
    return list(dict.fromkeys(p for p in partes if p in _VALID_LABELS))


#: Longitud máxima del texto base para el clasificador multi-tecnología.
#: Compartida por entrenamiento (``_build_multilabel_dataset``) y predicción
#: (``TechnologyClassifier.predict_one`` / ``predict_batch``) vía
#: :func:`preparar_texto_tecnologia` para evitar skew train/serve.
_TECH_TEXT_MAX_CHARS = 1000


def preparar_texto_tecnologia(text: str) -> str:
    """Recorta y limpia el texto base del clasificador multi-tecnología.

    Garantiza paridad exacta entre entrenamiento y serving antes de añadir los
    tokens estructurales con :func:`_augment_text`.
    """
    return text.strip()[:_TECH_TEXT_MAX_CHARS]


def _build_multilabel_dataset(
    df: pd.DataFrame,
    labels: list[str],
    *,
    label_column: str = "tecnologia",
) -> tuple[list[str], Any, list[int]]:
    """Construye (textos_aumentados, Y_binaria, positivos_por_label).

    Args:
        df: DataFrame con columnas titulo, descripcion y la columna de
            etiquetas indicada por ``label_column`` (CSV de tecnologías).
            Opcionalmente: cpv, importe.
        labels: Lista canónica de tecnologías (orden columnar de Y).
        label_column: Columna de la que salen las etiquetas. Por defecto
            ``"tecnologia"``, que es el resultado de ``matches_technology()``
            —el mismo regex que ve el texto de entrada, así que entrenar
            contra ella es circular. Los call sites que disponen de una
            etiqueta independiente (humana o LLM) deben pasar aquí su
            columna resuelta; ver ``services.ml.tech_classifier``.

    Returns:
        ``texts``: lista de strings (título + descripción + tokens estructurales).
        ``Y``: matriz numpy shape ``(n, len(labels))`` con 0/1.
        ``positives``: nº de positivos por label (mismo orden que ``labels``).
    """
    import numpy as np

    validate_training_data(df)

    label_to_idx = {lbl: i for i, lbl in enumerate(labels)}
    Y = np.zeros((len(df), len(labels)), dtype=np.int8)
    texts: list[str] = []

    columnas = ("titulo", "descripcion", "cpv", "importe", label_column)
    rows = df[[c for c in columnas if c in df.columns]].to_dict("records")
    for i, row in enumerate(rows):
        base = preparar_texto_tecnologia(
            f"{row.get('titulo') or ''} {row.get('descripcion') or ''}"
        )
        importe_val = row.get("importe")
        try:
            importe_f = float(importe_val) if importe_val else None
        except (TypeError, ValueError):
            importe_f = None
        texts.append(_augment_text(base, cpv=str(row.get("cpv") or ""), importe=importe_f))

        for tag in _parse_tecnologia_csv(row.get(label_column)):
            idx = label_to_idx.get(tag)
            if idx is not None:
                Y[i, idx] = 1

    positives = [int(Y[:, j].sum()) for j in range(len(labels))]
    return texts, Y, positives


def _keyword_fallback_score(text: str, keywords: list[str]) -> float:
    """Fracción de keywords del label presentes en el texto (palabra entera).

    Usado para tecnologías en tier "rules" (sin modelo entrenado por falta
    de positivos). Devuelve un valor en ``[0, 1]`` apto para usarse como
    proxy de probabilidad — no calibrado, pero monótono en señal.

    Si todo lo que casa son keywords ambiguas (``config.keywords.KEYWORDS_AMBIGUAS``:
    «cpd», «backup», «mantenimiento correctivo»…) el score es 0 salvo que el
    texto aumentado traiga el token ``CPV_TI`` de :func:`_augment_text`: es la
    misma corroboración por CPV que pide la puerta de ingesta, y sin ella el
    tier etiquetaba ``CLOUD_INFRA`` la limpieza de la sala del CPD.
    """
    if not keywords:
        return 0.0
    # El mismo patrón que la ingesta: con un ``in``, «erp» casa en «interpretación».
    presentes = [kw for kw in keywords if patron_de_keyword(kw).search(text)]
    if presentes and all(es_ambigua(kw) for kw in presentes) and _MARCA_CPV_TI not in text.split():
        return 0.0
    return len(presentes) / len(keywords)
