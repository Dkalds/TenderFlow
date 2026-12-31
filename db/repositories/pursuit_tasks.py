"""Tareas de una oportunidad (C6.1, v122).

Una oportunidad tenía **una** `next_action` con **una** fecha, y preparar una
oferta son cinco o diez acciones con responsables y plazos distintos. Con un
solo campo, el equipo se organiza fuera del producto o pierde todo menos la
siguiente.

`next_action` no se retira: se **deriva** de aquí (:func:`derivar_next_action`), así
que el tablero, la agenda y el ICS siguen leyendo lo que ya leían.

Quien escribe tareas bloquea primero su fila de ``pursuits`` y después las de
``pursuit_tasks``: en el orden contrario, dos escrituras a la vez se interbloquean.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from graphlib import CycleError, TopologicalSorter
from typing import TYPE_CHECKING, TypedDict

from db.database import connect, connect_read, now_utc_iso
from db.repositories.base import ambito_agenda_sql, rows_to_dicts, typed_rows
from db.repositories.pursuits import (
    _ESTADOS_TERMINALES_SQL,
    _IMPORTE_DEL_PURSUIT_SQL,
    _LOTE_DEL_PURSUIT_JOIN,
    PursuitRepository,
)
from db.sql_fragments import PLAZO_EFECTIVO_SQL

if TYPE_CHECKING:
    from db.connection import _PgConnAdapter

# Formas de las filas, con los tipos de columna del esquema (`vence`,
# `created_at` y `updated_at` son texto ISO). Las cubren los tests de
# integración de tareas, agenda y plantillas.


class TareaRow(TypedDict):
    """Una fila de ``_SELECT``: la tarea con el nombre de su responsable."""

    id: int
    pursuit_id: int
    organization_id: int
    titulo: str
    horas_estimadas: float | None
    dependencias: list[int]
    responsable_user_id: int | None
    responsable_name: str | None
    vence: str | None
    estado: str
    created_at: str
    updated_at: str


class TareaQueVenceRow(TareaRow):
    """Una fila de :meth:`PursuitTasksRepository.vencen_en`, con el expediente."""

    licitacion_id: str


class CapacidadRow(TypedDict):
    user_id: int
    horas_semanales: float | None
    ausencias: list[date]


class TareaAgendaRow(TypedDict):
    """Una fila de ``_AGENDA_TAREAS_SELECT``: tarea, oportunidad y licitación."""

    tarea_id: int
    tarea_texto: str
    tarea_vence: str | None
    tarea_estado: str
    tarea_responsable_user_id: int | None
    pursuit_id: int
    licitacion_id: str
    titulo: str
    tender_deadline: str | None
    importe_eur: float | None
    organo: str | None
    ccaa: str | None
    tecnologia: str | None
    url: str | None
    responsible_user_id: int | None
    responsible_name: str | None
    status: str
    decision: str
    next_action: str | None
    next_action_due: str | None
    version: int


ESTADOS = frozenset({"pendiente", "en_curso", "hecha", "descartada"})

MAX_TITULO = 300

_SELECT = (
    "SELECT t.id, t.pursuit_id, t.organization_id, t.titulo, "
    "t.horas_estimadas::float8 AS horas_estimadas, t.dependencias, "
    "t.responsable_user_id, u.display_name AS responsable_name, "
    "t.vence, t.estado, t.created_at, t.updated_at "
    "FROM pursuit_tasks t "
    "LEFT JOIN users u ON u.id = t.responsable_user_id "
)

# Tarea abierta con su oportunidad y su licitación, en una sola consulta. Las
# columnas de la oportunidad llevan los mismos nombres que ``_AGENDA_SELECT``
# de ``db/repositories/pursuits.py`` a propósito: el servicio construye la fila
# de agenda de una tarea con el mismo constructor de campos que la del
# pursuit, y un alias distinto sería un campo vacío sin que nada avisara.
_AGENDA_TAREAS_SELECT = (
    "SELECT t.id AS tarea_id, t.titulo AS tarea_texto, t.vence AS tarea_vence, "
    "t.estado AS tarea_estado, t.responsable_user_id AS tarea_responsable_user_id, "
    "p.id AS pursuit_id, p.licitacion_id, "
    "CASE WHEN p.lote_numero IS NULL THEN l.titulo "
    "     ELSE COALESCE(l.titulo, p.licitacion_id) || ' · Lote ' || p.lote_numero "
    "END AS titulo, "
    f"{PLAZO_EFECTIVO_SQL} AS tender_deadline, {_IMPORTE_DEL_PURSUIT_SQL} AS importe_eur, "
    "l.organo_contratacion AS organo, l.ccaa, l.tecnologia, l.url, "
    "p.responsible_user_id, u.display_name AS responsible_name, "
    "p.status, p.decision, p.next_action, p.next_action_due, p.version "
    "FROM pursuit_tasks t "
    "JOIN pursuits p ON p.id = t.pursuit_id "
    "JOIN licitaciones l ON l.id_externo = p.licitacion_id "
    + _LOTE_DEL_PURSUIT_JOIN
    + "LEFT JOIN users u ON u.id = p.responsible_user_id "
)


def _validar_dependencias(
    conn: _PgConnAdapter,
    organization_id: int,
    pursuit_id: int | None,
    task_id: int | None,
    dependencias: list[int] | None,
    estado: str | None = None,
) -> None:
    # Serializa altas, borrados y ediciones del grafo, incluso A→B y B→A concurrentes.
    conn.execute(
        "SELECT id FROM pursuits WHERE id = %s AND organization_id = %s FOR UPDATE",
        (pursuit_id, organization_id),
    )
    filas = rows_to_dicts(
        conn.execute(
            "SELECT id, dependencias, estado FROM pursuit_tasks "
            "WHERE organization_id = %s AND pursuit_id = %s AND deleted_at IS NULL",
            (organization_id, pursuit_id),
        )
    )
    grafo = {fila["id"]: fila["dependencias"] for fila in filas}
    if task_id is not None and task_id not in grafo:
        return
    if task_id is not None and estado is None:
        estado = next(f["estado"] for f in filas if f["id"] == task_id)
    if dependencias is not None:
        if len(set(dependencias)) != len(dependencias) or set(dependencias) - grafo.keys():
            raise ValueError("Selecciona tareas previas distintas de esta misma oportunidad.")
        grafo[task_id] = dependencias
        try:
            TopologicalSorter(grafo).prepare()
        except CycleError as exc:
            raise ValueError("Las dependencias de las tareas forman un ciclo.") from exc
    if estado in {"hecha", "en_curso"} and any(
        f["id"] in grafo[task_id] and f["estado"] in {"pendiente", "en_curso"} for f in filas
    ):
        raise ValueError("Completa antes las tareas previas.")


def adoptar_accion_manual(
    conn: _PgConnAdapter,
    organization_id: int,
    pursuit_id: int,
    *,
    titulo_nuevo: str | None = None,
) -> str | None:
    """Convierte en tarea la próxima acción escrita a mano, antes de tocar las tareas.

    Sin tareas abiertas, ``next_action`` es lo que alguien escribió, y la
    derivación que sigue a la escritura lo sustituiría sin dejar rastro. Conserva
    su fecha y, si sigue en el equipo, al responsable de la oportunidad.

    Si la tarea que se va a crear (``titulo_nuevo``) es esa misma acción no la
    repite: devuelve su fecha, para que la tarea la herede si no trae otra.
    """
    # Primero el bloqueo y después mirar las tareas: así la segunda de dos altas
    # a la vez ya ve la tarea que dejó la primera. Se bloquea aunque no haya nada
    # escrito: si no, quien la escriba ahora la perdería al derivar.
    accion = conn.execute(
        "SELECT btrim(next_action), next_action_due FROM pursuits "
        "WHERE id = %s AND organization_id = %s FOR NO KEY UPDATE",
        (pursuit_id, organization_id),
    ).fetchone()
    if accion is None or not (accion[0] or accion[1]):
        return None
    titulo, vence = str(accion[0] or "")[:MAX_TITULO], accion[1]
    # Solo la fecha, sin texto, no da para una tarea: la hereda la que se crea.
    repetida = not titulo or (titulo_nuevo or "").strip().casefold() == titulo.casefold()
    hay_abiertas = conn.execute(
        "SELECT 1 FROM pursuit_tasks WHERE organization_id = %s AND pursuit_id = %s "
        "AND estado IN ('pendiente', 'en_curso') AND deleted_at IS NULL LIMIT 1",
        (organization_id, pursuit_id),
    ).fetchone()
    if hay_abiertas is not None:
        return None
    if repetida:
        return None if vence is None else str(vence)
    ahora = now_utc_iso()
    conn.execute(
        "INSERT INTO pursuit_tasks "
        "(pursuit_id, organization_id, titulo, responsable_user_id, vence, "
        " estado, created_at, updated_at) "
        "SELECT p.id, p.organization_id, %s, "
        "  (SELECT m.user_id FROM organization_memberships m "
        "   WHERE m.organization_id = p.organization_id AND m.user_id = p.responsible_user_id "
        "     AND m.status = 'active'), "
        "  %s, 'pendiente', %s, %s "
        "FROM pursuits p WHERE p.id = %s AND p.organization_id = %s",
        (titulo, vence, ahora, ahora, pursuit_id, organization_id),
    )
    return None


def derivar_next_action(conn: _PgConnAdapter, organization_id: int, pursuit_id: int) -> None:
    """Refleja en `next_action` la tarea abierta más urgente, o la vacía si no queda.

    Va en la transacción que cambió la tarea: se guardan las dos cosas o ninguna.
    Por separado, dos cierres a la vez dejaban aquí una tarea ya hecha.

    **No pasa por `PursuitRepository.update()` a propósito**, y las tres
    diferencias importan:

    - No incrementa `version`. `next_action` deja de ser una decisión del
      usuario y pasa a ser un campo derivado; hacerlo subir la versión haría
      que marcar una tarea como hecha provocase un conflicto de concurrencia
      a quien estuviera editando la oportunidad en otra pestaña.
    - No escribe en `pursuit_events`. El ledger registra decisiones; un
      campo recalculado no lo es, y anotarlo llenaría el historial de ruido
      justo donde se lee la historia de la decisión.
    - No toca `updated_by_user_id`. Quien cerró una tarea no ha «modificado
      la oportunidad»: atribuírselo falsearía el rastro.
    """
    conn.execute(
        "SELECT 1 FROM pursuits WHERE id = %s AND organization_id = %s FOR NO KEY UPDATE",
        (pursuit_id, organization_id),
    )
    siguiente = conn.execute(
        "SELECT titulo, vence FROM pursuit_tasks "
        "WHERE pursuit_id = %s AND organization_id = %s "
        "AND estado IN ('pendiente', 'en_curso') AND deleted_at IS NULL "
        "ORDER BY vence IS NULL, vence, id LIMIT 1",
        (pursuit_id, organization_id),
    ).fetchone()
    titulo, vence = siguiente or (None, None)
    conn.execute(
        "UPDATE pursuits SET next_action = %s, next_action_due = %s "
        "WHERE organization_id = %s AND id = %s",
        (titulo, vence, organization_id, pursuit_id),
    )


class PursuitTasksRepository:
    """Acceso a ``pursuit_tasks`` (TID251: el SQL de tareas vive solo aquí)."""

    def create(
        self,
        *,
        pursuit_id: int,
        organization_id: int,
        titulo: str,
        responsable_user_id: int | None = None,
        vence: str | None = None,
        horas_estimadas: float | None = None,
        dependencias: list[int] | None = None,
    ) -> TareaRow | None:
        """Crea una tarea dentro de una oportunidad **de esa organización**.

        Devuelve ``None`` si el pursuit no pertenece a la organización: el
        chequeo va en el mismo `INSERT ... SELECT` y no en un `SELECT` previo
        para que no exista una ventana entre comprobar y escribir.

        Si es la primera tarea abierta y había una próxima acción escrita a
        mano, esa acción pasa también a tarea (:func:`adoptar_accion_manual`).
        """
        ahora = now_utc_iso()
        with connect() as c:
            if dependencias:
                _validar_dependencias(c, organization_id, pursuit_id, None, dependencias)
            fecha_manual = adoptar_accion_manual(
                c, organization_id, pursuit_id, titulo_nuevo=titulo
            )
            cur = c.execute(
                "INSERT INTO pursuit_tasks "
                "(pursuit_id, organization_id, titulo, responsable_user_id, vence, "
                " horas_estimadas, dependencias, estado, created_at, updated_at) "
                "SELECT p.id, p.organization_id, %s, %s, %s, %s, %s, 'pendiente', %s, %s "
                "FROM pursuits p WHERE p.id = %s AND p.organization_id = %s "
                "RETURNING id",
                (
                    titulo[:MAX_TITULO],
                    responsable_user_id,
                    vence or fecha_manual,
                    horas_estimadas,
                    dependencias or [],
                    ahora,
                    ahora,
                    pursuit_id,
                    organization_id,
                ),
            )
            fila = cur.fetchone()
            if fila is None:
                return None
            derivar_next_action(c, organization_id, pursuit_id)
        return self.get(organization_id, int(fila[0]))

    def get(
        self, organization_id: int, task_id: int, *, pursuit_id: int | None = None
    ) -> TareaRow | None:
        with connect_read() as c:
            cur = c.execute(
                _SELECT + " WHERE t.id = %s AND t.organization_id = %s "
                "AND (%s::bigint IS NULL OR t.pursuit_id = %s) AND t.deleted_at IS NULL",
                (task_id, organization_id, pursuit_id, pursuit_id),
            )
            filas = typed_rows(TareaRow, rows_to_dicts(cur))
        return filas[0] if filas else None

    def list_by_pursuit(self, organization_id: int, pursuit_id: int) -> list[TareaRow]:
        """Tareas de una oportunidad, las abiertas primero y por vencimiento.

        `vence IS NULL` va al final: una tarea sin fecha no es más urgente que
        una que vence mañana, y el orden por defecto de Postgres para NULL en
        `ASC` es justo el contrario.
        """
        with connect_read() as c:
            cur = c.execute(
                _SELECT + " WHERE t.pursuit_id = %s AND t.organization_id = %s "
                "AND t.deleted_at IS NULL "
                "ORDER BY (t.estado IN ('hecha', 'descartada')), "
                "         t.vence IS NULL, t.vence, t.id",
                (pursuit_id, organization_id),
            )
            return typed_rows(TareaRow, rows_to_dicts(cur))

    def agenda(self, organization_id: int, *, limit: int = 100) -> list[TareaRow]:
        """Tareas abiertas de la organización por urgencia (Mi Pipeline)."""
        with connect_read() as c:
            cur = c.execute(
                _SELECT + " WHERE t.organization_id = %s AND t.estado IN ('pendiente', 'en_curso') "
                "AND t.deleted_at IS NULL "
                "ORDER BY t.vence IS NULL, t.vence, t.id LIMIT %s",
                (organization_id, max(1, min(int(limit), 500))),
            )
            return typed_rows(TareaRow, rows_to_dicts(cur))

    def para_planificar(self, organization_id: int, pursuits: list[int]) -> list[TareaRow]:
        with connect_read() as c:
            cur = c.execute(
                _SELECT + " WHERE t.organization_id = %s AND t.pursuit_id = ANY(%s) "
                "AND t.estado IN ('pendiente', 'en_curso') AND t.deleted_at IS NULL ORDER BY t.id",
                (organization_id, pursuits),
            )
            return typed_rows(TareaRow, rows_to_dicts(cur))

    def capacidades(self, organization_id: int) -> list[CapacidadRow]:
        with connect_read() as c:
            cur = c.execute(
                "SELECT user_id, horas_semanales::float8 AS horas_semanales, ausencias "
                "FROM pursuit_capacity WHERE organization_id = %s",
                (organization_id,),
            )
            return typed_rows(CapacidadRow, rows_to_dicts(cur))

    def guardar_capacidad(
        self, organization_id: int, user_id: int, horas: float | None, ausencias: list[date]
    ) -> bool:
        with connect() as c:
            cur = c.execute(
                "INSERT INTO pursuit_capacity (organization_id, user_id, horas_semanales, ausencias) "
                "SELECT organization_id, user_id, %s, %s FROM organization_memberships "
                "WHERE organization_id = %s AND user_id = %s AND status = 'active' "
                "ON CONFLICT (organization_id, user_id) DO UPDATE SET "
                "horas_semanales = EXCLUDED.horas_semanales, ausencias = EXCLUDED.ausencias "
                "RETURNING user_id",
                (horas, ausencias, organization_id, user_id),
            )
            return cur.fetchone() is not None

    def agenda_rows(
        self,
        organization_id: int,
        *,
        responsible_user_id: int | None = None,
        tecnologias: Sequence[str] | None = None,
        ccaas: Sequence[str] | None = None,
        limit: int = 500,
    ) -> tuple[list[TareaAgendaRow], bool]:
        """Tareas abiertas de pursuits abiertos, con su oportunidad y licitación.

        Es la consulta de la agenda unificada de Mi Pipeline: cada fila lleva la
        tarea y los campos del pursuit al que pertenece, para que el servicio
        no vuelva a la base por cada una. Devuelve ``(filas, truncado)`` con el
        mismo contrato que ``PursuitRepository.agenda_rows``: se pide
        ``limit + 1`` y se recorta, y el servicio declara el corte (ADR-014).

        Solo tareas abiertas (``pendiente``/``en_curso``, no borradas) de
        oportunidades **abiertas**: una tarea pendiente de una oportunidad
        perdida es trabajo que ya nadie tiene que hacer. La excepción son las
        ganadas: entran sus revisiones de obligaciones (las que enlaza el
        ledger) y no lo que quedó sin cerrar de la oferta. ``responsible_user_id``
        filtra por el responsable de la **oportunidad**, que es lo que
        significa «solo mías» en el resto de la agenda; el responsable de la
        tarea viaja aparte (``tarea_responsable_user_id``).

        Orden: sin fecha al final, después por vencimiento y por ``id``, como
        :meth:`agenda`.
        """
        clauses = [
            "t.organization_id = %s",
            "t.estado IN ('pendiente', 'en_curso')",
            "(p.status NOT IN " + _ESTADOS_TERMINALES_SQL + " OR (p.status = 'won' AND EXISTS ("
            "SELECT 1 FROM pursuit_events e WHERE e.pursuit_id = t.pursuit_id "
            "AND e.idempotency_key = %s::text || t.id::text)))",
        ]
        params: list[object] = [organization_id, PursuitRepository.OBLIGACION_TAREA_PREFIJO]
        if responsible_user_id is not None:
            clauses.append("p.responsible_user_id = %s")
            params.append(responsible_user_id)
        ambito, valores = ambito_agenda_sql("l", tecnologias=tecnologias, ccaas=ccaas)
        clauses.extend(ambito)
        params.extend(valores)
        with connect_read() as c:
            # ``deleted_at`` va en el literal del ``execute`` y no en ``clauses``
            # a propósito: el guardarraíl estructural de v131
            # (``tests/test_pursuit_borrado_logico.py``) lee el AST de esta
            # llamada, y un filtro escondido en una lista de más arriba pasa la
            # revisión sin que nadie lo vea — que es exactamente el olvido que
            # ese test existe para atrapar.
            cur = c.execute(
                _AGENDA_TAREAS_SELECT
                + " WHERE t.deleted_at IS NULL AND "
                + " AND ".join(clauses)
                + " ORDER BY t.vence IS NULL, t.vence, t.id LIMIT %s",
                tuple([*params, limit + 1]),
            )
            rows = typed_rows(TareaAgendaRow, rows_to_dicts(cur))
        return rows[:limit], len(rows) > limit

    def update(
        self,
        organization_id: int,
        task_id: int,
        *,
        pursuit_id: int | None = None,
        titulo: str | None = None,
        responsable_user_id: int | None = None,
        vence: str | None = None,
        estado: str | None = None,
        limpiar_responsable: bool = False,
        limpiar_vence: bool = False,
        horas_estimadas: float | None = None,
        limpiar_horas: bool = False,
        dependencias: list[int] | None = None,
    ) -> TareaRow | None:
        """Actualiza los campos dados. `None` significa «no tocar».

        Vaciar un campo necesita un flag propio (`limpiar_*`) porque `None` ya
        significa «no tocar»: sin la distinción, quitarle la fecha a una tarea
        sería imposible o borrar la fecha sería el efecto de no mandarla.
        """
        sets: list[str] = []
        params: list[object] = []
        if limpiar_horas or horas_estimadas is not None:
            sets.append("horas_estimadas = %s")
            params.append(None if limpiar_horas else horas_estimadas)
        if dependencias is not None:
            sets.append("dependencias = %s")
            params.append(dependencias)
        if titulo is not None:
            sets.append("titulo = %s")
            params.append(titulo[:MAX_TITULO])
        if limpiar_responsable:
            sets.append("responsable_user_id = NULL")
        elif responsable_user_id is not None:
            sets.append("responsable_user_id = %s")
            params.append(responsable_user_id)
        if limpiar_vence:
            sets.append("vence = NULL")
        elif vence is not None:
            sets.append("vence = %s")
            params.append(vence)
        if estado is not None:
            if estado not in ESTADOS:
                raise ValueError(f"estado inválido: {estado}")
            sets.append("estado = %s")
            params.append(estado)
        if not sets:
            return self.get(organization_id, task_id, pursuit_id=pursuit_id)

        sets.append("updated_at = %s")
        params.extend([now_utc_iso(), task_id, organization_id])
        with connect() as c:
            # Con esta misma conexión: pedir otra dentro de la transacción gasta dos del pool.
            suya = c.execute(
                "SELECT pursuit_id FROM pursuit_tasks WHERE id = %s AND organization_id = %s "
                "AND (%s::bigint IS NULL OR pursuit_id = %s) AND deleted_at IS NULL",
                (task_id, organization_id, pursuit_id, pursuit_id),
            ).fetchone()
            if suya is None:
                return None
            pursuit_id = int(suya[0])
            if dependencias is not None or estado in {"hecha", "en_curso"}:
                _validar_dependencias(c, organization_id, pursuit_id, task_id, dependencias, estado)
            # Reabrir o editar una tarea cerrada también vuelve a derivar `next_action`.
            adoptar_accion_manual(c, organization_id, pursuit_id)
            cur = c.execute(
                "UPDATE pursuit_tasks SET " + ", ".join(sets) + " "
                "WHERE id = %s AND organization_id = %s AND deleted_at IS NULL",
                tuple(params),
            )
            if not getattr(cur, "rowcount", 0):
                return None
            derivar_next_action(c, organization_id, pursuit_id)
        return self.get(organization_id, task_id, pursuit_id=pursuit_id)

    def delete(self, organization_id: int, task_id: int, *, pursuit_id: int | None = None) -> bool:
        """Marca la tarea como borrada (v131). `False` si no existía o ya lo estaba.

        Borrado lógico por lo mismo que en el hilo de comentarios: la tarea es
        trabajo del equipo en un espacio compartido, y un `DELETE` dejaba que un
        compañero la hiciera desaparecer sin que quedara quién ni cuándo.
        """
        with connect() as c:
            oportunidad = c.execute(
                "SELECT id FROM pursuits WHERE organization_id = %s AND id = ("
                "SELECT pursuit_id FROM pursuit_tasks WHERE id = %s AND organization_id = %s "
                "AND deleted_at IS NULL) FOR UPDATE",
                (organization_id, task_id, organization_id),
            ).fetchone()
            if oportunidad is None or (pursuit_id is not None and oportunidad[0] != pursuit_id):
                return False
            pursuit_id = int(oportunidad[0])
            adoptar_accion_manual(c, organization_id, pursuit_id)
            cur = c.execute(
                "UPDATE pursuit_tasks SET deleted_at = now() "
                "WHERE id = %s AND organization_id = %s AND deleted_at IS NULL",
                (task_id, organization_id),
            )
            if not cur.rowcount:
                return False
            c.execute(
                "UPDATE pursuit_tasks SET dependencias = array_remove(dependencias, %s), "
                "updated_at = %s WHERE organization_id = %s AND pursuit_id = %s "
                "AND %s = ANY(dependencias) AND deleted_at IS NULL",
                (task_id, now_utc_iso(), organization_id, pursuit_id, task_id),
            )
            derivar_next_action(c, organization_id, pursuit_id)
            return True

    def vencen_en(self, *, fecha: str) -> list[TareaQueVenceRow]:
        """Tareas abiertas que vencen en ``fecha`` (evento ``pursuit.task_due``).

        Sin filtro de organización a propósito: lo consume el despachador, que
        emite un evento por fila y necesita ver todas. Cada fila lleva su
        `organization_id`, así que el destinatario se resuelve sin volver a la BD,
        y el `licitacion_id` de su oportunidad, que el evento necesita para que
        el aviso enlace al expediente.
        """
        with connect_read() as c:
            cur = c.execute(
                "SELECT t.id, t.pursuit_id, t.organization_id, t.titulo, "
                "t.horas_estimadas::float8 AS horas_estimadas, t.dependencias, "
                # Solo si sigue en el equipo: quien salió o fue retirado no
                # recibe el título de la tarea ni el expediente. Sin
                # responsable activo la tarea sale igual, sin destinatario.
                "CASE WHEN EXISTS (SELECT 1 FROM organization_memberships m "
                "  WHERE m.organization_id = t.organization_id "
                "  AND m.user_id = t.responsable_user_id AND m.status = 'active') "
                "  THEN t.responsable_user_id END AS responsable_user_id, "
                "u.display_name AS responsable_name, "
                "t.vence, t.estado, t.created_at, t.updated_at, p.licitacion_id "
                "FROM pursuit_tasks t "
                "JOIN pursuits p ON p.id = t.pursuit_id "
                "LEFT JOIN users u ON u.id = t.responsable_user_id "
                # El despachador tampoco puede avisar de una tarea borrada:
                # sería un correo sobre trabajo que ya nadie ve en la ficha.
                "WHERE t.vence = %s AND t.estado IN ('pendiente', 'en_curso') "
                "AND t.deleted_at IS NULL "
                "ORDER BY t.organization_id, t.id",
                (fecha,),
            )
            return typed_rows(TareaQueVenceRow, rows_to_dicts(cur))

    def export_for_user(self, user_id: int) -> list[dict[str, object]]:
        """Tareas asignadas al usuario para el export RGPD.

        Incluye las borradas lógicamente (siguen en la base, igual que los
        comentarios) y no devuelve el nombre de otros: solo la tarea. Si la
        persona ya no es miembro activo de la organización, el contenido
        corporativo (`titulo`, `vence`, `estado`) se enmascara igual que en
        `pursuits` y `pursuit_comments`.
        """
        activo = (
            "EXISTS (SELECT 1 FROM organization_memberships m "
            "WHERE m.organization_id = pursuit_tasks.organization_id "
            "AND m.user_id = pursuit_tasks.responsable_user_id AND m.status = 'active')"
        )
        with connect_read() as c:
            return rows_to_dicts(
                c.execute(
                    "SELECT id, pursuit_id, organization_id, "
                    f"CASE WHEN {activo} THEN titulo END AS titulo, "
                    "responsable_user_id, "
                    f"CASE WHEN {activo} THEN vence END AS vence, "
                    f"CASE WHEN {activo} THEN estado END AS estado, "
                    "created_at, updated_at, deleted_at "
                    "FROM pursuit_tasks WHERE responsable_user_id = %s "
                    "ORDER BY id LIMIT 5000",
                    (user_id,),
                )
            )

    def anonymize_user_references(self, user_id: int) -> None:
        """Suelta al responsable sin borrar la tarea (ADR-030 §D).

        La tarea es trabajo del equipo: perderla porque alguien borra su cuenta
        sería destruir trabajo ajeno.
        """
        with connect() as c:
            c.execute(
                "UPDATE pursuit_tasks SET responsable_user_id = NULL, updated_at = %s "
                "WHERE responsable_user_id = %s",
                (now_utc_iso(), user_id),
            )
