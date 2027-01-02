"""Las tareas automáticas: cuáles hay, cuándo corrieron y cómo se lanzan a mano.

Todo lo que corre solo corre en GitHub Actions. Esto lo lee por quien administra, le
dice qué lleva demasiado sin correr y le deja adelantar, de una lista cerrada, lo que
harían solas en su próximo turno.

Los umbrales y la frecuencia repiten lo que dicen los ``cron`` de
``.github/workflows/`` y ``scheduler.rescate_turnos.TURNOS``, que ``services`` no puede
importar. Que coincidan lo comprueba ``tests/test_unit_tareas_automaticas.py``.
"""

from __future__ import annotations

import json
import threading
import time
from collections.abc import Iterator
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Literal

from config.settings_entorno import commit_corto, commit_desplegado
from config.settings_mcp import mcp_public_url
from observability.logging import get_logger
from services.rate_limiting import get_rate_limiter
from shared.github_actions import (
    RunDeWorkflow,
    credencial_de_actions,
    dispatch_workflow,
    listar_runs,
    runs_sin_terminar,
    workflow_activo,
    workflows_activos,
)
from shared.outbound_http import pinned_https_request

log = get_logger(__name__)

#: Rama que se lanza y cuyo último commit es «lo integrado»: la de producción.
_RAMA = "master"

#: Lo que se espera a GitHub y al MCP en total, no por petición: con un GitHub lento la
#: pantalla enseña lo que haya llegado y dice qué falta.
PLAZO_S = 12.0
_PLAZO_MCP_S = 8.0
_HILOS = 8

#: Una lectura completa vale esto; una a medias, lo justo para que recargar no apile
#: peticiones contra un GitHub que no contesta.
_VALE_S = 180.0
_VALE_A_MEDIAS_S = 20.0

#: Entre dos lanzamientos del mismo grupo: GitHub tarda unos segundos en listar el run
#: nuevo, y hasta entonces un doble clic no vería ninguno en marcha.
SEGUNDOS_ENTRE_LANZAMIENTOS = 60


@dataclass(frozen=True)
class Tarea:
    """Un workflow programado, con las palabras de quien administra."""

    workflow: str
    nombre: str
    que_hace: str
    cada: str
    #: Horas sin correr a partir de las que se da por atrasada.
    umbral_horas: int
    lanzable: bool = False
    #: Los que esperan en la misma cola de GitHub: si uno está en marcha y otro espera,
    #: el tercero cancela al que esperaba.
    comparte_cola_con: tuple[str, ...] = ()
    #: Qué decir de un rojo que puede no ser un fallo de la tarea; sin él, «Falló».
    texto_si_falla: str | None = None
    #: Hace dos trabajos el mismo día, cada uno en su run: que el último vaya bien no
    #: dice nada del otro.
    dos_el_mismo_dia: bool = False


_DOS_DIAS = 52
_NUEVE_DIAS = 216
_UN_MES = 792

#: Los programados de ``.github/workflows/``. Los que rescata ``TURNOS`` llevan su
#: umbral. Los demás aguantan un turno perdido, porque GitHub descarta turnos: en los
#: últimos 100 runs de cada uno (2026-12-31) los diarios llegaron a 51 h sin correr y
#: los de cada 15 minutos o cada hora, a 26 h y 22 h.
#: «Lanzar» deja fuera la entrega, las migraciones y las operaciones de datos, y lo que
#: entrena o rota claves. Lo demás solo adelanta su turno, con lo que eso traiga:
#: «Calcular predicciones» también activa y retira versiones de un modelo.
TAREAS: tuple[Tarea, ...] = (
    Tarea(
        "scrape-daily.yml",
        "Traer licitaciones",
        "Lee las plataformas oficiales y guarda lo nuevo y lo que ha cambiado.",
        "cada 4 horas",
        6,
        lanzable=True,
        comparte_cola_con=(
            "scrape-bulk.yml",
            "operaciones-datos.yml",
            "relectura-pscp.yml",
            "reprocesos.yml",
        ),
    ),
    Tarea(
        "pliegos.yml",
        "Leer pliegos",
        "Descarga los documentos, los prepara para poder citarlos y saca la ficha de cada uno. "
        "Aparte, busca fallos conocidos en las dependencias que usa.",
        "cada día",
        26,
        lanzable=True,
        comparte_cola_con=("etiquetas-tecnologia.yml",),
        texto_si_falla="Falló una parte",
    ),
    Tarea(
        "ml-scoring.yml",
        "Calcular predicciones",
        "Estima entre qué bajas se adjudicará cada expediente abierto y vigila que el modelo no se "
        "desvíe. "
        "Puede activar una versión nueva del modelo o retirar la que acierta menos.",
        "cada día",
        _DOS_DIAS,
        lanzable=True,
    ),
    Tarea(
        "healthcheck.yml",
        "Revisar el sistema",
        "Comprueba que llegan datos y que nada se ha parado. Si encuentra algo, avisa por correo.",
        "cada 6 horas",
        8,
        lanzable=True,
        texto_si_falla="Encontró algo crítico o falló",
    ),
    Tarea(
        "domain-truth.yml",
        "Auditar los datos",
        "Busca fechas, importes y empresas imposibles entre lo guardado.",
        "cada día",
        _DOS_DIAS,
        lanzable=True,
    ),
    Tarea(
        "reprocesos.yml",
        "Aplicar reglas nuevas",
        "Repasa lo que ya estaba guardado con las reglas que han cambiado.",
        "cada día",
        26,
        lanzable=True,
        comparte_cola_con=(
            "scrape-daily.yml",
            "scrape-bulk.yml",
            "operaciones-datos.yml",
            "relectura-pscp.yml",
        ),
    ),
    Tarea(
        "smoke.yml",
        "Sondear la API",
        "Pide a la API lo principal y comprueba que contesta con datos.",
        "cada 15 minutos",
        30,
        lanzable=True,
    ),
    Tarea(
        "recuperacion-contrasena.yml",
        "Probar «olvidé mi contraseña»",
        "Recupera la contraseña de una cuenta de prueba, con su correo, de principio a fin.",
        "cada semana",
        _NUEVE_DIAS,
        lanzable=True,
    ),
    Tarea(
        "mantenimiento-mensual.yml",
        "Mantenimiento mensual",
        "Ensaya la restauración de una copia y manda el informe de costes y disponibilidad.",
        "cada mes",
        _UN_MES,
        lanzable=True,
    ),
    Tarea(
        "rescate-turnos.yml",
        "Rescatar turnos perdidos",
        "Vuelve a lanzar lo que GitHub no arrancó a su hora.",
        "cada hora",
        30,
    ),
    Tarea(
        "relectura-pscp.yml",
        "Releer Cataluña",
        "Vuelve a leer entera la plataforma catalana cuando hay algo nuevo que sacar de ella.",
        "cada semana",
        _NUEVE_DIAS,
    ),
    Tarea(
        "nivel1.yml",
        "Clasificador de informática",
        "Examina, entrena y activa el modelo que decide qué licitaciones son de informática.",
        "cada día",
        _DOS_DIAS,
    ),
    Tarea(
        "ml-entrenar.yml",
        "Entrenar modelos",
        "Son dos entrenamientos el mismo día: el de los modelos de predicción y el de tecnologías.",
        "cada mes",
        _UN_MES,
        texto_si_falla="Falló uno de los dos",
        dos_el_mismo_dia=True,
    ),
    Tarea(
        "modelos-ia.yml",
        "Vigilar los modelos de IA",
        "Comprueba que los modelos en uso siguen disponibles y cambia el que falle.",
        "cada día",
        26,
    ),
    Tarea(
        "busqueda-semantica.yml",
        "Medir la búsqueda por significado",
        "Mira si acierta más que la búsqueda por palabras y, según salga, la enciende o la apaga.",
        "cada semana",
        _NUEVE_DIAS,
    ),
    Tarea(
        "secretos.yml",
        "Vigilar las claves",
        "Mira cuánto llevan sin cambiarse las claves de los servicios y avisa de las viejas.",
        "cada día",
        _DOS_DIAS,
        # Los lunes rota además una clave, en otro run.
        dos_el_mismo_dia=True,
    ),
    Tarea(
        "security.yml",
        "Analizar la seguridad",
        "Busca fallos conocidos en el código y en las dependencias.",
        "cada semana",
        _NUEVE_DIAS,
    ),
    Tarea(
        "mutation-sample.yml",
        "Probar los tests",
        "Estropea el código a propósito para ver si los tests se dan cuenta.",
        "cada semana",
        _NUEVE_DIAS,
    ),
)

ResultadoRun = Literal["bien", "fallo", "cancelada", "omitida"]
#: Cualquier otra conclusión de GitHub (fallo, tiempo agotado, no arrancó) es un fallo.
_RESULTADOS: dict[str, ResultadoRun] = {
    "success": "bien",
    "cancelled": "cancelada",
    "skipped": "omitida",
    "neutral": "omitida",
}


@dataclass(frozen=True)
class EstadoTarea:
    """Una tarea y lo que GitHub dice de ella."""

    tarea: Tarea
    #: ``False`` si GitHub no contestó por esta: lo demás no se sabe, no es «nunca».
    leida: bool
    deshabilitada: bool = False
    atrasada: bool = False
    en_curso_desde: datetime | None = None
    ultima_at: datetime | None = None
    resultado: ResultadoRun | None = None
    url: str | None = None


@dataclass(frozen=True)
class Entrega:
    """La última entrega a producción que llegó a arrancar."""

    commit: str | None
    at: datetime
    en_curso: bool
    resultado: ResultadoRun | None
    url: str


@dataclass(frozen=True)
class Versiones:
    """El commit que sirve cada pieza y el último integrado; ``None`` es «sin dato»."""

    api: str | None
    mcp: str | None
    integrado: str | None
    entrega: Entrega | None


GitHub = Literal["ok", "sin_conexion", "sin_respuesta"]


@dataclass(frozen=True)
class Tablero:
    github: GitHub
    consultado_at: datetime
    tareas: tuple[EstadoTarea, ...]
    versiones: Versiones


# --- Leer ---------------------------------------------------------------------


@contextmanager
def _hilos() -> Iterator[ThreadPoolExecutor]:
    """Un grupo de hilos que no se espera al salir: lo que siga colgado muere con su timeout."""
    hilos = ThreadPoolExecutor(_HILOS, thread_name_prefix="tareas")
    try:
        yield hilos
    finally:
        hilos.shutdown(wait=False, cancel_futures=True)


def _valor[T](futuro: Future[T], limite: float) -> T | None:
    """Lo que dio, o ``None`` si falló o no llegó antes de ``limite``."""
    try:
        return futuro.result(timeout=max(0.0, limite - time.monotonic()))
    except Exception as exc:
        log.warning("tareas_lectura_fallida", error=type(exc).__name__)
        return None


def _inicio(run: RunDeWorkflow) -> datetime:
    return datetime.fromisoformat(run["run_started_at"] or run["created_at"])


def _resultado(run: RunDeWorkflow) -> ResultadoRun:
    return _RESULTADOS.get(run["conclusion"] or "", "fallo")


def estado_de(
    tarea: Tarea, runs: list[RunDeWorkflow] | None, *, activa: bool | None, ahora: datetime
) -> EstadoTarea:
    """El estado de una tarea con sus últimos ``runs``, del más reciente al más viejo.

    Sin ninguno no está atrasada: aún no ha corrido, y eso se dice aparte.
    """
    if runs is None or activa is None:
        return EstadoTarea(tarea, leida=False)
    en_curso = next((r for r in runs if r["status"] != "completed"), None)
    terminados = [r for r in runs if r["status"] == "completed"]
    # Uno que se saltó no hizo nada: solo se enseña si no hay otro.
    de_verdad = [r for r in terminados if _resultado(r) != "omitida"]
    terminado = next(iter(de_verdad or terminados), None)
    # Con todos saltados, no corre al menos desde el más viejo de los leídos.
    parada_desde = en_curso or next(iter(de_verdad or terminados[-1:]), None)
    if tarea.dos_el_mismo_dia and terminado:
        dia = _inicio(terminado).date()
        del_dia = (r for r in de_verdad if _inicio(r).date() == dia)
        terminado = next((r for r in del_dia if _resultado(r) != "bien"), terminado)
    visible = en_curso or terminado
    limite = timedelta(hours=tarea.umbral_horas)
    return EstadoTarea(
        tarea,
        leida=True,
        deshabilitada=not activa,
        atrasada=activa and parada_desde is not None and ahora - _inicio(parada_desde) > limite,
        en_curso_desde=_inicio(en_curso) if en_curso else None,
        ultima_at=_inicio(terminado) if terminado else None,
        resultado=_resultado(terminado) if terminado else None,
        url=visible["html_url"] if visible else None,
    )


def _ultima_entrega(runs: list[RunDeWorkflow]) -> Entrega | None:
    # `entrega.yml` se salta cuando la CI que la despierta no era de un push bueno.
    run = next((r for r in runs if r["conclusion"] != "skipped"), None)
    if run is None:
        return None
    en_curso = run["status"] != "completed"
    return Entrega(
        commit=commit_corto(run["head_sha"]),
        at=_inicio(run),
        en_curso=en_curso,
        resultado=None if en_curso else _resultado(run),
        url=run["html_url"],
    )


def _commit_del_mcp() -> str | None:
    base = mcp_public_url()
    if not base:
        return None
    with pinned_https_request("GET", f"{base}/healthz", timeout_seconds=_PLAZO_MCP_S) as respuesta:
        respuesta.raise_for_status()
        return commit_corto(str(json.loads(b"".join(respuesta.iter_content()))["commit"]))


def _leer() -> Tablero:
    limite = time.monotonic() + PLAZO_S
    ahora = datetime.now(UTC)
    credencial = credencial_de_actions()
    activas: dict[str, bool] = {}
    runs: dict[str, list[RunDeWorkflow] | None] = {}
    with _hilos() as hilos:
        mcp = hilos.submit(_commit_del_mcp)
        token = _valor(hilos.submit(credencial.pedir_token), limite) if credencial else None
        if credencial and token:

            def pide(
                workflow: str, cuantos: int, push_a: str | None = None
            ) -> Future[tuple[int, list[RunDeWorkflow]] | None]:
                return hilos.submit(
                    listar_runs,
                    credencial.repo,
                    workflow,
                    token=token,
                    cuantos=cuantos,
                    push_a=push_a,
                )

            pedidas = {t.workflow: pide(t.workflow, 20) for t in TAREAS}
            pedidas["ci.yml"] = pide("ci.yml", 1, _RAMA)
            pedidas["entrega.yml"] = pide("entrega.yml", 10)
            estados = hilos.submit(workflows_activos, credencial.repo, token=token)
            for workflow, futuro in pedidas.items():
                leidos = _valor(futuro, limite)
                # Vienen 20 de cada evento: más atrás hay huecos del que corre más a menudo.
                runs[workflow] = None if leidos is None else leidos[1][:20]
            leidos_estados = _valor(estados, limite)
            activas = leidos_estados or {}
        version_mcp = _valor(mcp, limite)
    tareas = tuple(
        estado_de(t, runs.get(t.workflow), activa=activas.get(t.workflow), ahora=ahora)
        for t in TAREAS
    )
    github: GitHub = "ok" if any(t.leida for t in tareas) else "sin_respuesta"
    integrado = next(iter(runs.get("ci.yml") or []), None)
    return Tablero(
        github="sin_conexion" if credencial is None else github,
        consultado_at=ahora,
        tareas=tareas,
        versiones=Versiones(
            api=commit_corto(commit_desplegado()),
            mcp=version_mcp,
            integrado=commit_corto(integrado["head_sha"]) if integrado else None,
            entrega=_ultima_entrega(runs.get("entrega.yml") or []),
        ),
    )


_cerrojo = threading.Lock()
_leido: tuple[float, Tablero] | None = None


def tablero() -> Tablero:
    """Todas las tareas y versiones, leídas hace como mucho :data:`_VALE_S` segundos."""
    global _leido
    # Con el cerrojo puesto, dos pantallas a la vez hacen una sola lectura.
    with _cerrojo:
        if _leido is not None and time.monotonic() < _leido[0]:
            return _leido[1]
        nuevo = _leer()
        entero = nuevo.github == "ok" and all(t.leida for t in nuevo.tareas)
        _leido = (time.monotonic() + (_VALE_S if entero else _VALE_A_MEDIAS_S), nuevo)
        return nuevo


def olvidar_lectura() -> None:
    """La próxima lectura va a GitHub: acaba de cambiar algo."""
    global _leido
    _leido = None


# --- Lanzar -------------------------------------------------------------------

Lanzamiento = Literal[
    "lanzada",
    "en_curso",
    "deshabilitada",
    "hace_un_momento",
    "sin_conexion",
    "sin_respuesta",
    "rechazada",
]


def lanzar(tarea: Tarea) -> Lanzamiento:
    """Encola ``tarea`` en ``master`` con sus valores por defecto, si no pisa a nadie."""
    credencial = credencial_de_actions()
    if credencial is None:
        return "sin_conexion"
    limite = time.monotonic() + PLAZO_S
    cola = (tarea.workflow, *tarea.comparte_cola_con)
    with _hilos() as hilos:
        token = _valor(hilos.submit(credencial.pedir_token), limite)
        if not token:
            return "sin_respuesta"
        estado = hilos.submit(workflow_activo, credencial.repo, tarea.workflow, token=token)
        pedidos = [hilos.submit(runs_sin_terminar, credencial.repo, w, token=token) for w in cola]
        activo = _valor(estado, limite)
        pendientes = [_valor(p, limite) for p in pedidos]
    # Un plano de ingesta se apaga deshabilitando su workflow (ADR-012): no se le salta.
    if activo is False:
        return "deshabilitada"
    if any(pendientes):
        return "en_curso"
    if activo is None or None in pendientes:
        return "sin_respuesta"
    if not get_rate_limiter().check(
        f"lanzar-tarea:{min(cola)}", max_calls=1, window_seconds=SEGUNDOS_ENTRE_LANZAMIENTOS
    ):
        return "hace_un_momento"
    aceptada = dispatch_workflow(credencial.repo, tarea.workflow, ref=_RAMA, token=token)
    olvidar_lectura()
    return "lanzada" if aceptada else "rechazada"
