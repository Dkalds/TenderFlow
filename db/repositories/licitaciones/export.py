"""Exportaciones de ``licitaciones``: el PDF filtrado y el stream de recientes."""

from __future__ import annotations

from sqlalchemy import and_, select

from db.database import connect_read
from db.models import compile_query, licitaciones
from db.repositories.base import rows_to_dicts, typed_rows
from db.repositories.licitaciones.filas import ExportPdfRow, RecienteRow
from db.repositories.licitaciones.filtros import FiltrosMixin
from db.sql_fragments import (
    exclude_duplicados_presentacion_sql,
    instante_sql,
    param_instante_sql,
)
from shared.dto import FiltrosLicitacion


class ExportMixin(FiltrosMixin):
    """Lecturas para exportar: PDF y novedades recientes."""

    def fetch_recent(
        self,
        *,
        since_extraccion: str,
        since_actualizacion: str,
        limit: int,
    ) -> list[RecienteRow]:
        """Carga licitaciones recientes para SSE streaming.

        Es el feed en vivo del dashboard, otra cara del listado: esconde las
        republicaciones ``pending`` y ``confirmed`` con la misma regla de
        presentación (ADR-026 D23) para no anunciar como nueva una fila que la
        lista no va a enseñar.
        """
        extraccion = instante_sql("licitaciones", "fecha_extraccion")
        actualizacion = instante_sql("licitaciones", "fecha_actualizacion_fuente")
        param = param_instante_sql()
        with connect_read() as c:
            cur = c.execute(
                "SELECT id_externo, titulo, organo_contratacion, importe, estado, "
                "url, fecha_publicacion, ccaa, tecnologia, fecha_extraccion, "
                "fecha_actualizacion_fuente "
                "FROM licitaciones "
                f"WHERE ({extraccion} >= {param} OR {actualizacion} >= {param}) "
                f"AND {exclude_duplicados_presentacion_sql('id_externo')} "
                f"ORDER BY COALESCE({actualizacion}, {extraccion}) DESC "
                "LIMIT %s",
                (since_extraccion, since_actualizacion, limit),
            )
            return typed_rows(RecienteRow, rows_to_dicts(cur))

    def fetch_for_pdf(
        self,
        *,
        ccaa: str | None = None,
        estado: str | None = None,
        q: str | None = None,
        tecnologia: str | None = None,
        fecha_desde: str | None = None,
        fecha_hasta: str | None = None,
        importe_min: float | None = None,
        importe_max: float | None = None,
        provincia: str | None = None,
        procedimiento: str | None = None,
        solo_abiertas: bool = False,
        cierre_desde: str | None = None,
        cierre_hasta: str | None = None,
        limit: int = 500,
    ) -> list[ExportPdfRow]:
        """Carga licitaciones para exportación PDF.

        Los filtros son los del listado (:meth:`_base_filters`), para bajar lo
        que la pantalla enseña, con dos diferencias: no recorta al universo del
        producto, y las fechas de publicación se comparan tal como llegan. El
        listado responde 422 a una fecha mal escrita; aquí nadie la valida, y
        descartarla bajaría el corpus sin esa cota y sin avisar. Las de cierre
        mal escritas sí se descartan, como en la búsqueda.
        """
        filtros = FiltrosLicitacion(
            ccaa=ccaa,
            estado=estado,
            q=q,
            tecnologia=tecnologia,
            importe_min=importe_min,
            importe_max=importe_max,
            provincia=provincia,
            procedimiento=procedimiento,
            solo_abiertas=solo_abiertas,
            cierre_desde=cierre_desde,
            cierre_hasta=cierre_hasta,
        )
        lic = licitaciones.c
        condiciones = self._base_filters(filtros, solo_universo=False)
        if fecha_desde:
            condiciones.append(lic.fecha_publicacion >= fecha_desde)
        if fecha_hasta:
            condiciones.append(lic.fecha_publicacion <= fecha_hasta)
        stmt = (
            select(
                lic.id_externo,
                lic.titulo,
                lic.organo_contratacion,
                lic.importe,
                lic.estado,
                lic.fecha_publicacion,
                lic.ccaa,
                lic.cpv,
                lic.url,
                lic.tecnologia,
            )
            .where(and_(*condiciones))
            .order_by(lic.fecha_publicacion.desc())
            .limit(limit)
        )
        with connect_read() as c:
            return typed_rows(ExportPdfRow, rows_to_dicts(c.execute(*compile_query(stmt))))
