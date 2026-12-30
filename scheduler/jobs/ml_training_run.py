"""Lo que comparten los entrenamientos que publican, y el recálculo de ``ml_proba``.

:func:`verificar_publicacion` es la garantía de cualquier activación: ninguna versión
se activa sin que la Release publique el artefacto con el sha256 registrado. Sin
ella, el 2026-09-29 quedó activa una versión que nadie había subido y ``ml_scoring``
cayó cuatro días.

``python -m scheduler.jobs.ml_training_run rescore`` es la operación
``rescore-ml-proba`` de ``operaciones-datos.yml``: recalcula ``ml_proba`` con el
modelo que se sirve, sin entrenar nada. El job de cada noche
(``scheduler.jobs.nivel1``) ya lo hace cuando cambia la versión activa.

El clasificador SAP binario se entrenaba aquí hasta 2026-12-30 (ADR-045).
"""

from __future__ import annotations

import os
import time
from collections.abc import Callable
from typing import TYPE_CHECKING, Any

from observability.logging import get_logger

if TYPE_CHECKING:
    from db.model_registry import VersionModelo
    from services.ml.model_artifacts import ArtefactoPublicado

log = get_logger(__name__)

# Cuántas veces se lee la Release antes de dar por no publicado el artefacto,
# y cuánto se espera entre lecturas. La subida acaba de terminar: lo normal es
# que la primera lectura ya lo traiga, y los reintentos solo cubren un fallo
# pasajero de la API.
_INTENTOS_VERIFICACION = 3
_ESPERA_VERIFICACION_SEGUNDOS = 10.0


def verificar_publicacion(
    fila: VersionModelo, sleep: Callable[[float], None] = time.sleep
) -> ArtefactoPublicado:
    """Coteja ``fila`` con la Release, reintentando si todavía no cuadra.

    La usa ``scheduler.jobs.ml_predicciones.activar_predictivo``: ningún modelo se
    activa sin un artefacto publicado que lo respalde.
    """
    from services.ml.model_artifacts import check_published_artifact, fetch_model_releases

    intento = 1
    while True:
        estado = check_published_artifact(fila, fetch_model_releases())
        if estado.estado == "ok" or intento >= _INTENTOS_VERIFICACION:
            return estado
        log.warning(
            "ml_training_artefacto_no_verificado",
            version=fila.get("version"),
            intento=intento,
            estado=estado.estado,
            asset=estado.asset,
            registrado=estado.registrado,
            publicado=estado.publicado,
            release=estado.release,
        )
        sleep(_ESPERA_VERIFICACION_SEGUNDOS)
        intento += 1


def rescore() -> dict[str, Any]:
    """Recalcula ``ml_proba`` de toda la población con el modelo que se sirve.

    Para cuando la columna no sale de un solo modelo: una versión que se
    activó y se retiró, un rollback con ``activate_version``, un ``precompute``
    forzado que se cortó a medias. No entrena ni cambia qué versión está
    activa.

    Raises:
        RuntimeError: Si no hay modelo servible. Un rescore que no puntúa nada
            y sale en verde es peor que uno que falla.
    """
    from services.ml.classifier_training import precompute_ml_proba

    resultado = precompute_ml_proba(force=True)
    if resultado.get("skipped_no_model"):
        motivo = resultado.get("averia") or "ninguna versión activa"
        raise RuntimeError(f"No hay modelo servible ({motivo}): no se recalculó ningún ml_proba")
    return dict(resultado)


def _resumir(lineas: list[str]) -> None:
    """Añade ``lineas`` al resumen del run. No-op fuera de GitHub Actions."""
    destino = os.environ.get("GITHUB_STEP_SUMMARY")
    if not destino:
        return
    with open(destino, "a", encoding="utf-8") as fh:
        fh.write("\n".join(lineas) + "\n")


def _rescore_cli() -> int:
    try:
        resultado = rescore()
    except RuntimeError as exc:
        log.error("ml_rescore_fallido", error=str(exc))
        _resumir(["## Rescore fallido", "", str(exc)])
        return 1
    _resumir(
        [
            "## `ml_proba` recalculado",
            "",
            f"- Filas reescritas: `{resultado.get('updated', 0)}`",
            f"- Scores borrados fuera de la población: "
            f"`{resultado.get('limpiadas_fuera_de_poblacion', 0)}`",
        ]
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(prog="python -m scheduler.jobs.ml_training_run")
    sub = parser.add_subparsers(dest="comando", required=True)
    sub.add_parser("rescore", help="Recalcula ml_proba con el modelo que se sirve")
    parser.parse_args(argv)
    return _rescore_cli()


if __name__ == "__main__":
    import sys

    sys.exit(main())
