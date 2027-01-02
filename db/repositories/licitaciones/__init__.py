"""Repository para licitaciones.

Las queries complejas usan SQLAlchemy Core para construcción type-safe
(ver :mod:`db.models`). Las queries simples por PK usan SQL directo.

El paquete se parte por familia de métodos —cada una un mixin del que hereda
:class:`LicitacionRepository`—: ``filtros`` (traducción de
``FiltrosLicitacion`` y helpers de columna y orden), ``listado`` (offset,
cursor y FTS), ``busqueda``, ``ml`` y ``export``; las formas de fila viven en
``filas``. Aquí se quedan las lecturas por expediente y la bandeja «Próximas».
La ruta de import pública sigue siendo ``db.repositories.licitaciones``.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import UTC, datetime
from typing import Any, Literal, TypedDict

from sqlalchemy import and_, func, select

from db.database import connect_read
from db.models import compile_query, licitaciones
from db.repositories.base import loose_distinct_strings, rows_to_dicts, typed_rows
from db.repositories.licitaciones.busqueda import BusquedaMixin
from db.repositories.licitaciones.export import ExportMixin
from db.repositories.licitaciones.filas import (
    DeOtrasTablasRow,
    DriftRow,
    ExportPdfRow,
    HistorialRow,
    LicitacionBusquedaRow,
    LicitacionEnPlazoRow,
    LicitacionLoteRow,
    LicitacionResumenRow,
    ProximaRow,
    RecienteRow,
    TechScoreRow,
)
from db.repositories.licitaciones.filtros import (
    _PROXIMAS_COLS,
    _SUMMARY_COLS,
    _any_of,
)
from db.repositories.licitaciones.listado import ListadoMixin
from db.repositories.licitaciones.ml import PREFIJO_REPORTE, MlMixin, etiqueta_humana
from db.repositories.publico import FilaLotePublico
from db.sql_fragments import PLAZO_EFECTIVO_SQL, fechas_ts_lectura_activa, instante_sql
from shared.estados import abierta_core

__all__ = [
    "PREFIJO_REPORTE",
    "DeOtrasTablasRow",
    "DriftRow",
    "ExportPdfRow",
    "FilaContacto",
    "FilaLoteFicha",
    "HistorialRow",
    "LicitacionBusquedaRow",
    "LicitacionEnPlazoRow",
    "LicitacionLoteRow",
    "LicitacionRepository",
    "LicitacionResumenRow",
    "ProximaRow",
    "RecienteRow",
    "TechScoreRow",
    "contacto_de",
    "etiqueta_humana",
    "licitaciones_por_lote",
    "lotes_de",
]


#: Columnas que devuelve ``get_by_id``. Quién lee qué:
#:
#: - la ficha (``api/routes/licitaciones/ficha.py``): las de ``LicitacionDetail``
#:   que son columna, desde ``id_externo`` hasta ``fuente``;
#: - el RAG (``services/rag/context.py``, vía ``get_licitacion_detail``): las de
#:   ``_PRIMARY_DOC_FIELDS`` y ``descripcion``;
#: - el dossier: ``importe``, ``importe_base_sin_iva``, ``titulo``,
#:   ``organo_contratacion``, ``id_externo``, ``estado``, ``fecha_limite`` y ``cpv``;
#: - el detalle de tecnologías, ``tecnologia``; pursuits, ``estado``; el
#:   simulador, ``peso_precio_pct``; las preguntas al órgano
#:   (``services/dudas_pliego.py``), ``tipos_anuncio``.
#:
#: Una columna que la ficha deba enseñar entra aquí y en ``LicitacionDetail``:
#: ``tests/test_licitacion_get_by_id_proyeccion.py`` falla si el DTO pide una
#: columna que la proyección no trae.
_COLS_DETALLE = (
    "id_externo",
    "titulo",
    "organo_contratacion",
    "importe",
    "estado",
    "fecha_publicacion",
    "fecha_limite",
    "ccaa",
    "cpv",
    "url",
    "tecnologia",
    "ml_tecnologias",
    "ml_proba_max",
    "ml_tech_principal",
    "procedimiento",
    "tramitacion",
    "descripcion",
    "tipo_contrato",
    "moneda",
    "provincia",
    "nuts_code",
    "duracion_valor",
    "duracion_unidad",
    "prorroga_descripcion",
    "fecha_inicio",
    "fecha_fin",
    "sistema_contratacion",
    "max_lotes_oferta",
    "max_lotes_adjudicacion",
    "fondos_codigos",
    "fondos_programa",
    "importe_tipo",
    "importe_con_iva",
    "valor_estimado",
    "raw_keywords",
    "fecha_extraccion",
    "fecha_actualizacion_fuente",
    "fuente",
    "importe_base_sin_iva",
    "peso_precio_pct",
    "tipos_anuncio",
)


#: Columnas que devuelve ``get_anuncio``: las de la ficha menos las keywords del
#: pipeline, más el importe exacto y las claves del órgano, el marco y la primera
#: extracción, que el glosario del MCP explica. Lista cerrada: una columna nueva de
#: ``licitaciones`` no sale por el MCP hasta que alguien la añade aquí.
_COLS_ANUNCIO = (
    *(c for c in _COLS_DETALLE if c != "raw_keywords"),
    "importe_num",
    "organo_id",
    "organo_ref_fuente",
    "marco_ref",
    "primera_extraccion",
)


class LicitacionRepository(ListadoMixin, BusquedaMixin, MlMixin, ExportMixin):
    """Acceso de lectura a la tabla ``licitaciones``."""

    def peso_precio_ted(self, canonica: str) -> float | None:
        with connect_read() as conn:
            row = conn.execute(
                "SELECT l.peso_precio_pct FROM licitaciones_duplicados d "
                "JOIN licitaciones l ON l.id_externo = d.licitacion_id "
                "WHERE d.canonical_id = %s AND d.status = 'confirmed' AND l.fuente = 'ted' "
                "AND l.peso_precio_pct BETWEEN 0 AND 100 "
                "ORDER BY l.fecha_pub_d DESC NULLS LAST, l.id_externo LIMIT 1",
                (canonica,),
            ).fetchone()
        return float(row[0]) if row else None

    def get_by_id(self, id_externo: str) -> dict[str, Any] | None:
        """Las columnas de ``_COLS_DETALLE`` del expediente, o None."""
        return self._fila(f"SELECT {', '.join(_COLS_DETALLE)} FROM licitaciones", id_externo)

    def get_anuncio(self, id_externo: str) -> dict[str, object] | None:
        """Las columnas de ``_COLS_ANUNCIO`` del expediente, o None.

        Para ``services.expediente.expediente_completo`` (herramienta MCP
        ``ficha_licitacion``, también la del cliente). Lleva ``tecnologia`` y
        las columnas de ML: no se reutiliza en una superficie pública
        (``scripts/check_public_surface.py``).
        """
        return self._fila(f"SELECT {', '.join(_COLS_ANUNCIO)} FROM licitaciones", id_externo)

    @staticmethod
    def _fila(select: str, id_externo: str) -> dict[str, object] | None:
        with connect_read() as c:
            # `select` es siempre una de las dos sentencias constantes de arriba.
            cur = c.execute(f"{select} WHERE id_externo = %s", (id_externo,))
            return next(iter(rows_to_dicts(cur)), None)

    def exists(self, id_externo: str) -> bool:
        """``True`` si el expediente existe. Para los guardas de 404.

        No es ``get_by_id(...) is not None``: quien pregunta esto solo quiere
        saber si responder 404, y traerse las columnas de la ficha para
        tirarlas es trabajo que nadie mira. Vive aquí y no en la ruta porque
        todo el SQL vive en ``db/`` (ADR-022).
        """
        with connect_read() as c:
            row = c.execute(
                "SELECT 1 FROM licitaciones WHERE id_externo = %s",
                (id_externo,),
            ).fetchone()
        return row is not None

    def proximas(
        self,
        *,
        estados: Sequence[str],
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[ProximaRow], int, int]:
        """Compras anunciadas que aún no han salido a licitación.

        Devuelve ``(items, total, con_fecha_prevista)``. Los tres números son
        del **universo entero** que cumple el filtro, no de la página: el
        llamante tiene que poder decir «X de Y traen fecha prevista» sin
        derivarlo de las filas que le llegaron (ADR-014 — sin denominador no se
        pinta una proporción).

        ``estados`` lo elige el llamante (la ruta pasa
        ``services.classification.ESTADOS_PRE_LICITACION``, es decir ``PRE`` y
        ``CPM``) y no se enumera aquí: este estrato posee el SQL, no el juicio
        de qué es una compra anunciada.

        «Abierta» significa lo mismo que en el resto del Radar —el predicado de
        :func:`shared.estados.abierta_core`, que excluye los terminales— y se
        aplica aunque hoy sea redundante: ni ``PRE`` ni ``CPM`` están en
        ``ESTADOS_CERRADOS``. Escribirlo es lo que hace que el día que uno de
        esos dos códigos pase a contar como cerrado, la bandeja lo respete sin
        que nadie tenga que acordarse de esta consulta.

        La **fecha prevista es ``licitaciones.fecha_inicio``** y sale de
        ``ProcurementProject/PlannedPeriod/cbc:StartDate``
        (``scraper/codice_parser.py:526,667``). Es el inicio de ejecución
        previsto del contrato, no una fecha de licitación: es lo único que la
        fuente publica para un expediente sin pliego, y no se deriva ni se
        estima nada a partir de ella. Cuando falta, la fila viaja con ``None``.

        El orden es por fecha prevista ascendente **con las nulas al final**:
        lo que tiene fecha se lee como un calendario, y lo que no la tiene queda
        detrás ordenado por publicación reciente en vez de encabezar la lista
        con un hueco. No se inventa una fecha para las nulas ni se las esconde:
        son el caso mayoritario y la bandeja tiene que saber pintarlas.
        """
        if not estados:
            return [], 0, 0

        clauses = [
            _any_of(licitaciones.c.estado, list(estados)),
            abierta_core(licitaciones.c.estado),
        ]
        base = select(*_PROXIMAS_COLS).select_from(licitaciones).where(and_(*clauses))

        # Un solo viaje para las dos cifras: contarlas por separado permitiría
        # que discreparan si entra una fila entre las dos consultas, y la
        # proporción «X de Y» dejaría de sumar. `count(col)` no cuenta NULL,
        # que es exactamente la definición de «trae fecha prevista».
        conteos_stmt = (
            select(
                func.count(),
                func.count(licitaciones.c.fecha_inicio),
            )
            .select_from(licitaciones)
            .where(and_(*clauses))
        )
        data_stmt = (
            base.order_by(
                # `nullslast` explícito y no el defecto del motor: en Postgres
                # los NULL van últimos en ASC por defecto, pero ese defecto no
                # es el mismo en DESC, y aquí el orden es parte del contrato de
                # la bandeja y no una casualidad del dialecto.
                licitaciones.c.fecha_inicio.asc().nullslast(),
                licitaciones.c.fecha_publicacion.desc(),
                # Desempate estable: sin él dos filas con la misma fecha pueden
                # cambiar de sitio entre páginas y una de ellas no salir nunca.
                licitaciones.c.id_externo.asc(),
            )
            .limit(limit)
            .offset(offset)
        )

        conteos_sql, conteos_params = compile_query(conteos_stmt)
        data_sql, data_params = compile_query(data_stmt)

        with connect_read() as c:
            fila = c.execute(conteos_sql, conteos_params).fetchone()
            total = int(fila[0]) if fila else 0
            con_fecha = int(fila[1]) if fila else 0
            items = typed_rows(ProximaRow, rows_to_dicts(c.execute(data_sql, data_params)))

        return items, total, con_fecha

    def get_filter_options(self, *, cpv_values: list[str] | None = None) -> dict[str, list[str]]:
        """Devuelve listas de valores únicos para filtros (CCAA, estado, tecnologia, CPV).

        Usa el *loose index scan* de :func:`db.repositories.base.
        loose_distinct_strings` en vez de ``SELECT DISTINCT``, que recorría el
        índice entero: 39 s de media con picos de 116 s para devolver 19 CCAA,
        medido en producción el 2026-08-10. Con el salto por el btree, 41,8 ms.

        ``cpv`` es la excepción que el cambio de algoritmo no arregló: 18.203
        valores distintos son 18.203 descensiones, unos 9,5 s. Por eso
        ``cpv_values`` permite inyectar la lista que el precálculo de KPIs deja
        en ``kpi_snapshots`` (los CPV nuevos solo aparecen al ingerir, así que
        el desfase es como mucho el de la última pasada del scraper). Sin
        inyección se calcula en vivo, que es lo que sigue haciendo la suite y
        cualquier despliegue sin snapshot todavía.
        """
        with connect_read() as c:
            return {
                "estado": loose_distinct_strings(c, "licitaciones", "estado"),
                "ccaa": loose_distinct_strings(c, "licitaciones", "ccaa"),
                "tecnologia": loose_distinct_strings(c, "licitaciones", "tecnologia"),
                "cpv": (
                    cpv_values
                    if cpv_values is not None
                    else loose_distinct_strings(c, "licitaciones", "cpv")
                ),
            }

    def get_last_extraction_date(self) -> str | None:
        """MAX(fecha_extraccion) para Last-Modified header.

        Con ``FECHAS_TS_LECTURA`` lee primero ``MAX(fecha_extraccion_ts)``
        (índice de ``v160``) y lo devuelve en ISO UTC; si la sombra está vacía
        —backfill sin empezar— cae a la columna de texto. El máximo del texto
        es un máximo lexicográfico: con ``' '`` y ``'T'`` mezclados en
        producción, puede no ser el instante más reciente; el de la sombra sí.
        """
        with connect_read() as c:
            if fechas_ts_lectura_activa():
                fila = c.execute("SELECT MAX(fecha_extraccion_ts) FROM licitaciones").fetchone()
                if fila and isinstance(fila[0], datetime):
                    return str(fila[0].astimezone(UTC).isoformat())
            row = c.execute("SELECT MAX(fecha_extraccion) FROM licitaciones").fetchone()
        return str(row[0]) if row and row[0] else None

    def get_by_ids(self, ids: list[str]) -> list[LicitacionResumenRow]:
        """Obtiene múltiples licitaciones por id_externo en una sola query.

        Preserva el orden de entrada. IDs no encontrados se omiten.
        Máximo 100 IDs por llamada (responsabilidad del llamante).
        """
        if not ids:
            return []
        placeholders = ",".join(["%s"] * len(ids))
        col_names = ", ".join(col.key for col in _SUMMARY_COLS)
        with connect_read() as conn:
            cur = conn.execute(
                f"SELECT {col_names} FROM licitaciones WHERE id_externo IN ({placeholders})",
                ids,
            )
            rows = typed_rows(LicitacionResumenRow, rows_to_dicts(cur))
        order = {id_: i for i, id_ in enumerate(ids)}
        return sorted(rows, key=lambda r: order.get(r["id_externo"], 999))

    def get_history(self, id_externo: str, limit: int = 50) -> list[HistorialRow]:
        """Devuelve el historial de cambios de una licitación."""
        limit = max(1, min(limit, 1000))
        with connect_read() as c:
            cur = c.execute(
                "SELECT id, id_externo, captured_at, source, snapshot_json, changed_fields "
                "FROM licitaciones_history "
                "WHERE id_externo = %s "
                f"ORDER BY {instante_sql('licitaciones_history', 'captured_at')} DESC LIMIT %s",
                [id_externo, limit],
            )
            return typed_rows(HistorialRow, rows_to_dicts(cur))


class FilaLoteFicha(FilaLotePublico):
    id: int
    importe_tipo: Literal["sin_iva", "con_iva", "desconocido"] | None


def lotes_de(id_externo: str) -> list[FilaLoteFicha]:
    """Lotes de un expediente, ordenados por número (C1.4).

    `db/repositories/publico.py` ya tenía esta consulta para la superficie
    anónima, pero la ficha autenticada no la usaba: `GET /licitaciones/{id}`
    devolvía el expediente sin sus lotes, y el frontend no tenía de dónde
    sacarlos. Un expediente multi-lote se presentaba como uno solo con el
    presupuesto total, que es la misma confusión que `BASE_COMPARABLE_SQL`
    resolvió del lado del cálculo.

    Orden numérico cuando el número lo permite: `ORDER BY numero` como texto
    pone el lote 10 antes del 2. El `CASE` cae al orden textual para los
    números que no son enteros ("1.A", "Lote 3"), que existen en PLACSP, y para
    los de más de nueve cifras, que no caben en `INTEGER`.
    """
    sql = (
        "SELECT lo.id, lo.numero, lo.titulo, lo.cpv, lo.importe, lo.importe_tipo, "
        f"{PLAZO_EFECTIVO_SQL} AS fecha_limite "
        "FROM lotes lo JOIN licitaciones l ON l.id_externo = lo.licitacion_id "
        "WHERE lo.licitacion_id = %s "
        "ORDER BY CASE WHEN numero ~ '^[0-9]{1,9}$' THEN CAST(numero AS INTEGER) END, numero"
    )
    with connect_read() as c:
        return typed_rows(FilaLoteFicha, rows_to_dicts(c.execute(sql, (id_externo,))))


class FilaContacto(TypedDict):
    email: str | None
    telefono: str | None


def contacto_de(id_externo: str) -> FilaContacto | None:
    """El correo y el teléfono del anuncio. Solo para la ficha y con sesión: pueden ser de
    una persona, y no van a claves de API, al MCP, a exportaciones ni a la web pública."""
    with connect_read() as c:
        cur = c.execute(
            "SELECT email, telefono FROM licitacion_contacto WHERE licitacion_id = %s",
            (id_externo,),
        )
        return next(iter(typed_rows(FilaContacto, rows_to_dicts(cur))), None)


def licitaciones_por_lote(ids: list[str]) -> list[LicitacionLoteRow]:
    """Una fila por lote para los expedientes dados (C1.4, export).

    Los expedientes **sin** lotes salen igual, con los campos de lote a `NULL`:
    un export que solo trajera los multi-lote perdería la mayoría del corpus
    sin decirlo. El `LEFT JOIN` es esa decisión.
    """
    if not ids:
        return []
    marcadores = ",".join("%s" for _ in ids)
    sql = (
        "SELECT l.id_externo, l.titulo, l.organo_contratacion, l.importe, "
        "       l.cpv, l.estado, l.ccaa, l.fecha_publicacion, l.fecha_limite, l.url, "
        "       lo.numero AS lote_numero, lo.titulo AS lote_titulo, lo.cpv AS lote_cpv, "
        "       lo.importe AS lote_importe, CASE WHEN lo.id IS NOT NULL THEN "
        f"       {PLAZO_EFECTIVO_SQL} END AS lote_fecha_limite "
        "FROM licitaciones l "
        "LEFT JOIN lotes lo ON lo.licitacion_id = l.id_externo "
        f"WHERE l.id_externo IN ({marcadores}) "
        "ORDER BY l.id_externo, "
        "  CASE WHEN lo.numero ~ '^[0-9]{1,9}$' THEN CAST(lo.numero AS INTEGER) END, lo.numero"
    )
    with connect_read() as c:
        return typed_rows(LicitacionLoteRow, rows_to_dicts(c.execute(sql, ids)))
