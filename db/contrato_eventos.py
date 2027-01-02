"""Persistencia de ``contrato_eventos`` (eventos del ciclo de vida del contrato).

La tabla la deriva ``services/contract_events.py`` de ``licitaciones_history``
(Fase 4): la clasificación de cada cambio vive allí; aquí, el SQL con el que
lee el historial y escribe los eventos —dentro de la transacción que abre
:func:`en_transaccion`— y las lecturas del feed y de la línea de tiempo.
ADR-022: todo el SQL vive en ``db/``.

Módulo de funciones, no clase: es el mismo estrato que ``db/repositories/*``
(AGENTS.md §3.10), y las consultas de esta tabla no comparten estado ni
filtros que justifiquen agruparlas en un repository.
"""

from __future__ import annotations

import json
from collections import defaultdict
from typing import TYPE_CHECKING, TypedDict, cast

from db.connection import en_transaccion as en_transaccion
from db.database import connect_read
from db.repositories.aggregates import LicitacionesFilters, build_licitaciones_where
from db.repositories.base import rows_to_dicts, typed_rows
from db.sql_fragments import admite_empresas_sql

if TYPE_CHECKING:
    from collections.abc import Mapping, Sequence

    from db.connection import _PgConnAdapter


class FilaHistorialPendiente(TypedDict):
    """Una fila de ``licitaciones_history`` por derivar (:func:`historial_pendiente`)."""

    id: int
    id_externo: str
    captured_at: object  # texto ISO o timestamp según la revisión; se usa con str()[:10]
    snapshot_json: str
    changed_fields: str | None
    #: Hoy es un SDA en el que se entra: que conste adjudicado no es que haya acabado.
    admite_empresas: bool


class EventoContratoPendiente(TypedDict):
    """Un evento derivado pendiente de persistir en ``contrato_eventos``."""

    licitacion_id: str
    tipo: str
    fecha: str
    campo: str
    valor_antes: str | None
    valor_despues: str | None
    importe_delta: float | None
    detalle: str
    history_id: int


#: Columnas de la fila actual de ``licitaciones`` que hacen de estado «después»
#: del último cambio de un expediente. Además de los cinco campos de contrato
#: van ``fecha_limite``, ``cpv``, ``url`` y ``titulo``: el aviso al seguidor
#: (S4.5) los necesita para decir qué cambió y a qué.
COLUMNAS_ESTADO_ACTUAL: tuple[str, ...] = (
    "estado",
    "importe",
    "fecha_fin",
    "duracion_valor",
    "duracion_unidad",
    "fecha_limite",
    "cpv",
    "url",
    "titulo",
)


def historial_pendiente(
    conn: _PgConnAdapter, after_id: int, limit: int
) -> list[FilaHistorialPendiente]:
    """Filas de ``licitaciones_history`` con ``id > after_id``, en orden de id."""
    filas = rows_to_dicts(
        conn.execute(
            "SELECT h.id, h.id_externo, h.captured_at, h.snapshot_json, h.changed_fields, "
            f"{admite_empresas_sql()} AS admite_empresas "
            "FROM licitaciones_history h LEFT JOIN licitaciones l ON l.id_externo = h.id_externo "
            "WHERE h.id > %s ORDER BY h.id LIMIT %s",
            (after_id, limit),
        )
    )
    return cast("list[FilaHistorialPendiente]", filas)


def contar_historial_pendiente(after_id: int) -> int:
    """Cuántas filas de ``licitaciones_history`` quedan con ``id > after_id``."""
    with connect_read() as conn:
        fila = conn.execute(
            "SELECT COUNT(*) FROM licitaciones_history WHERE id > %s", (after_id,)
        ).fetchone()
    return int(fila[0]) if fila else 0


def estados_actuales(
    conn: _PgConnAdapter, ids_externos: Sequence[str]
) -> dict[str, dict[str, object]]:
    """:data:`COLUMNAS_ESTADO_ACTUAL` de varias licitaciones; la que ya no existe no aparece."""
    ids = list(dict.fromkeys(ids_externos))
    if not ids:
        return {}
    filas = conn.execute(
        "SELECT id_externo, "
        + ", ".join(COLUMNAS_ESTADO_ACTUAL)
        + " FROM licitaciones WHERE id_externo = ANY(%s)",
        (ids,),
    ).fetchall()
    return {
        str(fila[0]): dict(zip(COLUMNAS_ESTADO_ACTUAL, fila[1:], strict=False)) for fila in filas
    }


def siguientes_snapshots_post_lote(
    conn: _PgConnAdapter, ultimos_por_expediente: Mapping[str, int]
) -> dict[str, dict[str, object]]:
    """Primer snapshot posterior en ``licitaciones_history`` para cada ``(id_externo, max_id)``.

    Evita que un cambio partido entre dos lotes salte directamente a la fila
    actual de ``licitaciones`` perdiendo estados intermedios (p. ej.
    ``PUB -> ADJ -> RES``).
    """
    if not ultimos_por_expediente:
        return {}
    ids = list(ultimos_por_expediente.keys())
    max_ids = [int(ultimos_por_expediente[k]) for k in ids]
    filas = conn.execute(
        "SELECT DISTINCT ON (h.id_externo) h.id_externo, h.snapshot_json "
        "FROM licitaciones_history h "
        "JOIN (SELECT * FROM unnest(%s::text[], %s::bigint[])) AS p(id_externo, max_id) "
        "  ON h.id_externo = p.id_externo AND h.id > p.max_id "
        "ORDER BY h.id_externo, h.id ASC",
        (ids, max_ids),
    ).fetchall()
    resultado: dict[str, dict[str, object]] = {}
    for ext_id, raw_snapshot in filas:
        try:
            parsed = json.loads(str(raw_snapshot))
        except (TypeError, ValueError):
            continue
        if isinstance(parsed, dict):
            resultado[str(ext_id)] = parsed
    return resultado


_INSERT_EVENTO_SQL = (
    "INSERT INTO contrato_eventos "
    "(licitacion_id, tipo, fecha, campo, valor_antes, valor_despues, "
    " importe_delta, detalle, history_id) "
    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s) "
    "ON CONFLICT (history_id, tipo, COALESCE(campo, '')) "
    "WHERE history_id IS NOT NULL DO NOTHING"
)


def insertar_eventos(conn: _PgConnAdapter, eventos: Sequence[EventoContratoPendiente]) -> None:
    """Escribe un lote de eventos en bloque; idempotente por ``(history_id, tipo, campo)``.

    Re-procesar la misma fila de historial no duplica: el índice único
    ``idx_eventos_dedupe`` convierte el segundo ``INSERT`` en un no-op.
    """
    if not eventos:
        return
    conn.executemany(
        _INSERT_EVENTO_SQL,
        [
            (
                ev["licitacion_id"],
                ev["tipo"],
                ev["fecha"],
                ev["campo"],
                ev["valor_antes"],
                ev["valor_despues"],
                ev["importe_delta"],
                ev["detalle"],
                ev["history_id"],
            )
            for ev in eventos
        ],
    )


class EventoTimelineRow(TypedDict):
    """Una fila de :func:`timeline` (eventos materializados más hitos implícitos)."""

    fecha: str
    tipo: str
    campo: str | None
    valor_antes: str | None
    valor_despues: str | None
    importe_delta: float | None
    detalle: str | None
    #: Solo en ``duracion_valor``: en qué unidad estaba cada valor (``MON``, ``ANN``…).
    unidad_antes: str | None
    unidad_despues: str | None


# Como el importe en `db/historial_ruido.py`: el snapshot es texto, puede estar truncado y no ser JSON.
_UNIDAD_EN_SNAPSHOT = r'(?<!\\)"duracion_unidad": "([^"]+)"'


class EventoRecienteRow(TypedDict):
    """Una fila de :func:`eventos_recientes`."""

    licitacion_id: str
    tipo: str
    fecha: str
    detalle: str | None
    importe_delta: float | None
    titulo: str
    organo_contratacion: str | None
    fuente: str


class EventosDeTipo(TypedDict):
    """Una fila de :func:`eventos_por_tipo`."""

    tipo: str
    n: int


class EventoDeLicitacionRow(TypedDict):
    """Una fila de :func:`eventos_de_licitacion`."""

    id: int
    licitacion_id: str
    tipo: str
    fecha: str
    campo: str | None
    valor_antes: str | None
    valor_despues: str | None
    importe_delta: float | None
    detalle: str | None


def timeline(licitacion_id: str) -> list[EventoTimelineRow]:
    """Línea de tiempo completa de un contrato.

    Une los eventos materializados con los hitos implícitos en los datos:
    publicación (licitaciones.fecha_publicacion) y adjudicaciones por empresa
    (adjudicaciones.fecha_adjudicacion, con nombre canónico del maestro).

    ``fecha_publicacion`` es la primera publicación que trae la fuente, y no
    siempre es un anuncio de licitación: un contrato menor (``AGR``, la
    publicación agregada de la PSCP) se publica meses después de adjudicarse, y
    un procedimiento sin anuncio previo aparece por primera vez con su
    adjudicación. La fecha es correcta, pero con el título debajo la cronología
    se leía como «adjudicada antes de licitarse»; en esos casos el ``detalle``
    dice qué se publicó.

    Un cambio de duración guarda los dos números pero no su unidad, y «24 meses →
    3 años» se leería al revés con la de hoy. Sale del historial: la de antes, del
    snapshot del que se derivó el evento; la de después, del siguiente o, si no
    hay, de la fila actual.

    shortcut: el historial se purga a los RETENTION_LICITACIONES_HISTORY_DAYS y
    entonces quedan los números sin unidad; si hacen falta más atrás, guardar la
    unidad en ``contrato_eventos`` al derivar el evento.
    """
    with connect_read() as c:
        return typed_rows(
            EventoTimelineRow,
            rows_to_dicts(
                c.execute(
                    """
                SELECT fecha, tipo, campo, valor_antes, valor_despues,
                       importe_delta, detalle, unidad_antes, unidad_despues
                FROM (
                SELECT ev.fecha, ev.tipo, ev.campo, ev.valor_antes, ev.valor_despues,
                       ev.importe_delta, ev.detalle,
                       substring(h.snapshot_json FROM %(unidad)s::text) AS unidad_antes,
                       CASE
                           WHEN sig.id IS NOT NULL
                               THEN substring(sig.snapshot_json FROM %(unidad)s::text)
                           WHEN h.id IS NOT NULL THEN l.duracion_unidad
                       END AS unidad_despues,
                       ev.id AS orden
                FROM contrato_eventos ev
                LEFT JOIN licitaciones l ON l.id_externo = ev.licitacion_id
                LEFT JOIN licitaciones_history h
                    ON h.id = ev.history_id AND ev.campo = 'duracion_valor'
                LEFT JOIN LATERAL (
                    SELECT n.id, n.snapshot_json
                    FROM licitaciones_history n
                    WHERE n.id_externo = h.id_externo AND n.id > h.id
                    ORDER BY n.id
                    LIMIT 1
                ) sig ON true
                WHERE ev.licitacion_id = %(id)s
                UNION ALL
                SELECT substr(l.fecha_publicacion, 1, 10), 'publicacion',
                       NULL, NULL, NULL, NULL,
                       CASE
                           -- `estado` es la última fase y `fecha_publicacion` la
                           -- primera: un AGR puede venir de un anuncio anterior.
                           WHEN substr(l.fecha_publicacion, 1, 10) > (
                               SELECT min(substr(a.fecha_adjudicacion, 1, 10))
                               FROM adjudicaciones a
                               WHERE a.licitacion_id = l.id_externo
                           ) THEN CASE
                               WHEN l.estado = 'AGR' THEN 'Publicación agregada: el órgano publica el contrato después de adjudicarlo'
                               ELSE 'Publicado después de la adjudicación'
                           END
                           ELSE l.titulo
                       END,
                       NULL, NULL, NULL
                FROM licitaciones l
                WHERE l.id_externo = %(id)s AND l.fecha_publicacion IS NOT NULL
                UNION ALL
                SELECT substr(a.fecha_adjudicacion, 1, 10), 'adjudicacion',
                       'adjudicatario', NULL, COALESCE(e.nombre_canonico, a.nombre),
                       a.importe_adjudicado,
                       'adjudicado a ' || COALESCE(e.nombre_canonico, a.nombre),
                       NULL, NULL, NULL
                FROM adjudicaciones a
                LEFT JOIN empresas e ON e.empresa_id = a.empresa_id
                WHERE a.licitacion_id = %(id)s AND a.fecha_adjudicacion IS NOT NULL
                ) hitos
                ORDER BY fecha, orden NULLS FIRST
                """,
                    {"id": licitacion_id, "unidad": _UNIDAD_EN_SNAPSHOT},
                )
            ),
        )


def _filtro_eventos(
    *,
    tipos: tuple[str, ...] | None,
    dias: int,
    desde: str | None,
    hasta: str | None,
    filters: LicitacionesFilters | None,
) -> tuple[str, list[object]]:
    """``WHERE`` del feed sobre ``contrato_eventos ev JOIN licitaciones l``.

    Una sola cláusula para la lista y para el reparto por tipo: si cada uno
    construyera la suya, el recuento podría medir otra ventana u otro ámbito que
    las filas que resume.

    Las fechas van aparte de ``filters`` a propósito: ahí acotarían
    ``fecha_publicacion`` (cuándo se publicó el expediente) y aquí lo que se
    pregunta es cuándo se movió el contrato. ``desde`` sustituye a la ventana
    relativa de ``dias``; ``hasta`` la remata por arriba.
    """
    cutoff_expr = "to_char(CURRENT_DATE - (%s * INTERVAL '1 day'), 'YYYY-MM-DD')"
    clauses: list[str] = []
    params: list[object] = []
    if desde:
        clauses.append("ev.fecha >= %s")
        params.append(desde)
    else:
        # cutoff_expr es un fragmento constante; el valor va con placeholder
        clauses.append(f"ev.fecha >= {cutoff_expr}")
        params.append(max(1, int(dias)))
    if hasta:
        clauses.append("ev.fecha <= %s")
        params.append(hasta)
    if tipos:
        placeholders = ",".join("%s" for _ in tipos)
        clauses.append(f"ev.tipo IN ({placeholders})")
        params.extend(tipos)
    if filters is not None and not filters.is_empty():
        lic_where, lic_params = build_licitaciones_where(filters, alias="l")
        clauses.append(f"({lic_where})")
        params.extend(lic_params)
    return " AND ".join(clauses), params


def eventos_recientes(
    *,
    tipos: tuple[str, ...] | None = None,
    dias: int = 30,
    limit: int = 100,
    desde: str | None = None,
    hasta: str | None = None,
    filters: LicitacionesFilters | None = None,
) -> list[EventoRecienteRow]:
    """Feed de eventos recientes (modificaciones, prórrogas…) para el dashboard.

    ``filters`` acota el feed al mismo universo de licitaciones que el resto del
    Resumen (CCAA, tecnología, estado, importe mínimo, búsqueda…): el JOIN con
    ``licitaciones`` ya estaba ahí para el título, así que el ámbito se aplica
    sobre él con el mismo ``WHERE`` que las agregaciones. Ventana y fechas, en
    :func:`_filtro_eventos`.
    """
    where, params = _filtro_eventos(
        tipos=tipos, dias=dias, desde=desde, hasta=hasta, filters=filters
    )
    # Lo único interpolado son fragmentos construidos aquí o en
    # `build_licitaciones_where`; todo valor de usuario va con placeholder.
    sql = (
        "SELECT ev.licitacion_id, ev.tipo, ev.fecha, ev.detalle, ev.importe_delta, "
        "       l.titulo, l.organo_contratacion, l.fuente "
        "FROM contrato_eventos ev "
        "JOIN licitaciones l ON l.id_externo = ev.licitacion_id "
        "WHERE " + where + " ORDER BY ev.fecha DESC LIMIT %s"
    )
    params.append(max(1, min(int(limit), 500)))
    with connect_read() as c:
        return typed_rows(EventoRecienteRow, rows_to_dicts(c.execute(sql, params)))


def eventos_por_tipo(
    *,
    tipos: tuple[str, ...] | None = None,
    dias: int = 30,
    desde: str | None = None,
    hasta: str | None = None,
    filters: LicitacionesFilters | None = None,
) -> list[EventosDeTipo]:
    """Cuántos movimientos de cada tipo hay en la ventana y el ámbito del feed.

    El feed devuelve como mucho ``limit`` filas, y contarlas en el navegador
    daría el reparto de la muestra, no el de la ventana (ADR-014). Esto cuenta
    en SQL sobre el mismo ``WHERE`` y sin tope: la cardinalidad la acota el
    ``GROUP BY tipo`` (los tipos de eventos derivados y del historial, unos
    pocos), no el número de movimientos (ADR-023).
    """
    where, params = _filtro_eventos(
        tipos=tipos, dias=dias, desde=desde, hasta=hasta, filters=filters
    )
    sql = (
        "SELECT ev.tipo, COUNT(*) AS n "
        "FROM contrato_eventos ev "
        "JOIN licitaciones l ON l.id_externo = ev.licitacion_id "
        "WHERE " + where + " GROUP BY ev.tipo ORDER BY n DESC, ev.tipo"
    )
    with connect_read() as c:
        return [{"tipo": tipo, "n": int(n)} for tipo, n in c.execute(sql, params).fetchall()]


# Los dos únicos tipos que hoy se usan como proxy de satisfacción del cliente
# en el etiquetado de retención. Se acotan en SQL para no traer a Python el
# resto del log de eventos (adjudicacion, formalizacion, anulacion, ...).
TIPOS_SATISFACCION: tuple[str, ...] = ("modificacion", "prorroga")


def contar_por_licitacion_y_tipo(
    tipos: tuple[str, ...] = TIPOS_SATISFACCION,
) -> dict[str, dict[str, int]]:
    """Nº de eventos por licitación y tipo: ``{licitacion_id: {tipo: n}}``.

    Las licitaciones sin eventos de los tipos pedidos **no aparecen** en el
    resultado; el llamador decide qué significa la ausencia (en el etiquetado
    de retención, cero).

    El SQL vivía en ``services/ml/retencion_labels.py``; se movió aquí al sacar
    ese módulo del ratchet TID251.
    """
    # Lo interpolado es solo la lista de `%s` (una por tipo pedido); los valores
    # viajan como parámetros, nunca dentro del SQL.
    placeholders = ",".join("%s" for _ in tipos)
    sql = (
        "SELECT licitacion_id, tipo, COUNT(*) AS n FROM contrato_eventos "
        f"WHERE tipo IN ({placeholders}) GROUP BY licitacion_id, tipo"
    )
    with connect_read() as c:
        rows = rows_to_dicts(c.execute(sql, tipos))
    out: dict[str, dict[str, int]] = defaultdict(dict)
    for r in rows:
        out[str(r["licitacion_id"])][str(r["tipo"])] = int(r["n"])
    return out


def eventos_de_licitacion(licitacion_id: str) -> list[EventoDeLicitacionRow]:
    """Los eventos materializados de un contrato, del más antiguo al más nuevo.

    Es lo que enseña ``GET /pursuits/cartera/{id}/eventos``: el ciclo de vida
    del contrato vigente (adjudicación, formalización, modificaciones,
    prórrogas, anulación) tal como lo derivó ``services/contract_events.py``.
    Sólo la tabla, sin los hitos implícitos que añade :func:`timeline`
    (publicación, adjudicaciones): la
    cartera pregunta qué le pasó al contrato **después** de ganarlo.

    ``id`` desempata dos eventos del mismo día en el orden en que se
    derivaron, que es el orden del historial.
    """
    with connect_read() as c:
        return typed_rows(
            EventoDeLicitacionRow,
            rows_to_dicts(
                c.execute(
                    "SELECT id, licitacion_id, tipo, fecha, campo, valor_antes, valor_despues, "
                    "       importe_delta, detalle "
                    "FROM contrato_eventos WHERE licitacion_id = %s ORDER BY fecha, id",
                    (licitacion_id,),
                )
            ),
        )
