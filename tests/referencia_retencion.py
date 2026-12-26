"""Las features de retención recorriendo el histórico entero, sin índices.

Es el oráculo de paridad de los dos índices de ``services.ml.retencion_labels``:
el de entrenamiento (``tests/test_ml_retencion_indices.py``) y el de serving
(``tests/test_ml_retencion_serving.py``).
"""

from __future__ import annotations

from collections import defaultdict
from datetime import datetime
from typing import Any

import services.ml.retencion_labels as rl
from services.dedupe import normalize_organo
from shared.cpv import cpv4 as _cpv4


def features_de_referencia(
    adjudicaciones: list[dict[str, Any]],
    eventos: dict[str, dict[str, int]],
    *,
    adj: dict[str, Any],
    ancla: str,
    ancla_dt: datetime,
    organo_n: str,
    cpv4: str,
    empresa_id: int,
    excluir_licitaciones: frozenset[str] = frozenset(),
) -> dict[str, float | None]:
    """La implementación anterior a los índices, tal cual."""
    previos = [
        c
        for c in adjudicaciones
        if c.get("empresa_id") == empresa_id
        and normalize_organo(c.get("organo")) == organo_n
        and str(c["fecha_adjudicacion"]) < ancla
        and str(c["licitacion_id"]) not in excluir_licitaciones
    ]
    segmento_previo = [
        c
        for c in adjudicaciones
        if _cpv4(c.get("cpv")) == cpv4
        and str(c["fecha_adjudicacion"]) < ancla
        and str(c["licitacion_id"]) not in excluir_licitaciones
        and (c.get("importe_adjudicado") or 0) > 0
    ]
    total_seg = sum(float(c["importe_adjudicado"]) for c in segmento_previo)
    importe_empresa = sum(
        float(c["importe_adjudicado"]) for c in segmento_previo if c.get("empresa_id") == empresa_id
    )
    por_empresa: dict[Any, float] = defaultdict(float)
    for c in segmento_previo:
        por_empresa[c.get("empresa_id") or c.get("nombre")] += float(c["importe_adjudicado"])
    hhi = sum((v * 100.0 / total_seg) ** 2 for v in por_empresa.values()) if total_seg > 0 else None

    antiguedad = (
        (ancla_dt - rl._fecha_dt(str(previos[0]["fecha_adjudicacion"]))).days / 30.0
        if previos
        else None
    )
    return {
        "antiguedad_relacion_meses": antiguedad,
        "contratos_previos_organo": float(len(previos)),
        "cuota_segmento": importe_empresa / total_seg if total_seg > 0 else None,
        "hhi_segmento": hhi,
        "contratos_ajenos_segmento": float(
            sum(
                1
                for c in adjudicaciones
                if _cpv4(c.get("cpv")) == cpv4
                and normalize_organo(c.get("organo")) == organo_n
                and c.get("empresa_id") != empresa_id
                and str(c["fecha_adjudicacion"]) < ancla
                and str(c["licitacion_id"]) not in excluir_licitaciones
            )
        ),
        **rl._features_del_contrato(adj, eventos),
    }
