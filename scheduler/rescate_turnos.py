"""Relanza un workflow programado cuando GitHub se ha saltado sus turnos.

GitHub Actions no garantiza los ``schedule``: con carga los retrasa y los
descarta. Del 2026-11-06 al 12-06, ``scrape-daily.yml`` (seis turnos al día)
corrió 2,32 veces al día, con 13 huecos de más de 12 h y uno de 35,9 h, y
``healthcheck.yml`` (cuatro) 2,06, con un hueco de 28,9 h: el vigilante del SLO
de frescura (36 h) podía callar más de un día. Lo que falta se encola por
``workflow_dispatch``, que GitHub no descarta. Un run fallido no se relanza:
reintentar cada hora un preflight que falla solo multiplicaría los avisos. Un
workflow deshabilitado en la pestaña Actions tampoco: así lo apaga el cutover al
worker.

:data:`TURNOS` es la única lista de turnos, y la usan dos vigilantes:

- **El vigía** (``scheduler/vigia_turnos.py``), un hilo del proceso de la API,
  que está siempre encendido. Mira cada pocos minutos si el turno que tocaba
  tiene run y, si no, lo encola a los :data:`GRACIA` de su hora.
- **``rescate-turnos.yml``**, el respaldo si la API o su token fallan. También
  es un ``schedule``, así que GitHub le descarta casi todas las horas: por eso
  solo actúa pasado el umbral de cada turno, por encima de su cron.

Un turno que GitHub retrasa puede llegar cuando ya se encoló el suyo. En
``scrape-daily.yml``, ``pliegos.yml``, ``modelos-ia.yml``, ``reprocesos.yml`` y
``relectura-pscp.yml`` un primer job pregunta ``--cubierto`` y no repite la pasada, salvo que la encolada fallara: entonces
hace de reintento.

``reprocesos.yml`` cede su turno si hay ingesta, y acaba en verde sin hacer nada. Del
2026-12-27 al 2027-01-01 GitHub lo arrancó entre 6 y 7 h tarde, a la hora de la pasada de
las 08:23, y así perdió noches enteras. ``relectura-pscp.yml``, que cede igual, habría perdido
semanas. Un turno cedido sigue pendiente: se relanza una vez,
cuando no quede ingesta en marcha y quepa antes de la siguiente.

``ml-entrenar.yml`` agrupa entrenamientos con un cron mensual cada uno: el turno
se mira y se relanza por modelo (``ml-entrenar.yml:predictivos``). GitHub
descartó los dos del 2026-12-01 y nadie se enteró en tres semanas.

CLI (la invocan los workflows)::

    python -m scheduler.rescate_turnos                              # el rescate
    python -m scheduler.rescate_turnos scrape-daily.yml=5           # con otros umbrales
    python -m scheduler.rescate_turnos --cubierto scrape-daily.yml  # ¿ya corrió este turno?

El rescate sale con ``1`` si no pudo leer o relanzar alguno, para que el run
quede en rojo.
"""

from __future__ import annotations

import os
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from observability.acciones_github import anotar
from observability.logging import configure_logging, get_logger
from observability.ops_events import record_event
from shared.github_actions import (
    RunDeWorkflow,
    dispatch_workflow,
    job_acabo_bien,
    listar_runs,
    runs_sin_terminar,
    ultimo_run,
    workflow_activo,
    workflow_creado,
)

log = get_logger(__name__)

#: Entrada ``modelo`` de ``ml-entrenar.yml`` → ``name:`` de su job, que es por lo
#: que la API deja saber qué modelo entrenó un run.
_JOB_POR_MODELO = {
    "predictivos": "Retrain baja/retención & upload to release",
    "tecnologias": "Train tech classifier & upload to release",
}

#: ``ops_events`` de cada turno relanzado; lo cuenta el informe mensual. Solo llegan
#: los del vigía: ``rescate-turnos.yml`` corre sin base y deja su anotación.
EVENTO_RELANZADO = "turno_relanzado"


@dataclass(frozen=True)
class Turno:
    """Un cron de ``.github/workflows/`` que no puede perderse.

    ``umbral_horas`` es lo que tolera el rescate horario desde el último run.
    ``cada_horas`` y ``minuto`` describen un cron ``M */N * * *`` (con 24 y ``hora``,
    uno diario ``M H * * *``; con 168 y ``dia``, que empieza en el lunes como 0, uno
    semanal) y permiten al vigía mirar turno a turno; sin ellos
    (los mensuales) usa el mismo umbral. Que coincidan con el YAML lo
    comprueba ``tests/test_unit_rescate_turnos.py``.

    ``job`` es el que hace el trabajo, si el workflow tiene otros que pueden ponerlo
    en rojo: con él en verde, el turno está cubierto. ``puerta`` es el que decide si
    ``job`` corre: un run en verde con la puerta hecha y ``job`` no cedió su turno, y no
    lo cubre. Mientras alguno de ``despues_de`` esté en marcha, o se haya encolado antes
    en la misma ronda, el turno no se relanza: queda para la ronda siguiente. Tampoco si al próximo
    turno de ``despues_de`` le falta menos de ``hueco``.
    """

    workflow: str
    umbral_horas: int
    modelo: str = ""
    cada_horas: int = 0
    dia: int = 0
    hora: int = 0
    minuto: int = 0
    job: str = ""
    puerta: str = ""
    despues_de: tuple[str, ...] = ()
    hueco: timedelta = timedelta()

    @property
    def clave(self) -> str:
        return f"{self.workflow}:{self.modelo}" if self.modelo else self.workflow

    def inicio(self, momento: datetime) -> datetime:
        """La hora del cron más reciente que no es posterior a ``momento``."""
        medianoche = momento.astimezone(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        # Restar días enteros no mueve los turnos diarios ni los de varias horas.
        lunes = medianoche - timedelta(days=medianoche.weekday())
        base = lunes + timedelta(days=self.dia, hours=self.hora, minutes=self.minuto)
        periodo = timedelta(hours=self.cada_horas)
        return base + periodo * ((momento - base) // periodo)


#: Los mensuales, 792 h (33 días): el mes más largo más dos días. En horas exactas
#: de día, para que el rescate caiga a la hora de su cron, que evita las pasadas
#: del scrape.
TURNOS: tuple[Turno, ...] = (
    Turno("scrape-daily.yml", umbral_horas=6, cada_horas=4, minuto=23),
    Turno("healthcheck.yml", umbral_horas=8, cada_horas=6, minuto=47),
    Turno("modelos-ia.yml", umbral_horas=26, cada_horas=24, hora=5, minuto=43),
    # Lee con el modelo que elige el examen, y a la vez le gastaría la cuota de NVIDIA. Su
    # auditoría de dependencias pone el run en rojo aunque los pliegos salgan bien.
    Turno(
        "pliegos.yml",
        umbral_horas=26,
        cada_horas=24,
        hora=9,
        minuto=37,
        job="pliegos",
        despues_de=("modelos-ia.yml",),
    ),
    # Dura hasta 235 min: la pasada que toque mientras tanto espera en el grupo, y por eso
    # no puede empezar con una al caer. Va antes que los reprocesos porque su turno es
    # semanal: si en una ronda faltan los dos, corre este.
    Turno(
        "relectura-pscp.yml",
        umbral_horas=9 * 24,
        cada_horas=7 * 24,
        dia=5,
        hora=21,
        minuto=52,
        job="relectura",
        puerta="puerta",
        despues_de=(
            "scrape-daily.yml",
            "scrape-bulk.yml",
            "operaciones-datos.yml",
            "reprocesos.yml",
        ),
        hueco=timedelta(minutes=15),
    ),
    # Cede a los que comparten con él el grupo `scrape`: relanzarlo con uno en marcha
    # sería ceder otra vez. Su tope es de 140 min y el vigía lo encola entre las 02:12 y
    # las 02:25: con 110 cabe siempre a su hora (hasta las 02:33, si un despliegue reinicia
    # las rondas). Lo que se pase de las 04:23 cae casi entero en la gracia de esa pasada.
    Turno(
        "reprocesos.yml",
        umbral_horas=26,
        cada_horas=24,
        hora=1,
        minuto=52,
        job="reprocesos",
        puerta="puerta",
        despues_de=(
            "scrape-daily.yml",
            "scrape-bulk.yml",
            "operaciones-datos.yml",
            "relectura-pscp.yml",
        ),
        hueco=timedelta(minutes=110),
    ),
    Turno("ml-entrenar.yml", umbral_horas=792, modelo="predictivos"),
    Turno("ml-entrenar.yml", umbral_horas=792, modelo="tecnologias"),
    Turno("mantenimiento-mensual.yml", umbral_horas=792),
)

#: Lo que el vigía espera a que llegue el ``schedule`` antes de encolar el turno.
#: Los retrasos de GitHub van de minutos a horas: el que llegue más tarde lo
#: descarta el propio workflow (``--cubierto``).
GRACIA = timedelta(minutes=20)


def umbrales_del_rescate() -> dict[str, timedelta]:
    return {t.clave: timedelta(hours=t.umbral_horas) for t in TURNOS}


def umbrales_del_vigia(ahora: datetime) -> dict[str, timedelta]:
    """Lo mismo que :func:`umbrales_del_rescate`, ajustado al turno que toca ``ahora``.

    El umbral es el tiempo desde el inicio del último turno cuya gracia venció:
    un run anterior a ese inicio, del estado que sea, no lo cubre.
    """
    return {
        t.clave: ahora - t.inicio(ahora - GRACIA)
        if t.cada_horas
        else timedelta(hours=t.umbral_horas)
        for t in TURNOS
    }


def _cedio(turno: Turno, run: RunDeWorkflow, *, repo: str, token: str) -> bool:
    """Si ``run`` acabó en verde sin trabajar, porque su puerta cedió el turno.

    Con la puerta omitida (el workflow apagado por variable, o un turno ya cubierto) no
    cedió nada: relanzarlo haría lo mismo en cada ronda.
    """
    if not turno.puerta or run["conclusion"] != "success":
        return False

    def bien(job: str) -> bool:
        return job_acabo_bien(repo, int(run["id"]), job, token=token)

    # `job_acabo_bien` calla sus fallos de lectura, y un turno hecho pasaría por cedido:
    # se pregunta otra vez cuando la puerta ya ha contestado.
    # shortcut: dos lecturas fallidas a los lados de una buena repiten una pasada, que es
    # idempotente; separar «no» de «no se sabe» en shared/github_actions.py si se ve.
    return not bien(turno.job) and bien(turno.puerta) and not bien(turno.job)


def _solo_cedio(turno: Turno, desde: datetime, *, repo: str, token: str) -> bool:
    """Si todos los runs desde ``desde`` cedieron. Sin poder leerlos, no se relanza."""
    leidos = listar_runs(repo, turno.workflow, token=token)
    runs = (
        [r for r in leidos[1] if datetime.fromisoformat(r["created_at"]) >= desde] if leidos else []
    )
    return bool(runs) and all(_cedio(turno, r, repo=repo, token=token) for r in runs)


def _cabe(turno: Turno, momento: datetime) -> bool:
    """Si queda ``hueco`` hasta el próximo turno de los de ``despues_de``.

    En la gracia de uno de ellos el próximo es ese mismo, que aún no se ha encolado.
    """
    return not turno.hueco or all(
        t.inicio(momento - GRACIA) + timedelta(hours=t.cada_horas) - momento >= turno.hueco
        for t in TURNOS
        if t.workflow in turno.despues_de and t.cada_horas
    )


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
    encolados: set[str] = set()
    for turno, umbral in umbrales.items():
        workflow, _, modelo = turno.partition(":")
        definido = next((t for t in TURNOS if t.clave == turno), Turno(workflow, umbral_horas=0))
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
        if (
            ultimo is None
            and activo
            and listar_runs(repo, workflow, token=token, cuantos=1) == (0, [])
        ):
            # Sin estrenar: el plazo cuenta desde su alta. GitHub también puede
            # descartar el primer turno, y sin run nadie lo echaría en falta.
            ultimo = workflow_creado(repo, workflow, token=token)
        if ultimo is None:
            anotar(
                "error",
                "Turno sin comprobar",
                f"No se pudo leer el estado o el último run de {turno}.",
            )
            sin_fallos = False
            continue
        momento = ahora()
        transcurrido = momento - ultimo
        horas = transcurrido.total_seconds() / 3600
        if transcurrido < umbral and not (
            definido.puerta and _solo_cedio(definido, momento - umbral, repo=repo, token=token)
        ):
            log.info("rescate_turnos.al_dia", workflow=turno, horas=round(horas, 1))
            continue
        if not _cabe(definido, momento):
            log.info("rescate_turnos.no_cabe", workflow=turno)
            continue
        # GitHub tarda en listar lo recién encolado: lo de esta ronda se sabe aparte.
        previo = next(
            (
                p
                for p in definido.despues_de
                if p in encolados or runs_sin_terminar(repo, p, token=token)
            ),
            None,
        )
        if previo:
            log.info("rescate_turnos.espera", workflow=turno, a=previo)
            continue
        inputs = {"modelo": modelo} if modelo else None
        if dispatch_workflow(repo, workflow, ref=ref, token=token, inputs=inputs):
            encolados.add(workflow)
            anotar(
                "warning",
                "Turno perdido relanzado",
                f"{turno}: {horas:.1f} h desde su último run, que no cubre este turno; "
                "encolado por workflow_dispatch.",
            )
            record_event(EVENTO_RELANZADO, value=round(horas, 1), detail=turno)
        else:
            anotar("error", "Turno perdido sin relanzar", f"{turno}: falló el workflow_dispatch.")
            sin_fallos = False
    return sin_fallos


def turno_cubierto(workflow: str, *, run_id: int, repo: str, token: str) -> bool:
    """Si otro run anterior ya cubrió el turno en el que se creó ``run_id``.

    Lo pregunta un ``schedule`` antes de trabajar: si llega tarde, el vigía ya
    encoló su turno. Solo cubre un run sin terminar o terminado bien y sin ceder:
    tras uno fallido, el que llega tarde es el reintento, y si se saltara la pasada su
    run en verde dispararía ``ml-scoring.yml`` sin datos nuevos. Ante la duda,
    ``False``: una pasada de más cuesta runner; una de menos, frescura.
    """
    (turno,) = (t for t in TURNOS if t.workflow == workflow and t.cada_horas)
    leidos = listar_runs(repo, workflow, token=token)
    if leidos is None:
        return False
    creados = {int(r["id"]): datetime.fromisoformat(r["created_at"]) for r in leidos[1]}
    propio = creados.get(run_id)
    if propio is None:
        return False
    inicio = turno.inicio(propio)
    return any(
        (r["conclusion"] in (None, "success") and not _cedio(turno, r, repo=repo, token=token))
        or (turno.job and job_acabo_bien(repo, int(r["id"]), turno.job, token=token))
        for r in leidos[1]
        if inicio <= creados[int(r["id"])] < propio
    )


def main(argv: Sequence[str] | None = None) -> int:
    configure_logging()
    argumentos = sys.argv[1:] if argv is None else argv
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    token = os.environ.get("GITHUB_TOKEN", "")
    if argumentos and argumentos[0] == "--cubierto":
        cubierto = turno_cubierto(
            argumentos[1], run_id=int(os.environ["GITHUB_RUN_ID"]), repo=repo, token=token
        )
        if cubierto:
            anotar("notice", "Turno ya cubierto", "Otra pasada cubre este turno: no se repite.")
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as salida:
            salida.write(f"cubierto={str(cubierto).lower()}\n")
        return 0
    ok = rescatar(
        _umbrales(argumentos) if argumentos else umbrales_del_rescate(),
        repo=repo,
        ref=os.environ.get("GITHUB_REF_NAME", ""),
        token=token,
    )
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
