"""Cola de trabajo: tipos, encolado y ciclo de vida — plan 2026-09 v2, S5.1.

Qué resuelve
------------
El trabajo pesado que pide un usuario (extraer la ficha de un pliego, maquetar
un PDF grande, embeber los documentos de un expediente) corría en los
``BackgroundTasks`` del proceso de la API, con 30 s de drenado al apagar. Un
despliegue en mitad de una extracción la mataba. Aquí ese
trabajo se convierte en una fila de ``jobs`` que sobrevive al proceso: si el
worker muere, el lock caduca y otro lo termina.

Reparto de planos (D14)
-----------------------
- Lo que **pide un usuario** lo consume el worker de Render
  (``scheduler/worker.py``, ``APP_PROFILE=worker``): :data:`TIPOS_A_DEMANDA`.
- Lo **programado** sigue siendo de GitHub Actions, que es el único plano de
  cron (ADR-012). El cierre de la pasada encola sus pasos
  (:data:`TIPO_PASO_PIPELINE`) y **consume su propia cola dentro del job**, sin
  depender del worker ni introducir un segundo planificador.

La tabla es la misma para los dos; lo que separa los planos es el filtro de
``tipos`` al reclamar.

Qué NO es
---------
No es un sustituto de ``db/job_locks.py``. Aquel es un mutex con nombre y TTL
que ``scheduler/pipeline_pasos_impl.py::_run_periodic`` usa como ventana de cadencia
(el lock no se libera al terminar bien, y por eso el digest diario no sale seis
veces al día). Ver la nota de ``db/alembic/versions/v106_jobs.py``.
"""

from __future__ import annotations

import json
import threading
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal

from config.settings import (
    jobs_backoff_base_segundos,
    jobs_lock_ttl_segundos,
    jobs_max_intentos,
)
from db.repositories.jobs import CierreJob, JobRow, JobsRepository
from observability.logging import get_logger
from observability.runtime_metrics import (
    jobs_duracion_segundos,
    jobs_espera_segundos,
    jobs_terminados_total,
)

log = get_logger(__name__)

JobEstado = Literal["pending", "running", "done", "failed"]

# ── Tipos de job ────────────────────────────────────────────────────────────

#: Extracción de la ficha del pliego (``POST …/ficha-pliego/extract-async``).
TIPO_FICHA_PLIEGO = "ficha_pliego"
#: Maquetado del PDF de exportación por encima del umbral de filas.
TIPO_EXPORT_PDF = "export_pdf"
#: Un paso del cierre post-ingesta (S5.4). No es trabajo a demanda: lo encola y
#: lo consume el propio job de Actions.
TIPO_PASO_PIPELINE = "paso_pipeline"
#: Una pasada del despachador del outbox (ADR-027 §C, «a demanda dentro del
#: worker de ADR-028»). La encola quien acaba de escribir un evento que una
#: persona espera ver ya —una asignación, una solicitud de acceso— para no
#: esperar al cierre de la siguiente ingesta, que corre cada cuatro horas.
TIPO_DESPACHO_EVENTOS = "despacho_eventos"
#: Lectura de las puntuaciones por licitador del acta de la mesa de UN
#: expediente adjudicado (descarga el acta + una llamada al modelo). La encola
#: ``services.puntuaciones_acta.encolar_pendientes`` tras cada pasada, no una
#: persona, pero es trabajo pesado que el worker de la cola a demanda consume.
TIPO_PUNTUACIONES_ACTA = "puntuaciones_acta"
#: Extracción, fragmentos y embeddings de UN adjunto que su organización marcó
#: indexable (ADR-040). Lo encola ``services.pursuit_attachments.marcar_indexable``.
TIPO_INDEXADO_ADJUNTO = "indexado_adjunto"
#: Revisión de UN documento de la oferta contra su pliego (CU-64). La pide una persona
#: con ``services.revision_oferta.pedir``.
TIPO_REVISION_DOCUMENTO = "revision_documento"
#: Revisión de UNA solicitud de acceso con la regla del correo corporativo
#: (``services.concesion_automatica``). La encola el formulario público después
#: de responder; el payload lleva solo el id, nunca la dirección.
TIPO_SOLICITUD_ACCESO = "solicitud_acceso"
#: Lo mismo para UNA persona invitada a un equipo. La encola
#: ``services.organizations`` **sin** ``organization_id`` en la fila: con él, el
#: equipo leería en ``GET /jobs/{id}`` si se concedió el acceso.
TIPO_ACCESO_INVITADO = "acceso_invitado"
#: Lo que solo puede hacer el proceso que tiene los secretos de Render: medir la
#: edad de los suyos y verificar (y purgar) la cadena de auditoría. Lo encola a
#: diario el cierre de la pasada, que es quien lleva el reloj (ADR-012).
TIPO_CUSTODIA = "custodia"
#: Emisión de la sustituta de la clave del smoke, cifrada para quien la pide
#: (``scheduler/jobs/rotar_clave_smoke.py``).
TIPO_EMITIR_CLAVE_SMOKE = "emitir_clave_smoke"
#: Final de esa rotación: la clave sustituida pasa a caducar en unos días.
TIPO_CERRAR_ROTACION_SMOKE = "cerrar_rotacion_smoke"
#: Eventos de auditoría de lo que decidió solo el cierre en Actions, que no tiene
#: la clave de la cadena (``services/auditoria_automatica.py``).
TIPO_AUDITAR_AUTOMATICAS = "auditar_automaticas"
#: El resumen por correo de quien eligió su hora. Lo encola para esa hora el cierre
#: de cada pasada, y Ajustes al guardarla (``services/entrega_avisos.py``).
TIPO_RESUMEN_A_SU_HORA = "resumen_a_su_hora"
#: Los avisos de la campana a los móviles y navegadores que los pidieron. Lo encola el
#: despachador del outbox; solo la API tiene la clave para mandarlos.
TIPO_AVISOS_PUSH = "avisos_push"


@dataclass(frozen=True)
class TipoJob:
    """Declaración de un tipo de job: quién lo ejecuta y cómo se deduplica.

    ``handler`` es una ruta ``modulo:funcion`` y no la función misma para que
    importar este módulo no arrastre el RAG, Typst ni sentence-transformers:
    la API lo importa solo para encolar, y quien resuelve el handler es el
    consumidor (``scheduler/worker.py``).

    ``clave_dedupe`` es el campo del payload que identifica el trabajo. Dos
    peticiones con el mismo valor y la organización de la primera todavía en
    cola no encolan dos veces — es el equivalente honesto del "ya está en curso"
    que antes vivía en una bandera de caché por proceso.
    """

    nombre: str
    handler: str
    clave_dedupe: str | None
    descripcion: str


#: Tipos que **pide un usuario** y consume el worker de Render.
TIPOS_A_DEMANDA: dict[str, TipoJob] = {
    TIPO_FICHA_PLIEGO: TipoJob(
        nombre=TIPO_FICHA_PLIEGO,
        handler="scheduler.worker:ejecutar_ficha_pliego",
        clave_dedupe="licitacion_id",
        descripcion="Extrae la ficha estructurada del pliego (descarga PDFs + LLM).",
    ),
    TIPO_EXPORT_PDF: TipoJob(
        nombre=TIPO_EXPORT_PDF,
        handler="scheduler.worker:ejecutar_export_pdf",
        clave_dedupe=None,
        descripcion="Maqueta el PDF de exportación por encima del umbral de filas.",
    ),
    # Sin deduplicar a propósito: un job ya `running` puede haber leído la cola
    # antes de que llegara el evento nuevo, y devolverlo como «equivalente»
    # dejaría ese evento esperando al cierre. Dos pasadas a la vez no duplican
    # nada: el despachador es idempotente por `(event_id, canal)`.
    TIPO_DESPACHO_EVENTOS: TipoJob(
        nombre=TIPO_DESPACHO_EVENTOS,
        handler="scheduler.worker:ejecutar_despacho_eventos",
        clave_dedupe=None,
        descripcion="Reparte los eventos pendientes del outbox (domain_events).",
    ),
    TIPO_PUNTUACIONES_ACTA: TipoJob(
        nombre=TIPO_PUNTUACIONES_ACTA,
        handler="scheduler.worker:ejecutar_puntuaciones_acta",
        clave_dedupe="licitacion_id",
        descripcion="Lee las puntuaciones por licitador del acta de la mesa.",
    ),
    TIPO_INDEXADO_ADJUNTO: TipoJob(
        nombre=TIPO_INDEXADO_ADJUNTO,
        handler="scheduler.worker:ejecutar_indexado_adjunto",
        # Sin deduplicar, como el despacho de eventos: quitar y volver a dar el
        # permiso mientras un job corre tiene que encolar otro (ver
        # `services.pursuit_attachments._encolar_indexado`).
        clave_dedupe=None,
        descripcion="Indexa un adjunto propio que su organización marcó indexable.",
    ),
    TIPO_REVISION_DOCUMENTO: TipoJob(
        nombre=TIPO_REVISION_DOCUMENTO,
        handler="scheduler.worker:ejecutar_revision_documento",
        # Quien la pide ya mira si hay otra en marcha, antes de marcarla pendiente.
        clave_dedupe=None,
        descripcion="Revisa un documento de la oferta contra su pliego.",
    ),
    TIPO_SOLICITUD_ACCESO: TipoJob(
        nombre=TIPO_SOLICITUD_ACCESO,
        handler="scheduler.worker:ejecutar_solicitud_acceso",
        clave_dedupe="solicitud_id",
        descripcion="Concede sola la solicitud de acceso de un correo corporativo.",
    ),
    TIPO_ACCESO_INVITADO: TipoJob(
        nombre=TIPO_ACCESO_INVITADO,
        handler="scheduler.worker:ejecutar_acceso_invitado",
        clave_dedupe="invitacion_id",
        descripcion="Da acceso a quien invitó un equipo, si su correo es corporativo.",
    ),
    TIPO_CUSTODIA: TipoJob(
        nombre=TIPO_CUSTODIA,
        handler="scheduler.custodia:ejecutar_custodia",
        clave_dedupe="ambito",
        descripcion="Edad de los secretos de la API y cadena de auditoría (diario).",
    ),
    # Sin deduplicar: cada petición trae su propia clave pública, y la respuesta
    # de otra no se podría descifrar.
    TIPO_EMITIR_CLAVE_SMOKE: TipoJob(
        nombre=TIPO_EMITIR_CLAVE_SMOKE,
        handler="scheduler.custodia:ejecutar_emitir_clave_smoke",
        clave_dedupe=None,
        descripcion="Emite, cifrada, la sustituta de la clave de API del smoke.",
    ),
    TIPO_CERRAR_ROTACION_SMOKE: TipoJob(
        nombre=TIPO_CERRAR_ROTACION_SMOKE,
        handler="scheduler.custodia:ejecutar_cerrar_rotacion_smoke",
        clave_dedupe="clave_id",
        descripcion="Acorta la clave del smoke que la nueva ya sustituye.",
    ),
    TIPO_AUDITAR_AUTOMATICAS: TipoJob(
        nombre=TIPO_AUDITAR_AUTOMATICAS,
        handler="scheduler.custodia:ejecutar_auditar_automaticas",
        clave_dedupe=None,
        descripcion="Firma en la auditoría lo que decidió solo el cierre de la pasada.",
    ),
    TIPO_RESUMEN_A_SU_HORA: TipoJob(
        nombre=TIPO_RESUMEN_A_SU_HORA,
        handler="scheduler.worker:ejecutar_resumen_a_su_hora",
        clave_dedupe="turno",
        descripcion="Envía el resumen por correo a la hora que eligió cada persona.",
    ),
    TIPO_AVISOS_PUSH: TipoJob(
        nombre=TIPO_AVISOS_PUSH,
        handler="scheduler.worker:ejecutar_avisos_push",
        clave_dedupe="turno",
        descripcion="Manda a los dispositivos lo que acaba de entrar en la campana.",
    ),
}

#: Tipos del plano programado (Actions). Separados de los de arriba porque el
#: worker NO debe reclamarlos: si lo hiciera, el cierre de la pasada dependería
#: de que un servicio distinto estuviera vivo, y ADR-012 dice lo contrario.
TIPOS_PROGRAMADOS: dict[str, TipoJob] = {
    TIPO_PASO_PIPELINE: TipoJob(
        nombre=TIPO_PASO_PIPELINE,
        handler="scheduler.pipeline_runs:ejecutar_paso_encolado",
        clave_dedupe=None,
        descripcion="Un paso de CANONICAL_STEPS dentro del cierre de la pasada.",
    ),
}

TIPOS: dict[str, TipoJob] = {**TIPOS_A_DEMANDA, **TIPOS_PROGRAMADOS}


# ── Transporte del binario de un export ─────────────────────────────────────
#
# El resultado de un ``export_pdf`` no cabe en ``resultado_json``: es un PDF de
# hasta 50 000 filas. Viaja por la caché compartida —Redis en producción, que
# es obligatorio en el perfil `api` y también lo declara el worker—, que es el
# único almacén que ya comparten los dos procesos. Las dos puntas del cable
# viven aquí para que no puedan desincronizarse: el worker escribe
# (``scheduler/worker.py``) y la API lee (``api/routes/exports.py``).
#
# Con el backend en memoria (sin ``REDIS_URL``) worker y API solo se ven si son
# el mismo proceso. Por eso el umbral que activa este camino
# (``JOBS_EXPORT_UMBRAL_FILAS``) es alto y configurable: en un despliegue sin
# Redis, el camino síncrono sigue cubriendo todo lo que se pide de verdad.

#: Namespace de caché del binario de los exports encolados.
CACHE_EXPORTS = "exports"

#: Vida del PDF maquetado. Una hora es tiempo de sobra para que quien lo pidió
#: lo descargue, y evita que un export de 50 000 filas ocupe Redis para siempre.
EXPORT_TTL_SEGUNDOS = 3600


def clave_cache_export(job_id: int) -> str:
    """Clave del binario de un export dentro de :data:`CACHE_EXPORTS`."""
    return f"job:{job_id}"


#: Ruta con la que se recoge el PDF que dejó maquetado el worker. Vive aquí, y
#: no interpolada en el handler, porque quien la ESCRIBE (el worker, en el
#: ``resultado`` del job) y quien la SIRVE (``api/routes/exports.py``) son dos
#: procesos distintos: con la cadena repetida en los dos sitios, renombrar la
#: ruta dejaba al worker publicando una URL que ya no existía. Y el modo de
#: fallo no era un 404 — ``/exports/download?job_id=N`` responde **200 con otro
#: PDF**, el de los filtros por defecto, porque esa ruta ignora el parámetro a
#: propósito (issue #50). Un test comprueba que esta ruta existe en la app.
RUTA_DESCARGA_EXPORT = "/api/v1/exports/descargas/{job_id}"


def ruta_descarga_export(job_id: int) -> str:
    """URL desde la que se recoge el export encolado ``job_id``."""
    return RUTA_DESCARGA_EXPORT.format(job_id=job_id)


@dataclass(frozen=True)
class Job:
    """Una fila de ``jobs`` ya tipada."""

    id: int
    tipo: str
    payload: dict[str, Any]
    organization_id: int | None
    estado: JobEstado
    intentos: int
    run_after: datetime
    locked_by: str | None
    locked_at: datetime | None
    resultado: dict[str, Any] | None
    error_detail: str | None
    created_at: datetime
    updated_at: datetime


class JobDesconocido(ValueError):
    """El tipo pedido no está declarado en :data:`TIPOS`."""


class JobSinReintento(RuntimeError):
    """El handler sabe que repetir el job no cambiaría el resultado.

    :func:`procesar_uno` la cierra como ``failed`` en el primer intento en vez
    de reprogramarla con backoff. Es para causas que no se curan en minutos: un
    expediente sin pliegos, un modelo que el proveedor ya no sirve. Reintentarlas
    gastaba dos turnos más del consumidor —y en el caso del modelo, dos llamadas
    al proveedor— para llegar al mismo error (24 ``ficha_pliego`` fallidas
    hasta el 2026-11-03, 18 de ellas por causas así, todas con tres intentos).
    """


class CuotaDeJobsExcedida(RuntimeError):
    """La organización ya tiene demasiados jobs de ese tipo en la cola.

    Las rutas la traducen a 429. No hereda de ``ValueError`` para que no la
    recoja el 422 de quien captura los errores de validación.
    """


#: Tipos que un miembro encola a demanda y cuestan trabajo del worker serie. La
#: cola es un FIFO global: sin tope por organización, una sola puede dejar sin
#: turno a las demás (auditoría de seguridad 2026-11, G1-2-4 / G1-3-3).
TIPOS_CON_CUOTA: frozenset[str] = frozenset(
    {TIPO_FICHA_PLIEGO, TIPO_EXPORT_PDF, TIPO_INDEXADO_ADJUNTO, TIPO_REVISION_DOCUMENTO}
)

#: Jobs ``pending``/``running`` por organización y tipo. shortcut: constante fija
#: y no ajuste, 20 cubre el uso humano de una consola; subirla a ajuste si una
#: organización legítima la toca.
MAX_JOBS_ACTIVOS_POR_ORG = 20


def _cargar_json(crudo: str | None) -> dict[str, Any]:
    """Deserializa un campo JSON de la tabla, tolerando basura.

    ``Any`` en el valor es inevitable: el payload de cada tipo tiene una forma
    distinta y quien la conoce es su handler, no esta función.
    """
    if not crudo:
        return {}
    try:
        cargado = json.loads(crudo)
    except (TypeError, ValueError):
        return {}
    return cargado if isinstance(cargado, dict) else {}


#: Los mismos cuatro valores que el ``CHECK`` de ``v106_jobs``. Se recorren en
#: :func:`_a_estado` en vez de castear, porque un ``cast`` daría por bueno
#: cualquier texto que hubiera en la columna: si el vocabulario de la tabla y el
#: de este módulo divergieran, el fallo debe verse aquí y no tres capas después.
_ESTADOS: tuple[JobEstado, ...] = ("pending", "running", "done", "failed")


def _a_estado(valor: str) -> JobEstado:
    for estado in _ESTADOS:
        if estado == valor:
            return estado
    raise ValueError(f"Estado de job desconocido en la BD: {valor!r}")


def _a_job(fila: JobRow) -> Job:
    return Job(
        id=int(fila["id"]),
        tipo=str(fila["tipo"]),
        payload=_cargar_json(fila["payload_json"]),
        organization_id=None if fila["organization_id"] is None else int(fila["organization_id"]),
        estado=_a_estado(str(fila["estado"])),
        intentos=int(fila["intentos"]),
        run_after=fila["run_after"],
        locked_by=fila["locked_by"],
        locked_at=fila["locked_at"],
        resultado=_cargar_json(fila["resultado_json"]) if fila["resultado_json"] else None,
        error_detail=fila["error_detail"],
        created_at=fila["created_at"],
        updated_at=fila["updated_at"],
    )


_repo = JobsRepository()


# ── API pública de la cola ──────────────────────────────────────────────────


def enqueue(
    tipo: str,
    payload: dict[str, Any],
    *,
    organization_id: int | None = None,
    run_after: datetime | None = None,
    deduplicar: bool = True,
) -> int:
    """Encola un job y devuelve su id (o el del equivalente ya en cola).

    La deduplicación es un ``SELECT`` seguido de un ``INSERT`` y no un índice
    único: dos peticiones simultáneas pueden colarse ambas. El coste de esa
    carrera es una ejecución duplicada de un handler idempotente —el upsert de
    la ficha lo es— y a cambio dos organizaciones distintas que piden el mismo
    expediente siguen teniendo cada una SU job, que es lo que hace que
    ``GET /jobs/{id}`` pueda responder 404 por organización sin mentir.

    Raises:
        JobDesconocido: si el tipo no está declarado. Encolar un tipo que nadie
            sabe ejecutar dejaría una fila girando hasta agotar intentos.
        CuotaDeJobsExcedida: si la organización ya tiene
            :data:`MAX_JOBS_ACTIVOS_POR_ORG` jobs activos de un tipo de
            :data:`TIPOS_CON_CUOTA`. Se comprueba **después** de la
            deduplicación: repetir una petición ya en cola no gasta cupo.
    """
    declarado = TIPOS.get(tipo)
    if declarado is None:
        raise JobDesconocido(f"Tipo de job no declarado: {tipo!r}")

    if deduplicar and declarado.clave_dedupe:
        valor = payload.get(declarado.clave_dedupe)
        if valor is not None:
            existente = _repo.buscar_activo(
                tipo=tipo,
                campo=declarado.clave_dedupe,
                valor=str(valor),
                organization_id=organization_id,
                filtrar_organizacion=True,
            )
            if existente is not None:
                log.info("job_deduplicado", tipo=tipo, job_id=int(existente["id"]))
                return int(existente["id"])

    if organization_id is not None and tipo in TIPOS_CON_CUOTA:
        activos = _repo.contar_activos(tipo=tipo, organization_id=organization_id)
        if activos >= MAX_JOBS_ACTIVOS_POR_ORG:
            log.warning("job_cuota_excedida", tipo=tipo, organization_id=organization_id)
            raise CuotaDeJobsExcedida(
                f"Tu organización ya tiene {activos} trabajos de este tipo en cola. "
                "Espera a que terminen antes de encolar más."
            )

    job_id = _repo.insertar(
        tipo=tipo,
        payload_json=json.dumps(payload, ensure_ascii=False, default=str),
        organization_id=organization_id,
        run_after=run_after,
    )
    log.info("job_encolado", tipo=tipo, job_id=job_id, organization_id=organization_id)
    return job_id


def reportar_progreso(
    job_id: int,
    etapa: str,
    *,
    detalle: str | None = None,
    locked_by: str | None = None,
) -> None:
    """Anota la etapa en curso del job en ``resultado_json``. Fail-open."""
    try:
        _repo.actualizar_progreso(
            job_id,
            resultado_json=json.dumps({"etapa": etapa, "detalle": detalle}, ensure_ascii=False),
            locked_by=locked_by,
        )
    except Exception as exc:
        log.debug("job_progreso_no_guardado", job_id=job_id, etapa=etapa, error=str(exc)[:160])


def solicitar_despacho_de_eventos(motivo: str) -> int | None:
    """Pide una pasada del despachador del outbox. Devuelve el id del job o ``None``.

    Se llama **después** del commit de la mutación que escribió el evento: el
    evento ya está a salvo en ``domain_events``, así que esto solo adelanta su
    entrega. Por eso nunca lanza: si la cola no responde, el evento sale igual
    en el paso ``event_dispatch`` del siguiente cierre (ADR-027 §C).
    """
    try:
        return enqueue(TIPO_DESPACHO_EVENTOS, {"motivo": motivo}, deduplicar=False)
    except Exception as exc:
        log.warning("despacho_eventos_no_encolado", motivo=motivo, error=str(exc)[:200])
        return None


def claim(worker_id: str, *, tipos: tuple[str, ...] | None = None) -> Job | None:
    """Reclama un job para este consumidor, o ``None`` si no hay trabajo.

    ``tipos`` por defecto son los de :data:`TIPOS_A_DEMANDA`: el worker no toca
    los pasos programados (ADR-012). Pasar la tupla explícitamente es lo que
    hace el cierre de la pasada para consumir la suya.
    """
    fila = _repo.reclamar(
        worker_id=worker_id,
        tipos=tuple(TIPOS_A_DEMANDA) if tipos is None else tipos,
    )
    return _a_job(fila) if fila else None


def _medir_cierre(
    cierre: CierreJob | None, estado: str, reclamado: datetime | None = None
) -> dict[str, object]:
    """Anota el cierre de un intento en las métricas y devuelve sus campos de log.

    ``cierre`` es lo que devuelve el repositorio: el tipo, el ``run_after`` y
    el ``locked_at`` del intento y el ``NOW()`` del cierre, todo con el reloj
    del servidor. Espera: de ``run_after`` a la reclamación; duración: de la
    reclamación al cierre. Sin ``locked_at`` (cerrar un job que nadie reclamó) solo se
    cuenta.

    ``reclamado`` es el ``locked_at`` que traía el job al reclamarlo. El de la fila lo
    adelanta cada :func:`latido`: con él, un job largo solo mediría desde el último.
    """
    if cierre is None:
        return {}
    tipo = str(cierre["tipo"])
    campos: dict[str, object] = {"tipo": tipo}
    jobs_terminados_total.labels(tipo=tipo, estado=estado).inc()
    locked_at = reclamado or cierre["locked_at"]
    if locked_at is not None:
        espera = max(0.0, (locked_at - cierre["run_after"]).total_seconds())
        duracion = max(0.0, (cierre["ahora"] - locked_at).total_seconds())
        jobs_espera_segundos.labels(tipo=tipo).observe(espera)
        jobs_duracion_segundos.labels(tipo=tipo, estado=estado).observe(duracion)
        campos.update(espera_s=round(espera, 3), duracion_s=round(duracion, 3))
    return campos


def _cierre_perdido(job_id: int, worker_id: str | None) -> bool:
    """Registra que un cierre con dueño no se aplicó: el lock ya no era suyo."""
    if worker_id is None:
        return False
    log.warning("job_cierre_sin_lock", job_id=job_id, worker_id=worker_id)
    return True


def ack(
    job_id: int,
    resultado: dict[str, Any] | None = None,
    *,
    worker_id: str | None = None,
    reclamado: datetime | None = None,
) -> None:
    """Cierra el job como ``done`` con su resultado.

    Con ``worker_id`` el cierre solo se aplica si el job sigue reclamado por
    ese consumidor (ver la valla en ``db/repositories/jobs.py``). Quien lo ejecutó
    bajo :func:`latido` pasa su ``job.locked_at`` en ``reclamado`` (:func:`_medir_cierre`).
    """
    cierre = _repo.marcar_terminado(
        job_id,
        resultado_json=(
            None if resultado is None else json.dumps(resultado, ensure_ascii=False, default=str)
        ),
        locked_by=worker_id,
    )
    if cierre is None and _cierre_perdido(job_id, worker_id):
        return
    log.info("job_terminado", job_id=job_id, **_medir_cierre(cierre, "done", reclamado))


def fail(
    job_id: int,
    error: str,
    *,
    intentos: int,
    terminal: bool = False,
    worker_id: str | None = None,
    reclamado: datetime | None = None,
) -> JobEstado:
    """Registra el fallo: reintento con backoff, o ``failed`` definitivo.

    ``intentos`` es el contador que ya lleva la fila (se incrementó al
    reclamar), así que el tercer fallo de un job con ``JOBS_MAX_INTENTOS=3`` es
    terminal.

    ``terminal=True`` salta el backoff. Lo usa el cierre post-ingesta (S5.4):
    sus pasos corren dentro de un job de Actions con presupuesto de 55 minutos,
    así que esperar 30 s y 60 s para reintentar un paso roto se comería la
    ventana de los que aún no han corrido. Un paso fallido lo reintenta la
    pasada siguiente, cuatro horas después, que es el comportamiento que el
    cierre ya tenía.

    ``worker_id`` es la misma valla que en :func:`ack`: si el lock ya no es de
    quien falla, la fila no se toca y el estado devuelto es el que tenía que
    quedar, no el que quedó. ``reclamado``, también como allí.

    Returns:
        El estado en el que queda el job: ``"pending"`` o ``"failed"``.
    """
    if terminal or intentos >= jobs_max_intentos():
        cierre = _repo.marcar_fallido(job_id, error_detail=error, locked_by=worker_id)
        if cierre is None and _cierre_perdido(job_id, worker_id):
            return "failed"
        log.warning(
            "job_fallido_definitivo",
            job_id=job_id,
            intentos=intentos,
            error=error[:200],
            **_medir_cierre(cierre, "failed", reclamado),
        )
        return "failed"

    espera = jobs_backoff_base_segundos() * (2 ** max(0, intentos - 1))
    proximo = datetime.now(UTC) + timedelta(seconds=espera)
    cierre = _repo.reprogramar(job_id, error_detail=error, run_after=proximo, locked_by=worker_id)
    if cierre is None and _cierre_perdido(job_id, worker_id):
        return "pending"
    log.info(
        "job_reprogramado",
        job_id=job_id,
        intentos=intentos,
        espera_segundos=espera,
        **_medir_cierre(cierre, "reintento", reclamado),
    )
    return "pending"


def reclamar_caducados(
    *,
    ttl_segundos: int | None = None,
    max_intentos: int | None = None,
    worker_ids: list[str] | None = None,
) -> tuple[list[int], list[int]]:
    """Libera los jobs cuyo worker dejó de dar señales: ``(devueltos, fallidos)``.

    Los que aún tienen intentos vuelven a ``pending``; los que ya gastaron
    ``JOBS_MAX_INTENTOS`` quedan ``failed``. Es el único sitio donde se aplica
    el tope a un job que mata al proceso: :func:`fail` no llega a correr. Por
    eso también es aquí donde un indexado de adjunto agotado deja su adjunto en
    ``error`` (:func:`_agotar_adjunto`).

    Con ``worker_ids`` solo mira lo que reclamaron esos consumidores: es como un
    proceso que se para suelta lo suyo (``Worker.esperar``). El intento cuenta
    igual, y así el handler sabe que no es el primero.
    """
    filas = _repo.reclamar_caducados(
        ttl_segundos=jobs_lock_ttl_segundos() if ttl_segundos is None else ttl_segundos,
        max_intentos=jobs_max_intentos() if max_intentos is None else max_intentos,
        worker_ids=worker_ids,
    )
    devueltos = sorted(f["id"] for f in filas if f["estado"] == "pending")
    fallidos = sorted(f["id"] for f in filas if f["estado"] == "failed")
    for f in filas:
        estado = "failed" if f["estado"] == "failed" else "lock_caducado"
        jobs_terminados_total.labels(tipo=f["tipo"], estado=estado).inc()
    if devueltos:
        log.warning("jobs_lock_caducado_devueltos", ids=devueltos)
    if fallidos:
        log.error("jobs_lock_caducado_fallidos", ids=fallidos)
    for f in filas:
        if f["estado"] == "failed" and f["tipo"] in (
            TIPO_INDEXADO_ADJUNTO,
            TIPO_REVISION_DOCUMENTO,
        ):
            _agotar_adjunto(f["id"])
    return devueltos, fallidos


def _agotar_adjunto(job_id: int) -> None:
    """Deja en ``error`` el indexado o la revisión que murió en su último intento.

    Nunca lanza: la barrida ya liberó la cola, y un fallo aquí solo deja el
    adjunto «pendiente», que es como quedaba antes.
    """
    from services.memoria_organizacion import marcar_agotado
    from services.revision_oferta import marcar_agotada

    try:
        job = obtener(job_id)
        if job is None or job.organization_id is None:
            return
        cerrar = marcar_agotada if job.tipo == TIPO_REVISION_DOCUMENTO else marcar_agotado
        cerrar(int(job.payload["attachment_id"]), job.organization_id)
    except Exception:
        log.warning("adjunto_agotado_no_marcado", job_id=job_id, exc_info=True)


def obtener(job_id: int) -> Job | None:
    """Job por id, sin filtro de organización (lo aplica la ruta)."""
    fila = _repo.obtener(job_id)
    return _a_job(fila) if fila else None


def job_activo(tipo: str, *, campo: str, valor: str, anticipadas: bool = True) -> Job | None:
    """Job ``pending``/``running`` de ese tipo para ``campo=valor``, si lo hay.

    Es lo que lee ``GET …/ficha-pliego/estado``: el estado de la extracción es
    ahora una consulta a la cola y no una bandera en la caché del proceso, que
    era invisible desde cualquier otra instancia.

    Una ficha pedida por adelantado puede esperar un cuarto de hora y acabar omitida:
    con ``anticipadas=False`` solo cuenta cuando ya se está leyendo.
    """
    fila = _repo.buscar_activo(tipo=tipo, campo=campo, valor=valor, anticipadas=anticipadas)
    return _a_job(fila) if fila else None


def ejecutar(job: Job) -> dict[str, Any] | None:
    """Resuelve el handler declarado del tipo y lo ejecuta.

    El handler recibe el :class:`Job` entero —y no solo su payload— porque el
    resultado de alguno depende de su propio id: el PDF de exportación se
    guarda bajo una clave derivada del job, que es la que después publica
    ``resultado``. Las excepciones **se propagan**: quien decide entre reintento
    y ``failed`` es :func:`fail`, no el handler.
    """
    declarado = TIPOS.get(job.tipo)
    if declarado is None:
        raise JobDesconocido(f"Tipo de job no declarado: {job.tipo!r}")
    modulo_nombre, _, funcion_nombre = declarado.handler.partition(":")
    import importlib

    modulo = importlib.import_module(modulo_nombre)
    funcion: Callable[[Job], dict[str, Any] | None] = getattr(modulo, funcion_nombre)
    return funcion(job)


@contextmanager
def latido(job: Job, worker_id: str, *, intervalo_segundos: float | None = None) -> Iterator[None]:
    """Renueva el lock de ``job`` en un hilo mientras dura el bloque.

    El intervalo por defecto es un tercio del TTL: hacen falta dos latidos
    perdidos seguidos (BD caída un rato) para que la barrida lo dé por muerto.
    Si el proceso muere, el latido muere con él y el TTL vuelve a hacer su
    trabajo. Un fallo puntual al renovar no corta el handler: el siguiente
    latido lo reintenta.
    """
    intervalo = (
        max(1.0, jobs_lock_ttl_segundos() / 3) if intervalo_segundos is None else intervalo_segundos
    )
    parar = threading.Event()

    def _latir() -> None:
        while not parar.wait(intervalo):
            try:
                if not _repo.renovar_lock(job.id, worker_id=worker_id):
                    log.warning("job_lock_perdido", job_id=job.id, tipo=job.tipo)
                    return
            except Exception as exc:  # la BD puede caerse un momento; el próximo latido reintenta
                log.warning("job_latido_fallido", job_id=job.id, error=str(exc))

    hilo = threading.Thread(target=_latir, name=f"job-latido-{job.id}", daemon=True)
    hilo.start()
    try:
        yield
    finally:
        parar.set()
        hilo.join(timeout=5)


def procesar_uno(worker_id: str, *, tipos: tuple[str, ...] | None = None) -> Job | None:
    """Reclama, ejecuta y cierra un job. ``None`` si no había trabajo.

    Nunca lanza por un fallo del handler: el error se guarda en la fila, que es
    donde el usuario lo consulta. Sí propaga un fallo de la propia cola (BD
    caída), porque eso no es un job roto sino un consumidor que no puede seguir.
    """
    job = claim(worker_id, tipos=tipos)
    if job is None:
        return None
    try:
        with latido(job, worker_id):
            resultado = ejecutar(job)
    except Exception as exc:
        fail(
            job.id,
            f"{type(exc).__name__}: {exc}",
            intentos=job.intentos,
            terminal=isinstance(exc, JobSinReintento),
            worker_id=worker_id,
            reclamado=job.locked_at,
        )
        log.warning("job_handler_fallo", job_id=job.id, tipo=job.tipo, error=str(exc))
        return job
    ack(job.id, resultado, worker_id=worker_id, reclamado=job.locked_at)
    return job
