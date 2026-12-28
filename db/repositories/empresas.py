"""Lecturas del maestro de empresas para la API (buscador y detalle).

Complementa ``db/empresas.py``, que es la cara de *escritura* del maestro
(resolución de entidades, aliases, cola de revisión) y trabaja sobre una
conexión abierta por quien orquesta el backfill. Aquí viven las dos consultas
de lectura que sirven ``GET /empresas`` y ``GET /empresas/{id}``, que abren su
propia conexión de solo lectura y no comparten transacción con nadie.

Existen como repositorio porque hasta 2026-09 vivían dentro de
``api/routes/empresas.py``: SQL crudo en la ruta, con ``connect_read``
importado en el router. ADR-022 dice que todo el SQL vive en ``db/``, y el
ratchet TID251 tenía ese fichero en la whitelist de excepciones legacy.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal, NotRequired, TypedDict

from db.database import connect_read
from db.repositories.base import rows_to_dicts, typed_rows
from db.sql_fragments import FOLD_TABLE, escape_like, exclude_duplicados_sql, fold_expr

if TYPE_CHECKING:
    from db.connection import _PgConnAdapter

EmpresasOrderBy = Literal["nombre", "nif", "contratos", "importe"]
EmpresasOrderDir = Literal["asc", "desc"]


class EmpresaListada(TypedDict):
    """Fila del buscador del maestro, con sus agregados (:meth:`list_empresas`)."""

    empresa_id: int
    nombre_canonico: str
    nif_canonico: str | None
    es_ute: int
    es_pyme: int | None
    grupo: str | None
    n_adjudicaciones: int
    importe_total: float


class _EmpresaFicha(TypedDict):
    empresa_id: int
    nombre_canonico: str
    nif_canonico: str | None
    es_ute: int
    es_pyme: int | None
    grupo: str | None
    created_at: str
    updated_at: str


class AliasEmpresa(TypedDict):
    alias_normalizado: str
    nif_variante: str | None
    fuente: str
    confianza: float


class EmpresaRelacionada(TypedDict):
    """Miembro de una UTE o UTE en la que participa la empresa."""

    empresa_id: int
    nombre_canonico: str
    nif_canonico: NotRequired[str | None]


class EmpresaDetalle(_EmpresaFicha):
    """La empresa con sus aliases y relaciones UTE (:meth:`get_empresa`)."""

    aliases: list[AliasEmpresa]
    ute_miembros: list[EmpresaRelacionada]
    participa_en_utes: list[EmpresaRelacionada]


#: Contratos e importe por empresa son métricas (ADR-026 §D23): el duplicado
#: confirmado no suma. La vista lleva la misma condición congelada en ``v221``.
_ADJ_UNICA = exclude_duplicados_sql("a.licitacion_id")

_LISTA_SELECT = (
    "SELECT e.empresa_id, e.nombre_canonico, e.nif_canonico, e.es_ute, e.es_pyme, "
    "       g.nombre AS grupo, "
    "       COUNT(a.id) AS n_adjudicaciones, "
    "       COALESCE(SUM(a.importe_adjudicado), 0) AS importe_total "
    "FROM empresas e "
    "LEFT JOIN grupos_empresariales g ON g.grupo_id = e.grupo_id "
    f"LEFT JOIN adjudicaciones a ON a.empresa_id = e.empresa_id AND {_ADJ_UNICA} "
)

# Una rama por índice trigram de ``v172``, unidas por ``UNION`` dentro del ``IN``:
# con las tres en ``OR`` sobre ``empresas`` la rama de alias (una subconsulta)
# no admite ``BitmapOr`` y la consulta volvía a recorrer el maestro entero. El
# nombre se compara plegado, con la misma expresión que la paleta y su índice.
_LISTA_WHERE_BUSQUEDA = (
    "WHERE e.empresa_id IN ("
    f"SELECT empresa_id FROM empresas WHERE {fold_expr('nombre_canonico')} LIKE %s "
    "UNION SELECT empresa_id FROM empresas WHERE nif_canonico LIKE %s "
    "UNION SELECT empresa_id FROM empresa_aliases WHERE alias_normalizado LIKE %s) "
)


def _parametros_busqueda(q: str) -> list[object]:
    """Los tres patrones de :data:`_LISTA_WHERE_BUSQUEDA`, en su orden.

    El nombre se compara plegado y en minúsculas; NIF y alias ya se guardan en
    mayúsculas y sin tildes. Los comodines del usuario se escapan.
    """
    plegado = escape_like(q.strip().translate(FOLD_TABLE))
    mayusculas = f"%{plegado.upper()}%"
    return [f"%{plegado.lower()}%", mayusculas, mayusculas]


_LISTA_GROUP = (
    "GROUP BY e.empresa_id, e.nombre_canonico, e.nif_canonico, e.es_ute, e.es_pyme, g.nombre "
)

# Clave del contrato → expresión por la que ordenar. La tabla, y no el
# parámetro, es lo único que acaba concatenado en el SQL: el ``Literal`` de la
# ruta ya acota los valores que entran, pero un enum de Pydantic no defiende a
# la capa que construye la query, y esta tabla sí. ``contratos`` e ``importe``
# apuntan a los alias de salida del propio SELECT, que Postgres admite en
# ``ORDER BY`` (es lo que ya hacía el orden fijo por importe).
_ORDEN_EXPR: dict[str, str] = {
    "contratos": "n_adjudicaciones",
    "importe": "importe_total",
}

#: Órdenes que no dependen de los agregados: con ellos la página se corta sobre
#: ``empresas`` y solo sus filas se agregan (``LATERAL`` sobre
#: ``idx_adj_empresa``), en vez de agrupar todas las adjudicaciones del maestro
#: para tirar todo menos ``limit`` filas. ``contratos`` e ``importe`` necesitan
#: el agregado de todas para saber cuáles van primero: lo dan la vista
#: :data:`VISTA_AGREGADOS` (``v190``) y :data:`_PAGINA_POR_AGREGADO`.
_ORDEN_SIN_AGREGADOS: dict[str, str] = {
    "nombre": "LOWER({t}.nombre_canonico)",
    "nif": "{t}.nif_canonico",
}

_PAGINA_PRIMERO = (
    "SELECT p.empresa_id, p.nombre_canonico, p.nif_canonico, p.es_ute, p.es_pyme, "
    "       g.nombre AS grupo, agg.n_adjudicaciones, agg.importe_total "
    "FROM (SELECT e.empresa_id, e.nombre_canonico, e.nif_canonico, e.es_ute, e.es_pyme, "
    "             e.grupo_id "
    "      FROM empresas e {where}{orden_e}LIMIT %s OFFSET %s) p "
    "LEFT JOIN grupos_empresariales g ON g.grupo_id = p.grupo_id "
    "CROSS JOIN LATERAL ("
    "  SELECT COUNT(a.id) AS n_adjudicaciones, "
    "         COALESCE(SUM(a.importe_adjudicado), 0) AS importe_total "
    f"  FROM adjudicaciones a WHERE a.empresa_id = p.empresa_id AND {_ADJ_UNICA}"
    ") agg "
    "{orden_p}"
)

#: Agregado precalculado por empresa (``v190``, cuerpo de ``v221``), que refresca
#: ``scheduler/aggregates_precompute.py`` tras cada pasada.
VISTA_AGREGADOS = "empresas_agregados"

#: La página de los órdenes ``contratos`` e ``importe``: se elige sobre la vista
#: y sus filas se agregan en vivo, como en :data:`_PAGINA_PRIMERO`. Las cifras
#: son las de ahora y el orden el del último refresco. ``LEFT JOIN`` desde
#: ``empresas``: una empresa dada de alta después del refresco no tiene fila en
#: la vista y sale al final (``NULLS LAST``), pero sale.
_PAGINA_POR_AGREGADO = (
    "SELECT p.empresa_id, p.nombre_canonico, p.nif_canonico, p.es_ute, p.es_pyme, "
    "       g.nombre AS grupo, agg.n_adjudicaciones, agg.importe_total "
    "FROM (SELECT e.empresa_id, e.nombre_canonico, e.nif_canonico, e.es_ute, e.es_pyme, "
    "             e.grupo_id, ea.{columna} AS orden "
    f"      FROM empresas e LEFT JOIN {VISTA_AGREGADOS} ea ON ea.empresa_id = e.empresa_id "
    "      {where}ORDER BY ea.{columna} {direccion} NULLS LAST, e.empresa_id ASC "
    "      LIMIT %s OFFSET %s) p "
    "LEFT JOIN grupos_empresariales g ON g.grupo_id = p.grupo_id "
    "CROSS JOIN LATERAL ("
    "  SELECT COUNT(a.id) AS n_adjudicaciones, "
    "         COALESCE(SUM(a.importe_adjudicado), 0) AS importe_total "
    f"  FROM adjudicaciones a WHERE a.empresa_id = p.empresa_id AND {_ADJ_UNICA}"
    ") agg "
    "ORDER BY p.orden {direccion} NULLS LAST, p.empresa_id ASC"
)

_COUNT_SELECT = "SELECT COUNT(*) FROM empresas e "


def _agregados_poblados(c: _PgConnAdapter) -> bool:
    """¿Se puede leer :data:`VISTA_AGREGADOS`? No, si falta o está ``WITH NO DATA``.

    Una vista recién creada sin datos (el esquema de la suite, que sale de
    ``pg_dump --schema-only``) hace fallar cualquier ``SELECT``: entonces el
    listado agrega como antes de ``v190``.
    """
    fila = c.execute(
        "SELECT relispopulated FROM pg_class WHERE oid = to_regclass(%s)", [VISTA_AGREGADOS]
    ).fetchone()
    return bool(fila and fila[0])


def refrescar_agregados_empresas() -> int:
    """Refresca :data:`VISTA_AGREGADOS` y devuelve cuántas empresas tiene.

    ``CONCURRENTLY`` para que ``/empresas`` siga leyendo la versión anterior
    mientras se construye la nueva (exige el índice único de ``v190``); el
    primer refresco de una vista sin poblar es el normal, que es el único que
    Postgres acepta sobre ella (mismo caso que ``refrescar_vista_canonicas``).
    """
    from db.database import connect

    with connect() as c:
        concurrente = "CONCURRENTLY " if _agregados_poblados(c) else ""
        c.execute(f"REFRESH MATERIALIZED VIEW {concurrente}{VISTA_AGREGADOS}")
        fila = c.execute(f"SELECT COUNT(*) FROM {VISTA_AGREGADOS}").fetchone()
    return int(fila[0]) if fila else 0


class EmpresasReadRepository:
    """Consultas de lectura del maestro de empresas."""

    def list_empresas(
        self,
        q: str | None,
        limit: int,
        offset: int,
        sort: EmpresasOrderBy = "importe",
        order: EmpresasOrderDir = "desc",
    ) -> tuple[list[EmpresaListada], int]:
        """Página de empresas canónicas con sus agregados, y cuántas hay en total.

        ``q`` busca en nombre canónico, NIF y aliases. El total viaja con la
        página porque el buscador pagina: sin él la vista sólo puede decir
        cuántas filas ha recibido —«14 de 1.284» eran las 14 que cabían— y ese
        es justo el número que no responde a si queda algo detrás.

        Las dos consultas comparten conexión a propósito, por el mismo motivo
        que las cuatro de :meth:`get_empresa`: son la misma pantalla.
        """
        where = _LISTA_WHERE_BUSQUEDA if q else ""
        params: list[object] = []
        if q:
            params.extend(_parametros_busqueda(q))

        # ``NULLS LAST`` en los dos sentidos: un NIF ausente no es el valor más
        # pequeño, es la fila de la que no se sabe el dato, y en el maestro esa
        # fila no debe encabezar la página en ninguno de los dos órdenes.
        # ``empresa_id`` desempata para que paginar sea estable: sin él, dos
        # empresas con el mismo importe pueden cruzarse entre la página 1 y la
        # 2 y una de ellas no aparece en ninguna.
        direction = "ASC" if order == "asc" else "DESC"
        with connect_read() as c:
            if sort in _ORDEN_SIN_AGREGADOS:
                expr = _ORDEN_SIN_AGREGADOS[sort]
                sql = _PAGINA_PRIMERO.format(
                    where=where,
                    orden_e=f"ORDER BY {expr.format(t='e')} {direction} NULLS LAST, "
                    "e.empresa_id ASC ",
                    orden_p=f"ORDER BY {expr.format(t='p')} {direction} NULLS LAST, "
                    "p.empresa_id ASC",
                )
            elif _agregados_poblados(c):
                sql = _PAGINA_POR_AGREGADO.format(
                    where=where, columna=_ORDEN_EXPR[sort], direccion=direction
                )
            else:
                orden = f"ORDER BY {_ORDEN_EXPR[sort]} {direction} NULLS LAST, e.empresa_id ASC "
                sql = _LISTA_SELECT + where + _LISTA_GROUP + orden + "LIMIT %s OFFSET %s"
            rows = typed_rows(
                EmpresaListada, rows_to_dicts(c.execute(sql, [*params, limit, offset]))
            )
            total_row = c.execute(_COUNT_SELECT + where, params).fetchone()
        return rows, int(total_row[0] if total_row else 0)

    def get_empresa(self, empresa_id: int) -> EmpresaDetalle | None:
        """Empresa con aliases, miembros de UTE y UTEs en las que participa.

        Las cuatro consultas comparten conexión a propósito: son la misma
        pantalla y pedir cuatro slots del pool para pintarla sería gratuito
        solo si el pool fuera infinito (tiene 12).
        """
        with connect_read() as c:
            rows = rows_to_dicts(
                c.execute(
                    "SELECT e.empresa_id, e.nombre_canonico, e.nif_canonico, e.es_ute, "
                    "       e.es_pyme, g.nombre AS grupo, e.created_at, e.updated_at "
                    "FROM empresas e "
                    "LEFT JOIN grupos_empresariales g ON g.grupo_id = e.grupo_id "
                    "WHERE e.empresa_id = %s",
                    (empresa_id,),
                )
            )
            if not rows:
                return None
            empresa = rows[0]
            empresa["aliases"] = rows_to_dicts(
                c.execute(
                    "SELECT alias_normalizado, nif_variante, fuente, confianza "
                    "FROM empresa_aliases WHERE empresa_id = %s ORDER BY id",
                    (empresa_id,),
                )
            )
            empresa["ute_miembros"] = rows_to_dicts(
                c.execute(
                    "SELECT m.empresa_id, m.nombre_canonico, m.nif_canonico "
                    "FROM ute_miembros u JOIN empresas m ON m.empresa_id = u.miembro_empresa_id "
                    "WHERE u.ute_empresa_id = %s",
                    (empresa_id,),
                )
            )
            empresa["participa_en_utes"] = rows_to_dicts(
                c.execute(
                    "SELECT u2.ute_empresa_id AS empresa_id, e2.nombre_canonico "
                    "FROM ute_miembros u2 JOIN empresas e2 ON e2.empresa_id = u2.ute_empresa_id "
                    "WHERE u2.miembro_empresa_id = %s",
                    (empresa_id,),
                )
            )
            return typed_rows(EmpresaDetalle, [empresa])[0]


__all__ = ["EmpresasReadRepository"]
