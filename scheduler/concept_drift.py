"""Deriva de los datos: PSI de una columna numérica entre dos ventanas."""

from __future__ import annotations

from observability import get_logger

log = get_logger(__name__)


def compute_psi(
    *,
    feature: str = "importe",
    ref_days: int = 90,
    cur_days: int = 7,
    n_bins: int = 10,
    eps: float = 1e-6,
) -> float:
    """Calcula el Population Stability Index (PSI) para una feature numérica.

    Compara la distribución de ``feature`` en la ventana de referencia
    (``ref_days`` días antes de la ventana actual) contra la ventana actual
    (``cur_days`` días).  Un PSI < 0.10 es estable; 0.10-0.25 requiere
    seguimiento; > 0.25 indica drift significativo.

    Args:
        feature:  Columna numérica de la tabla ``licitaciones``.
        ref_days: Tamaño de la ventana de referencia (días).
        cur_days: Tamaño de la ventana actual (días).
        n_bins:   Número de bins para discretizar.
        eps:      Pequeño valor para evitar log(0).

    Returns:
        PSI como float. Devuelve 0.0 si no hay datos suficientes.
    """

    try:
        import numpy as np
    except ImportError:
        log.warning("compute_psi_numpy_unavailable")
        return 0.0

    try:
        from services.licitaciones import load_drift_window

        ref_rows = load_drift_window(ref_days, offset_days=cur_days)
        cur_rows = load_drift_window(cur_days)
    except Exception as exc:
        log.warning("compute_psi_load_failed", error=str(exc))
        return 0.0

    if not ref_rows or not cur_rows:
        return 0.0

    ref_vals = np.array(
        [r.get(feature) for r in ref_rows if r.get(feature) is not None], dtype=float
    )
    cur_vals = np.array(
        [r.get(feature) for r in cur_rows if r.get(feature) is not None], dtype=float
    )

    if len(ref_vals) < 10 or len(cur_vals) < 5:
        return 0.0

    # Calcular bins sobre la distribución de referencia
    bin_edges = np.percentile(ref_vals, np.linspace(0, 100, n_bins + 1))
    # Evitar bins duplicados en percentiles
    bin_edges = np.unique(bin_edges)
    if len(bin_edges) < 2:
        return 0.0

    ref_counts, _ = np.histogram(ref_vals, bins=bin_edges)
    cur_counts, _ = np.histogram(cur_vals, bins=bin_edges)

    ref_pct = ref_counts / ref_counts.sum()
    cur_pct = cur_counts / cur_counts.sum()

    # Aplicar eps para evitar log(0)
    ref_pct = np.where(ref_pct == 0, eps, ref_pct)
    cur_pct = np.where(cur_pct == 0, eps, cur_pct)

    psi = float(np.sum((cur_pct - ref_pct) * np.log(cur_pct / ref_pct)))
    log.debug(
        "compute_psi_result",
        feature=feature,
        psi=round(psi, 4),
        ref_n=len(ref_vals),
        cur_n=len(cur_vals),
    )
    return max(0.0, psi)
