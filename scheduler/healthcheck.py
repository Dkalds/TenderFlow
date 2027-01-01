"""Healthcheck del pipeline.

Comprueba:
  1. La BD es accesible y tiene esquema correcto.
  2. Hubo al menos una extracción exitosa en las últimas N horas.
  3. No hay >K fallos abiertos (aún en reintento) en la DLQ.
    4. Al menos el 99% de adjudicaciones están enlazadas con una empresa.
    5. La vista `licitaciones_canonicas` —de la que lee la superficie pública
       entera— se refrescó hace poco y no ha encogido.
    6. Cada fuente registrada (`scraper.connectors.REGISTERED_SOURCES`) tuvo un
       run exitoso dentro de su propio `max_lag_hours`, distinguiendo «apagada
       a propósito» de «muerta» — y que tenga cursor y, si declara
       `max_antiguedad_dato_hours`, que siga avanzando: un run exitoso con la
       fuente congelada, o que nunca leyó nada, no es una fuente fresca.
    7. Ningún error de JavaScript del navegador ni de la API (`client_errors`)
       sigue ocurriendo después de haberse repetido.
    8. La cola de trabajo a demanda (`jobs`, ADR-028) se mueve: nada
       reclamable desde hace más de media hora ni con el lock caducado sin
       barrer.
    9. Ninguna convocatoria TED vigente que enlaza PLACSP lleva más de 72 h
       sin su expediente de PLACSP como pareja.
   10. Hay un simulacro de restauración bueno de hace 45 días o menos, y el
       vigía de turnos, si ha funcionado alguna vez, sigue haciéndolo.
   11. La última verificación de la cadena de auditoría (la hace la API a
       diario, ``scheduler/custodia.py``) salió íntegra y es reciente.
   12. Las reglas de watchlist se evalúan y sus correos salen a tiempo.

Salida:
  exit 0 → healthy
  exit 1 → warning (degraded)
  exit 2 → critical (unhealthy)

También imprime un JSON con el estado para consumirse vía dashboard o CI.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import json
import os
import re
import shutil
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

# Ensure project root is on sys.path when run as `python -m scheduler.healthcheck`
_project_root = str(Path(__file__).resolve().parent.parent)
if _project_root not in sys.path:
    sys.path.insert(0, _project_root)

from db import healthcheck as sql  # noqa: E402
from db import registros_mantenimiento as registros  # noqa: E402
from db import schema_revision, tamano_base  # noqa: E402
from db.database import init_db  # noqa: E402
from db.repositories.client_errors import (  # noqa: E402
    activos_desde as errores_activos,
)
from db.repositories.publico import estado_refresco_canonicas  # noqa: E402
from observability import AlertLevel, configure_logging, get_logger, notify  # noqa: E402
from observability.acciones_github import anotar  # noqa: E402
from observability.alerts import AVISO_OPERADOR, COOLDOWN_RECORDATORIO_DIARIO_S  # noqa: E402
from observability.errores import errores_repetidos  # noqa: E402
from observability.logging import redact_dsn  # noqa: E402
from observability.mailer import EVENTO_CORREO_FALLIDO  # noqa: E402
from scheduler.latido import enviar_latido  # noqa: E402
from scheduler.vigia_turnos import PARADO_TRAS  # noqa: E402
from shared.dates import instante_utc  # noqa: E402
from shared.fuentes import ESTADO_FUENTE_APAGADA  # noqa: E402

log = get_logger(__name__)

#: La conexión que abre ``db.healthcheck.en_transaccion``, que no está tipada
#: (``Iterator[Any]``). Un alias para no repetir el ``Any`` en cada bloque.
_Conexion = Any
#: Las partes del informe que va llenando cada bloque.
_Checks = list[dict[str, object]]
_Info = dict[str, object]

#: Caída relativa del corpus publicable que se considera anómala entre dos
#: refrescos consecutivos. El corpus solo crece salvo purga deliberada, así que
#: un 10% de pérdida ya no es ruido: es un umbral de sustancia mal tocado, un
#: lote de duplicados mal marcado o una fuente que dejó de ingerir.
_CAIDA_CANONICAS_MAX = 0.10


def _comprobar_vista_canonicas(
    c: _Conexion, stale_hours: int, checks: _Checks, warnings: list[str], info: _Info
) -> bool:
    """Antigüedad y tamaño del último refresco de la vista pública.

    Va en su propio ``try`` por el mismo motivo que sus vecinos: un check
    secundario no puede llevarse por delante el informe entero, y con
    ``connect()`` una consulta fallida deja la sesión abortada si no se hace
    ROLLBACK.

    Devuelve si la vista tiene corpus (``False`` si no se pudo medir): el check
    de silencio de ``ops_events`` lo necesita para no avisar en una base vacía.
    """
    try:
        estado = estado_refresco_canonicas(conn=c)
        con_datos = bool(estado["con_datos"])
        filas = list(estado["eventos"])
    except Exception as exc:
        # ROLLBACK obligatorio: `connect()` abre transacción, y una consulta
        # fallida dejaría abortado todo lo que viene después.
        with contextlib.suppress(Exception):
            c.rollback()
        info["canonicas_error"] = str(exc)[:200]
        # "No lo pude medir" no es "está mal", y tampoco puede tumbar el resto
        # del informe: mismo criterio que el check de resolución de empresas.
        warnings.append("canonicas_no_medida")
        checks.append({"name": "canonicas_frescas", "ok": True})
        return False

    if not filas:
        # Sin ningún refresco registrado.
        #
        # Con la vista VACÍA no hay nada que afirmar: es una base sin corpus
        # —un schema de test, un entorno recién creado— y avisar ahí sería
        # ruido que acaba desactivando el check.
        #
        # Con la vista LLENA es otra cosa: hay corpus publicándose y el job que
        # debería refrescarlo no ha dejado rastro ni una vez. Es exactamente el
        # estado que este check existe para no dejar pasar.
        info["canonicas_sin_registro"] = True
        if con_datos:
            warnings.append("canonicas_sin_registro_de_refresco")
        checks.append({"name": "canonicas_frescas", "ok": not con_datos})
        return con_datos

    ultimo = instante_utc(filas[0][0]) if filas[0][0] is not None else None
    if ultimo is None:
        ultimo = datetime.now(UTC) - timedelta(days=365)

    edad_horas = (datetime.now(UTC) - ultimo).total_seconds() / 3600
    n_actual = int(filas[0][1] or 0)
    info["canonicas"] = {
        "ultimo_refresco": filas[0][0],
        "edad_horas": round(edad_horas, 1),
        "filas": n_actual,
    }

    fresca = edad_horas <= stale_hours
    if not fresca:
        warnings.append(f"canonicas_stale:{edad_horas:.1f}h")
    checks.append({"name": "canonicas_frescas", "ok": fresca})

    # Un refresco que deja la vista vacía —o mucho más pequeña— no levanta
    # ninguna excepción: es exactamente la clase de fallo que hay que cazar
    # comparando, no observando.
    if n_actual == 0:
        warnings.append("canonicas_vacias")
        checks.append({"name": "canonicas_tamano", "ok": False})
        return con_datos
    if len(filas) > 1:
        n_previo = int(filas[1][1] or 0)
        cayo = n_previo > 0 and n_actual < n_previo * (1 - _CAIDA_CANONICAS_MAX)
        if cayo:
            warnings.append(f"canonicas_encogieron:{n_previo}->{n_actual}")
        checks.append({"name": "canonicas_tamano", "ok": not cayo})
    else:
        checks.append({"name": "canonicas_tamano", "ok": True})
    return con_datos


#: Horas que un fallo que no pide arreglo inmediato sigue saliendo como aviso
#: desde que el healthcheck lo vio por primera vez: una fuente opcional que se
#: pasa de su umbral, un lote que quedó colgado. Cubre más de una pasada del
#: cron de seis horas, y la huella del correo degradado
#: (:func:`_clave_aviso_degradado`) hace que salga un solo correo. Pasado ese
#: plazo, el caso sigue en ``info`` y en el panel de fuentes, pero deja de avisar.
VENTANA_AVISO_UNICO_HORAS = 24

#: Cuánto se recuerda que un fallo ya se vio desde la última vez que se vio
#: (``db.job_locks.visto_desde``). Más que cualquier hueco entre pasadas del
#: healthcheck: si se olvida mientras sigue igual, vuelve a avisar 24 h.
MEMORIA_AVISO_UNICO_S = 7 * 86_400

#: Horas en ``running`` a partir de las que un lote histórico (``bulk_YYYYMM``)
#: murió sin cerrar su fila: ``scrape-bulk.yml`` corta a las 4 h y un job de
#: Actions no pasa de 6.
LOTE_INTERRUMPIDO_HORAS = 12

#: Horas por delante de ahora a partir de las que un cursor está mal. Un día de
#: margen: hay fuentes con cursor sin hora o con la hora peninsular como UTC.
CURSOR_FUTURO_HORAS = 24


def _lag_horas(last_success_at: Any, momento: datetime) -> float | None:
    """Horas desde el último run exitoso; ``None`` si nunca hubo uno legible.

    «Nunca tuvo éxito» y «fecha ilegible» se colapsan al mismo valor a
    propósito: las dos significan «no puedo afirmar que esta fuente haya
    ingerido», y tratar la segunda como fresca sería inventarse un verde.
    """
    ultimo = instante_utc(last_success_at) if last_success_at else None
    return (momento - ultimo).total_seconds() / 3600 if ultimo else None


def comprobar_frescura_fuentes(
    repo: Any | None = None,
    *,
    ahora: datetime | None = None,
    visto_desde: Callable[..., str] | None = None,
) -> dict[str, Any]:
    """Frescura por fuente registrada, contra su propio ``max_lag_hours``.

    Hasta 2026-09 un conector podía llevar semanas muerto y el job de scraping
    salía verde: seis de los siete corren con ``continue-on-error: true``, así
    que su fallo no toca el exit code de nadie, y este healthcheck solo miraba
    el último ``extraction_run`` **global** — que el carril PLACSP mantiene
    fresco aunque las otras seis fuentes estén paradas.

    Cruza ``scraper.connectors.REGISTERED_SOURCES`` con
    ``source_ingestion_health`` y clasifica cada fuente:

    - ``atrasada``: hay registro pero el último run exitoso supera su umbral
      (o no hubo ninguno pese a existir la fila). **Avisa.** Una fuente
      ``opcional`` avisa solo durante :data:`VENTANA_AVISO_UNICO_HORAS`
      desde que se la vio atrasada con ese último éxito; luego queda en
      ``atrasadas_ya_avisadas``: que falte no rompe el producto, y la decisión
      (arreglarla o apagarla) se toma una vez. La ventana no se mide desde el último éxito: una
      opcional que vuelve de estar apagada y falla lleva meses «atrasada» y
      tiene que avisar igual.
    - ``apagada``: la fuente escribió ``status='disabled'`` — le falta su
      variable de entorno obligatoria y lo dijo. No avisa.
    - ``sin_registro``: no hay fila. Avisa salvo que la fuente sea
      ``opcional``: repetir cada seis horas que algo nunca se configuró es el
      ruido que acaba desactivando el check.
    - ``sin_datos_nuevos``: los runs terminan bien, pero el cursor de la fuente
      —el ``last_seen_updated`` de ``ingestion_cursors``— lleva más horas
      parado que su ``max_antiguedad_dato_hours``. **Avisa.** Es el caso que
      ``atrasada`` no puede ver: desde el 2026-09-08 el feed ATOM de PLACSP no
      publicó ni una entrada nueva, cada pasada terminó en ``success`` con 0
      avisos y la fuente figuró como «fresca» durante 16 días. La antigüedad
      solo se mide en las fuentes que declaran el umbral, y un cursor ilegible
      cuenta como parado, por lo mismo que en :func:`_lag_horas`. Un cursor
      **futuro** (:data:`CURSOR_FUTURO_HORAS`) avisa en todas: deja atrás lo
      que se publique hasta esa fecha. Un cursor **ausente** avisa en todas: runs exitosos sin un solo aviso leído jamás
      son una fuente que no produce (``euskadi_rss`` hasta el 2026-12-01, en
      ``success`` con ``fetched=0``). No hace ruido en las fuentes de
      descubrimiento: su cursor avanza con cada aviso leído, pase o no el
      filtro tecnológico.

    Los lotes históricos (``bulk_YYYYMM``, ``<conector>_bulk_YYYYMM``) no
    tienen frescura que medir. Lo único que se mira de ellos es que no se queden
    en ``running``: más de :data:`LOTE_INTERRUMPIDO_HORAS` es una pasada que
    murió y dejó el mes a medias. Avisa como ``lotes_interrumpidos`` durante
    :data:`VENTANA_AVISO_UNICO_HORAS` desde que se vio y luego queda en
    ``lotes_interrumpidos_ya_avisados`` (``bulk_202611``, colgado desde el
    2026-11-10, no salía en ningún aviso).

    Las fuentes con ``estado == "fuera_de_alcance"`` (T7/D16) no se miden ni
    aparecen en el detalle: están declaradas fuera del producto en
    `/cobertura`, así que exigirles frescura sería alertar de que no hacen lo
    que se decidió que no hicieran.

    Args:
        repo: Repositorio de salud. Inyectable para probar sin BD; por defecto
            ``SourceHealthRepository``.
        ahora: Momento de referencia (UTC). Inyectable por lo mismo.
        visto_desde: Memoria de «cuándo se vio por primera vez» de los avisos
            de una vez. Inyectable por lo mismo; por defecto
            ``db.job_locks.visto_desde``.

    Returns:
        Dict con ``atrasadas``, ``atrasadas_ya_avisadas``, ``apagadas``,
        ``sin_registro``, ``sin_datos_nuevos``, ``lotes_interrumpidos``,
        ``lotes_interrumpidos_ya_avisados`` y ``fuentes`` (detalle por fuente:
        umbrales, lags medidos y estado reportado).
    """
    from scraper.connectors import REGISTERED_SOURCES

    if repo is None:
        from db.repositories.source_health import SourceHealthRepository

        repo = SourceHealthRepository()

    from db.job_locks import visto_desde as visto_en_bd

    marcar = visto_desde or visto_en_bd
    momento = ahora or datetime.now(UTC)
    filas = {str(fila.get("source")): fila for fila in repo.list_health()}

    def avisa(clave: str) -> bool:
        """¿Está ``clave`` dentro de su ventana desde la primera vez que se vio?"""
        desde = instante_utc(
            marcar(f"healthcheck:{clave}", ttl_seconds=MEMORIA_AVISO_UNICO_S, holder="healthcheck")
        )
        return desde is None or momento - desde <= timedelta(hours=VENTANA_AVISO_UNICO_HORAS)

    atrasadas: list[str] = []
    atrasadas_ya_avisadas: list[str] = []
    apagadas: list[str] = []
    sin_registro: list[str] = []
    sin_datos_nuevos: list[str] = []
    detalle: dict[str, Any] = {}

    for fuente in REGISTERED_SOURCES:
        if fuente.estado == "fuera_de_alcance":
            continue

        entrada: dict[str, Any] = {
            "max_lag_hours": fuente.max_lag_hours,
            "opcional": fuente.opcional,
        }
        detalle[fuente.source_id] = entrada
        fila = filas.get(fuente.source_id)

        if fila is None:
            entrada["estado"] = "sin_registro"
            if not fuente.opcional:
                sin_registro.append(fuente.source_id)
            continue

        estado = str(fila.get("status") or "")
        entrada["status"] = estado
        if estado == ESTADO_FUENTE_APAGADA:
            entrada["estado"] = "apagada"
            apagadas.append(fuente.source_id)
            continue

        lag = _lag_horas(fila.get("last_success_at"), momento)
        entrada["lag_hours"] = None if lag is None else round(lag, 1)
        if lag is None or lag > fuente.max_lag_hours:
            # Un run que no termina tapa cualquier otra lectura: es lo primero
            # que hay que arreglar, y medir el dato encima sería ruido.
            entrada["estado"] = "atrasada"
            # Sin fecha de éxito no hay con qué fechar el fallo: avisa siempre.
            ya_avisada = (
                fuente.opcional
                and lag is not None
                and not avisa(f"fuente_atrasada:{fuente.source_id}:{fila['last_success_at']}")
            )
            (atrasadas_ya_avisadas if ya_avisada else atrasadas).append(fuente.source_id)
            continue

        umbral_dato = fuente.max_antiguedad_dato_hours
        # `last_seen_updated` es el cursor vivo; `cursor_value`, la foto que dejó
        # el último run al terminar. Coinciden salvo carrera con un run en curso.
        cursor = fila.get("last_seen_updated") or fila.get("cursor_value")
        if not cursor:
            # Runs exitosos sin un solo aviso leído jamás: la fuente no produce.
            entrada["antiguedad_dato_hours"] = None
            entrada["estado"] = "sin_datos_nuevos"
            sin_datos_nuevos.append(fuente.source_id)
            continue
        antiguedad = _lag_horas(cursor, momento)
        if antiguedad is not None and antiguedad < -CURSOR_FUTURO_HORAS:
            entrada["antiguedad_dato_hours"] = round(antiguedad, 1)
            entrada["estado"] = "sin_datos_nuevos"
            sin_datos_nuevos.append(fuente.source_id)
            continue
        if umbral_dato is not None:
            entrada["max_antiguedad_dato_hours"] = umbral_dato
            entrada["antiguedad_dato_hours"] = None if antiguedad is None else round(antiguedad, 1)
            if antiguedad is None or antiguedad > umbral_dato:
                entrada["estado"] = "sin_datos_nuevos"
                sin_datos_nuevos.append(fuente.source_id)
                continue

        entrada["estado"] = "fresca"

    from services.source_health import LOTE_HISTORICO_RE

    lotes_interrumpidos: list[str] = []
    lotes_ya_avisados: list[str] = []
    for source, fila in filas.items():
        if not LOTE_HISTORICO_RE.search(source) or fila.get("status") != "running":
            continue
        horas = _lag_horas(fila.get("last_started_at"), momento)
        if horas is None or horas <= LOTE_INTERRUMPIDO_HORAS:
            continue
        nuevo = avisa(f"lote_interrumpido:{source}:{fila['last_started_at']}")
        (lotes_interrumpidos if nuevo else lotes_ya_avisados).append(source)

    return {
        "atrasadas": atrasadas,
        "atrasadas_ya_avisadas": atrasadas_ya_avisadas,
        "apagadas": apagadas,
        "sin_registro": sin_registro,
        "sin_datos_nuevos": sin_datos_nuevos,
        "lotes_interrumpidos": lotes_interrumpidos,
        "lotes_interrumpidos_ya_avisados": lotes_ya_avisados,
        "fuentes": detalle,
    }


def _incorporar_frescura_fuentes(checks: _Checks, warnings: list[str], info: _Info) -> None:
    """Ejecuta el chequeo de frescura por fuente y lo vuelca en el informe.

    En su propio ``try`` por el mismo motivo que sus vecinos: un check
    secundario no puede llevarse por delante el informe entero.
    """
    try:
        resultado = comprobar_frescura_fuentes()
    except Exception as exc:
        info["fuentes_frescura_error"] = str(exc)[:200]
        warnings.append("fuentes_frescura_no_medida")
        checks.append({"name": "fuentes_frescas", "ok": True})
        return

    info["fuentes_frescura"] = resultado
    # `.get`: quien sustituya `comprobar_frescura_fuentes` (un test, un doble)
    # puede no traer la clave, y un check secundario no tumba el informe.
    sin_datos_nuevos = list(resultado.get("sin_datos_nuevos", []))
    problemas = [*resultado["atrasadas"], *resultado["sin_registro"], *sin_datos_nuevos]
    warnings.extend(f"fuente_atrasada:{s}" for s in resultado["atrasadas"])
    warnings.extend(f"fuente_sin_registro:{s}" for s in resultado["sin_registro"])
    warnings.extend(f"fuente_sin_datos_nuevos:{s}" for s in sin_datos_nuevos)
    checks.append({"name": "fuentes_frescas", "ok": not problemas})
    lotes = list(resultado.get("lotes_interrumpidos", []))
    warnings.extend(f"lote_interrumpido:{s}" for s in lotes)
    checks.append({"name": "lotes_terminados", "ok": not lotes})

    if problemas:
        congeladas = (
            f" Sin datos nuevos aunque el run termine bien: {', '.join(sin_datos_nuevos)}."
            if sin_datos_nuevos
            else ""
        )
        try:
            notify(
                # PLACSP es el corpus, no un complemento: parada no es un aviso más.
                AlertLevel.CRITICAL if "placsp" in problemas else AlertLevel.WARN,
                f"Ingesta: {len(problemas)} fuente(s) sin datos frescos",
                # Una vez y luego a diario mientras no cambie qué fuentes: salía en
                # cada pasada (57 correos iguales del 2026-11-18 al 12-01) y es el
                # ruido entre el que se perdió el crítico de `schema_behind`.
                dedup_key=(
                    f"ingesta_fuentes:{','.join(sorted(resultado['atrasadas']))}"
                    f"|{','.join(sorted(resultado['sin_registro']))}"
                    f"|{','.join(sorted(sin_datos_nuevos))}"
                ),
                cooldown_s=COOLDOWN_RECORDATORIO_DIARIO_S,
                body=(
                    "Fuentes fuera de su SLA de frescura (umbrales en "
                    "scraper/connectors/REGISTERED_SOURCES): "
                    f"{', '.join(problemas)}.{congeladas}"
                ),
                atrasadas=resultado["atrasadas"],
                sin_registro=resultado["sin_registro"],
                sin_datos_nuevos=sin_datos_nuevos,
                apagadas=resultado["apagadas"],
            )
        except Exception:
            log.debug("fuentes_frescura_notify_failed")


def _pantalla(ruta: object) -> str:
    """La ruta de una página sin los segmentos que identifican algo: ``/detalle/…``."""
    return re.sub(r"[^/]*[^/a-z-][^/]*", "…", str(ruta or "")) or "?"


def _incorporar_errores_de_frontend(
    checks: _Checks,
    warnings: list[str],
    info: _Info,
    *,
    horas: int,
    min_ocurrencias: int,
    de_la_api: bool = False,
) -> None:
    """Vuelca en el informe los errores de JavaScript que siguen ocurriendo.

    Un error activo y repetido entra aquí como aviso, y con él en el correo de
    estado degradado. ``de_la_api`` hace lo mismo con los fallos de la API, que
    comparten tabla (``client_errors``) y llevan sus propios códigos: los arregla
    otra persona y no pueden quedar tapados por los del navegador.

    De los del navegador, el informe lleva la pantalla y las veces. El mensaje se
    lee en ``/ops``.

    En su propio ``try`` como sus vecinos: un check secundario no puede llevarse
    por delante el informe entero.
    """
    origen = "errores_api" if de_la_api else "client_errors"
    try:
        desde = (datetime.now(UTC) - timedelta(hours=horas)).isoformat()
        activos, top = errores_activos(
            desde=desde,
            min_ocurrencias=min_ocurrencias,
            fuente="api" if de_la_api else "navegador",
        )
    except Exception as exc:
        info[f"{origen}_error"] = str(exc)[:200]
        warnings.append(f"{origen}_no_medido")
        checks.append({"name": f"{origen}_sin_actividad", "ok": True})
        return

    if not de_la_api:
        top = [
            {k: _pantalla(v) if k == "ruta" else v for k, v in error.items() if k != "mensaje"}
            for error in top
        ]
    info[origen] = {"ventana_horas": horas, "activos": activos, "top": top}
    if activos:
        warnings.append(f"{origen}_activos:{activos}")
        # El correo solo lleva los valores planos de `info`: sin esta línea
        # diría «hay un error» y obligaría a ir a la BD a ver cuál.
        peor = top[0]
        partes = (peor.get("mensaje"), peor.get("ruta") or "?", f"{peor.get('ocurrencias')} veces")
        info[f"{origen}_top"] = " · ".join(parte for parte in partes if parte)
    checks.append({"name": f"{origen}_sin_actividad", "ok": not activos})


#: Minutos que un job a demanda puede esperar reclamable antes de contar como
#: atascado. Con el consumidor vivo la espera es de segundos (sondea cada 5 s)
#: o de lo que tarde la cola por delante; media hora sin moverse es un
#: consumidor parado o una cola que ya no da abasto.
JOBS_ATASCO_MINUTOS = 30


def _incorporar_cola_jobs(checks: _Checks, warnings: list[str], info: _Info) -> None:
    """Avisa de la cola a demanda (ADR-028) que nadie está moviendo.

    Del 14 de septiembre al 1 de octubre de 2026 los ``ficha_pliego`` se
    encolaron sin consumidor —el worker nunca arrancó— y nada avisó: la pestaña
    Pliego decía «Extrayendo…» para siempre (ADR-028 §G). Este bloque es el
    aviso que faltaba: jobs reclamables desde hace más de
    :data:`JOBS_ATASCO_MINUTOS` o ``running`` con el lock caducado sin barrer.

    Solo los tipos a demanda. Los pasos del cierre los consume el job de
    Actions dentro de su propia pasada: si muere a mitad, sus restos esperan a
    la pasada siguiente, que los descarta y lo avisa
    (``scheduler.pipeline_cierre``). Los ``failed`` no entran: ya los cuentan
    ``jobs_terminados_total`` y la vista Ejecuciones de Ops.
    """
    from config.settings import jobs_lock_ttl_segundos
    from db.repositories.jobs import JobsRepository
    from services.jobs import TIPOS_A_DEMANDA

    try:
        atascados = JobsRepository().atascados(
            tipos=tuple(TIPOS_A_DEMANDA),
            espera_segundos=JOBS_ATASCO_MINUTOS * 60,
            ttl_segundos=jobs_lock_ttl_segundos(),
        )
    except Exception as exc:
        info["jobs_atascados_error"] = str(exc)[:200]
        warnings.append("jobs_atascados_no_medido")
        checks.append({"name": "jobs_cola_a_demanda_al_dia", "ok": True})
        return

    total = sum(f["pendientes"] + f["sin_barrer"] for f in atascados)
    if total:
        warnings.append(f"jobs_atascados:{total}")
        # Plano y no dict: el correo solo lleva los valores planos de `info`.
        info["jobs_atascados"] = ", ".join(
            f"{f['tipo']}: {f['pendientes']} sin reclamar, {f['sin_barrer']} con lock "
            f"caducado, el más antiguo hace {f['mas_antiguo_s'] // 60} min"
            for f in atascados
        )
    checks.append({"name": "jobs_cola_a_demanda_al_dia", "ok": not total})


#: Tasa de rebotes permanentes y quejas en 24 h que avisa. Es el umbral con el
#: que un ESP empieza a revisar la cuenta (Postmark la suspende por encima).
CORREO_TASA_MAX = 0.02
#: Y cuántos hacen falta para mirarla: con decenas de correos al día, un solo
#: rebote ya pasa del 2 % y no dice nada de la reputación del remitente.
CORREO_MIN_INCIDENCIAS = 3


def _incorporar_rebotes_de_correo(checks: _Checks, warnings: list[str], info: _Info) -> None:
    """Avisa si rebota o se queja demasiada gente (``email_eventos``, v215).

    Se mide en la base y no con ``email_bounces_total``: los resúmenes salen de
    jobs de GitHub Actions, cuyo proceso muere sin que Prometheus lo vea.
    """
    from db.email_supresion import recuento_de_eventos

    try:
        n = recuento_de_eventos(24)
    except Exception as exc:
        info["correo_rebotes_error"] = str(exc)[:200]
        warnings.append("correo_rebotes_no_medido")
        checks.append({"name": "correo_rebotes_bajo_umbral", "ok": True})
        return
    malos = n.get("rebote", 0) + n.get("queja", 0)
    # `max`: un rebote que llega hoy de un envío de ayer no puede dar más del 100 %.
    tasa = malos / max(n.get("enviado", 0), malos, 1)
    alta = malos >= CORREO_MIN_INCIDENCIAS and tasa > CORREO_TASA_MAX
    if alta:
        warnings.append("correo_rebotes_altos")
        info["correo_rebotes"] = (
            f"{n.get('rebote', 0)} rebotes y {n.get('queja', 0)} quejas "
            f"sobre {n.get('enviado', 0)} envíos en 24 h"
        )
    checks.append({"name": "correo_rebotes_bajo_umbral", "ok": not alta})


#: Días sin una verificación terminada de la cadena antes de avisar. La cadencia
#: es diaria; tres dejan sitio a un día de Actions perdido y a los reintentos.
AUDITORIA_SIN_VERIFICAR_DIAS = 3


def _incorporar_auditoria(
    checks: _Checks, warnings: list[str], errors: list[str], info: _Info
) -> None:
    """Enseña la última verificación de la cadena de auditoría (job ``custodia``).

    Rota es crítico y lo sigue siendo en cada chequeo hasta que una verificación
    la dé por íntegra; una alterada de verdad no se arregla sola, y se sale
    reconociéndola (``db.audit.reconocer_rotura``, playbook §8). Sin ningún job
    encolado no se dice nada: es una instalación que aún no ha hecho su primer cierre.
    """
    from db.repositories.jobs import JobsRepository
    from services.jobs import TIPO_CUSTODIA

    try:
        jobs = JobsRepository().ultimos(TIPO_CUSTODIA)
        ultimo = next((j for j in jobs if j["estado"] == "done"), None)
        resultado = json.loads((ultimo["resultado_json"] if ultimo else None) or "{}")
    except Exception as exc:
        info["auditoria_error"] = redact_dsn(str(exc))[:200]
        warnings.append("auditoria_no_medida")
        checks.append({"name": "auditoria_integra", "ok": True})
        return
    if not jobs:
        info["auditoria"] = "sin verificar todavía"
        return

    if "error" in (resultado.get("secretos") or {}):
        warnings.append("secretos_edad_api_sin_medir")
        info["secretos_edad_api_error"] = resultado["secretos"]["error"]
    if (resultado.get("auditoria") or {}).get("apagada"):
        info["auditoria"] = "verificación apagada (AUDITORIA_VERIFICACION_ENABLED)"
        return

    alguna_rota = False
    # La general y la del MCP. Un resultado sin la segunda es de antes de v232.
    for clave in ("auditoria", "auditoria_mcp"):
        auditoria = resultado.get(clave)
        if auditoria is None:
            continue
        if "purga_error" in auditoria:
            warnings.append(f"{clave}_purga_fallida")
            info[f"{clave}_purga_error"] = auditoria["purga_error"]
        rota = auditoria.get("valid") is False
        if rota:
            alguna_rota = True
            fila = auditoria.get("first_tampered_id")
            errors.append(f"{clave}_rota:{fila if fila is not None else 'cabecera'}")
        if ultimo:
            desde = auditoria.get("reconocida_hasta")
            info[clave] = (
                f"{'ROTA' if rota else 'íntegra'}, {auditoria.get('checked')} filas, "
                f"{ultimo['updated_at'].isoformat(timespec='minutes')}"
                + (f", desde la rotura reconocida en la fila {desde}" if desde is not None else "")
            )
    limite = datetime.now(UTC) - timedelta(days=AUDITORIA_SIN_VERIFICAR_DIAS)
    if not alguna_rota and (ultimo["updated_at"] if ultimo else jobs[-1]["created_at"]) < limite:
        warnings.append("auditoria_sin_verificar")
    checks.append({"name": "auditoria_integra", "ok": not alguna_rota})


def _incorporar_secretos_de_actions(warnings: list[str], info: dict[str, object]) -> None:
    """Avisa si ``secretos.yml`` dejó de correr: es quien avisa de lo vencido y rota el smoke.

    Sin ninguna medida no dice nada: aún no ha corrido o falta la migración.
    """
    from config import settings
    from db.repositories.secretos_huellas import edades

    if not settings.SECRETOS_EDAD_ENABLED:
        return
    try:
        vistas = [e["comprobada_en"] for e in edades() if e["plano"] == "actions"]
    except Exception as exc:
        info["secretos_edad_actions_error"] = redact_dsn(str(exc))[:200]
        warnings.append("secretos_edad_actions_no_medido")
        return
    if vistas and max(vistas) < datetime.now(UTC) - timedelta(days=AUDITORIA_SIN_VERIFICAR_DIAS):
        warnings.append("secretos_edad_actions_sin_medir")
        info["secretos_edad_actions_medida"] = max(vistas).isoformat(timespec="minutes")


#: Horas que un aviso TED con enlace a PLACSP puede esperar su expediente. Del
#: 2026-10-01 al 11-23, de 327 emparejados el que más tardó fueron 47 h.
TED_ESPERA_PLACSP_HORAS = 72


def _incorporar_ted_esperando_placsp(checks: _Checks, warnings: list[str], info: _Info) -> None:
    """Avisa de las convocatorias TED que siguen sin su expediente de PLACSP.

    Sin él la ficha no tiene lotes ni criterios, y desde 2026-11-04 tampoco
    pliegos. Pasadas :data:`TED_ESPERA_PLACSP_HORAS` hay dos casos con remedio
    distinto (runbook ``observability-alerts.md`` §7.5): el expediente no está
    en la BD (``ted_esperando_placsp``: la entry no volverá por el ATOM y la
    trae el reproceso, cuyo comando va en el informe) o está y no se emparejó
    (``ted_placsp_sin_emparejar``: el reproceso se lo saltaría).
    """
    from db.repositories import dedupe as dedupe_repo

    ahora = datetime.now(UTC)
    antes_de = (ahora - timedelta(hours=TED_ESPERA_PLACSP_HORAS)).isoformat()
    try:
        filas = dedupe_repo.ted_esperando_placsp(antes_de)
    except Exception as exc:
        info["ted_esperando_placsp_error"] = str(exc)[:200]
        warnings.append("ted_esperando_placsp_no_medido")
        checks.append({"name": "ted_con_expediente_placsp", "ok": True})
        return

    # Plano: el correo solo lleva los valores planos de `info`.
    faltan = [f for f in filas if not f["en_bd"]]
    if faltan:
        warnings.append(f"ted_esperando_placsp:{len(faltan)}")
        info["ted_esperando_placsp"] = ", ".join(f["id_externo"] for f in faltan[:10])
        # PLACSP publica el expediente antes que TED: desde el mes anterior al
        # aviso más antiguo hasta el actual, que es donde caen las re-emisiones.
        fechas = [str(f["fecha_publicacion"]) for f in faltan if f["fecha_publicacion"]]
        hasta = ahora.strftime("%Y-%m")
        desde = hasta
        if fechas:
            anio, mes = int(min(fechas)[:4]), int(min(fechas)[5:7])
            desde = f"{anio - 1}-12" if mes == 1 else f"{anio}-{mes - 1:02d}"
        info["ted_esperando_placsp_reproceso"] = (
            f"python -m scraper.reproceso_ted --desde {desde} --hasta {hasta} --aplicar"
        )
    sin_emparejar = [f["id_externo"] for f in filas if f["en_bd"]]
    if sin_emparejar:
        warnings.append(f"ted_placsp_sin_emparejar:{len(sin_emparejar)}")
        info["ted_placsp_sin_emparejar"] = ", ".join(sin_emparejar[:10])
    checks.append({"name": "ted_con_expediente_placsp", "ok": not filas})


#: Horas que un pliego extraído puede esperar a ser buscable: dos noches del lote
#: (``pliegos.yml``), para que una pasada fallida no avise sola.
PLIEGOS_SIN_TROCEAR_HORAS = 48


def _incorporar_pliegos_sin_trocear(checks: _Checks, warnings: list[str], info: _Info) -> None:
    """Avisa de los pliegos de expedientes abiertos que el buscador no ve.

    Del 28 de septiembre al 25 de diciembre de 2026 nada de lo descargado llegó
    a ``documento_chunks`` y todas las pasadas salieron en verde: el lote hacía
    su cupo, siempre con lo más antiguo de la cola.
    """
    from db.repositories.documentos import DocumentosRepository

    antes_de = (datetime.now(UTC) - timedelta(hours=PLIEGOS_SIN_TROCEAR_HORAS)).isoformat()
    try:
        total = DocumentosRepository().abiertos_sin_trocear(antes_de)
    except Exception as exc:
        info["pliegos_sin_trocear_error"] = str(exc)[:200]
        warnings.append("pliegos_sin_trocear_no_medido")
        checks.append({"name": "pliegos_abiertos_buscables", "ok": True})
        return
    if total:
        warnings.append(f"pliegos_sin_trocear:{total}")
    checks.append({"name": "pliegos_abiertos_buscables", "ok": not total})


#: Horas que un aviso puede esperar según su frecuencia, para sus dos mitades:
#: evaluar la regla y enviar el correo. El diario encolado justo después del
#: envío de las 6 sale mañana, como tarde a las 21: 39 h.
AVISOS_ATRASADOS_HORAS = {"inmediatas": 24, "diarias": 40, "semanales": 8 * 24}


def limites_de_avisos(ahora: datetime) -> dict[str, str]:
    """Desde cuándo está atrasado un aviso sin salir, por frecuencia (ISO)."""
    return {
        frecuencia: (ahora - timedelta(hours=horas)).isoformat()
        for frecuencia, horas in AVISOS_ATRASADOS_HORAS.items()
    }


def _incorporar_avisos_atrasados(checks: _Checks, warnings: list[str], info: _Info) -> None:
    """Avisa si las alertas no se evalúan o sus correos no salen, sea cual sea la causa.

    Mide el resultado y no los errores: el 2026-12-29 no falló nada, solo que
    ninguna pasada cayó en la ventana de envío, y nadie recibió el resumen. Un
    día perdido suelto puede no llegar al plazo; dos seguidos, siempre.
    """
    from db.repositories.watchlist import WatchlistRepository
    from db.repositories.watchlist_rules import reglas_sin_evaluar

    limites = limites_de_avisos(datetime.now(UTC))
    try:
        reglas = reglas_sin_evaluar(**limites)
        resumenes = WatchlistRepository().digests_sin_enviar(**limites).atrasados
    except Exception as exc:
        info["avisos_atrasados_error"] = str(exc)[:200]
        warnings.append("avisos_atrasados_no_medido")
        checks.append({"name": "avisos_entregados", "ok": True})
        return
    if reglas:
        warnings.append(f"reglas_sin_evaluar:{reglas}")
    if resumenes:
        warnings.append(f"resumenes_sin_enviar:{resumenes}")
    checks.append({"name": "avisos_entregados", "ok": not (reglas or resumenes)})


def _incorporar_infraestructura(c: _Conexion, checks: _Checks, info: _Info) -> None:
    """Tamaño de la BD y recuento de licitaciones: la BD se puede leer."""
    # Tamaño real de la BD. Antes se leía el tamaño del fichero SQLite
    # local, que con Postgres en producción era siempre 0 (ADR-021).
    try:
        info["db_size_bytes"] = sql.tamano_bd(c)
    except Exception:
        # ROLLBACK, como en los demás bloques: sin él, la transacción queda
        # abortada y el recuento de licitaciones de justo debajo —que no
        # captura nada— tumbaba el healthcheck entero con
        # InFailedSqlTransaction.
        with contextlib.suppress(Exception):
            c.rollback()
        info["db_size_bytes"] = 0

    t0 = time.monotonic()
    total, total_estimado = sql.contar_licitaciones(c)
    info["last_query_ms"] = round((time.monotonic() - t0) * 1000, 2)
    info["licitaciones_total"] = total
    info["licitaciones_total_estimado"] = total_estimado
    checks.append({"name": "db_readable", "ok": True})


def _incorporar_ultima_ingesta(
    c: _Conexion,
    checks: _Checks,
    warnings: list[str],
    info: _Info,
    errors: list[str],
    *,
    freshness_hours: int,
    dlq_threshold: int,
) -> None:
    """Último ``extraction_run`` (fresco y sin error) y entradas pendientes en la DLQ."""
    last_run = sql.ultimo_extraction_run(c)
    run_ok = True
    if last_run is None:
        errors.append("sin_runs_registrados")
        run_ok = False
    else:
        info["last_run"] = {
            "run_id": last_run[0],
            "started_at": last_run[1],
            "status": last_run[2],
            "months_ok": last_run[3],
            "months_failed": last_run[4],
        }
        started = instante_utc(last_run[1])
        if started is None:
            started = datetime.now(UTC) - timedelta(days=365)
        age = datetime.now(UTC) - started
        info["last_run_age_hours"] = round(age.total_seconds() / 3600, 1)
        if age > timedelta(hours=freshness_hours):
            warnings.append(f"last_run_stale:{info['last_run_age_hours']}h")
            run_ok = False
        if last_run[2] == "error":
            errors.append(f"last_run_failed:{last_run[0]}")
            run_ok = False
    checks.append({"name": "last_run_fresh", "ok": run_ok})

    # El umbral mide la cola que se sigue reintentando. Una agotada ya avisó una
    # vez al agotarse (`scheduler.dlq_retry`); contarla aquí la repetía en cada
    # pasada hasta que alguien la descartara (2026-12-01: 58 de 59, de julio).
    abiertas, agotadas = sql.dlq_sin_resolver(c)
    info["dlq_unresolved"] = abiertas + agotadas
    info["dlq_abiertas"] = abiertas
    info["dlq_agotadas"] = agotadas
    dlq_ok = abiertas < dlq_threshold
    if not dlq_ok:
        warnings.append(f"dlq_above_threshold:{abiertas}")
    checks.append({"name": "dlq_below_threshold", "ok": dlq_ok})


#: Ventana del aviso de filas sin sombra de fecha: lo escrito en estos días.
#: Lo anterior a ``v159`` (2026-10-25) lo cubre el backfill, no este aviso.
SOMBRA_FECHA_DIAS = 7


def _incorporar_sombra_fecha(
    c: _Conexion, checks: _Checks, warnings: list[str], info: _Info
) -> None:
    """Avisa de licitaciones recientes escritas sin ``fecha_extraccion_ts``.

    Las escribió un camino que no es ``db/upsert.py`` (SQL a mano, un escritor
    que no escribe las sombras): sin sombra, la lectura tipada
    (``FECHAS_TS_LECTURA``) las ordena por la conversión del texto y la
    verificación del backfill no sale en cero. El 2026-11-22 fueron 701
    negativos del entrenamiento SAP (``db.semillas.insertar_negativos``, ya
    corregido). Remedio en el runbook ``observability-alerts.md`` §7.6.
    """
    desde = (datetime.now(UTC) - timedelta(days=SOMBRA_FECHA_DIAS)).date().isoformat()
    try:
        filas, ejemplo = sql.licitaciones_sin_sombra_fecha(c, desde)
    except Exception as exc:
        with contextlib.suppress(Exception):
            c.rollback()
        info["sombra_fecha_error"] = str(exc)[:200]
        warnings.append("sombra_fecha_no_medida")
        checks.append({"name": "sombra_fecha_extraccion", "ok": True})
        return
    if filas:
        warnings.append(f"licitaciones_sin_sombra_fecha:{filas}")
        info["licitaciones_sin_sombra_fecha_ejemplo"] = ejemplo
    checks.append({"name": "sombra_fecha_extraccion", "ok": not filas})


def _incorporar_resolucion_empresas(
    c: _Conexion, checks: _Checks, warnings: list[str], info: _Info
) -> None:
    """Cobertura de la resolución de empresas sobre ``adjudicaciones``."""
    # Cobertura de resolución de empresas. Va en su propio try/except (mismo
    # patrón que ops_events y job_locks más abajo) porque es la parte más
    # cara del healthcheck: dos recorridos completos de `adjudicaciones` —
    # uno de ellos agrupa las filas sin resolver por identidad y las
    # normaliza en Python. Si cruza el statement_timeout, un check
    # secundario no puede llevarse por delante el informe entero: eso es lo
    # que pasó con el COUNT(*) de licitaciones (ver _contar_licitaciones).
    try:
        empresa_total, empresa_linked = sql.adjudicaciones_enlazadas(c)
        from db.empresas import filas_en_revision, identidades_sin_resolver, pending_review_keys
        from services.normalization import normalize_company, normalize_nif

        # En SQL lo que ya tiene identidad normalizada (v191); en Python solo lo
        # que el backfill no ha rellenado o se partió en la base.
        review_keys = pending_review_keys(c)
        empresa_review = filas_en_revision(c) + sum(
            filas
            for nombre, nif, filas in identidades_sin_resolver(c)
            if (normalize_company(nombre), normalize_nif(nif) or "") in review_keys
        )
        empresa_covered = empresa_linked + empresa_review
        empresa_coverage = empresa_covered / empresa_total * 100 if empresa_total else 100.0
        empresa_coverage_ok = empresa_coverage >= 99.0
        info["empresa_resolution"] = {
            "total": empresa_total,
            "enlazadas": empresa_linked,
            "en_revision": empresa_review,
            "pendientes": empresa_total - empresa_covered,
            "pct_filas": round(empresa_coverage, 2),
        }
        if not empresa_coverage_ok:
            warnings.append(f"empresa_resolution_below_threshold:{empresa_coverage:.2f}%")
        checks.append({"name": "empresa_resolution_coverage", "ok": empresa_coverage_ok})
    except Exception as exc:
        # ROLLBACK obligatorio antes de seguir: `connect()` abre una
        # transacción (no es autocommit), así que una consulta fallida deja
        # la sesión en estado abortado y TODO lo que viene después —
        # kpi_snapshots, job_locks, ops_events — moriría con
        # InFailedSqlTransaction. Sin esto, tragarse el error empeora el
        # síntoma en vez de arreglarlo.
        with contextlib.suppress(Exception):
            c.rollback()
        # Degrada a warning explícito: "no lo pude medir" es un estado
        # distinto de "está por debajo del umbral", y ninguno de los dos
        # justifica perder el resto del informe.
        info["empresa_resolution_error"] = str(exc)[:200]
        warnings.append("empresa_resolution_no_medida")
        checks.append({"name": "empresa_resolution_coverage", "ok": True})


def _incorporar_plano(c: _Conexion, info: _Info) -> None:
    """Plano de orquestación activo y última pipeline canónica (ADR-012)."""
    info["active_plane"] = os.environ.get("SCHEDULER_PLANE", "unknown")

    # Última pipeline canónica: timestamp del último KPI snapshot
    info["last_pipeline_run"] = sql.ultimo_kpi_snapshot(c)


def _incorporar_locks(c: _Conexion, info: _Info) -> None:
    """Locks de ``job_locks`` vigentes (ADR-012)."""
    try:
        info["active_locks"] = sql.locks_vigentes(c, datetime.now(UTC).isoformat())
    except Exception:
        # ROLLBACK, como en los demás bloques: sin él, el de ops_events de
        # abajo moría con InFailedSqlTransaction y se informaba como
        # `ops_events_error` un fallo que era de `job_locks`.
        with contextlib.suppress(Exception):
            c.rollback()
        info["active_locks"] = []


def _incorporar_ops_events(
    c: _Conexion, checks: _Checks, warnings: list[str], info: _Info, *, hay_corpus: bool
) -> None:
    """Tripwires de persistencia leídos de ``ops_events`` (ADR-004) y su retención."""
    # Los counters Prometheus mueren con el proceso efimero del scheduler
    # (GH Actions). ops_events persiste en BD para que este healthcheck,
    # que SI corre en prod cada 6h, pueda leerlos.
    # Umbrales espejo de observability/alert_rules.yml.
    try:
        ahora = datetime.now(UTC)
        cutoff = (ahora - timedelta(hours=6)).isoformat()
        cutoff_24h = (ahora - timedelta(hours=24)).isoformat()
        rows = sql.ops_events_por_tipo(c, cutoff, cutoff_24h)
        ops_counts: dict[str, int] = {tipo: n_6h for tipo, n_6h, _ in rows if n_6h > 0}
        info["ops_events_6h"] = ops_counts
        # Sin los avisos ni los correos fallidos: los deja este mismo chequeo al
        # avisar, y con ellos dentro taparía el silencio que mide abajo.
        n_24h = sum(n for tipo, _, n in rows if tipo not in (AVISO_OPERADOR, EVENTO_CORREO_FALLIDO))
        info["ops_events_24h"] = n_24h

        # write_slow: >=20 warn
        n_slow = ops_counts.get("write_slow", 0)
        if n_slow >= 20:
            warnings.append(f"write_slow_high:{n_slow}")
        checks.append({"name": "ops_events_write_slow", "ok": n_slow < 20})

        # writers_high: >=1 warn
        n_wh = ops_counts.get("writers_high", 0)
        if n_wh >= 1:
            warnings.append(f"writers_high:{n_wh}")
        checks.append({"name": "ops_events_writers_high", "ok": n_wh == 0})

        # Errores capturados repetidos (observability/errores.py): el mismo
        # paso de un módulo caliente fallando una y otra vez sin tumbar la
        # pasada. Es el espejo de `DbConnectionErroresCapturados` y
        # `LlmClientErroresCapturados` para los procesos efímeros (scraper,
        # cierre de la pasada, pliegos), que Prometheus no ve.
        repetidos = errores_repetidos(ops_counts)
        for clave, n in repetidos.items():
            warnings.append(f"errores_capturados:{clave}:{n}")
        if repetidos:
            info["errores_capturados_repetidos"] = repetidos
        checks.append({"name": "ops_events_errores_capturados", "ok": not repetidos})

        # Silencio: cada pasada de cierre emite varios eventos, así que un
        # día entero sin ninguno es que no llegan, no que no pase nada. Es
        # el estado en que estuvo la tabla de septiembre a octubre de 2026
        # (el flush no encontraba la CA de verify-full), y entonces solo lo
        # delataba de rebote `canonicas_sin_registro_de_refresco`. Con la
        # base sin corpus —un schema de test, un entorno nuevo— nada tiene
        # por qué emitir, y avisar ahí sería ruido: mismo criterio que el
        # check de la vista pública, que es quien mide si hay corpus.
        silencio = n_24h == 0 and hay_corpus
        if silencio:
            warnings.append("ops_events_sin_eventos_24h")
        checks.append({"name": "ops_events_recientes", "ok": not silencio})

        # Retención best-effort: eliminar eventos > 30 días
        try:
            retention_cutoff = (datetime.now(UTC) - timedelta(days=30)).isoformat()
            sql.purgar_ops_events(c, retention_cutoff)
        except Exception:
            # Best-effort, pero sin dejar la transacción abortada:
            # `en_transaccion` intentaría confirmarla al salir.
            with contextlib.suppress(Exception):
                c.rollback()

    except Exception as exc:
        with contextlib.suppress(Exception):
            c.rollback()
        exc_msg = str(exc).lower()
        # Postgres dice 'relation "ops_events" does not exist' (o su
        # traducción, según `lc_messages`).
        tabla_ausente = (
            "no existe" in exc_msg or "does not exist" in exc_msg or "undefinedtable" in exc_msg
        )
        if tabla_ausente:
            info["ops_events_missing"] = True
            for check in ("write_slow", "writers_high", "errores_capturados", "recientes"):
                checks.append({"name": f"ops_events_{check}", "ok": True})
        else:
            info["ops_events_error"] = str(exc)[:200]
            warnings.append("ops_events_no_medido")


#: Qué hacer con cada desalineamiento, en el correo del aviso.
_ACCION_SCHEMA = {
    "behind": (
        "La BD no tiene las migraciones que exige el código de master. La ingesta y el "
        "scoring siguen con el último commit compatible con la BD (ADR-041), pero lo "
        "mergeado desde la primera migración pendiente no corre y deploy.yml no "
        "despliega. entrega.yml no la aplicó sola: mirá por qué en su último run, y "
        "lanzá Actions > 'Apply DB migrations (alembic)' (migrate.yml) con mode=apply y "
        "después deploy.yml."
    ),
    "ahead": (
        "La BD tiene revisiones que el código no conoce: revisá qué se desplegó o si "
        "hubo un rollback. Migrar no lo arregla."
    ),
}


def _incorporar_schema(
    checks: _Checks, warnings: list[str], errors: list[str], info: _Info
) -> None:
    """Revisión aplicada frente a la del código, con el sondeo de ``/health`` y del preflight.

    Con el schema desalineado, el preflight de ``scrape-daily`` corta cada pasada
    y los demás avisos solo enseñan el síntoma (fuentes atrasadas, canónicas
    viejas): del 2026-11-14 al 16 la ingesta estuvo parada así sin que ningún
    aviso nombrara la causa. Desde ADR-041 ``behind`` ya no la para (corre el
    último commit compatible), pero sigue siendo crítico: congela el plano de
    datos en código viejo y bloquea ``deploy.yml`` hasta que alguien migre.
    ``ahead`` sí la para. ``unknown`` es un sondeo que no pudo leer y solo
    degrada. Sin
    ``DATABASE_URL`` no hay nada que comparar.
    """
    diagnostico = schema_revision.diagnosticar()
    resultado = diagnostico.resultado
    if resultado == "unconfigured":
        return
    info["schema_revision"] = diagnostico.estado
    if resultado in _ACCION_SCHEMA:
        errors.append(f"schema_{resultado}")
        info["schema_accion"] = _ACCION_SCHEMA[resultado]
    elif resultado == "unknown":
        warnings.append("schema_sin_verificar")
        info["schema_error"] = diagnostico.error or ""
    # Como los demás bloques: «no se pudo medir» avisa, pero no da el check por fallido.
    checks.append({"name": "schema_alineado", "ok": resultado in ("ok", "unknown")})


def _incorporar_mantenimiento(
    c: _Conexion, checks: _Checks, warnings: list[str], info: _Info, *, hay_corpus: bool
) -> None:
    """Simulacro de restauración y vigía de turnos (``registros_mantenimiento``).

    El vigía sin ninguna ronda no avisa: es que nunca tuvo token o que alguien lo
    apagó, y los turnos los cubre ``rescate-turnos.yml``. Avisa si funcionaba y
    dejó de hacerlo, o si está corriendo y ninguna ronda le ha salido bien.
    """
    try:
        ultimo = registros.ultimo_en(c, registros.SIMULACRO)
        bueno = registros.ultimo_en(c, registros.SIMULACRO, solo_ok=True)
        ronda = registros.ultimo_en(c, registros.VIGIA)
        marca = registros.ultimo_en(c, registros.VIGIA, solo_ok=True)
    except Exception as exc:
        with contextlib.suppress(Exception):
            c.rollback()
        info["mantenimiento_error"] = str(exc)[:200]
        warnings.append("mantenimiento_no_medido")
        return
    ahora = datetime.now(UTC)

    simulacro_ok = True
    if bueno is None:
        info["simulacro_restauracion"] = "ninguno bueno registrado"
        # Con la base sin corpus —un schema de test, un entorno nuevo— no hay
        # nada que ensayar: mismo criterio que el silencio de `ops_events`. Y
        # hasta que venza el primer plazo tampoco falta ninguno.
        plazo = timedelta(days=registros.SIMULACRO_MAX_DIAS)
        if hay_corpus and ahora - registros.SIMULACRO_DESDE > plazo:
            simulacro_ok = False
            warnings.append("simulacro_restauracion_nunca")
    else:
        dias = (ahora - bueno.registrado_at).days
        info["simulacro_restauracion"] = f"último bueno hace {dias} días"
        if dias > registros.SIMULACRO_MAX_DIAS:
            simulacro_ok = False
            warnings.append(f"simulacro_restauracion_viejo:{dias}")
    if ultimo is not None and not ultimo.ok:
        simulacro_ok = False
        warnings.append("simulacro_restauracion_fallido")
        info["simulacro_restauracion_fallos"] = ultimo.datos.get("fallos")
    checks.append({"name": "simulacro_restauracion", "ok": simulacro_ok})

    vigia_ok = True
    if marca is None and ronda is not None and ahora - ronda.registrado_at <= PARADO_TRAS:
        vigia_ok = False
        info["vigia_turnos"] = (
            "ninguna ronda buena: revisar que la GitHub App (o el token personal) siga "
            "instalada en el repositorio y con permiso de Actions"
        )
        warnings.append("vigia_turnos_sin_ronda_buena")
    elif marca is None:
        info["vigia_turnos"] = "sin rondas: falta la GitHub App del vigía o está apagado"
    else:
        edad = ahora - marca.registrado_at
        horas = edad.total_seconds() / 3600
        info["vigia_turnos"] = f"última ronda buena hace {horas:.1f} h"
        if edad > PARADO_TRAS:
            vigia_ok = False
            warnings.append(f"vigia_turnos_parado:{horas:.1f}h")
    checks.append({"name": "vigia_turnos", "ok": vigia_ok})


def run_check(
    freshness_hours: int = 36,
    dlq_threshold: int = 50,
    canonicas_stale_hours: int = 9,
    client_errors_min_ocurrencias: int = 2,
) -> dict[str, Any]:
    init_db()
    checks: _Checks = []
    warnings: list[str] = []
    errors: list[str] = []
    info: _Info = {}

    # --- Métricas de infraestructura ---
    from config import settings

    data_dir = Path(settings.DATA_DIR)
    try:
        info["data_dir_free_bytes"] = shutil.disk_usage(data_dir).free
    except OSError:
        info["data_dir_free_bytes"] = None

    def _medir(c: _Conexion) -> None:
        _incorporar_infraestructura(c, checks, info)
        _incorporar_ultima_ingesta(
            c,
            checks,
            warnings,
            info,
            errors,
            freshness_hours=freshness_hours,
            dlq_threshold=dlq_threshold,
        )
        _incorporar_resolucion_empresas(c, checks, warnings, info)
        _incorporar_sombra_fecha(c, checks, warnings, info)
        _incorporar_plano(c, info)

        # ── Frescura de la vista pública (v94) ─────────────────────────
        # `last_pipeline_run` NO sirve para esto y ese es justo el problema que
        # cierra este bloque: sale de `kpi_snapshots`, que escribe el paso
        # ANTERIOR al refresco de la vista. Un `aggregates_precompute` que
        # fallara dejaría la pipeline "fresca" y la superficie pública
        # congelada, sirviendo cifras coherentes entre sí y viejas.
        #
        # Se mide sobre `ops_events` y no sobre la vista porque Postgres no
        # registra cuándo se refrescó una vista materializada, y comparar sus
        # filas contra la tabla exige repetir el anti-join que la vista existe
        # para evitar. El evento lo emite `scheduler/aggregates_precompute.py`.
        hay_corpus = _comprobar_vista_canonicas(c, canonicas_stale_hours, checks, warnings, info)

        # ── Frescura POR FUENTE (S2.3) ─────────────────────────────────
        # `last_run_fresh`, más arriba, mira el último `extraction_run`
        # global, que el carril PLACSP mantiene fresco aunque las otras seis
        # fuentes lleven semanas muertas — y sus steps corren con
        # `continue-on-error: true`, así que tampoco ponen el job en rojo.
        _incorporar_frescura_fuentes(checks, warnings, info)

        # ── Errores del navegador y, aparte, los de la API ─────────────
        for de_la_api in (False, True):
            _incorporar_errores_de_frontend(
                checks,
                warnings,
                info,
                horas=24,
                min_ocurrencias=client_errors_min_ocurrencias,
                de_la_api=de_la_api,
            )
        _incorporar_cola_jobs(checks, warnings, info)
        _incorporar_rebotes_de_correo(checks, warnings, info)
        _incorporar_auditoria(checks, warnings, errors, info)
        _incorporar_secretos_de_actions(warnings, info)
        _incorporar_ted_esperando_placsp(checks, warnings, info)
        _incorporar_pliegos_sin_trocear(checks, warnings, info)
        _incorporar_avisos_atrasados(checks, warnings, info)
        _incorporar_locks(c, info)
        _incorporar_ops_events(c, checks, warnings, info, hay_corpus=hay_corpus)
        _incorporar_mantenimiento(c, checks, warnings, info, hay_corpus=hay_corpus)

    # Antes que las mediciones y fuera de su transacción (el sondeo abre su propia
    # conexión, NullPool): con el schema por detrás, una consulta de `_medir` a una
    # columna que aún no existe lanzaría y el aviso con la causa no saldría nunca.
    _incorporar_schema(checks, warnings, errors, info)
    try:
        # Una sola transacción para todos los bloques: la abre `db/` (ADR-022).
        sql.en_transaccion(_medir)
    except Exception as exc:
        if not any(e.startswith("schema_") for e in errors):
            raise
        info["medicion_error"] = redact_dsn(f"{type(exc).__name__}: {exc}")[:200]

    return {
        "status": "critical" if errors else "degraded" if warnings else "healthy",
        "checked_at": datetime.now(UTC).isoformat(),
        "checks": checks,
        "warnings": warnings,
        "errors": errors,
        "info": info,
    }


#: La cifra con la que acaban los avisos medidos (``dlq_above_threshold:53``,
#: ``canonicas_stale:12.5h``, ``canonicas_encogieron:900->700``). Un sufijo que
#: es un nombre (``fuente_atrasada:ted``) no casa y se queda en la huella.
_CIFRA_DE_UN_AVISO = re.compile(r":[\d.,%h>-]+$")


def _clave_aviso_degradado(warnings: list[str]) -> str:
    """Clave de dedup del aviso de estado degradado: cambia si cambia lo que dice.

    La huella son los avisos **sin su cifra** y sin orden: que la DLQ pase de 53
    a 57 no es una noticia, que aparezca un aviso que ayer no estaba sí.
    """
    codigos = sorted({_CIFRA_DE_UN_AVISO.sub("", aviso) for aviso in warnings})
    huella = hashlib.sha256("\n".join(codigos).encode()).hexdigest()[:16]
    return f"healthcheck:degraded:{huella}"


#: Asunto del correo crítico por código de error (lo que va antes de ``:``). Con
#: el mismo «Healthcheck tenderflow» que el degradado de cada día, los 23
#: críticos de ``schema_behind`` del 2026-11-25 al 12-01 se perdieron entre
#: ~9 correos diarios de avisos. Un código sin entrada sale tal cual.
_CAUSA_CRITICA = {
    "schema_behind": "migración pendiente, lanzá migrate.yml",
    "schema_ahead": "schema por delante del código",
    "sin_runs_registrados": "ninguna ingesta registrada",
    "last_run_failed": "la última ingesta falló",
    "auditoria_rota": "cadena de auditoría rota",
    "auditoria_mcp_rota": "cadena de auditoría del MCP rota",
}


def _titulo_critico(errors: list[str]) -> str:
    """Asunto del aviso crítico: nombra las causas, no el estado."""
    causas = dict.fromkeys(_CAUSA_CRITICA.get(e.partition(":")[0], e) for e in errors)
    return "Crítico: " + ("; ".join(causas) or "healthcheck")


def alertar(result: dict[str, Any]) -> None:
    """Avisa si el estado no es ``healthy``: lo que añade ``--alert`` al chequeo."""
    if result["status"] == "healthy":
        return
    critico = result["status"] == "critical"
    accion = result["info"].get("schema_accion")
    # Un estado crítico no se calla nunca, salvo que lo único crítico sea la
    # cadena de auditoría: la fila rota no vuelve a casar sola y su alerta con el
    # detalle ya la manda `scheduler/custodia.py`. Eso, y uno degradado que no
    # cambia, sale una vez y luego recuerda a diario: este check corre tras cada
    # pasada y cada seis horas, diez veces al día con los mismos avisos.
    clave: str | None = _clave_aviso_degradado(result["warnings"])
    if critico:
        rotura = all(
            e.startswith(("auditoria_rota:", "auditoria_mcp_rota:")) for e in result["errors"]
        )
        clave = f"{clave}:{','.join(result['errors'])}" if rotura and result["errors"] else None
    notify(
        AlertLevel.CRITICAL if critico else AlertLevel.WARN,
        _titulo_critico(result["errors"]) if critico else "Healthcheck Outvey",
        body=f"Estado: {result['status']}" + (f"\n\n{accion}" if accion else ""),
        dedup_key=clave,
        cooldown_s=COOLDOWN_RECORDATORIO_DIARIO_S if clave else None,
        warnings=result["warnings"],
        errors=result["errors"],
        **{k: v for k, v in result["info"].items() if not isinstance(v, dict)},
    )


def _partir_aviso(aviso: str) -> tuple[str, str | None]:
    """``(clave, cifra)`` de un aviso: la clave es la misma aunque cambie la cifra."""
    if aviso.startswith("last_run_failed:"):
        # Lo que sigue es el id de esa pasada: con él, cada fallo parecería nuevo.
        return "last_run_failed", None
    clave = _CIFRA_DE_UN_AVISO.sub("", aviso)
    return clave, aviso[len(clave) + 1 :] or None


def _guardar_chequeo(result: dict[str, Any]) -> None:
    """Guarda el estado y los avisos vivos, con la fecha en que apareció cada uno."""
    comprobado_at = str(result["checked_at"])
    anterior = registros.leer(registros.CHEQUEO, registros.ULTIMA)
    desde: dict[str, str] = anterior.datos.get("desde", {}) if anterior else {}
    # Con el schema por detrás, parte de las mediciones no llegó a hacerse.
    parcial = "medicion_error" in result["info"]
    avisos: list[dict[str, object]] = []
    vistos: dict[str, str] = {}
    # El correo las calla al segundo día; la consola dice lo que falla ahora.
    fuentes = result["info"].get("fuentes_frescura", {})
    calladas = [f"fuente_atrasada:{s}" for s in fuentes.get("atrasadas_ya_avisadas", ())]
    calladas += [
        f"lote_interrumpido:{s}" for s in fuentes.get("lotes_interrumpidos_ya_avisados", ())
    ]
    for tipo, lista in (("errors", result["errors"]), ("warnings", result["warnings"] + calladas)):
        for aviso in lista:
            clave, cifra = _partir_aviso(aviso)
            vistos[clave] = desde.get(clave, comprobado_at)
            avisos.append(
                {
                    "clave": clave,
                    "cifra": cifra,
                    "desde": vistos[clave],
                    "critico": tipo == "errors",
                }
            )
    # Lo que no se midió no está arreglado: si vuelve a salir, sigue siendo el mismo.
    # shortcut: conserva el «desde» de todos, no solo del bloque sin medir; separarlos si uno
    # queda semanas sin medirse y un fallo ya arreglado reaparece con la fecha antigua.
    a_medias = parcial or any(
        "_no_medid" in aviso or aviso == "schema_sin_verificar" for aviso in result["warnings"]
    )
    # De una fuente atrasada no se mira si su dato es viejo: tampoco eso se midió.
    sin_mirar = {
        clave: fecha
        for clave, fecha in desde.items()
        if clave.startswith("fuente_sin_datos_nuevos:")
        and f"fuente_atrasada:{clave.partition(':')[2]}" in vistos
    }
    registros.registrar(
        registros.CHEQUEO,
        registros.ULTIMA,
        ok=result["status"] == "healthy",
        datos={
            "estado": result["status"],
            "parcial": parcial,
            "avisos": avisos,
            "desde": {**(desde if a_medias else sin_mirar), **vistos},
        },
    )


def _guardar_tamano() -> None:
    """La foto del tamaño de la base de hoy; la última del día es la que queda."""
    registros.registrar(
        registros.TAMANO_BASE,
        datetime.now(UTC).date().isoformat(),
        ok=True,
        datos=tamano_base.foto(),
    )


def guardar(result: dict[str, Any]) -> None:
    """Deja el chequeo en la base para la consola, sin poder tumbar a quien vigila."""
    pasos: list[tuple[str, Callable[[], None]]] = [
        ("chequeo", lambda: _guardar_chequeo(result)),
        ("tamano", _guardar_tamano),
    ]
    for que, paso in pasos:
        try:
            paso()
        except Exception as exc:
            log.warning(
                "healthcheck_no_guardado",
                que=que,
                error=redact_dsn(f"{type(exc).__name__}: {exc}")[:200],
            )


def comprobar_y_alertar() -> dict[str, Any]:
    """El chequeo post-pasada con sus alertas, con los umbrales por defecto.

    Es lo que ``scrape-daily.yml`` ejecuta al final de cada pasada
    (``python -m scheduler.healthcheck --alert``), sin pasar por la CLI: lo usa
    el carril diario del worker (``scheduler/jobs/daily_atom.py``). Termina con
    el latido externo (``scheduler/latido.py``), igual que la CLI con ``--alert``.
    """
    result = run_check()
    alertar(result)
    guardar(result)
    enviar_latido(result)
    return result


def _informe_al_log(result: dict[str, Any]) -> None:
    log.info(
        "healthcheck_resultado",
        status=result.get("status"),
        warnings=result.get("warnings"),
        errors=result.get("errors"),
        checks=result.get("checks"),
        info=result.get("info"),
    )


def main(informe: Callable[[dict[str, Any]], None] = _informe_al_log) -> int:
    """La CLI del healthcheck. Devuelve el exit code.

    ``informe`` decide dónde va el resultado: al log si se llama importada (los
    tests, otro proceso), y como JSON legible por ``stdout`` cuando corre como
    programa (el bloque ``__main__`` de abajo), que es lo que se lee en el run
    de Actions y a mano.
    """
    p = argparse.ArgumentParser()
    p.add_argument("--freshness-hours", type=int, default=36)
    p.add_argument("--dlq-threshold", type=int, default=50)
    p.add_argument(
        "--canonicas-stale-hours",
        type=int,
        default=9,
        help="Horas sin refrescar `licitaciones_canonicas` que se consideran viejas "
        "(por defecto 9: dos ciclos del carril de 4h más margen)",
    )
    p.add_argument(
        "--client-errors-min",
        type=int,
        default=2,
        help="Ocurrencias a partir de las que un error de JavaScript o de la API activo en "
        "las últimas 24 h degrada el estado (por defecto 2: uno suelto no cuenta)",
    )
    p.add_argument("--alert", action="store_true", help="Emite alertas si el estado no es healthy")
    args = p.parse_args()

    configure_logging()
    result = run_check(
        args.freshness_hours,
        args.dlq_threshold,
        args.canonicas_stale_hours,
        args.client_errors_min,
    )
    informe(result)

    if args.alert:
        # Guardar y latir acompañan a las alertas: sin `--alert` esto es una
        # consulta a mano, no el vigilante.
        alertar(result)
        guardar(result)
        enviar_latido(result)

    if result["status"] == "critical":
        # En el resumen del run, con la causa en el título: es lo que lee el hook
        # de arranque de sesión (`.claude/hooks/session_start_contexto.py`) y lo
        # que se ve sin abrir el log. Sin esto el run solo decía «exit code 2».
        anotar(
            "error",
            _titulo_critico(result["errors"]),
            str(result["info"].get("schema_accion") or ", ".join(result["errors"])),
        )

    if args.alert and result["status"] == "degraded":
        # El email ya avisó del estado degradado; el job de CI queda verde para
        # no convertir cada aviso en un run rojo.
        return 0

    # "critical" SIEMPRE devuelve exit != 0, también con --alert: hasta 2026-08
    # este camino devolvía 0 incondicionalmente y el workflow healthcheck.yml
    # era estructuralmente incapaz de fallar — un estado crítico solo se veía
    # si alguien leía el email (si el SMTP estaba configurado).
    return {"healthy": 0, "degraded": 1, "critical": 2}.get(result["status"], 2)


if __name__ == "__main__":
    # Como programa, el informe es su salida: JSON legible por stdout.
    sys.exit(main(informe=lambda result: print(json.dumps(result, indent=2, default=str))))
