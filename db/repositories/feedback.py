"""Repository para ml_feedback."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any, TypedDict, cast

from db.database import connect, connect_read, now_utc_iso
from db.repositories.base import PREFIJO_AUTO, rows_to_dicts, typed_rows
from observability.logging import get_logger

log = get_logger(__name__)

#: Un reporte que cerró ``scraper.reportes_dato`` y no una persona.
_CERRADO_POR_REGLA = (
    f"left(coalesce(f.reporte_resuelto_por, ''), {len(PREFIJO_AUTO)}) = '{PREFIJO_AUTO}'"
)

#: Etiqueta de la revisión humana desde el plan de clasificación en tres
#: niveles (2026-09-27): `relevante` = «es TI». Las filas `human` anteriores
#: significaban «es SAP» y se conservan como histórico.
FUENTE_REVISION_TI = "revision_ti"
#: Las filas humanas anteriores a ese plan: su `relevante` era «es SAP». La
#: cola de revisión (`db/repositories/revision_ti.py`, motivo `legado`) las
#: vuelve a pedir hasta que tengan una fila `revision_ti`.
FUENTE_LEGADO = "human"
#: Las dos fuentes de etiqueta humana de familia (tecnologia/secundarias).
FUENTES_HUMANAS: tuple[str, ...] = (FUENTE_LEGADO, FUENTE_REVISION_TI)


#: Reportes de dato que una persona puede tener abiertos a la vez: la mitad de lo que
#: cabe en una pasada de ``reportes_dato``, que los va cerrando.
MAX_REPORTES_ABIERTOS = 25


class TopeDeReportesAlcanzado(Exception):
    """La persona ya tiene abiertos los reportes que caben."""

    def __init__(self) -> None:
        super().__init__(
            f"Tienes {MAX_REPORTES_ABIERTOS} reportes sin resolver, que es el máximo. "
            "Podrás enviar más cuando se contrasten."
        )


class EstadisticasFeedback(TypedDict):
    """Conteos de ``ml_feedback``; los ``SUM`` son ``NULL`` con la tabla vacía."""

    total: int
    positivos: int | None
    negativos: int | None
    last_feedback_at: str | None


class FilaRevisionTi(TypedDict):
    """Revisión humana vigente de un expediente, con lo que el golden set lee del anuncio."""

    expediente: str
    relevante: int
    tecnologia: str | None
    #: Array JSON serializado (v44).
    tecnologias_secundarias: str | None
    created_at: str
    fuente: str
    fecha_publicacion: str | None
    titulo: str | None
    descripcion: str | None
    cpv: str | None


class ReporteDato(TypedDict):
    """Un reporte de dato de un usuario sobre un expediente."""

    id: int
    expediente: str
    tipo: str
    nota: str | None
    created_at: str
    titulo: str | None
    fuente: str | None
    #: ``None`` mientras está abierto (v210).
    estado: str | None
    #: ``auto:<regla>``, o el id de la persona que lo cerró.
    resuelto_por: str | None
    resuelto_en: str | None


class ReporteAbierto(TypedDict):
    """Un reporte por contrastar, con lo que hace falta para avisar del resultado."""

    id: int
    expediente: str
    tipo: str
    created_at: str
    user_id: int | None
    intentos: int
    huella: str | None
    titulo: str | None


class DatosReportables(TypedDict):
    """Lo que un usuario puede reportar como mal, tal como está hoy en la base."""

    id_externo: str
    fuente: str | None
    fecha_extraccion: str | None
    importe: float | None
    importe_base_sin_iva: float | None
    importe_con_iva: float | None
    valor_estimado: float | None
    ccaa: str | None
    provincia: str | None
    #: ``[nif, nombre]`` por adjudicación.
    adjudicatarios: list[list[str | None]]
    #: ``"<estado> <duplicada> <canónica>"`` por marca, en cualquiera de los dos lados.
    marcas_duplicado: list[str]


class FeedbackRepository:
    def insert(
        self,
        *,
        expediente: str,
        relevante: bool,
        nota: str,
        tecnologia: str | None = None,
        tecnologias_secundarias: list[str] | None = None,
        model_version: int | None = None,
        user_id: int | None = None,
        source: str = "human",
    ) -> str:
        """Inserta feedback y devuelve el timestamp de creación.

        ``source`` distingue la etiqueta puesta por una persona
        (:data:`FUENTES_HUMANAS`: ``'human'``, el default -- lo que era todo
        antes de v80 --, y ``'revision_ti'`` desde el plan de clasificación en
        tres niveles, que es lo que escribe ``POST /api/v1/feedback``) de la
        automática del etiquetado por LLM (``'llm_batch'``). El entrenamiento
        del binario mira solo ``revision_ti`` (su `relevante` es «es TI»); el
        contador de reentrenamiento mira las dos. Ver el docstring de la
        migración ``v80_ml_feedback_source``.
        """
        import json

        now = now_utc_iso()
        ts_json = (
            json.dumps(tecnologias_secundarias, ensure_ascii=False)
            if tecnologias_secundarias
            else None
        )
        with connect() as c:
            c.execute(
                "INSERT INTO ml_feedback "
                "(expediente, relevante, nota, tecnologia, tecnologias_secundarias, "
                "model_version, user_id, source, created_at) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    expediente,
                    1 if relevante else 0,
                    nota,
                    tecnologia,
                    ts_json,
                    model_version,
                    user_id,
                    source,
                    now,
                ),
            )
        return now

    def insertar_reporte(
        self,
        *,
        expediente: str,
        prefijo: str,
        tipo: str,
        nota: str,
        user_id: int | None,
        huella: str | None,
    ) -> str:
        """Guarda un reporte de dato y devuelve cuándo se creó.

        Si esa persona ya tiene abierto el mismo, devuelve aquel y le añade el
        comentario nuevo; si el dato cambió desde entonces, pasa a ser un reporte de lo
        que hay ahora. Salvo el de duplicado: lo que cambia ahí es nuestra decisión sobre
        él. Los que envía una clave sin persona no se juntan: pueden ser de gente
        distinta. Lanza :class:`TopeDeReportesAlcanzado` si no caben más.
        """
        source = f"{prefijo}{tipo}"
        now = now_utc_iso()
        with connect() as c:
            # Dura lo que la transacción: dos altas a la vez no se ven al contar.
            c.execute(
                "SELECT pg_advisory_xact_lock(hashtext('tope_reportes:' || %s))",
                (str(user_id),),
            )
            if user_id is not None:
                abierto = c.execute(
                    "UPDATE ml_feedback SET nota = CASE WHEN position(%s IN nota) > 0 THEN nota "
                    "  ELSE left(concat_ws(E'\\n', NULLIF(nota, ''), %s::text), 2000) END "
                    "WHERE user_id = %s AND expediente = %s AND source = %s "
                    "  AND reporte_estado IS NULL RETURNING created_at",
                    (nota, nota, user_id, expediente, source),
                ).fetchone()
                if abierto is not None and tipo != "duplicado":
                    renovado = c.execute(
                        "UPDATE ml_feedback "
                        "SET created_at = %s, reporte_huella = %s, reporte_intentos = 0 "
                        "WHERE user_id = %s AND expediente = %s AND source = %s "
                        "  AND reporte_estado IS NULL AND reporte_huella IS DISTINCT FROM %s "
                        "RETURNING created_at",
                        (now, huella, user_id, expediente, source, huella),
                    ).fetchone()
                    abierto = renovado or abierto
                if abierto is not None:
                    return str(abierto[0])
            fila = c.execute(
                "SELECT COUNT(*) FROM ml_feedback "
                "WHERE (user_id = %s OR (%s::int IS NULL AND user_id IS NULL)) "
                "  AND source LIKE %s AND reporte_estado IS NULL",
                (user_id, user_id, f"{prefijo}%"),
            ).fetchone()
            if fila and int(fila[0]) >= MAX_REPORTES_ABIERTOS:
                raise TopeDeReportesAlcanzado
            c.execute(
                "INSERT INTO ml_feedback "
                "(expediente, relevante, nota, user_id, source, created_at, reporte_huella) "
                "VALUES (%s, 0, %s, %s, %s, %s, %s)",
                (expediente, nota, user_id, source, now, huella),
            )
        return now

    def existing_expedientes(self, expedientes: list[str]) -> set[str]:
        """Cuáles de estos expedientes ya tienen alguna fila de feedback.

        El etiquetado automático la usa para no insertar dos veces la misma
        licitación: ``ml_feedback`` no tiene unique sobre ``expediente`` ni
        upsert, así que la deduplicación es responsabilidad del que escribe.
        """
        if not expedientes:
            return set()
        with connect_read() as c:
            rows = c.execute(
                "SELECT DISTINCT expediente FROM ml_feedback WHERE expediente = ANY(%s)",
                (list(expedientes),),
            ).fetchall()
        return {str(r[0]) for r in rows}

    def stats(self) -> EstadisticasFeedback:
        with connect_read() as c:
            cur = c.execute(
                "SELECT "
                "  COUNT(*) AS total, "
                "  SUM(CASE WHEN relevante=1 THEN 1 ELSE 0 END) AS positivos, "
                "  SUM(CASE WHEN relevante=0 THEN 1 ELSE 0 END) AS negativos, "
                "  MAX(created_at) AS last_feedback_at "
                "FROM ml_feedback"
            )
            rows = typed_rows(EstadisticasFeedback, rows_to_dicts(cur))
        if not rows:
            return {"total": 0, "positivos": 0, "negativos": 0, "last_feedback_at": None}
        return rows[0]

    def exists_idempotency(self, key: str) -> dict[str, Any] | None:
        """Devuelve la respuesta cacheada si la idempotency key ya existe."""
        with connect_read() as c:
            row = c.execute(
                "SELECT response_json, created_at FROM idempotency_keys "
                "WHERE idem_key = %s AND endpoint = 'feedback'",
                (key,),
            ).fetchone()
        if not row:
            return None
        import json

        try:
            return cast(dict[str, Any], json.loads(row[0]))
        except Exception:
            # Un JSON corrupto en la caché de idempotencia se presenta como
            # "esta key no existe", así que la petición se reprocesa como nueva
            # — justo lo que la idempotencia venía a evitar.
            log.warning("feedback_idempotency_payload_corrupto", exc_info=True)
            return None

    def store_idempotency(self, key: str, response: dict[str, Any]) -> None:
        import json

        with connect() as c:
            c.execute(
                "INSERT INTO idempotency_keys "
                "(idem_key, endpoint, response_json, created_at) "
                "VALUES (%s, 'feedback', %s, %s) "
                "ON CONFLICT(idem_key, endpoint) DO NOTHING",
                (key, json.dumps(response, ensure_ascii=False), now_utc_iso()),
            )

    def export_for_user(self, user_id: int, limit: int = 10_000) -> list[dict[str, object]]:
        """Exporta exclusivamente el feedback atribuible a un usuario."""
        with connect_read() as c:
            cur = c.execute(
                "SELECT * FROM ml_feedback WHERE user_id = %s LIMIT %s",
                (user_id, limit),  # SELECT *: export RGPD: la fila entera es el contrato
            )
            return rows_to_dicts(cur)

    def delete_for_user(self, user_id: int) -> int:
        """Elimina el feedback personal como parte del derecho de supresión."""
        with connect() as c:
            cur = c.execute("DELETE FROM ml_feedback WHERE user_id = %s", (user_id,))
            return int(cur.rowcount or 0)

    def filas_revision_ti(self) -> list[FilaRevisionTi]:
        """La revisión humana vigente por expediente, con lo que hace falta del anuncio.

        Una fila por expediente (la más reciente, ``DISTINCT ON``): un mismo
        expediente puede llevar varias revisiones (correcciones), y solo la
        última cuenta. Alimenta a ``services.ml.golden_ti`` para construir el
        golden set real de «¿es TI?» — de ahí el JOIN con ``licitaciones``,
        que trae lo que el golden set necesita del anuncio y que
        ``ml_feedback`` no duplica (fuente, fecha de publicación, título,
        descripción, CPV).
        """
        with connect_read() as c:
            cur = c.execute(
                "SELECT DISTINCT ON (f.expediente) f.expediente, f.relevante, f.tecnologia, "
                "f.tecnologias_secundarias, f.created_at, l.fuente, l.fecha_publicacion, "
                "l.titulo, l.descripcion, l.cpv "
                "FROM ml_feedback f JOIN licitaciones l ON l.id_externo = f.expediente "
                "WHERE f.source = %s ORDER BY f.expediente, f.created_at DESC, f.id DESC",
                (FUENTE_REVISION_TI,),
            )
            return typed_rows(FilaRevisionTi, rows_to_dicts(cur))

    def revisadas_como_ti(self, ids: Sequence[str]) -> set[str]:
        """De ``ids``, los expedientes cuya última revisión humana dice que son tecnología."""
        with connect_read() as c:
            filas = c.execute(
                "SELECT DISTINCT ON (f.expediente) f.expediente, f.relevante FROM ml_feedback f "
                "WHERE f.source = %s AND f.expediente = ANY(%s) "
                "ORDER BY f.expediente, f.created_at DESC, f.id DESC",
                (FUENTE_REVISION_TI, list(ids)),
            ).fetchall()
        return {str(f[0]) for f in filas if f[1]}

    def revision_ti_desde(self, desde_iso: str) -> list[tuple[Any, ...]]:
        """``(expediente, relevante, titulo, descripcion, cpv, importe)`` revisados desde ``desde_iso``.

        La etiqueta contra la que ``scheduler.drift_report.compute_f1_drop``
        mide el F1 del binario. ``revision_ti`` y no ``FUENTES_HUMANAS``: aquí
        ``relevante`` se compara contra la predicción del binario (es TI), y
        las filas ``human`` anteriores al plan de tres niveles significaban
        «es SAP» -- mezclarlas mediría el acuerdo contra una pregunta
        distinta. El feedback automático del etiquetado por LLM tampoco:
        son predicciones, no ground truth. Una fila por expediente, la más
        reciente: con correcciones hay varias, y contarlas todas pesaba doble
        el expediente corregido, también con su etiqueta vieja.
        """
        with connect() as c:
            return c.execute(  # type: ignore[no-any-return]  # connect() no está tipada
                "SELECT DISTINCT ON (f.expediente) f.expediente, f.relevante, "
                "l.titulo, l.descripcion, l.cpv, l.importe "
                "FROM ml_feedback f "
                "JOIN licitaciones l ON l.id_externo = f.expediente "
                "WHERE f.created_at >= %s AND f.source = %s "
                "ORDER BY f.expediente, f.created_at DESC, f.id DESC",
                (desde_iso, FUENTE_REVISION_TI),
            ).fetchall()

    def reportes_abiertos_por_tipo(self, *, prefijo: str) -> dict[str, int]:
        """``{tipo: nº de reportes}`` de los reportes de dato aún sin contrastar (v210)."""
        with connect_read() as c:
            cur = c.execute(
                "SELECT source, COUNT(*) AS n FROM ml_feedback "
                "WHERE source LIKE %s AND reporte_estado IS NULL "
                "GROUP BY source ORDER BY n DESC",
                (f"{prefijo}%",),
            )
            return {
                str(fila["source"])[len(prefijo) :]: int(fila["n"]) for fila in rows_to_dicts(cur)
            }

    def contar_reportes(self, *, prefijo: str) -> tuple[int, int, int]:
        """``(recibidos, aún sin contrastar, los que esperan a una persona)``.

        Esperan a una persona los que la regla cerró sin poder contrastarlos: los
        abiertos los vuelve a intentar ella sola en cada pasada.
        """
        with connect_read() as c:
            fila = c.execute(
                "SELECT COUNT(*), COUNT(*) FILTER (WHERE f.reporte_estado IS NULL), "
                " COUNT(*) FILTER (WHERE f.reporte_estado = 'no_contrastable' "
                f"  AND {_CERRADO_POR_REGLA}) "
                "FROM ml_feedback f WHERE f.source LIKE %s",
                (f"{prefijo}%",),
            ).fetchone()
        return (int(fila[0]), int(fila[1]), int(fila[2])) if fila else (0, 0, 0)

    def reportes(self, *, prefijo: str, limit: int = 50) -> list[ReporteDato]:
        """Los reportes de dato uno a uno: los abiertos primero y, dentro, el más reciente.

        ``LEFT JOIN``: un reporte cuyo expediente ya no está se enseña igual,
        sin título, porque sigue siendo un aviso que alguien dejó.
        """
        with connect_read() as c:
            cur = c.execute(
                "SELECT f.id, f.expediente, substr(f.source, %s) AS tipo, f.nota, f.created_at, "
                "       l.titulo, l.fuente, f.reporte_estado AS estado, "
                "       f.reporte_resuelto_por AS resuelto_por, "
                "       f.reporte_resuelto_en AS resuelto_en "
                "FROM ml_feedback f LEFT JOIN licitaciones l ON l.id_externo = f.expediente "
                "WHERE f.source LIKE %s "
                "ORDER BY f.reporte_estado IS NULL DESC, f.created_at DESC, f.id DESC LIMIT %s",
                (len(prefijo) + 1, f"{prefijo}%", limit),
            )
            return typed_rows(ReporteDato, rows_to_dicts(cur))

    def reportes_por_contrastar(self, *, prefijo: str, limit: int) -> list[ReporteAbierto]:
        """Los reportes abiertos, por turnos de persona; de cada una, primero los que
        menos se han intentado. Los de claves sin persona comparten turno."""
        with connect_read() as c:
            cur = c.execute(
                "SELECT f.id, f.expediente, substr(f.source, %s) AS tipo, f.created_at, "
                "       f.user_id, f.reporte_intentos AS intentos, f.reporte_huella AS huella, "
                "       l.titulo "
                "FROM ml_feedback f LEFT JOIN licitaciones l ON l.id_externo = f.expediente "
                "WHERE f.source LIKE %s AND f.reporte_estado IS NULL "
                "ORDER BY row_number() OVER ("
                "  PARTITION BY f.user_id ORDER BY f.reporte_intentos, f.created_at, f.id"
                "), f.reporte_intentos, f.created_at, f.id LIMIT %s",
                (len(prefijo) + 1, f"{prefijo}%", limit),
            )
            return typed_rows(ReporteAbierto, rows_to_dicts(cur))

    def datos_reportables(self, expedientes: list[str]) -> dict[str, DatosReportables]:
        """El estado actual de lo que se puede reportar, por expediente."""
        if not expedientes:
            return {}
        # Por el pool de escritura: el que contrasta acaba de escribir la relectura.
        with connect() as c:
            cur = c.execute(
                "SELECT l.id_externo, l.fuente, l.fecha_extraccion, l.importe, "
                "       l.importe_base_sin_iva, l.importe_con_iva, l.valor_estimado, "
                "       l.ccaa, l.provincia, "
                "       ARRAY(SELECT ARRAY[COALESCE(a.nif_normalizado, a.nif), "
                "                          COALESCE(a.nombre_normalizado, a.nombre)] "
                "             FROM adjudicaciones a WHERE a.licitacion_id = l.id_externo "
                "            ) AS adjudicatarios, "
                "       ARRAY(SELECT concat_ws(' ', d.status, d.licitacion_id, d.canonical_id) "
                "             FROM licitaciones_duplicados d "
                "             WHERE d.licitacion_id = l.id_externo "
                "                OR d.canonical_id = l.id_externo) AS marcas_duplicado "
                "FROM licitaciones l WHERE l.id_externo = ANY(%s)",
                (expedientes,),
            )
            filas = typed_rows(DatosReportables, rows_to_dicts(cur))
        return {fila["id_externo"]: fila for fila in filas}

    def fijar_huella(self, reporte_id: int, huella: str) -> None:
        """La huella de un reporte que se envió antes de guardarla (v210)."""
        with connect() as c:
            c.execute(
                "UPDATE ml_feedback SET reporte_huella = %s "
                "WHERE id = %s AND reporte_huella IS NULL",
                (huella, reporte_id),
            )

    def anotar_intento(self, reporte_id: int, *, creado_en: str) -> None:
        """Se intentó contrastar y la fuente aún no dice nada.

        ``creado_en`` es el del reporte leído, como en :meth:`cerrar_reporte`.
        """
        with connect() as c:
            c.execute(
                "UPDATE ml_feedback SET reporte_intentos = reporte_intentos + 1 "
                "WHERE id = %s AND created_at = %s",
                (reporte_id, creado_en),
            )

    def cerrar_reporte(
        self,
        reporte_id: int,
        *,
        prefijo: str,
        estado: str,
        resuelto_por: str,
        creado_en: str | None = None,
    ) -> ReporteAbierto | None:
        """Cierra un reporte y lo devuelve, o ``None`` si no se podía.

        Una regla (``resuelto_por='auto:…'``) solo cierra lo que está abierto;
        una persona, además, cambia lo que cerró una regla. Lo que decidió otra
        persona no se reabre. Con ``creado_en``, solo si sigue siendo el reporte que
        se leyó: repetirlo sobre otro dato lo renueva (:meth:`insertar_reporte`).
        """
        cambiable = "f.reporte_estado IS NULL"
        if not resuelto_por.startswith(PREFIJO_AUTO):
            cambiable = f"({cambiable} OR {_CERRADO_POR_REGLA})"
        with connect() as c:
            cur = c.execute(
                "UPDATE ml_feedback f SET reporte_estado = %s, reporte_resuelto_por = %s, "
                " reporte_resuelto_en = %s "
                f"WHERE f.id = %s AND f.source LIKE %s AND {cambiable} "
                "  AND f.created_at = COALESCE(%s, f.created_at) "
                "RETURNING f.id, f.expediente, substr(f.source, %s) AS tipo, f.created_at, "
                " f.user_id, f.reporte_intentos AS intentos, f.reporte_huella AS huella, "
                " (SELECT l.titulo FROM licitaciones l WHERE l.id_externo = f.expediente) "
                "   AS titulo",
                (
                    estado,
                    resuelto_por,
                    now_utc_iso(),
                    reporte_id,
                    f"{prefijo}%",
                    creado_en,
                    len(prefijo) + 1,
                ),
            )
            filas = typed_rows(ReporteAbierto, rows_to_dicts(cur))
        return filas[0] if filas else None
