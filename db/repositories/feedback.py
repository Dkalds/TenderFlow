"""Repository para ml_feedback."""

from __future__ import annotations

from typing import Any, TypedDict, cast

from db.database import connect, connect_read, now_utc_iso
from db.repositories.base import rows_to_dicts, typed_rows
from observability.logging import get_logger

log = get_logger(__name__)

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
        """``{tipo: nº de reportes}`` de los reportes de dato de F6.2.

        «Abiertos» hoy es «todos»: la tabla no tiene estado de resolución y
        añadírselo era una migración que F6.2 no tiene autorizada. Lo que la
        vista de Calidad puede afirmar con esto es cuántos ha recibido, que es
        el número que abre el trabajo; cuando exista el estado, esta consulta
        gana el filtro y la vista no cambia.
        """
        with connect_read() as c:
            cur = c.execute(
                "SELECT source, COUNT(*) AS n FROM ml_feedback "
                "WHERE source LIKE %s GROUP BY source ORDER BY n DESC",
                (f"{prefijo}%",),
            )
            return {
                str(fila["source"])[len(prefijo) :]: int(fila["n"]) for fila in rows_to_dicts(cur)
            }

    def reportes(self, *, prefijo: str, limit: int = 50) -> list[ReporteDato]:
        """Los reportes de dato uno a uno, el más reciente primero.

        ``LEFT JOIN``: un reporte cuyo expediente ya no está se enseña igual,
        sin título, porque sigue siendo un aviso que alguien dejó.
        """
        with connect_read() as c:
            cur = c.execute(
                "SELECT f.id, f.expediente, substr(f.source, %s) AS tipo, f.nota, f.created_at, "
                "       l.titulo, l.fuente "
                "FROM ml_feedback f LEFT JOIN licitaciones l ON l.id_externo = f.expediente "
                "WHERE f.source LIKE %s ORDER BY f.created_at DESC, f.id DESC LIMIT %s",
                (len(prefijo) + 1, f"{prefijo}%", limit),
            )
            return typed_rows(ReporteDato, rows_to_dicts(cur))
