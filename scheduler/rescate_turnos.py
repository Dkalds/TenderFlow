"""Relanza un workflow programado cuando GitHub se ha saltado sus turnos.

GitHub Actions no garantiza los ``schedule``: con carga los retrasa y los
descarta. Del 2026-11-06 al 12-06, ``scrape-daily.yml`` (seis turnos al día)
corrió 2,32 veces al día, con 13 huecos de más de 12 h y uno de 35,9 h, y
``healthcheck.yml`` (cuatro) 2,06, con un hueco de 28,9 h: el vigilante del SLO
de frescura (36 h) podía callar más de un día. ``rescate-turnos.yml`` corre cada
hora y, si el último run de un workflow, de cualquier evento y estado, es más
viejo que su umbral, lo encola por ``workflow_dispatch``, que GitHub no descarta.
Un run fallido cuenta como turno: reintentar cada hora un preflight que falla
solo multiplicaría los avisos. Un workflow deshabilitado en la pestaña Actions
no se relanza: así lo apaga el cutover al worker.

El umbral no distingue un turno descartado de uno que GitHub solo retrasa más
allá de él: ese llega después del rescate y corren dos pasadas seguidas. Es
coste de runner, no de datos (el upsert es idempotente y ``scrape-daily.yml``
las pone en cola con su ``concurrency``); por eso el umbral deja dos horas por
encima del intervalo del cron, no una.

``ml-entrenar.yml`` agrupa entrenamientos con un cron mensual cada uno: el turno
se mira y se relanza por modelo (``ml-entrenar.yml:predictivos=792``). GitHub
descartó los dos del 2026-12-01 y nadie se enteró en tres semanas.

CLI (lo invoca ``rescate-turnos.yml``)::

    python -m scheduler.rescate_turnos scrape-daily.yml=6 healthcheck.yml=8

Sale con ``1`` si no pudo leer o relanzar alguno, para que el run quede en rojo.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Sequence
from datetime import UTC, datetime, timedelta

from observability.acciones_github import anotar
from observability.logging import configure_logging, get_logger
from shared.github_actions import dispatch_workflow, ultimo_run, workflow_activo

log = get_logger(__name__)

#: Entrada ``modelo`` de ``ml-entrenar.yml`` → ``name:`` de su job, que es por lo
#: que la API deja saber qué modelo entrenó un run.
_JOB_POR_MODELO = {
    "predictivos": "Retrain baja/retención & upload to release",
    "tecnologias": "Train tech classifier & upload to release",
}


def _umbrales(argumentos: Sequence[str]) -> dict[str, timedelta]:
    """``["scrape-daily.yml=5"]`` → ``{"scrape-daily.yml": 5 h}``."""
    umbrales: dict[str, timedelta] = {}
    for argumento in argumentos:
        turno, _, horas = argumento.partition("=")
        workflow, _, modelo = turno.partition(":")
        if not workflow or not horas or (modelo and modelo not in _JOB_POR_MODELO):
            raise SystemExit(f"argumento sin forma <workflow>[:<modelo>]=<horas>: {argumento!r}")
        umbrales[turno] = timedelta(hours=float(horas))
    return umbrales


def rescatar(
    umbrales: dict[str, timedelta],
    *,
    repo: str,
    ref: str,
    token: str,
    ahora: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> bool:
    """Relanza los workflows cuyo último run supera su umbral. ``True`` si no hubo fallos."""
    sin_fallos = True
    for turno, umbral in umbrales.items():
        workflow, _, modelo = turno.partition(":")
        activo = workflow_activo(repo, workflow, token=token)
        if activo is False:
            # Lo apagó una persona; el cutover al worker apaga así scrape-daily.yml (ADR-012).
            log.info("rescate_turnos.deshabilitado", workflow=turno)
            continue
        ultimo = (
            ultimo_run(repo, workflow, token=token, job=_JOB_POR_MODELO.get(modelo))
            if activo
            else None
        )
        if ultimo is None:
            anotar(
                "error",
                "Turno sin comprobar",
                f"No se pudo leer el estado o el último run de {turno}.",
            )
            sin_fallos = False
            continue
        transcurrido = ahora() - ultimo
        horas = transcurrido.total_seconds() / 3600
        if transcurrido < umbral:
            log.info("rescate_turnos.al_dia", workflow=turno, horas=round(horas, 1))
            continue
        inputs = {"modelo": modelo} if modelo else None
        if dispatch_workflow(repo, workflow, ref=ref, token=token, inputs=inputs):
            anotar(
                "warning",
                "Turno perdido relanzado",
                f"{turno}: el último run arrancó hace {horas:.1f} h; encolado por workflow_dispatch.",
            )
        else:
            anotar("error", "Turno perdido sin relanzar", f"{turno}: falló el workflow_dispatch.")
            sin_fallos = False
    return sin_fallos


def main(argv: Sequence[str] | None = None) -> int:
    configure_logging()
    umbrales = _umbrales(sys.argv[1:] if argv is None else argv)
    ok = rescatar(
        umbrales,
        repo=os.environ.get("GITHUB_REPOSITORY", ""),
        ref=os.environ.get("GITHUB_REF_NAME", ""),
        token=os.environ.get("GITHUB_TOKEN", ""),
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
