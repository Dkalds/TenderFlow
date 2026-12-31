"""SQL de «qué cambió desde tu última visita» (F5.4) y de los avisos F5.1/F5.2.

Tres consultas acotadas por una marca temporal (``desde``) y por lo que el
usuario sigue. Todas llevan ``LIMIT``: la banda del Resumen enseña unas pocas
líneas, y traerse un mes de cambios para pintar cinco sería pagar el coste sin
usarlo.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any, TypedDict, cast

from db.database import connect_read
from db.repositories.base import rows_to_dicts
from db.sql_fragments import fechas_ts_lectura_activa, instante_sql, param_instante_sql

__all__ = [
    "AvisosSeguidosRepository",
    "NovedadesRepository",
    "ResolucionSeguida",
    "ResolucionVinculadaTarde",
]


class ResolucionSeguida(TypedDict):
    """Una resolución de recurso sobre un expediente seguido (aviso F5.2)."""

    resolucion_id: int
    licitacion_id: str
    sentido: str | None
    fecha: str | None
    tribunal: str
    numero_resolucion: str
    titulo: str | None


class ResolucionVinculadaTarde(ResolucionSeguida):
    """La misma, con cuándo se enlazó con su expediente (v186)."""

    vinculada_en: datetime


#: Predicado de identidad sobre ``watchlist_items w`` (v181, ADR-030 fase 3).
#: Parámetros: ``(user_id, user_id)``. Un favorito sin id es tuyo si lleva la
#: clave que ``clave_legada_de_usuario`` calcula con tu correo actual, como en
#: ``db/repositories/watchlist.py``.
_IDENT_W = "(w.user_id = %s OR (w.user_id IS NULL AND w.user_key = clave_legada_de_usuario(%s)))"


#: Cuándo llegó una resolución a lo que el usuario sigue (v186): al vincularse
#: con su licitación si fue después de entrar, y si no al entrar. Su ``fecha``
#: no sirve: una resolución ingerida o vinculada días después de dictarse ya
#: tiene una fecha anterior a la visita y no saldría nunca.
_LLEGADA_R = "COALESCE(r.vinculada_en, r.llegada_en)"


class NovedadesRepository:
    """Lo que ha pasado, desde una fecha, en lo que el usuario sigue."""

    def cambios_en_seguidos(
        self, *, user_id: int, desde_iso: str, limit: int = 50
    ) -> list[dict[str, object]]:
        """Cambios registrados en `licitaciones_history` de expedientes seguidos.

        Devuelve el **snapshot anterior y el actual** para que el servicio
        pueda ponerle nombre al cambio (F5.3) sin volver a consultar. Es lo
        que permite que la clasificación viva en un módulo puro.

        Se une por `id_externo` contra `watchlist_items` del usuario: sin esa
        unión la consulta traería los cambios de todo el corpus, que son miles
        al día.
        """
        # Con `FECHAS_TS_LECTURA`, el corte compara instantes (sombra de v159
        # o, si falta, el texto convertido); apagado, el texto de siempre.
        capturado = instante_sql("licitaciones_history", "captured_at", "h")
        with connect_read() as c:
            cur = c.execute(
                "SELECT h.id_externo, h.captured_at, h.changed_fields, h.snapshot_json, "
                "       l.titulo, l.estado, l.fecha_limite, l.importe, l.organo_contratacion "
                "FROM licitaciones_history h "
                "JOIN watchlist_items w ON w.id_externo = h.id_externo "
                "JOIN licitaciones l ON l.id_externo = h.id_externo "
                f"WHERE {_IDENT_W} AND {capturado} >= {param_instante_sql()} "
                f"ORDER BY {capturado} DESC "
                "LIMIT %s",
                (user_id, user_id, desde_iso, limit),
            )
            return rows_to_dicts(cur)

    def documentos_nuevos_en_seguidos(
        self, *, user_id: int, desde_iso: str, limit: int = 50
    ) -> list[dict[str, object]]:
        """Adjuntos publicados después de ``desde_iso`` en expedientes seguidos.

        La identidad va por ``source_hash`` (v88): sin él, la rotación del
        token en la URL de PLACSP hace parecer nuevo cada día el mismo pliego,
        y el aviso de F5.1 sería ruido diario en vez de una señal. Se agrupa
        por hash y se toma la primera aparición, que es la fecha en que de
        verdad se publicó.

        ``created_at`` se compara como instante y no como texto: hasta v151 su
        ``DEFAULT now()`` lo escribía con espacio (``2026-09-16 15:00:00+00``)
        y el corte llega con ``T``, así que ``' ' < 'T'`` dejaba fuera todo
        pliego publicado el mismo día de la visita. Las filas anteriores a
        v151 que no se hayan normalizado siguen comparando bien así.

        Con ``FECHAS_TS_LECTURA`` el instante sale de la sombra de ``v159``
        (``created_at_ts``) y, donde falte, de la misma conversión que la
        sombra; el cast directo de siempre queda para el flag apagado.
        """
        creado = (
            instante_sql("documentos", "created_at", "d")
            if fechas_ts_lectura_activa()
            else "d.created_at::timestamptz"
        )
        with connect_read() as c:
            cur = c.execute(
                "SELECT d.licitacion_id, d.tipo, d.filename, "
                f"       MIN({creado}) AS publicado_en, l.titulo "
                "FROM documentos d "
                "JOIN watchlist_items w ON w.id_externo = d.licitacion_id "
                "JOIN licitaciones l ON l.id_externo = d.licitacion_id "
                f"WHERE {_IDENT_W} AND {creado} >= %s::timestamptz AND d.retirado_at IS NULL "
                "GROUP BY COALESCE(d.source_hash, d.uri), d.licitacion_id, d.tipo, "
                "         d.filename, l.titulo "
                "ORDER BY publicado_en DESC "
                "LIMIT %s",
                (user_id, user_id, desde_iso, limit),
            )
            return rows_to_dicts(cur)

    def recursos_en_seguidos(
        self, *, user_id: int, desde_iso: str, limit: int = 20
    ) -> list[dict[str, object]]:
        """Resoluciones de recurso llegadas a expedientes seguidos después de ``desde_iso`` (F5.2)."""
        with connect_read() as c:
            cur = c.execute(
                "SELECT r.licitacion_id, r.sentido, r.fecha, r.organo, l.titulo, "
                f"       {_LLEGADA_R} AS llegada "
                "FROM resoluciones_recurso r "
                "JOIN watchlist_items w ON w.id_externo = r.licitacion_id "
                "JOIN licitaciones l ON l.id_externo = r.licitacion_id "
                f"WHERE {_IDENT_W} AND {_LLEGADA_R} > %s::timestamptz "
                "ORDER BY llegada DESC "
                "LIMIT %s",
                (user_id, user_id, desde_iso, limit),
            )
            return rows_to_dicts(cur)

    # ── Un solo expediente: la franja «cambió desde tu última visita» de la ficha.
    # Las mismas tres fuentes que arriba, sin la unión con lo seguido: quien
    # abre la ficha la está mirando, la siga o no.

    def cambios_de(
        self, id_externo: str, *, desde_iso: str, limit: int = 20
    ) -> list[dict[str, object]]:
        """Cambios de `licitaciones_history` de un expediente desde ``desde_iso``."""
        capturado = instante_sql("licitaciones_history", "captured_at", "h")
        with connect_read() as c:
            cur = c.execute(
                "SELECT h.id_externo, h.captured_at, h.changed_fields, h.snapshot_json, "
                "       l.titulo, l.estado, l.fecha_limite, l.importe, l.organo_contratacion "
                "FROM licitaciones_history h "
                "JOIN licitaciones l ON l.id_externo = h.id_externo "
                f"WHERE h.id_externo = %s AND {capturado} >= {param_instante_sql()} "
                f"ORDER BY {capturado} DESC "
                "LIMIT %s",
                (id_externo, desde_iso, limit),
            )
            return rows_to_dicts(cur)

    def documentos_nuevos_de(
        self, id_externo: str, *, desde_iso: str, limit: int = 20
    ) -> list[dict[str, object]]:
        """Adjuntos de un expediente publicados después de ``desde_iso``.

        Misma identidad por ``source_hash`` que :meth:`documentos_nuevos_en_seguidos`.
        """
        creado = (
            instante_sql("documentos", "created_at", "d")
            if fechas_ts_lectura_activa()
            else "d.created_at::timestamptz"
        )
        with connect_read() as c:
            cur = c.execute(
                "SELECT d.licitacion_id, d.tipo, d.filename, "
                f"       MIN({creado}) AS publicado_en "
                "FROM documentos d "
                "WHERE d.licitacion_id = %s AND d.retirado_at IS NULL "
                "GROUP BY COALESCE(d.source_hash, d.uri), d.licitacion_id, d.tipo, d.filename "
                f"HAVING MIN({creado}) >= %s::timestamptz "
                "ORDER BY publicado_en DESC "
                "LIMIT %s",
                (id_externo, desde_iso, limit),
            )
            return rows_to_dicts(cur)

    def recursos_de(
        self, id_externo: str, *, desde_iso: str, limit: int = 10
    ) -> list[dict[str, object]]:
        """Resoluciones de recurso llegadas a un expediente después de ``desde_iso``."""
        with connect_read() as c:
            cur = c.execute(
                f"SELECT r.licitacion_id, r.sentido, r.fecha, {_LLEGADA_R} AS llegada "
                "FROM resoluciones_recurso r "
                f"WHERE r.licitacion_id = %s AND {_LLEGADA_R} > %s::timestamptz "
                "ORDER BY llegada DESC "
                "LIMIT %s",
                (id_externo, desde_iso, limit),
            )
            return rows_to_dicts(cur)

    def pursuits_movidos(
        self, organization_id: int, *, desde_iso: str, limit: int = 30
    ) -> list[dict[str, object]]:
        """Oportunidades del equipo abiertas o cambiadas de fase desde ``desde_iso``.

        Una fila por oportunidad, con su último movimiento: ``fase`` es la fase
        a la que pasó, o ``NULL`` si lo último fue abrirla. El ``LIMIT`` cuenta
        oportunidades.

        Se lee del ledger (`pursuit_events`) y no de `pursuits.updated_at`:
        editar un importe o anotar una pregunta también toca la fila, y eso no
        es moverla.
        """
        creado = instante_sql("pursuit_events", "created_at", "e")
        with connect_read() as c:
            cur = c.execute(
                "WITH ultimo AS ("
                "SELECT DISTINCT ON (e.pursuit_id) e.pursuit_id, e.created_at, "
                f"      {creado} AS instante, "
                "       e.payload_json::jsonb #>> '{changes,status,to}' AS fase "
                "FROM pursuit_events e "
                "WHERE e.organization_id = %s "
                "  AND (e.event_type = 'pursuit.created' "
                "       OR (e.event_type = 'pursuit.updated' "
                "           AND e.payload_json::jsonb #>> '{changes,status,to}' "
                "               <> COALESCE(e.payload_json::jsonb #>> '{changes,status,from}', ''))) "
                f"AND {creado} >= {param_instante_sql()} "
                f"ORDER BY e.pursuit_id, {creado} DESC, e.id DESC"
                ") "
                "SELECT u.pursuit_id, u.created_at, u.fase, p.licitacion_id, l.titulo "
                "FROM ultimo u "
                "JOIN pursuits p ON p.id = u.pursuit_id "
                "JOIN licitaciones l ON l.id_externo = p.licitacion_id "
                "ORDER BY u.instante DESC "
                "LIMIT %s",
                (organization_id, desde_iso, limit),
            )
            return rows_to_dicts(cur)


#: Un expediente «seguido» a efectos de los avisos del outbox: favorito de
#: alguien u oportunidad abierta de alguna organización. Es el mismo criterio
#: que ``db.events.seguidores_de_licitaciones``, expresado como ``EXISTS`` para
#: poder filtrar en la consulta de candidatos en vez de preguntar fila a fila.
_SEGUIDO = (
    "(EXISTS (SELECT 1 FROM watchlist_items w WHERE w.id_externo = {col}) "
    " OR EXISTS (SELECT 1 FROM pursuits p WHERE p.licitacion_id = {col} "
    "            AND p.status NOT IN ('won', 'lost', 'withdrawn')))"
)


class AvisosSeguidosRepository:
    """Candidatos de los avisos F5.1 y F5.2 del outbox, por cursor de id.

    El productor (``services/avisos_outbox.py``) guarda el último id visto en
    ``ingestion_cursors`` y pide lo que llegó después **hasta un tope fijado al
    empezar** (``hasta_id``): así el cursor puede avanzar hasta el tope aunque
    la mayoría de filas nuevas sean de expedientes que no sigue nadie y por
    eso no vuelvan en la consulta.
    """

    def max_documento_id(self) -> int:
        with connect_read() as c:
            row = c.execute("SELECT COALESCE(MAX(id), 0) FROM documentos").fetchone()
        return int(row[0]) if row else 0

    def documentos_nuevos_seguidos(
        self, *, desde_id: int, hasta_id: int, limit: int = 500
    ) -> list[dict[str, Any]]:
        """Adjuntos con ``desde_id < id <= hasta_id`` de expedientes seguidos.

        Un adjunto cuyo ``source_hash`` ya existía en el mismo expediente con
        un id anterior **no** es nuevo: es el mismo pliego con el token de la
        URL rotado (v88). Sin ese corte, el aviso de F5.1 sería ruido diario.
        """
        with connect_read() as c:
            cur = c.execute(
                "SELECT d.id AS documento_id, d.licitacion_id, d.tipo, d.filename, "
                "       d.created_at, l.titulo "
                "FROM documentos d "
                "JOIN licitaciones l ON l.id_externo = d.licitacion_id "
                "WHERE d.id > %s AND d.id <= %s AND d.retirado_at IS NULL "
                "  AND NOT EXISTS ("
                "    SELECT 1 FROM documentos d2 "
                "    WHERE d2.licitacion_id = d.licitacion_id AND d2.id < d.id "
                "      AND d.source_hash IS NOT NULL AND d2.source_hash = d.source_hash"
                "  ) "
                f"  AND {_SEGUIDO.format(col='d.licitacion_id')} "
                "ORDER BY d.id "
                "LIMIT %s",
                (desde_id, hasta_id, limit),
            )
            return rows_to_dicts(cur)

    def max_resolucion_id(self) -> int:
        with connect_read() as c:
            row = c.execute("SELECT COALESCE(MAX(id), 0) FROM resoluciones_recurso").fetchone()
        return int(row[0]) if row else 0

    def recursos_seguidos(
        self, *, desde_id: int, hasta_id: int, limit: int = 200
    ) -> list[ResolucionSeguida]:
        """Resoluciones con ``desde_id < id <= hasta_id`` sobre expedientes seguidos.

        Sólo las que ya vienen enlazadas a un expediente (``licitacion_id``):
        la que se enlaza **después** de que el cursor la dejara atrás la
        recoge :meth:`recursos_vinculados_tarde`, por ``vinculada_en``.
        """
        with connect_read() as c:
            cur = c.execute(
                "SELECT r.id AS resolucion_id, r.licitacion_id, r.sentido, r.fecha, "
                "       r.tribunal, r.numero_resolucion, l.titulo "
                "FROM resoluciones_recurso r "
                "JOIN licitaciones l ON l.id_externo = r.licitacion_id "
                "WHERE r.id > %s AND r.id <= %s AND r.licitacion_id IS NOT NULL "
                f"  AND {_SEGUIDO.format(col='r.licitacion_id')} "
                "ORDER BY r.id "
                "LIMIT %s",
                (desde_id, hasta_id, limit),
            )
            return cast(list[ResolucionSeguida], rows_to_dicts(cur))

    def recursos_vinculados_tarde(
        self, *, desde: str, desde_id: int, hasta: str, limit: int = 200
    ) -> list[ResolucionVinculadaTarde]:
        """Resoluciones enlazadas a un expediente seguido después de entrar (v186).

        Cursor compuesto ``(vinculada_en, id)``: el vinculador enlaza varias en
        una transacción con el mismo ``now()``, y un cursor solo de instante
        saltaría las empatadas que no cupieron en el lote. ``hasta`` acota por
        arriba para que no se lea una fila cuyo enlace aún no hizo COMMIT.
        """
        with connect_read() as c:
            cur = c.execute(
                "SELECT r.id AS resolucion_id, r.licitacion_id, r.sentido, r.fecha, "
                "       r.tribunal, r.numero_resolucion, l.titulo, "
                "       r.vinculada_en "
                "FROM resoluciones_recurso r "
                "JOIN licitaciones l ON l.id_externo = r.licitacion_id "
                "WHERE r.vinculada_en IS NOT NULL "
                "  AND (r.vinculada_en, r.id) > (%s::timestamptz, %s) "
                "  AND r.vinculada_en <= %s::timestamptz "
                f"  AND {_SEGUIDO.format(col='r.licitacion_id')} "
                "ORDER BY r.vinculada_en, r.id "
                "LIMIT %s",
                (desde, desde_id, hasta, limit),
            )
            return cast(list[ResolucionVinculadaTarde], rows_to_dicts(cur))
