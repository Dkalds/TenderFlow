"""Persistencia de la cola de trabajo (`jobs`) — plan 2026-09 v2, S5.1.

**Todo el SQL de la cola vive aquí** (ADR-022). ``services/jobs.py`` es la capa de
dominio (qué tipos existen, qué handler ejecuta cada uno, cuándo se reintenta) y
no escribe una sola sentencia.

La pieza que hace correcta la cola es la reclamación::

    WITH candidato AS (
        SELECT id FROM jobs
         WHERE estado = 'pending' AND run_after <= now()
         ORDER BY run_after, id
         FOR UPDATE SKIP LOCKED
         LIMIT 1
    )
    UPDATE jobs … FROM candidato …

``FOR UPDATE`` toma el row lock dentro de la transacción, así que ningún otro
consumidor puede tomar esa fila mientras dure; ``SKIP LOCKED`` hace que el
segundo consumidor **salte** a la siguiente en vez de esperar, que es lo que
convierte la tabla en una cola y no en un embudo. El ``UPDATE`` a ``running``
viaja en la misma transacción que el ``SELECT``: si el proceso muere entre
ambos, no hay ambos — o la fila sigue ``pending`` o ya está reclamada.

``intentos`` se incrementa **al reclamar**, no al fallar. Es lo que acota
también los fallos que no dejan traza (el proceso muere a mitad):
``reclamar_caducados`` ve el intento ya contado y, si era el último, lo deja
``failed`` en vez de devolverlo a ``pending`` para siempre.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any, TypedDict, cast

from db.database import connect, connect_read

#: Columnas que devuelve cualquier lectura. Una sola constante para que el
#: mapeo a ``services.jobs.Job`` no dependa del orden que escriba cada consulta.
_COLUMNAS = (
    "id",
    "tipo",
    "payload_json",
    "organization_id",
    "estado",
    "intentos",
    "run_after",
    "locked_by",
    "locked_at",
    "resultado_json",
    "error_detail",
    "created_at",
    "updated_at",
)

_SELECT = ", ".join(_COLUMNAS)
_RETURNING = ", ".join(f"j.{c}" for c in _COLUMNAS)


class JobRow(TypedDict):
    """Una fila de ``jobs`` con las columnas de :data:`_COLUMNAS`."""

    id: int
    tipo: str
    payload_json: str
    organization_id: int | None
    estado: str
    intentos: int
    run_after: datetime
    locked_by: str | None
    locked_at: datetime | None
    resultado_json: str | None
    error_detail: str | None
    created_at: datetime
    updated_at: datetime


def _fila(valores: Sequence[object]) -> JobRow:
    """Empareja una tupla del cursor con :data:`_COLUMNAS`."""
    # cast: el SELECT proyecta exactamente `_COLUMNAS` en ese orden (`strict=True`
    # lo comprueba) y los tipos de `JobRow` son los de la tabla. Mismo contrato
    # que `db.repositories.base.typed_rows`.
    return cast("JobRow", dict(zip(_COLUMNAS, valores, strict=True)))


_RETURNING_CIERRE = "RETURNING j.tipo, a.run_after, a.locked_at, NOW()"


class CierreJob(TypedDict):
    """Cómo era un intento justo antes de cerrarlo, y cuándo se cerró."""

    tipo: str
    run_after: datetime
    locked_at: datetime | None
    ahora: datetime


class JobCaducado(TypedDict):
    """Un job liberado por la barrida de locks y el estado en que quedó."""

    id: int
    estado: str
    tipo: str


def _cierre(fila: tuple[str, datetime, datetime | None, datetime] | None) -> CierreJob | None:
    """Fila de :data:`_RETURNING_CIERRE`, o ``None`` si el job no existía."""
    if not fila:
        return None
    return CierreJob(tipo=str(fila[0]), run_after=fila[1], locked_at=fila[2], ahora=fila[3])


def _valla(locked_by: str | None) -> tuple[str, tuple[str, ...]]:
    """Condición extra de un cierre con dueño, y su parámetro (vacía sin dueño)."""
    if locked_by is None:
        return "", ()
    # Sobre `j`, la fila que se actualiza: es la que Postgres vuelve a evaluar si
    # otra transacción la cambió entre medias; `a` es la instantánea anterior.
    return " AND j.estado = 'running' AND j.locked_by = %s", (locked_by,)


class JobAtascado(TypedDict):
    """Jobs de un tipo que nadie está moviendo, para el healthcheck."""

    tipo: str
    pendientes: int
    sin_barrer: int
    mas_antiguo_s: int


class JobsRepository:
    """Repositorio fino para ``jobs``. Sin lógica de reintento ni de handlers."""

    # ── Escritura ────────────────────────────────────────────────────────

    def insertar(
        self,
        *,
        tipo: str,
        payload_json: str,
        organization_id: int | None,
        run_after: datetime | None = None,
    ) -> int:
        """Inserta un job ``pending`` y devuelve su id.

        ``run_after`` a ``None`` significa «reclamable ya»: se deja el
        ``DEFAULT NOW()`` de la columna en vez de calcular el instante en el
        proceso, para que el reloj de referencia sea siempre el del servidor
        (el mismo que compara ``claim``).
        """
        with connect() as c:
            if run_after is None:
                fila = c.execute(
                    "INSERT INTO jobs (tipo, payload_json, organization_id) "
                    "VALUES (%s, %s, %s) RETURNING id",
                    (tipo, payload_json, organization_id),
                ).fetchone()
            else:
                fila = c.execute(
                    "INSERT INTO jobs (tipo, payload_json, organization_id, run_after) "
                    "VALUES (%s, %s, %s, %s) RETURNING id",
                    (tipo, payload_json, organization_id, run_after),
                ).fetchone()
        return int(fila[0])

    def reclamar(self, *, worker_id: str, tipos: tuple[str, ...] | None = None) -> JobRow | None:
        """Toma el job reclamable más antiguo, o ``None`` si no hay ninguno.

        ``tipos`` acota qué sabe ejecutar este consumidor: el worker de Render
        pide los tipos a demanda y el cierre de la pasada pide los suyos, sobre
        la misma tabla (D14). Sin filtro, un consumidor se llevaría trabajo que
        no sabe ejecutar y lo haría fallar tres veces antes de rendirse.

        Las relecturas van detrás de todo lo demás: se piden por decenas y nadie las
        espera, así que nadie las tiene delante más que la que ya se está leyendo.
        """
        filtro_tipo = "" if tipos is None else " AND tipo = ANY(%s)"
        params: list[object] = []
        if tipos is not None:
            params.append(list(tipos))
        params.append(worker_id)

        with connect() as c:
            fila = c.execute(
                "WITH candidato AS ("
                "  SELECT id FROM jobs"
                "   WHERE estado = 'pending' AND run_after <= NOW()" + filtro_tipo + ""
                "   ORDER BY payload_json::jsonb @> '{\"relectura\": true}', run_after, id"
                "   FOR UPDATE SKIP LOCKED"
                "   LIMIT 1"
                ") "
                "UPDATE jobs j SET estado = 'running', locked_by = %s, locked_at = NOW(), "
                "intentos = j.intentos + 1, updated_at = NOW() "
                "FROM candidato c WHERE j.id = c.id "
                "RETURNING " + _RETURNING,
                tuple(params),
            ).fetchone()
        return _fila(fila) if fila else None

    def renovar_lock(self, job_id: int, *, worker_id: str) -> bool:
        """Refresca ``locked_at`` del job que este consumidor sigue ejecutando.

        Es el latido de un handler largo: sin él, un job que dura más que
        ``JOBS_LOCK_TTL_SEGUNDOS`` lo libera la barrida estando vivo y otro
        worker lo ejecuta a la vez. ``False`` si el lock ya no es suyo (la
        barrida se lo llevó o el job se cerró), que es la señal de dejar de latir.
        """
        with connect() as c:
            fila = c.execute(
                "UPDATE jobs SET locked_at = NOW() "
                "WHERE id = %s AND estado = 'running' AND locked_by = %s RETURNING id",
                (job_id, worker_id),
            ).fetchone()
        return fila is not None

    def actualizar_progreso(
        self, job_id: int, *, resultado_json: str, locked_by: str | None = None
    ) -> bool:
        """Escribe el progreso intermedio en ``resultado_json`` mientras el job corre."""
        valla, dueno = _valla(locked_by)
        with connect() as c:
            fila = c.execute(
                "UPDATE jobs j SET resultado_json = %s, updated_at = NOW() "
                "WHERE j.id = %s AND j.estado = 'running'" + valla + " RETURNING j.id",
                (resultado_json, job_id, *dueno),
            ).fetchone()
        return fila is not None

    # Los tres cierres devuelven cómo era el intento ANTES de cerrarlo —tipo,
    # ``run_after`` y ``locked_at``— y el ``NOW()`` del cierre: con eso
    # ``services.jobs`` mide la espera en cola y la duración con el reloj del
    # servidor, sin otro viaje. El ``FROM jobs a`` es la misma fila leída con
    # la instantánea de la sentencia, es decir, antes de que el ``SET`` vacíe
    # ``locked_at``. ``None`` si el job no existía. Ese ``locked_at`` es el del último
    # latido: quien ejecutó bajo ``latido`` pasa además el de su reclamación.
    #
    # ``locked_by`` es la valla de quien cierra lo que reclamó: con él, el cierre
    # solo se aplica si el job sigue ``running`` a su nombre. Sin valla, un
    # worker cuyo lock barrió la barrida (BD caída más de dos latidos) y que
    # otro ya ha vuelto a reclamar pisaría el estado del segundo —un ``fail``
    # lo devolvía a ``pending`` y lo tomaba un tercero—. Con valla, el cierre
    # tardío no toca nada y devuelve ``None``.

    def marcar_terminado(
        self, job_id: int, *, resultado_json: str | None, locked_by: str | None = None
    ) -> CierreJob | None:
        """``done``: suelta el lock y guarda el resultado."""
        valla, dueno = _valla(locked_by)
        with connect() as c:
            fila = c.execute(
                "UPDATE jobs j SET estado = 'done', resultado_json = %s, error_detail = NULL, "
                "locked_by = NULL, locked_at = NULL, updated_at = NOW() "
                "FROM jobs a WHERE j.id = %s AND a.id = j.id" + valla + " " + _RETURNING_CIERRE,
                (resultado_json, job_id, *dueno),
            ).fetchone()
        return _cierre(fila)

    def marcar_fallido(
        self, job_id: int, *, error_detail: str, locked_by: str | None = None
    ) -> CierreJob | None:
        """``failed`` definitivo: se agotaron los intentos."""
        valla, dueno = _valla(locked_by)
        with connect() as c:
            fila = c.execute(
                "UPDATE jobs j SET estado = 'failed', error_detail = %s, "
                "locked_by = NULL, locked_at = NULL, updated_at = NOW() "
                "FROM jobs a WHERE j.id = %s AND a.id = j.id" + valla + " " + _RETURNING_CIERRE,
                (error_detail[:4000], job_id, *dueno),
            ).fetchone()
        return _cierre(fila)

    def reprogramar(
        self,
        job_id: int,
        *,
        error_detail: str,
        run_after: datetime,
        locked_by: str | None = None,
    ) -> CierreJob | None:
        """Devuelve el job a ``pending`` con su próxima ventana (backoff).

        ``error_detail`` se conserva entre intentos a propósito: si el job acaba
        agotando los reintentos, el detalle del último fallo ya está escrito
        aunque el proceso que lo intentó muriera sin poder contarlo.
        """
        valla, dueno = _valla(locked_by)
        with connect() as c:
            fila = c.execute(
                "UPDATE jobs j SET estado = 'pending', run_after = %s, error_detail = %s, "
                "locked_by = NULL, locked_at = NULL, updated_at = NOW() "
                "FROM jobs a WHERE j.id = %s AND a.id = j.id" + valla + " " + _RETURNING_CIERRE,
                (run_after, error_detail[:4000], job_id, *dueno),
            ).fetchone()
        return _cierre(fila)

    def reclamar_caducados(
        self, *, ttl_segundos: int, max_intentos: int, worker_ids: list[str] | None = None
    ) -> list[JobCaducado]:
        """Libera los ``running`` cuyo lock caducó; una fila ``{id, estado, tipo}`` por job.

        Es la red que hace verdad la promesa de S5.3: un despliegue mata al
        worker en mitad de una extracción, su ``locked_at`` deja de refrescarse
        y, pasado el TTL, otro worker la termina. Sin esto el job se quedaría
        ``running`` para siempre y el usuario sondeando un estado muerto.

        Los que ya gastaron ``max_intentos`` pasan a ``failed`` y no a
        ``pending``: un job que mata al proceso (OOM con un pliego enorme) no
        llega nunca a ``services.jobs.fail``, que es donde se aplica el tope, y
        sin este corte se reencolaba —y volvía a tumbar al worker— sin fin.

        ``worker_ids`` acota la barrida a lo reclamado por esos consumidores.

        El ``make_interval`` va parametrizado y no interpolado: el TTL viene de
        configuración y no tiene por qué ser un literal de confianza.
        """
        with connect() as c:
            filas = c.execute(
                "UPDATE jobs SET "
                "estado = CASE WHEN intentos >= %(max)s THEN 'failed' ELSE 'pending' END, "
                "error_detail = CASE WHEN intentos >= %(max)s THEN LEFT("
                "'lock caducado tras ' || intentos || ' intentos: el proceso que lo "
                "ejecutaba murió sin cerrarlo'"
                " || COALESCE(' (último error registrado: ' || error_detail || ')', ''), 4000"
                ") ELSE error_detail END, "
                "locked_by = NULL, locked_at = NULL, updated_at = NOW() "
                "WHERE estado = 'running' AND locked_at IS NOT NULL "
                "AND locked_at < NOW() - make_interval(secs => %(ttl)s) "
                "AND (%(ids)s::text[] IS NULL OR locked_by = ANY(%(ids)s::text[])) "
                "RETURNING id, estado, tipo",
                {"max": max_intentos, "ttl": float(ttl_segundos), "ids": worker_ids},
            ).fetchall()
        return [JobCaducado(id=int(f[0]), estado=str(f[1]), tipo=str(f[2])) for f in filas]

    # ── Lectura ──────────────────────────────────────────────────────────

    def ultimos(self, tipo: str, *, limite: int = 10) -> list[JobRow]:
        """Los últimos jobs de un tipo, en cualquier estado, el más reciente primero."""
        with connect_read() as c:
            filas = c.execute(
                f"SELECT {_SELECT} FROM jobs WHERE tipo = %s ORDER BY id DESC LIMIT %s",
                (tipo, limite),
            ).fetchall()
        return [_fila(f) for f in filas]

    def obtener(self, job_id: int) -> JobRow | None:
        """Job por id, sin filtrar por organización (eso lo decide la ruta)."""
        with connect_read() as c:
            fila = c.execute(
                f"SELECT {_SELECT} FROM jobs WHERE id = %s",
                (job_id,),
            ).fetchone()
        return _fila(fila) if fila else None

    def buscar_activo(
        self,
        *,
        tipo: str,
        campo: str,
        valor: str,
        organization_id: int | None = None,
        filtrar_organizacion: bool = False,
        anticipadas: bool = True,
    ) -> JobRow | None:
        """Job ``pending``/``running`` de ese tipo cuyo payload lleva ``campo=valor``.

        Con ``anticipadas=False`` no cuenta el que lleva ``anticipada`` y espera turno.

        Sirve a dos cosas a la vez, y por eso es una sola consulta: la
        deduplicación al encolar (dos clics en «Extraer ficha» no lanzan dos
        extracciones) y la lectura de estado de ``…/ficha-pliego/estado``, que
        desde S5.2 pregunta a la cola en vez de a una bandera en caché.

        ``filtrar_organizacion`` distingue las dos, y no basta con mirar si
        ``organization_id`` viene a ``None``: la deduplicación tiene que acotarse
        SIEMPRE a la organización que encola —incluido el trabajo del sistema,
        que no tiene ninguna—, porque un job compartido entre dos
        organizaciones se le devolvería a la segunda como suyo y su
        ``GET /jobs/{id}`` le respondería 404. Por eso la comparación es
        ``IS NOT DISTINCT FROM``: con ``= NULL`` ninguna fila casaría y el
        trabajo del sistema se duplicaría en cada intento. La lectura de estado,
        en cambio, pregunta a propósito sin filtro: la ficha del pliego es dato
        compartido y que la esté extrayendo otra organización es una respuesta
        correcta a «¿hay una extracción en curso?».

        El campo se busca con ``payload_json::jsonb ->> %s``: el nombre viaja
        como parámetro, no concatenado, así que no hay forma de inyectar por
        ahí. Sin índice funcional a propósito — la cola activa es corta por
        construcción y un índice sobre una expresión JSON costaría en cada
        escritura para ahorrar en un scan de decenas de filas.
        """
        filtro_org = ""
        params: list[object] = [tipo, campo, valor]
        if filtrar_organizacion:
            filtro_org = " AND organization_id IS NOT DISTINCT FROM %s"
            params.append(organization_id)
        filtro_anticipadas = (
            ""
            if anticipadas
            else " AND NOT (estado = 'pending' AND payload_json::jsonb @> '{\"anticipada\": true}')"
        )

        with connect_read() as c:
            fila = c.execute(
                f"SELECT {_SELECT} FROM jobs "
                "WHERE tipo = %s AND estado IN ('pending', 'running') "
                "AND payload_json::jsonb ->> %s = %s" + filtro_org + filtro_anticipadas + " "
                "ORDER BY id LIMIT 1",
                tuple(params),
            ).fetchone()
        return _fila(fila) if fila else None

    def contar_activos(self, *, tipo: str, organization_id: int) -> int:
        """Jobs ``pending``/``running`` de ese tipo que encoló esa organización.

        Es lo que acota el encolado por organización (``services.jobs.enqueue``):
        la cola es un FIFO global con un consumidor serie, así que una
        organización que encola sin tope retrasa a todas las demás.
        """
        with connect_read() as c:
            fila = c.execute(
                "SELECT COUNT(*) FROM jobs "
                "WHERE tipo = %s AND organization_id = %s AND estado IN ('pending', 'running')",
                (tipo, organization_id),
            ).fetchone()
        return int(fila[0]) if fila else 0

    def atascados(
        self, *, tipos: tuple[str, ...], espera_segundos: int, ttl_segundos: int
    ) -> list[JobAtascado]:
        """Por tipo, los jobs que ningún consumidor está moviendo.

        ``pendientes``: ``pending`` reclamables desde hace más de
        ``espera_segundos`` (el consumidor no está, o no da abasto).
        ``sin_barrer``: ``running`` cuyo lock caducó hace más de
        ``espera_segundos`` y que nadie devolvió a la cola (la barrida vive en
        el consumidor: si este no corre, tampoco ella). Solo filas atascadas,
        así que va por los índices parciales ``ix_jobs_pendientes`` e
        ``ix_jobs_corriendo`` y no recorre el histórico.
        """
        with connect_read() as c:
            filas = c.execute(
                "SELECT tipo, "
                "       COUNT(*) FILTER (WHERE estado = 'pending'), "
                "       COUNT(*) FILTER (WHERE estado = 'running'), "
                "       EXTRACT(EPOCH FROM NOW() - MIN("
                "         CASE WHEN estado = 'pending' THEN run_after ELSE locked_at END))::int "
                "  FROM jobs "
                " WHERE tipo = ANY(%(tipos)s) AND ("
                "       (estado = 'pending' "
                "        AND run_after < NOW() - make_interval(secs => %(espera)s)) "
                "    OR (estado = 'running' "
                "        AND locked_at < NOW() - make_interval(secs => %(ttl)s + %(espera)s))) "
                " GROUP BY tipo ORDER BY tipo",
                {"tipos": list(tipos), "espera": float(espera_segundos), "ttl": ttl_segundos},
            ).fetchall()
        return [
            JobAtascado(
                tipo=str(f[0]), pendientes=int(f[1]), sin_barrer=int(f[2]), mas_antiguo_s=int(f[3])
            )
            for f in filas
        ]

    # ── Resúmenes para la vista Ejecuciones de Ops ───────────────────────

    def resumen_por_paso(
        self,
        *,
        tipo: str,
        desde: datetime,
        horizonte: datetime,
        hasta: datetime,
        resultado_ok: str,
        ignorar_resultados: tuple[str, ...],
    ) -> list[dict[str, Any]]:
        """Una fila por paso (``payload ->> 'paso'``) con su historia reciente.

        Tres ventanas, y cada una contesta una pregunta distinta:

        - ``horizonte``..``hasta`` acota el recorrido de la tabla. La última
          ejecución, la última que fue bien y el último fallo se buscan ahí; un
          paso sin filas en el horizonte no sale (quien llama decide cómo
          decirlo).
        - ``desde``..``hasta`` es la ventana de recuento: ``fallos`` y
          ``ejecuciones`` solo cuentan ahí.

        ``ejecuciones`` cuenta lo que corrió de verdad —terminó ``failed`` o
        con ``resultado_ok``—, no lo que decidió no correr: un paso omitido por
        cadencia no es una ejecución de la que medir una tasa de fallo.
        ``ignorar_resultados`` saca del resumen los jobs que no representan una
        ejecución en absoluto (los restos de una pasada anterior que el cierre
        descarta): si contaran, el descarte de después taparía el fallo real.

        Un ``done`` sin ``resultado_json`` cuenta como ``resultado_ok``.
        """
        ok = [resultado_ok, ""]
        with connect_read() as c:
            filas = c.execute(
                "WITH ejecuciones AS ("
                "  SELECT id, payload_json::jsonb ->> 'paso' AS paso, estado, "
                "         COALESCE(resultado_json::jsonb ->> 'estado', '') AS resultado, "
                "         error_detail, updated_at "
                "    FROM jobs "
                "   WHERE tipo = %s AND estado IN ('done', 'failed') "
                "     AND updated_at >= %s AND updated_at <= %s "
                "     AND payload_json::jsonb ->> 'paso' IS NOT NULL "
                "     AND NOT (COALESCE(resultado_json::jsonb ->> 'estado', '') = ANY(%s::text[]))"
                "), ultima AS ("
                "  SELECT DISTINCT ON (paso) paso, estado, resultado, updated_at "
                "    FROM ejecuciones ORDER BY paso, updated_at DESC, id DESC"
                "), ultimo_fallo AS ("
                "  SELECT DISTINCT ON (paso) paso, updated_at, error_detail "
                "    FROM ejecuciones WHERE estado = 'failed' "
                "   ORDER BY paso, updated_at DESC, id DESC"
                "), agregado AS ("
                "  SELECT paso, "
                "         MAX(updated_at) FILTER ("
                "           WHERE estado = 'done' AND resultado = ANY(%s::text[])) AS ultima_ok, "
                "         COUNT(*) FILTER ("
                "           WHERE estado = 'failed' AND updated_at >= %s) AS fallos, "
                "         COUNT(*) FILTER ("
                "           WHERE updated_at >= %s "
                "             AND (estado = 'failed' OR resultado = ANY(%s::text[]))) AS ejecuciones "
                "    FROM ejecuciones GROUP BY paso"
                ") "
                "SELECT u.paso, u.estado, u.resultado, u.updated_at, a.ultima_ok, "
                "       f.updated_at, f.error_detail, a.fallos, a.ejecuciones "
                "  FROM ultima u "
                "  JOIN agregado a USING (paso) "
                "  LEFT JOIN ultimo_fallo f USING (paso) "
                " ORDER BY u.paso",
                (tipo, horizonte, hasta, list(ignorar_resultados), ok, desde, desde, ok),
            ).fetchall()
        columnas = (
            "paso",
            "estado",
            "resultado",
            "ultima_ejecucion",
            "ultima_ok",
            "ultimo_fallo",
            "ultimo_error",
            "fallos",
            "ejecuciones",
        )
        return [dict(zip(columnas, f, strict=True)) for f in filas]

    def resumen_por_tipo(
        self,
        *,
        excluir_tipo: str,
        desde: datetime,
        horizonte: datetime,
        hasta: datetime,
    ) -> list[dict[str, Any]]:
        """Recuento por tipo de job, sin ``excluir_tipo`` (los pasos del cierre).

        ``pendientes`` y ``en_curso`` son la cola de ahora, tenga la antigüedad
        que tenga: un job atascado desde hace un mes es justo lo que hay que
        ver. ``fallidos`` y ``hechos`` cuentan desde ``desde``; el último fallo
        se busca hasta ``horizonte``.
        """
        with connect_read() as c:
            filas = c.execute(
                "WITH trabajos AS ("
                "  SELECT id, tipo, estado, error_detail, updated_at "
                "    FROM jobs "
                "   WHERE tipo <> %s "
                "     AND (estado IN ('pending', 'running') "
                "          OR (updated_at >= %s AND updated_at <= %s))"
                "), ultimo_fallo AS ("
                "  SELECT DISTINCT ON (tipo) tipo, updated_at, error_detail "
                "    FROM trabajos WHERE estado = 'failed' "
                "   ORDER BY tipo, updated_at DESC, id DESC"
                ") "
                "SELECT t.tipo, "
                "       COUNT(*) FILTER (WHERE t.estado = 'pending') AS pendientes, "
                "       COUNT(*) FILTER (WHERE t.estado = 'running') AS en_curso, "
                "       COUNT(*) FILTER ("
                "         WHERE t.estado = 'failed' AND t.updated_at >= %s) AS fallidos, "
                "       COUNT(*) FILTER ("
                "         WHERE t.estado = 'done' AND t.updated_at >= %s) AS hechos, "
                "       f.updated_at, f.error_detail "
                "  FROM trabajos t "
                "  LEFT JOIN ultimo_fallo f USING (tipo) "
                " GROUP BY t.tipo, f.updated_at, f.error_detail "
                " ORDER BY t.tipo",
                (excluir_tipo, horizonte, hasta, desde, desde),
            ).fetchall()
        columnas = (
            "tipo",
            "pendientes",
            "en_curso",
            "fallidos",
            "hechos",
            "ultimo_fallo",
            "ultimo_error",
        )
        return [dict(zip(columnas, f, strict=True)) for f in filas]


__all__ = ["CierreJob", "JobAtascado", "JobCaducado", "JobsRepository"]
