"""Job de pre-cálculo de KPIs — se ejecuta tras cada scraping.

Calcula métricas clave sobre las licitaciones y las persiste en la tabla
``kpi_snapshots``. Los consumidores pueden leer estos snapshots en vez de
recalcular sobre el DataFrame completo en cada ejecución.

Uso:
    python -m scheduler.kpi_precompute                    # Ejecuta el cálculo
    python -m scheduler.kpi_precompute --latest           # Muestra el último snapshot

Dónde está el SQL
-----------------
En :mod:`db.kpi_precompute` (ADR-022): el reemplazo del snapshot y su lectura.
Este módulo se queda con la orquestación —cronometrar y loguear— y no abre
conexiones. Los logs salen de aquí y no de ``db/`` para que sigan firmados por
el logger ``scheduler.kpi_precompute``.

El job llega al SQL como ``kpi_db.<nombre>``, un atributo de
:mod:`db.kpi_precompute` que se resuelve en cada llamada. Para sustituir una
consulta en un test se parchea ahí o ``db.database.connect``: en este módulo no
queda ningún alias del SQL por el que pase el job.
"""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from db import kpi_precompute as kpi_db
from db.cache_signal import signal_cache_invalidation
from observability.logging import get_logger

log = get_logger(__name__)


def _filas_de_servicios() -> list[kpi_db.FilaSnapshot]:
    """Las piezas de ``services/precalculo.py`` que las pantallas leen ya hechas.

    Con import diferido por lo mismo que en ``db.kpi_precompute``: importar este
    módulo no puede arrastrar todo lo que esas piezas usan.
    """
    from services.analytics.competitors import COMPETIDORES
    from services.analytics.forecast_svc import PREVISION
    from services.analytics.geography import GEOGRAFIA
    from services.analytics.mercado import MERCADO
    from services.analytics.organos import ORGANOS
    from services.analytics.organos_lista import ORGANOS_LISTA
    from services.analytics.quality import PRECALCULOS_CALIDAD
    from services.analytics.scoring import SENAL_TECNICA
    from services.analytics.tecnologias import TECNOLOGIAS
    from services.analytics.trends import TENDENCIAS
    from services.analytics.trends_cpv import TENDENCIAS_CPV
    from services.competitive.bajas import BAJAS, REFERENCIA_CPV4
    from services.competitive.competencia_esperada import SEGMENTOS
    from services.competitive.mercado import HHI, IMPORTE_POR_EMPRESA, SCOPE_GLOBAL
    from services.competitive.renovaciones import CARTERA, RENOVACIONES
    from services.licitaciones import TOTAL_LISTADO
    from services.licitaciones_fuera_de_plazo import FUERA_DE_PLAZO
    from services.licitaciones_lista import DE_OTRAS_TABLAS
    from services.ml.calibration import CALIBRACION_BAJA
    from services.ml.pricing_scenarios import HISTORICO
    from services.precalculo import filas_precalculadas
    from services.relicitacion import RELICITACION
    from services.source_health import LATENCIA
    from services.vencimientos_de_reglas import VENTANA
    from services.verdad_dominio import VERDAD

    return filas_precalculadas(
        (
            VERDAD,
            *PRECALCULOS_CALIDAD,
            LATENCIA,
            CALIBRACION_BAJA,
            SEGMENTOS,
            COMPETIDORES,
            HHI,
            SCOPE_GLOBAL,
            IMPORTE_POR_EMPRESA,
            BAJAS,
            REFERENCIA_CPV4,
            HISTORICO,
            GEOGRAFIA,
            MERCADO,
            ORGANOS,
            ORGANOS_LISTA,
            TECNOLOGIAS,
            TENDENCIAS,
            TENDENCIAS_CPV,
            PREVISION,
            RENOVACIONES,
            CARTERA,
            RELICITACION,
            VENTANA,
            TOTAL_LISTADO,
            DE_OTRAS_TABLAS,
            SENAL_TECNICA,
            FUERA_DE_PLAZO,
        )
    )


def run_kpi_precompute() -> dict[str, Any]:
    """Ejecuta el pre-cálculo completo de KPIs y los persiste en la BD.

    Returns:
        Resumen con n_metricas calculadas y tiempo de ejecución.
    """
    import time

    from db.database import init_db
    from services.competitive.competencia_esperada import recalcular_ofertas_esperadas

    t0 = time.monotonic()
    init_db()

    empezada = datetime.now(UTC).isoformat()
    try:
        inicio = time.monotonic()
        # Antes que las piezas, que la enseñan en la lista. Su fallo pone el paso en rojo, con
        # las métricas guardadas: sin ella las reglas por competencia callarían.
        esperadas = recalcular_ofertas_esperadas()
        log.info(
            "ofertas_esperadas.done",
            n=esperadas,
            elapsed_ms=int((time.monotonic() - inicio) * 1000),
        )
    finally:
        filas = _filas_de_servicios()
        inicio = time.monotonic()
        n = kpi_db.compute_and_persist_snapshots(filas, computed_at=empezada)
        # Las piezas de servicios se miden una a una en `filas_precalculadas`.
        log.info("kpi_snapshots.done", elapsed_ms=int((time.monotonic() - inicio) * 1000))
        # Los conectores ya avisaron al cerrar, pero entonces lo precalculado aún era
        # lo de la pasada anterior: sin este aviso la API lo serviría hasta el TTL.
        signal_cache_invalidation()

    elapsed_ms = int((time.monotonic() - t0) * 1000)
    log.info("kpi_precompute.done", n_metricas=n, elapsed_ms=elapsed_ms)
    return {"n_metricas": n, "elapsed_ms": elapsed_ms}


# ── CLI ───────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    import sys

    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    if cmd == "run":
        log.info("kpi_precompute.starting")
        result = run_kpi_precompute()
        log.info(
            "kpi_precompute.done",
            n_metricas=result["n_metricas"],
            elapsed_ms=result["elapsed_ms"],
        )
    elif cmd == "--latest":
        from db.database import init_db

        init_db()
        data = kpi_db.get_all_latest()
        if not data:
            log.warning("kpi_precompute.no_snapshots")
        else:
            log.info("kpi_precompute.latest_snapshot", computed_at=data.get("_computed_at"))
            for k, v in data.items():
                if k != "_computed_at":
                    log.info("kpi_precompute.metric", key=k, value=v)
    else:
        log.error(
            "kpi_precompute.unknown_command",
            cmd=cmd,
            usage="python -m scheduler.kpi_precompute [run|--latest]",
        )
        sys.exit(1)
