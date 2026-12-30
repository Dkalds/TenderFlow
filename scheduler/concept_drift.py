"""Deriva de los datos: PSI de una columna numérica entre dos ventanas."""

from __future__ import annotations

from observability import get_logger

log = get_logger(__name__)


def compute_psi() -> float:
    """Population Stability Index (PSI) del importe de las licitaciones.

    Compara los 90 días anteriores a la última semana contra esa semana. Un PSI
    < 0.10 es estable; 0.10-0.25 requiere seguimiento; > 0.25 indica drift
    significativo. Devuelve 0.0 si no hay datos suficientes.
    """
    import numpy as np

    try:
        from services.licitaciones import load_drift_window

        ref_rows = load_drift_window(90, offset_days=7)
        cur_rows = load_drift_window(7)
    except Exception as exc:
        log.warning("compute_psi_load_failed", error=str(exc))
        return 0.0

    ref_vals, cur_vals = (
        np.array([r["importe"] for r in filas if r.get("importe") is not None], dtype=float)
        for filas in (ref_rows, cur_rows)
    )
    if len(ref_vals) < 10 or len(cur_vals) < 5:
        return 0.0

    # Calcular bins sobre la distribución de referencia
    # (diez, sin los duplicados que dejan los percentiles)
    bin_edges = np.unique(np.percentile(ref_vals, np.linspace(0, 100, 11)))
    if len(bin_edges) < 2:
        return 0.0

    ref_counts, _ = np.histogram(ref_vals, bins=bin_edges)
    cur_counts, _ = np.histogram(cur_vals, bins=bin_edges)

    ref_pct = ref_counts / ref_counts.sum()
    cur_pct = cur_counts / cur_counts.sum()

    eps = 1e-6  # evita log(0)
    ref_pct = np.where(ref_pct == 0, eps, ref_pct)
    cur_pct = np.where(cur_pct == 0, eps, cur_pct)

    psi = float(np.sum((cur_pct - ref_pct) * np.log(cur_pct / ref_pct)))
    log.debug(
        "compute_psi_result",
        psi=round(psi, 4),
        ref_n=len(ref_vals),
        cur_n=len(cur_vals),
    )
    return max(0.0, psi)
