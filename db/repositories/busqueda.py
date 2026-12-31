"""SQL de la búsqueda global de la paleta ⌘K (F1.2).

Cuatro consultas cortas, una por tipo, cada una con su ``LIMIT``. Van juntas
aquí y no repartidas por los repositorios de cada entidad porque comparten la
única restricción que de verdad las gobierna: **la paleta se abre con una
tecla**, así que ninguna puede tardar. Todas atacan un índice y ninguna hace
un ``COUNT(*)``.

El plegado de acentos usa ``fold_expr``, el mismo que el listado: si aquí se
plegara distinto, buscar «alcala» en la paleta y en el listado daría
resultados diferentes para el mismo órgano.
"""

from __future__ import annotations

from typing import NotRequired, TypedDict

from db.database import connect_read
from db.repositories.base import rows_to_dicts, typed_rows
from db.sql_fragments import (
    FOLD_TABLE,
    escape_like,
    fold_expr,
    importe_select_sql,
    organo_normalizado_sql,
)
from shared.estados import abierta_sql

__all__ = ["BusquedaRepository", "EmpresaPorNif", "ResultadoPaleta"]


class ResultadoPaleta(TypedDict):
    """Una fila de las cuatro búsquedas de la paleta."""

    #: ``id_externo``, ``empresa_id`` (entero), órgano normalizado o
    #: ``pursuits.id::text``, según la consulta.
    id: str | int
    titulo: str | None
    subtitulo: str | None
    #: Solo los proyecta la consulta de expedientes.
    estado: NotRequired[str | None]
    fecha_limite: NotRequired[str | None]
    importe: NotRequired[float | None]


class EmpresaPorNif(TypedDict):
    """Una fila de :meth:`BusquedaRepository.empresa_por_nif`."""

    id: int
    nombre_canonico: str
    #: El ``WHERE`` la iguala a un valor: nunca ``NULL``.
    nif: str


def _patron(termino: str) -> str:
    """El término plegado y en minúsculas, listo para un ``LIKE`` por prefijo
    o subcadena. Los comodines del usuario se escapan: escribir ``%`` en la
    paleta no puede convertirse en «tráemelo todo»."""
    limpio = termino.strip().translate(FOLD_TABLE).lower()
    return f"%{escape_like(limpio)}%"


class BusquedaRepository:
    """Las cuatro consultas de la paleta."""

    def expedientes(self, termino: str, limite: int) -> list[ResultadoPaleta]:
        """Por id externo o por título.

        El id va primero y sin plegar: quien pega un `id_externo` quiere ese
        expediente, y la coincidencia exacta encabeza el resultado.
        """
        # `exacto` ordena; sin él, el `ORDER BY`/`LIMIT` se aplicaban al
        # `UNION ALL` entero y ordenaban por `id_externo`, así que la
        # coincidencia exacta —lo único que el usuario pidió al pegar un id—
        # podía quedarse fuera del corte cuando había títulos que casaban con
        # ids lexicográficamente menores.
        with connect_read() as c:
            cur = c.execute(
                "SELECT id, titulo, subtitulo, estado, fecha_limite, importe FROM ("
                "  SELECT id_externo AS id, titulo, organo_contratacion AS subtitulo, "
                f"         estado, fecha_limite, {importe_select_sql(None)}, 1 AS exacto "
                "  FROM licitaciones "
                "  WHERE id_externo = %s "
                "  UNION ALL "
                "  SELECT id_externo, titulo, organo_contratacion, "
                f"         estado, fecha_limite, {importe_select_sql(None)}, 0 AS exacto "
                "  FROM licitaciones "
                f" WHERE id_externo <> %s AND {fold_expr('titulo')} LIKE %s "
                ") b "
                # A igual relevancia, lo que sigue abierto antes que lo cerrado.
                f"ORDER BY exacto DESC, ({abierta_sql()}) DESC, id "
                "LIMIT %s",
                (termino.strip(), termino.strip(), _patron(termino), limite),
            )
            return typed_rows(ResultadoPaleta, rows_to_dicts(cur))

    def empresas(self, termino: str, limite: int) -> list[ResultadoPaleta]:
        # Las columnas del maestro son `empresa_id` y `nif_canonico`: con `id` y
        # `nif` la consulta fallaba siempre y la paleta, que es fail-open por
        # tipo, nunca devolvía empresas.
        # `LIKE '%q%'` sobre el nombre plegado: lo resuelve el trigram de v172.
        with connect_read() as c:
            cur = c.execute(
                "SELECT empresa_id AS id, nombre_canonico AS titulo, nif_canonico AS subtitulo "
                f"FROM empresas WHERE {fold_expr('nombre_canonico')} LIKE %s "
                "ORDER BY nombre_canonico LIMIT %s",
                (_patron(termino), limite),
            )
            return typed_rows(ResultadoPaleta, rows_to_dicts(cur))

    def empresa_por_nif(self, nif: str) -> EmpresaPorNif | None:
        """Identificación exacta por NIF. Sin ``LIKE``: es una clave.

        ``nif_canonico`` ya está normalizado en mayúsculas (``normalize_nif``),
        así que la igualdad directa usa su índice único.
        """
        with connect_read() as c:
            cur = c.execute(
                "SELECT empresa_id AS id, nombre_canonico, nif_canonico AS nif FROM empresas "
                "WHERE nif_canonico = %s LIMIT 1",
                (nif.strip().upper(),),
            )
            filas = typed_rows(EmpresaPorNif, rows_to_dicts(cur))
        return filas[0] if filas else None

    def organos(self, termino: str, limite: int) -> list[ResultadoPaleta]:
        """Órganos distintos que casan, con cuántos expedientes tienen.

        Devuelve el nombre **normalizado** como id: es la identidad del órgano
        mientras no exista el maestro (C1.2), y es la misma clave con la que se
        siguen como cuenta objetivo (F1.5). Si aquí se devolviera el nombre
        crudo, seguir un órgano desde la paleta crearía una cuenta distinta de
        seguirlo desde Mercado.
        """
        normalizado = organo_normalizado_sql("l")
        with connect_read() as c:
            cur = c.execute(
                f"SELECT {normalizado} AS id, "
                "       min(l.organo_contratacion) AS titulo, "
                "       COUNT(*)::text AS subtitulo "
                "FROM licitaciones l "
                f"WHERE {fold_expr('l.organo_contratacion')} LIKE %s "
                f"GROUP BY {normalizado} "
                "ORDER BY COUNT(*) DESC LIMIT %s",
                (_patron(termino), limite),
            )
            return typed_rows(ResultadoPaleta, rows_to_dicts(cur))

    def oportunidades(
        self, termino: str, organization_id: int, limite: int
    ) -> list[ResultadoPaleta]:
        """Oportunidades de **esta** organización, por título del expediente.

        El ``organization_id`` va en el ``WHERE`` y no es opcional: es la
        única de las cuatro consultas con datos de un equipo, y una búsqueda
        que se olvidara del ámbito enseñaría el pipeline de otra empresa.
        """
        with connect_read() as c:
            cur = c.execute(
                "SELECT p.id::text AS id, l.titulo, p.status AS subtitulo "
                "FROM pursuits p "
                "JOIN licitaciones l ON l.id_externo = p.licitacion_id "
                "WHERE p.organization_id = %s "
                f"  AND ({fold_expr('l.titulo')} LIKE %s OR p.licitacion_id = %s) "
                "ORDER BY p.updated_at DESC LIMIT %s",
                (organization_id, _patron(termino), termino.strip(), limite),
            )
            return typed_rows(ResultadoPaleta, rows_to_dicts(cur))
