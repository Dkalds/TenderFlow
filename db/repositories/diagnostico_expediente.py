"""Lo que la ingesta sabe de un expediente, para ``GET /admin/expedientes/{id}``.

Solo dato de mercado y de proceso: quién lo sigue, quién lo reportó y qué escribió
no se leen aquí.
"""

from __future__ import annotations

from typing import TypedDict

from db.database import connect_read
from db.repositories.base import rows_to_dicts, typed_rows
from db.repositories.documentos import _sin_publicar_sql
from db.repositories.licitaciones import PREFIJO_REPORTE
from db.repositories.publico import _EN_PLAZO_SQL


class CabeceraExpediente(TypedDict):
    id_externo: str
    titulo: str | None
    fuente: str
    primera_extraccion: str | None
    fecha_extraccion: str | None
    estado: str | None
    fecha_limite: str | None
    en_plazo: bool
    organo_contratacion: str | None
    #: ``None`` mientras el nombre publicado no se ha asociado a un órgano del maestro.
    organo_canonico: str | None
    organo_en_revision: bool


class MarcaDuplicado(TypedDict):
    """Un par de ``licitaciones_duplicados`` visto desde el expediente pedido."""

    #: El pedido es la copia; si no, es el que se queda.
    es_la_copia: bool
    otro_id: str
    otro_titulo: str | None
    status: str


class GrupoDocumentos(TypedDict):
    status: str
    error_detail: str | None
    sin_publicar: bool
    n: int


class ReporteAbiertoDe(TypedDict):
    tipo: str
    created_at: str


class DiagnosticoExpedienteRepository:
    def cabecera(self, id_externo: str) -> CabeceraExpediente | None:
        with connect_read() as c:
            filas = typed_rows(
                CabeceraExpediente,
                rows_to_dicts(
                    c.execute(
                        "SELECT l.id_externo, l.titulo, l.fuente, l.primera_extraccion, "
                        "  l.fecha_extraccion, l.estado, l.fecha_limite, "
                        f"  COALESCE({_EN_PLAZO_SQL}, false) AS en_plazo, "
                        "  l.organo_contratacion, o.nombre_canonico AS organo_canonico, "
                        "  l.organo_id IS NULL AND EXISTS ("
                        "    SELECT 1 FROM organo_review_queue q WHERE q.status = 'pending' "
                        "    AND lower(btrim(q.nombre_original)) "
                        "      = lower(btrim(l.organo_contratacion))) AS organo_en_revision "
                        "FROM licitaciones l LEFT JOIN organos o ON o.organo_id = l.organo_id "
                        "WHERE l.id_externo = %s",
                        (id_externo,),
                    )
                ),
            )
        return filas[0] if filas else None

    def duplicados(self, id_externo: str) -> list[MarcaDuplicado]:
        """De quién es copia y qué copias tiene. Los pares descartados no salen."""
        with connect_read() as c:
            return typed_rows(
                MarcaDuplicado,
                rows_to_dicts(
                    c.execute(
                        "SELECT p.es_la_copia, p.otro_id, l.titulo AS otro_titulo, p.status FROM ("
                        "  SELECT true AS es_la_copia, canonical_id AS otro_id, status "
                        "  FROM licitaciones_duplicados WHERE licitacion_id = %s "
                        "  UNION ALL "
                        "  SELECT false, licitacion_id, status "
                        "  FROM licitaciones_duplicados WHERE canonical_id = %s"
                        ") p LEFT JOIN licitaciones l ON l.id_externo = p.otro_id "
                        "WHERE p.status IN ('pending', 'confirmed') "
                        "ORDER BY p.es_la_copia DESC, p.status, p.otro_id",
                        (id_externo, id_externo),
                    )
                ),
            )

    def documentos(self, id_externo: str) -> list[GrupoDocumentos]:
        """Los documentos del pliego por estado y motivo; ni actas ni lo que la fuente retiró."""
        with connect_read() as c:
            return typed_rows(
                GrupoDocumentos,
                rows_to_dicts(
                    c.execute(
                        "SELECT status, error_detail, sin_publicar, COUNT(*) AS n FROM ("
                        "  SELECT d.status, d.error_detail, "
                        f"    d.status = 'pending' AND {_sin_publicar_sql()} AS sin_publicar "
                        "  FROM documentos d "
                        "  JOIN licitaciones l ON l.id_externo = d.licitacion_id "
                        "  WHERE d.licitacion_id = %s AND d.tipo <> 'acta' "
                        "  AND d.retirado_at IS NULL"
                        ") g GROUP BY 1, 2, 3 ORDER BY 4 DESC, 1, 2",
                        (id_externo,),
                    )
                ),
            )

    def empresas_en_revision(self, id_externo: str) -> list[str]:
        """Adjudicatarios de este expediente cuya identidad espera decisión.

        Casa por la misma clave que :func:`db.empresas.filas_en_revision`.
        """
        with connect_read() as c:
            filas = c.execute(
                "SELECT DISTINCT a.nombre FROM adjudicaciones a "
                "JOIN empresa_review_queue q ON q.status = 'pending' "
                "  AND q.alias_normalizado = a.nombre_normalizado "
                "  AND COALESCE(q.nif, '') = COALESCE(a.nif_normalizado, '') "
                "WHERE a.licitacion_id = %s AND a.empresa_id IS NULL ORDER BY 1",
                (id_externo,),
            ).fetchall()
        return [str(f[0]) for f in filas]

    def reportes_abiertos(self, id_externo: str) -> list[ReporteAbiertoDe]:
        """Los reportes de dato por contrastar: de qué son y de cuándo, no de quién."""
        with connect_read() as c:
            return typed_rows(
                ReporteAbiertoDe,
                rows_to_dicts(
                    c.execute(
                        "SELECT substr(source, %s) AS tipo, created_at FROM ml_feedback "
                        "WHERE expediente = %s AND starts_with(source, %s) "
                        "AND reporte_estado IS NULL ORDER BY created_at DESC",
                        (len(PREFIJO_REPORTE) + 1, id_externo, PREFIJO_REPORTE),
                    )
                ),
            )
