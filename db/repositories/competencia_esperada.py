"""Lecturas de la competencia esperada de un expediente (ficha de la licitación).

Todo el SQL vive aquí (ADR-022). Qué se responde con estas lecturas —qué nivel
de segmento manda, cuándo una muestra basta, quién es la propia organización—
está en ``services/competitive/competencia_esperada.py``.

Cinco reglas comunes a las consultas
-------------------------------------
1. **Acotadas por segmento.** Todas exigen el CPV-4 del expediente; el órgano y
   la comunidad autónoma solo estrechan. El bloque que sustituyen pedía el
   drill-down entero del órgano —todas sus licitaciones, puntuadas en pandas—
   para pintar tres nombres de cualquier CPV y de cualquier año.
2. **Universo analítico** (:func:`technology_observed_sql`), el mismo que el
   score y las cuentas (ADR-026): las fuentes regionales con el censo entero de
   su comunidad no son mercado comparable.
3. **Ex ante.** El expediente consultado nunca cuenta: si ya está adjudicado,
   su propio resultado no puede ser parte de la competencia que se esperaba.
4. **El órgano, con lectura dual** (C1.2, ADR-032 §C): ``organo_id`` cuando el
   maestro lo resolvió, más las filas aún sin resolver con el mismo nombre
   plegado; solo el nombre plegado cuando el expediente no tiene ``organo_id``.
   El plegado es :func:`organo_normalizado_sql`, que tiene índice propio
   (``idx_lic_organo_norm``, v146): la comparación por ``lower(btrim(...))`` no
   lo tiene y recorría la tabla entera.
5. **Sin duplicados** ``confirmed`` (:func:`exclude_duplicados_sql`); los
   ``pending`` cuentan, como en toda métrica (ADR-026 D23).
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal, TypedDict, cast

from db.database import connect, connect_read
from db.repositories.base import rows_to_dicts, typed_rows
from db.sql_fragments import (
    BAJA_PCT_SQL,
    BASE_COMPARABLE_SQL,
    NO_ES_PARCIAL_SQL,
    PUJA_CON_PRESUPUESTO_SQL,
    SIN_IVA_CONOCIDO_SQL,
    TOLERANCIA_SOBRECOSTE,
    VALID_PAIR_LOTE,
    con_concurrencia_sql,
    cpv4_rango_sql,
    empresa_key_sql,
    exclude_duplicados_sql,
    iso_guard,
    organo_normalizado_sql,
    technology_observed_sql,
)

__all__ = [
    "NivelSegmento",
    "Segmento",
    "adjudicaciones_propias_desde",
    "expedientes_por_nivel",
    "guardar_ofertas_esperadas",
    "historial_propio",
    "objetivo",
    "ofertas_de_las_vigentes",
    "ofertas_del_segmento",
    "ofertas_guardadas",
    "propia_del_segmento",
    "rivales_del_segmento",
    "segmentos_grandes",
]

#: Los niveles de segmento, de más estrecho a más ancho. El CPV-4 está en los
#: tres: sin él no hay segmento (ver la regla 1 del docstring).
NivelSegmento = Literal["organo_cpv4", "cpv4_ccaa", "cpv4"]

#: Los conteos y las medias de ofertas de un expediente, por columna (``cpv4_*`` y ``organo_*``).
FilaOfertas = dict[str, float | None]

_UNIVERSO = technology_observed_sql("l")

#: NIF normalizado en SQL con la misma regla que ``services.normalization.
#: normalize_nif`` (sin espacios, guiones ni puntos, en mayúsculas): es contra
#: lo que se comparan los NIF declarados por la organización. Es la expresión de
#: ``idx_adj_nif_norm`` (``v207``): cambiarla aquí sin reconstruirlo lo deja sin uso.
_NIF_NORMALIZADO = r"upper(regexp_replace(a.nif, '[\s.-]', '', 'g'))"


@dataclass(frozen=True, slots=True)
class Segmento:
    """Dónde se compite: el CPV-4 del expediente y, si se conocen, su órgano y CCAA.

    ``organo_norm`` es el nombre del órgano ya plegado con
    :func:`db.sql_fragments.plegar_organo`, el gemelo Python de
    :func:`organo_normalizado_sql`.
    """

    cpv4: str
    organo_id: int | None = None
    organo_norm: str | None = None
    ccaa: str | None = None

    @property
    def tiene_organo(self) -> bool:
        return self.organo_id is not None or bool(self.organo_norm)


class ObjetivoRow(TypedDict):
    """Una fila de :func:`objetivo`."""

    id_externo: str
    titulo: str
    descripcion: str | None
    organo_contratacion: str | None
    organo_id: int | None
    cpv: str | None
    ccaa: str | None
    fecha_publicacion: str | None
    procedimiento: str | None
    #: Tiene alguna adjudicación propia, que habría que apartar del segmento.
    adjudicado: bool


def objetivo(id_externo: str) -> ObjetivoRow | None:
    """El expediente cuya competencia se estima, con lo que hace falta para segmentarlo.

    ``titulo`` y ``descripcion`` van porque el predecesor (``services/similares``)
    ordena sus candidatos por parecido del texto.
    """
    with connect_read() as c:
        filas = typed_rows(
            ObjetivoRow,
            rows_to_dicts(
                c.execute(
                    "SELECT l.id_externo, l.titulo, l.descripcion, l.organo_contratacion, "
                    "       l.organo_id, l.cpv, l.ccaa, l.fecha_publicacion, l.procedimiento, "
                    "       EXISTS (SELECT 1 FROM adjudicaciones a "
                    "               WHERE a.licitacion_id = l.id_externo) AS adjudicado "
                    "FROM licitaciones l WHERE l.id_externo = %s LIMIT 1",
                    (id_externo,),
                )
            ),
        )
    return filas[0] if filas else None


def _predicado_organo(segmento: Segmento) -> tuple[str, list[object]]:
    """Condición «es del órgano del expediente», o ``FALSE`` si no se conoce.

    Con ``organo_id`` entran también las filas del mismo órgano que el maestro
    todavía no resolvió (``organo_id`` nulo y mismo nombre plegado): el backfill
    no llega al 100 % y sin ellas la muestra del órgano encoge en silencio. Las
    dos ramas van por índice (``idx_lic_organo_id`` e ``idx_lic_organo_norm``).
    """
    plegado = organo_normalizado_sql("l")
    if segmento.organo_id is not None and segmento.organo_norm:
        return (
            f"(l.organo_id = %s OR (l.organo_id IS NULL AND {plegado} = %s))",
            [segmento.organo_id, segmento.organo_norm],
        )
    if segmento.organo_id is not None:
        return "l.organo_id = %s", [segmento.organo_id]
    if segmento.organo_norm:
        return f"{plegado} = %s", [segmento.organo_norm]
    return "FALSE", []


def _predicado_ccaa(segmento: Segmento) -> tuple[str, list[object]]:
    if segmento.ccaa:
        return "l.ccaa = %s", [segmento.ccaa]
    return "FALSE", []


def _predicado_nivel(segmento: Segmento, nivel: NivelSegmento) -> tuple[str, list[object]]:
    """La condición que estrecha el CPV-4 hasta ``nivel``."""
    if nivel == "organo_cpv4":
        return _predicado_organo(segmento)
    if nivel == "cpv4_ccaa":
        return _predicado_ccaa(segmento)
    return "TRUE", []


def _base_adjudicaciones(
    segmento: Segmento, *, excluir: str, desde_iso: str
) -> tuple[list[str], list[object]]:
    """``WHERE`` común: universo, CPV-4, ex ante, ventana y sin duplicados ``confirmed``.

    El segmento tiene que ser el que agrupa la señal de competencia del score
    (``AggregateRepository.competencia_ofertas_por_cpv4``, por
    ``substr(l.cpv, 1, 4)``); aquí va como rango, que da las mismas filas y usa
    ``idx_lic_universo_cpv`` en vez de recorrer el universo.
    """
    del_cpv, params_cpv = cpv4_rango_sql(segmento.cpv4)
    condiciones = [
        _UNIVERSO,
        del_cpv,
        "l.id_externo <> %s",
        "a.fecha_adjudicacion >= %s",
        iso_guard("a.fecha_adjudicacion"),
        exclude_duplicados_sql("a.licitacion_id"),
    ]
    return condiciones, [*params_cpv, excluir, desde_iso]


def _columnas_ofertas(prefijo: str, filtro: str) -> str:
    """Los conteos de ofertas de un nivel, sobre un CTE con una fila por expediente."""
    return ", ".join(
        [
            f"COUNT(*) FILTER (WHERE {filtro}) AS {prefijo}_adjudicados",
            f"COUNT(ofertas) FILTER (WHERE {filtro}) AS {prefijo}_expedientes",
            f"CAST(AVG(ofertas) FILTER (WHERE {filtro}) AS FLOAT) AS {prefijo}_media",
            f"COUNT(*) FILTER (WHERE {filtro} AND ofertas <= 1) AS {prefijo}_banda_1",
            f"COUNT(*) FILTER (WHERE {filtro} AND ofertas BETWEEN 2 AND 4) AS {prefijo}_banda_2_4",
            f"COUNT(*) FILTER (WHERE {filtro} AND ofertas >= 5) AS {prefijo}_banda_5",
        ]
    )


def ofertas_del_segmento(
    segmento: Segmento, *, excluir: str, desde_iso: str, solo_organo: bool = False
) -> FilaOfertas:
    """Cuántas ofertas recibieron los expedientes del CPV-4 y, dentro, los del órgano.

    Una fila con los dos niveles a la vez: el del CPV-4 y el del órgano (que es
    un subconjunto suyo), para no recorrer el segmento dos veces.

    Por expediente cuenta el **máximo** de ``n_ofertas_recibidas`` de sus
    adjudicaciones (una por lote) y la media es entre expedientes: es la
    definición de la dimensión ``competencia`` del score, con la misma ventana
    sobre ``fecha_adjudicacion`` y la misma exclusión de duplicados: el número
    del CPV tiene que poder compararse con el que explica la barra del Radar.
    ``adjudicados`` cuenta también los expedientes que no publican el dato (TED
    nunca lo publica): es el denominador de la cobertura. Los negociados sin
    publicidad no entran (:func:`con_concurrencia_sql`).

    Las bandas son las de ``services.ml.pricing_scenarios._competition_band``
    (1, 2-4, 5+): son las que acepta ``escenarios-precio?competencia_esperada``.

    ``solo_organo`` lee solo los expedientes del órgano, por su índice: es para
    quien ya tiene las columnas ``cpv4_*`` de :func:`segmentos_grandes`, que
    entonces aquí no valen.
    """
    del_organo, params_organo = _predicado_organo(segmento)
    condiciones, params_base = _base_adjudicaciones(segmento, excluir=excluir, desde_iso=desde_iso)
    condiciones.append(con_concurrencia_sql("l"))
    if solo_organo:
        condiciones.append(del_organo)
        params_base += params_organo
    # Solo se interpolan fragmentos constantes de `db.sql_fragments` y los
    # predicados de este módulo; todo valor viaja como parámetro.
    sql = (
        "WITH por_expediente AS ("
        "  SELECT a.licitacion_id, MAX(a.n_ofertas_recibidas) AS ofertas, "
        f"        bool_or({del_organo}) AS del_organo "
        "  FROM adjudicaciones a "
        "  JOIN licitaciones l ON l.id_externo = a.licitacion_id "
        f"  WHERE {' AND '.join(condiciones)} "
        "  GROUP BY a.licitacion_id"
        ") "
        f"SELECT {_columnas_ofertas('cpv4', 'TRUE')}, "
        f"       {_columnas_ofertas('organo', 'del_organo')} FROM por_expediente"
    )
    with connect_read() as c:
        filas = rows_to_dicts(c.execute(sql, [*params_organo, *params_base]))
    return filas[0] if filas else {}


class OfertasDeUna(TypedDict):
    """La estimación de un expediente, como se guarda en ``ofertas_esperadas``."""

    licitacion_id: str
    estimacion: int
    #: Lo que da :func:`ofertas_del_segmento` para él: de dónde sale la cifra.
    detalle: FilaOfertas


def ofertas_de_las_vigentes(
    *, desde_iso: str, hoy: str, publicadas_desde: str
) -> list[tuple[str, FilaOfertas]]:
    """:func:`ofertas_del_segmento` de una pasada, para lo que se puede buscar o avisar.

    Son los expedientes en plazo y los publicados desde ``publicadas_desde``, que es lo
    que cuenta la vista previa de una regla. Sin los adjudicados: no hay resultado propio
    que apartar. Tampoco salen los negociados sin publicidad, ni los de un CPV-4 que
    nadie haya ganado en la ventana.
    """
    # El órgano, con la lectura dual de `_predicado_organo`, aquí de columna a columna.
    sql = (
        "WITH vigentes AS MATERIALIZED ("
        "  SELECT l.id_externo, substr(l.cpv, 1, 4) AS cpv4, l.organo_id, "
        f"        {organo_normalizado_sql('l')} AS organo "
        "  FROM licitaciones l "
        f"  WHERE l.cpv ~ '^[0-9]{{4}}' AND {con_concurrencia_sql('l')} "
        "    AND (l.fecha_limite >= %s OR l.fecha_publicacion >= %s) "
        "    AND NOT EXISTS (SELECT 1 FROM adjudicaciones a WHERE a.licitacion_id = l.id_externo)"
        "), por_expediente AS MATERIALIZED ("
        "  SELECT substr(l.cpv, 1, 4) AS cpv4, l.organo_id, "
        f"        {organo_normalizado_sql('l')} AS organo, MAX(a.n_ofertas_recibidas) AS ofertas "
        "  FROM adjudicaciones a JOIN licitaciones l ON l.id_externo = a.licitacion_id "
        f"  WHERE {_UNIVERSO} AND l.cpv ~ '^[0-9]{{4}}' AND {con_concurrencia_sql('l')} "
        f"    AND a.fecha_adjudicacion >= %s AND {iso_guard('a.fecha_adjudicacion')} "
        f"    AND {exclude_duplicados_sql('a.licitacion_id')} "
        "  GROUP BY a.licitacion_id, 1, 2, 3"
        "), del_cpv4 AS ("
        f"  SELECT cpv4, {_columnas_ofertas('cpv4', 'TRUE')} FROM por_expediente GROUP BY cpv4"
        "), segmentos AS ("
        "  SELECT DISTINCT cpv4, organo_id, organo FROM vigentes"
        "), del_organo AS ("
        f"  SELECT s.cpv4, s.organo_id, s.organo, {_columnas_ofertas('organo', 'TRUE')} "
        "  FROM segmentos s JOIN por_expediente e ON e.cpv4 = s.cpv4 AND (e.organo_id = s.organo_id "
        "    OR ((e.organo_id IS NULL OR s.organo_id IS NULL) AND e.organo = s.organo)) "
        "  GROUP BY 1, 2, 3"
        ") "
        "SELECT v.id_externo, to_jsonb(c) - 'cpv4' || "
        "       COALESCE(to_jsonb(o) - ARRAY['cpv4', 'organo_id', 'organo'], '{}') AS detalle "
        "FROM vigentes v JOIN del_cpv4 c ON c.cpv4 = v.cpv4 "
        "LEFT JOIN del_organo o ON o.cpv4 = v.cpv4 AND o.organo_id IS NOT DISTINCT FROM v.organo_id "
        "                      AND o.organo IS NOT DISTINCT FROM v.organo"
    )
    with connect_read() as c:
        filas = c.execute(sql, [hoy, publicadas_desde, desde_iso]).fetchall()
    return [(str(id_externo), detalle) for id_externo, detalle in filas]


def guardar_ofertas_esperadas(filas: Sequence[OfertasDeUna]) -> None:
    """Deja en ``ofertas_esperadas`` justo estas estimaciones, más las de lo ya adjudicado.

    La de un expediente que se adjudicó se queda como estaba: es lo que se esperaba antes
    de saber el resultado.
    """
    with connect() as c:
        c.execute(
            "INSERT INTO ofertas_esperadas AS t (licitacion_id, estimacion, detalle) "
            "SELECT x.licitacion_id, x.estimacion, x.detalle FROM jsonb_to_recordset(%s::jsonb) "
            "  AS x(licitacion_id TEXT, estimacion INTEGER, detalle JSONB) "
            "ON CONFLICT (licitacion_id) DO UPDATE SET "
            "  estimacion = EXCLUDED.estimacion, detalle = EXCLUDED.detalle, calculado_en = now() "
            "WHERE (t.estimacion, t.detalle) IS DISTINCT FROM (EXCLUDED.estimacion, EXCLUDED.detalle)",
            [json.dumps(filas)],
        )
        c.execute(
            "DELETE FROM ofertas_esperadas o WHERE o.licitacion_id <> ALL(%s) AND NOT EXISTS ("
            "SELECT 1 FROM adjudicaciones a WHERE a.licitacion_id = o.licitacion_id)",
            [[fila["licitacion_id"] for fila in filas]],
        )


def ofertas_guardadas(id_externo: str) -> FilaOfertas | None:
    """El ``detalle`` de ``ofertas_esperadas`` de un expediente, o ``None`` si no lo hay."""
    with connect_read() as c:
        fila = c.execute(
            "SELECT detalle FROM ofertas_esperadas WHERE licitacion_id = %s", (id_externo,)
        ).fetchone()
    return None if fila is None else dict(fila[0])


def expedientes_por_nivel(
    segmento: Segmento, *, excluir: str, desde_iso: str, solo_organo: bool = False
) -> dict[NivelSegmento, int]:
    """Expedientes adjudicados en cada nivel, para elegir sobre cuál se rankea.

    Una sola pasada por el CPV-4 con un ``FILTER`` por nivel: los tres niveles
    están anidados, así que el ancho contiene a los estrechos. ``solo_organo``,
    como en :func:`ofertas_del_segmento`: solo vale entonces ``organo_cpv4``.
    """
    del_organo, params_organo = _predicado_organo(segmento)
    de_la_ccaa, params_ccaa = _predicado_ccaa(segmento)
    condiciones, params_base = _base_adjudicaciones(segmento, excluir=excluir, desde_iso=desde_iso)
    if solo_organo:
        condiciones.append(del_organo)
        params_base += params_organo
    # Fragmentos constantes y predicados de este módulo; valores como parámetros.
    sql = (
        "SELECT "
        f"  COUNT(DISTINCT a.licitacion_id) FILTER (WHERE {del_organo}) AS organo_cpv4, "
        f"  COUNT(DISTINCT a.licitacion_id) FILTER (WHERE {de_la_ccaa}) AS cpv4_ccaa, "
        "  COUNT(DISTINCT a.licitacion_id) AS cpv4 "
        "FROM adjudicaciones a "
        "JOIN licitaciones l ON l.id_externo = a.licitacion_id "
        f"WHERE {' AND '.join(condiciones)}"
    )
    with connect_read() as c:
        filas = rows_to_dicts(c.execute(sql, [*params_organo, *params_ccaa, *params_base]))
    fila = filas[0] if filas else {}
    return {
        "organo_cpv4": int(fila.get("organo_cpv4") or 0),
        "cpv4_ccaa": int(fila.get("cpv4_ccaa") or 0),
        "cpv4": int(fila.get("cpv4") or 0),
    }


class TotalSegmento(TypedDict):
    """El denominador de las cuotas de un segmento y cómo se puja en él."""

    expedientes: int
    importe_total: float
    baja_mediana_pct: float | None
    bajas_n: int
    baja_oferta_minima_mediana_pct: float | None
    ofertas_minimas_n: int


class PartePropia(TypedDict):
    """Lo que la propia organización ganó en un segmento."""

    propia_expedientes: int
    propia_importe: float


class TotalConPropia(TotalSegmento, PartePropia):
    """El denominador con la parte de quien pregunta."""


class RivalSegmento(TypedDict):
    """Una empresa que gana en el segmento."""

    clave: str
    empresa_id: int | None
    nifs: list[str]
    nombre: str | None
    expedientes: int
    importe: float
    baja_mediana_pct: float | None
    bajas_n: int
    ultima_adjudicacion: str | None


class DatosSegmento(TypedDict):
    total: TotalSegmento
    rivales: list[RivalSegmento]


class DatosRivales(TypedDict):
    """Lo que devuelve :func:`rivales_del_segmento`."""

    total: TotalConPropia
    rivales: list[RivalSegmento]


_BAJA_MINIMA = f"(({BASE_COMPARABLE_SQL}) - a.oferta_minima) / ({BASE_COMPARABLE_SQL}) * 100"
_OFERTA_MINIMA_VALIDA = (
    f"({BASE_COMPARABLE_SQL}) > 0 AND a.oferta_minima > 0 "
    f"AND a.oferta_minima <= ({BASE_COMPARABLE_SQL}) * {TOLERANCIA_SOBRECOSTE} "
    # La oferta más baja por una parte tampoco se mide contra el total.
    f"AND {PUJA_CON_PRESUPUESTO_SQL} AND {NO_ES_PARCIAL_SQL}"
)

# Las piezas del ranking de rivales, compartidas entre el de un segmento
# (`rivales_del_segmento`) y el de todos los grandes a la vez
# (`segmentos_grandes`): las cifras tienen que ser las mismas.
_COLUMNAS_FILA = (
    f"{empresa_key_sql('a')} AS clave, a.empresa_id, a.nif, a.nombre, "
    "NULLIF(btrim(e.nombre_canonico), '') AS nombre_canonico, "
    "a.licitacion_id, a.importe_adjudicado, a.fecha_adjudicacion, "
    f"CASE WHEN {VALID_PAIR_LOTE} AND {SIN_IVA_CONOCIDO_SQL} THEN {BAJA_PCT_SQL} END AS baja_pct, "
    f"CASE WHEN {_OFERTA_MINIMA_VALIDA} AND {SIN_IVA_CONOCIDO_SQL} THEN {_BAJA_MINIMA} END "
    "AS baja_minima_pct"
)
_TABLAS_FILA = (
    "adjudicaciones a "
    "JOIN licitaciones l ON l.id_externo = a.licitacion_id "
    "LEFT JOIN lotes lo ON lo.id = a.lote_id "
    "LEFT JOIN empresas e ON e.empresa_id = a.empresa_id"
)
_MEDIDAS_TOTAL = (
    "COUNT(DISTINCT licitacion_id) AS total_expedientes, "
    "COALESCE(SUM(importe_adjudicado), 0) AS importe_total, "
    "percentile_cont(0.5) WITHIN GROUP (ORDER BY baja_pct) AS total_baja_mediana_pct, "
    "COUNT(baja_pct) AS total_bajas_n, "
    "percentile_cont(0.5) WITHIN GROUP (ORDER BY baja_minima_pct) "
    "AS baja_oferta_minima_mediana_pct, "
    "COUNT(baja_minima_pct) AS ofertas_minimas_n"
)
_MEDIDAS_RIVAL = (
    "clave, MIN(empresa_id) AS empresa_id, "
    "array_agg(DISTINCT nif) FILTER (WHERE nif IS NOT NULL) AS nifs, "
    "COALESCE(MAX(nombre_canonico), "
    "         (array_agg(nombre ORDER BY fecha_adjudicacion DESC NULLS LAST, nombre))[1]) "
    "AS nombre, "
    "COUNT(DISTINCT licitacion_id) AS expedientes, "
    "COALESCE(SUM(importe_adjudicado), 0) AS importe, "
    "percentile_cont(0.5) WITHIN GROUP (ORDER BY baja_pct) AS baja_mediana_pct, "
    "COUNT(baja_pct) AS bajas_n, "
    "MAX(fecha_adjudicacion) AS ultima_adjudicacion"
)
_ORDEN_RIVALES = "importe DESC, expedientes DESC, clave"
_COLUMNAS_RIVAL = (
    "r.clave, r.empresa_id, r.nifs, r.nombre, r.expedientes, r.importe, "
    "r.baja_mediana_pct, r.bajas_n, r.ultima_adjudicacion"
)


def _total_de_fila(fila: dict[str, Any]) -> TotalSegmento:
    return TotalSegmento(
        expedientes=int(fila["total_expedientes"] or 0),
        importe_total=float(fila["importe_total"] or 0.0),
        baja_mediana_pct=fila["total_baja_mediana_pct"],
        bajas_n=int(fila["total_bajas_n"] or 0),
        baja_oferta_minima_mediana_pct=fila["baja_oferta_minima_mediana_pct"],
        ofertas_minimas_n=int(fila["ofertas_minimas_n"] or 0),
    )


def _rival_de_fila(fila: dict[str, Any]) -> RivalSegmento:
    return RivalSegmento(
        clave=str(fila["clave"]),
        empresa_id=fila["empresa_id"],
        nifs=list(fila["nifs"] or []),
        nombre=fila["nombre"],
        expedientes=int(fila["expedientes"] or 0),
        importe=float(fila["importe"] or 0.0),
        baja_mediana_pct=fila["baja_mediana_pct"],
        bajas_n=int(fila["bajas_n"] or 0),
        ultima_adjudicacion=fila["ultima_adjudicacion"],
    )


def rivales_del_segmento(
    segmento: Segmento,
    nivel: NivelSegmento,
    *,
    excluir: str,
    desde_iso: str,
    limite: int,
    propias_empresa_ids: Sequence[int] = (),
    propios_nifs: Sequence[str] = (),
) -> DatosRivales:
    """Quién gana en el segmento, con su cuota, y cómo se puja en él.

    Devuelve ``{"total": {...}, "rivales": [...]}``:

    - ``total``: expedientes e importe adjudicado del nivel —el denominador de
      las cuotas—, la baja mediana del ganador, la mediana de la baja de la
      oferta más baja (``oferta_minima``) y la parte de la propia organización.
    - ``rivales``: hasta ``limite`` empresas por importe adjudicado, cada una
      con sus expedientes, su baja mediana, su última adjudicación y los NIF con
      los que se presentó (para reconocer a la propia organización; no salen de
      ``services/``).

    La identidad de empresa es :func:`empresa_key_sql`, la misma del HHI y de
    «Contra mí»: dos definiciones de «quién es este competidor» darían dos
    respuestas a la misma pregunta. La parte propia se calcula aquí, sobre el
    nivel entero, y no con los rivales devueltos: la organización puede no
    estar entre los ``limite`` primeros y su cuota seguiría existiendo.

    Las bajas usan la fórmula por fila de :data:`BAJA_PCT_SQL` (presupuesto del
    lote cuando lo hay) y dejan fuera los presupuestos que se sabe que llevan
    IVA (:data:`SIN_IVA_CONOCIDO_SQL`): la base resultante es ``mixta``, como en
    ``/competitive/bajas``.
    """
    estrecha, params_nivel = _predicado_nivel(segmento, nivel)
    condiciones, params_base = _base_adjudicaciones(segmento, excluir=excluir, desde_iso=desde_iso)
    condiciones.append(estrecha)
    propia = f"(a.empresa_id = ANY(%s) OR {_NIF_NORMALIZADO} = ANY(%s))"
    # Solo fragmentos constantes de `db.sql_fragments` y predicados de este
    # módulo; todo valor viaja como parámetro.
    sql = (
        "WITH filas AS ("
        f"  SELECT {_COLUMNAS_FILA}, {propia} AS es_propia "
        f"  FROM {_TABLAS_FILA} WHERE {' AND '.join(condiciones)}"
        "), total AS ("
        f"  SELECT {_MEDIDAS_TOTAL}, "
        "         COUNT(DISTINCT licitacion_id) FILTER (WHERE es_propia) AS propia_expedientes, "
        "         COALESCE(SUM(importe_adjudicado) FILTER (WHERE es_propia), 0) "
        "           AS propia_importe "
        "  FROM filas"
        "), rivales AS ("
        f"  SELECT {_MEDIDAS_RIVAL} FROM filas WHERE clave IS NOT NULL "
        f"  GROUP BY clave ORDER BY {_ORDEN_RIVALES} LIMIT %s"
        ") "
        # LEFT JOIN desde `total`: sin rivales la consulta sigue devolviendo la
        # fila del denominador, que dice «0 expedientes» en vez de nada.
        f"SELECT t.*, {_COLUMNAS_RIVAL} FROM total t LEFT JOIN rivales r ON TRUE "
        "ORDER BY r.importe DESC NULLS LAST, r.expedientes DESC NULLS LAST, r.clave"
    )
    # El orden importa: el SELECT de `filas` lleva los dos `ANY(%s)` de la
    # propia organización **antes** que su WHERE, y el LIMIT va al final.
    params = [
        list(propias_empresa_ids),
        list(propios_nifs),
        *params_base,
        *params_nivel,
        max(1, int(limite)),
    ]
    with connect_read() as c:
        filas = rows_to_dicts(c.execute(sql, params))
    return DatosRivales(
        total={**_total_de_fila(filas[0]), **_propia_de_fila(filas[0])},
        rivales=[_rival_de_fila(fila) for fila in filas if fila["clave"] is not None],
    )


def _propia_de_fila(fila: dict[str, Any]) -> PartePropia:
    return PartePropia(
        propia_expedientes=int(fila["propia_expedientes"] or 0),
        propia_importe=float(fila["propia_importe"] or 0.0),
    )


def propia_del_segmento(
    segmento: Segmento,
    nivel: NivelSegmento,
    *,
    excluir: str,
    desde_iso: str,
    empresa_ids: Sequence[int],
    nifs: Sequence[str],
) -> PartePropia:
    """La parte propia de :func:`rivales_del_segmento`, sin recorrer el segmento.

    ``nifs`` son los **literales** de la columna y no los normalizados: así se
    buscan por ``idx_adj_nif``. Los que en el segmento van sin normalizar salen
    de ``nif_variantes`` en :func:`segmentos_grandes`.
    """
    estrecha, params_nivel = _predicado_nivel(segmento, nivel)
    condiciones, params = _base_adjudicaciones(segmento, excluir=excluir, desde_iso=desde_iso)
    condiciones += [
        estrecha,
        "(a.empresa_id = ANY(%s) OR a.nif = ANY(%s))",
    ]
    # Fragmentos constantes y predicados de este módulo; valores como parámetros.
    sql = (
        "SELECT COUNT(DISTINCT a.licitacion_id) AS propia_expedientes, "
        "       COALESCE(SUM(a.importe_adjudicado), 0) AS propia_importe "
        "FROM adjudicaciones a JOIN licitaciones l ON l.id_externo = a.licitacion_id "
        f"WHERE {' AND '.join(condiciones)}"
    )
    with connect_read() as c:
        filas = rows_to_dicts(
            c.execute(sql, [*params, *params_nivel, list(empresa_ids), list(nifs)])
        )
    return _propia_de_fila(filas[0])


class SegmentoGrande(TypedDict):
    """Lo de un CPV-4 que no depende del expediente ni de quién pregunta."""

    #: Las columnas ``cpv4_*`` de :func:`ofertas_del_segmento`.
    ofertas: dict[str, float | None]
    #: El CPV-4 entero.
    cpv4: DatosSegmento
    #: El CPV-4 dentro de cada comunidad autónoma.
    por_ccaa: dict[str, DatosSegmento]
    #: NIF que aparecen con espacios, guiones, puntos o minúsculas.
    nif_variantes: list[str]


def segmentos_grandes(
    *, desde_ofertas: str, desde_rivales: str, limite: int, min_adjudicaciones: int
) -> dict[str, SegmentoGrande]:
    """:class:`SegmentoGrande` de cada CPV-4 con ``min_adjudicaciones`` o más.

    Son las mismas piezas que :func:`ofertas_del_segmento`,
    :func:`expedientes_por_nivel` y :func:`rivales_del_segmento` calculan para
    uno, hechas de una pasada para todos: las llama el precálculo de cada
    ingesta. Los segmentos pequeños se quedan fuera porque en vivo ya son
    rápidos. Aquí no hay expediente que excluir: quien use el resultado para uno
    ya adjudicado contaría su propio desenlace.
    """
    cpv4 = "substr(l.cpv, 1, 4)"
    base = " AND ".join(
        [
            _UNIVERSO,
            "l.cpv ~ '^[0-9]{4}'",
            "a.fecha_adjudicacion >= %s",
            iso_guard("a.fecha_adjudicacion"),
            exclude_duplicados_sql("a.licitacion_id"),
        ]
    )
    # Solo fragmentos constantes; todo valor viaja como parámetro.
    rivales_sql = (
        "WITH filas AS MATERIALIZED ("
        f"  SELECT {cpv4} AS cpv4, l.ccaa, {_COLUMNAS_FILA} "
        f"  FROM {_TABLAS_FILA} WHERE {base}"
        "), grandes AS ("
        "  SELECT cpv4 FROM filas GROUP BY cpv4 HAVING COUNT(*) >= %s"
        "), filas_grandes AS ("
        "  SELECT f.* FROM filas f JOIN grandes USING (cpv4)"
        "), total AS ("
        f"  SELECT cpv4, ccaa, GROUPING(ccaa) = 0 AS por_ccaa, {_MEDIDAS_TOTAL} "
        "  FROM filas_grandes GROUP BY GROUPING SETS ((cpv4), (cpv4, ccaa))"
        "), por_clave AS ("
        f"  SELECT cpv4, ccaa, GROUPING(ccaa) = 0 AS por_ccaa, {_MEDIDAS_RIVAL} "
        "  FROM filas_grandes WHERE clave IS NOT NULL "
        "  GROUP BY GROUPING SETS ((cpv4, clave), (cpv4, ccaa, clave))"
        "), rivales AS ("
        "  SELECT *, row_number() OVER ("
        f"    PARTITION BY cpv4, por_ccaa, ccaa ORDER BY {_ORDEN_RIVALES}) AS puesto "
        "  FROM por_clave"
        ") "
        f"SELECT t.*, {_COLUMNAS_RIVAL} FROM total t "
        "LEFT JOIN rivales r ON r.cpv4 = t.cpv4 AND r.por_ccaa = t.por_ccaa "
        "                   AND r.ccaa IS NOT DISTINCT FROM t.ccaa AND r.puesto <= %s "
        "WHERE NOT t.por_ccaa OR t.ccaa IS NOT NULL "
        "ORDER BY t.cpv4, t.por_ccaa, t.ccaa, r.puesto"
    )
    ofertas_sql = (
        "WITH por_expediente AS ("
        f"  SELECT {cpv4} AS cpv4, a.licitacion_id, MAX(a.n_ofertas_recibidas) AS ofertas "
        "  FROM adjudicaciones a JOIN licitaciones l ON l.id_externo = a.licitacion_id "
        f"  WHERE {base} AND {con_concurrencia_sql('l')} GROUP BY 1, 2"
        ") "
        f"SELECT cpv4, {_columnas_ofertas('cpv4', 'TRUE')} FROM por_expediente "
        "WHERE cpv4 = ANY(%s) GROUP BY cpv4"
    )
    variantes_sql = (
        f"SELECT {cpv4} AS cpv4, array_agg(DISTINCT a.nif) AS nifs "
        "FROM adjudicaciones a JOIN licitaciones l ON l.id_externo = a.licitacion_id "
        f"WHERE {base} AND a.nif <> {_NIF_NORMALIZADO} AND {cpv4} = ANY(%s) GROUP BY 1"
    )
    segmentos: dict[str, SegmentoGrande] = {}
    with connect_read() as c:
        for fila in rows_to_dicts(
            c.execute(rivales_sql, [desde_rivales, min_adjudicaciones, max(1, int(limite))])
        ):
            # El CPV-4 entero va primero: `por_ccaa` ordena FALSE antes que TRUE.
            segmento = segmentos.get(fila["cpv4"])
            if segmento is None:
                datos = DatosSegmento(total=_total_de_fila(fila), rivales=[])
                segmento = SegmentoGrande(ofertas={}, cpv4=datos, por_ccaa={}, nif_variantes=[])
                segmentos[fila["cpv4"]] = segmento
            elif fila["por_ccaa"]:
                datos = segmento["por_ccaa"].setdefault(
                    fila["ccaa"], DatosSegmento(total=_total_de_fila(fila), rivales=[])
                )
            else:
                datos = segmento["cpv4"]
            if fila["clave"] is not None:
                datos["rivales"].append(_rival_de_fila(fila))
        cpvs = list(segmentos)
        for fila in rows_to_dicts(c.execute(ofertas_sql, [desde_ofertas, cpvs])):
            segmentos[fila.pop("cpv4")]["ofertas"] = fila
        for fila in rows_to_dicts(c.execute(variantes_sql, [desde_rivales, cpvs])):
            segmentos[fila["cpv4"]]["nif_variantes"] = fila["nifs"]
    return segmentos


class FilaResumenPropio(TypedDict):
    """Lo ganado en un ámbito (``organo`` o ``cpv4``)."""

    ambito: str
    expedientes: int
    importe: float
    baja_mediana_pct: float | None
    bajas_n: int


class FilaAdjudicacionPropia(TypedDict):
    """Una adjudicación propia del órgano o del CPV-4."""

    licitacion_id: str
    titulo: str | None
    organo_contratacion: str | None
    fecha_adjudicacion: str | None
    importe_adjudicado: float | None
    baja_pct: float | None
    mismo_organo: bool
    mismo_cpv4: bool


class FilaOportunidadPorEstado(TypedDict):
    status: str
    n: int


class HistorialPropioFilas(TypedDict):
    resumen: list[FilaResumenPropio]
    recientes: list[FilaAdjudicacionPropia]
    oportunidades: list[FilaOportunidadPorEstado]


def historial_propio(
    segmento: Segmento,
    *,
    organization_id: int,
    empresa_ids: Sequence[int],
    nifs: Sequence[str],
    excluir: str,
    limite: int = 8,
) -> HistorialPropioFilas:
    """Lo que la propia organización ha ganado con este órgano o en este CPV-4.

    Devuelve ``resumen`` (expedientes, importe y baja mediana por ámbito:
    ``organo`` y ``cpv4``), ``recientes`` (las últimas ``limite`` adjudicaciones
    propias de cualquiera de los dos, con a cuál pertenecen) y ``oportunidades``
    (las de la organización con el mismo órgano, por estado). Se reconoce a la
    organización como en :func:`rivales_del_segmento`: por ``empresa_id`` o por
    NIF normalizado. Sin universo analítico ni ventana: es el historial
    completo de la organización, no una muestra de mercado.
    """
    organo, params_organo = _predicado_organo(segmento)
    cpv = "substr(l.cpv, 1, 4) = %s" if segmento.cpv4 else "FALSE"
    params_cpv: list[str] = [segmento.cpv4] if segmento.cpv4 else []
    propia = f"(a.empresa_id = ANY(%s) OR {_NIF_NORMALIZADO} = ANY(%s))"
    filas = (
        "SELECT a.licitacion_id, l.titulo, l.organo_contratacion, a.fecha_adjudicacion, "
        "       a.importe_adjudicado, "
        f"      CASE WHEN {VALID_PAIR_LOTE} AND {SIN_IVA_CONOCIDO_SQL} "
        f"           THEN {BAJA_PCT_SQL} END AS baja_pct, "
        f"      {organo} AS mismo_organo, {cpv} AS mismo_cpv4 "
        "FROM adjudicaciones a "
        "JOIN licitaciones l ON l.id_externo = a.licitacion_id "
        "LEFT JOIN lotes lo ON lo.id = a.lote_id "
        f"WHERE {propia} AND a.licitacion_id <> %s "
        f"  AND {exclude_duplicados_sql('a.licitacion_id')} AND ({organo} OR {cpv})"
    )
    params_filas: list[object] = [
        *params_organo,
        *params_cpv,
        list(empresa_ids),
        list(nifs),
        excluir,
        *params_organo,
        *params_cpv,
    ]
    # Fragmentos constantes de `db.sql_fragments` y predicados de este módulo;
    # todo valor viaja como parámetro.
    resumen_sql = (
        f"WITH f AS ({filas}) "
        "SELECT ambito, COUNT(DISTINCT licitacion_id) AS expedientes, "
        "       COALESCE(SUM(importe_adjudicado), 0) AS importe, "
        "       percentile_cont(0.5) WITHIN GROUP (ORDER BY baja_pct) AS baja_mediana_pct, "
        "       COUNT(baja_pct) AS bajas_n "
        "FROM (SELECT 'organo' AS ambito, * FROM f WHERE mismo_organo "
        "      UNION ALL SELECT 'cpv4', * FROM f WHERE mismo_cpv4) x "
        "GROUP BY ambito"
    )
    recientes_sql = (
        f"WITH f AS ({filas}) SELECT * FROM f "
        "ORDER BY f.fecha_adjudicacion DESC NULLS LAST, f.licitacion_id LIMIT %s"
    )
    oportunidades_sql = (
        "SELECT p.status, COUNT(*) AS n FROM pursuits p "
        "JOIN licitaciones l ON l.id_externo = p.licitacion_id "
        f"WHERE p.organization_id = %s AND p.licitacion_id <> %s AND {organo} "
        "GROUP BY p.status"
    )
    with connect_read() as c:
        resumen = rows_to_dicts(c.execute(resumen_sql, params_filas))
        recientes = rows_to_dicts(c.execute(recientes_sql, [*params_filas, limite]))
        oportunidades = (
            rows_to_dicts(c.execute(oportunidades_sql, [organization_id, excluir, *params_organo]))
            if segmento.tiene_organo
            else []
        )
    return HistorialPropioFilas(
        resumen=cast(list[FilaResumenPropio], resumen),
        recientes=cast(list[FilaAdjudicacionPropia], recientes),
        oportunidades=cast(list[FilaOportunidadPorEstado], oportunidades),
    )


class FilaAdjudicacionPropiaReferencia(TypedDict):
    licitacion_id: str
    organo: str
    fecha_adjudicacion: str
    importe_adjudicado: float | None
    tecnologia: str | None
    #: Del conjunto entero, no de la página: van repetidos en cada fila.
    total_expedientes: int
    total_importe: float | None


def adjudicaciones_propias_desde(
    *,
    empresa_ids: Sequence[int],
    nifs: Sequence[str],
    desde: str,
    hasta: str | None = None,
    limite: int = 20,
) -> list[FilaAdjudicacionPropiaReferencia]:
    """Los expedientes que la organización ganó desde ``desde`` (ISO), uno por fila.

    ``hasta`` (ISO, excluido) acota por arriba: el historial de un año natural.

    Es la materia prima de las referencias de solvencia técnica: cada fila
    suma lo adjudicado a la organización en sus lotes del expediente (una
    UTE o dos NIF de la misma organización repiten la fila por lote, así que
    se toma el máximo por lote antes de sumar). Se reconoce a la organización
    como en :func:`historial_propio`; el órgano sale del maestro cuando está
    resuelto. Ordenadas por importe: las de más peso acreditan más.
    """
    if not empresa_ids and not nifs:
        return []
    sql = (
        "WITH por_lote AS ("
        "  SELECT a.licitacion_id, a.lote_id, MAX(a.importe_adjudicado) AS importe, "
        "         MIN(a.fecha_adjudicacion) AS fecha "
        "  FROM adjudicaciones a "
        f"  WHERE (a.empresa_id = ANY(%s) OR {_NIF_NORMALIZADO} = ANY(%s)) "
        f"    AND a.fecha_adjudicacion >= %s AND {iso_guard('a.fecha_adjudicacion')} "
        + ("    AND a.fecha_adjudicacion < %s " if hasta else "")
        + f"    AND {exclude_duplicados_sql('a.licitacion_id')} "
        "  GROUP BY a.licitacion_id, a.lote_id"
        ") "
        "SELECT p.licitacion_id, "
        "       COALESCE(o.nombre_canonico, l.organo_contratacion) AS organo, "
        "       MIN(p.fecha) AS fecha_adjudicacion, SUM(p.importe) AS importe_adjudicado, "
        "       NULLIF(split_part(replace(COALESCE(l.tecnologia, ''), ' ', ''), ',', 1), '') AS tecnologia, "
        "       COUNT(*) OVER () AS total_expedientes, "
        "       SUM(SUM(p.importe)) OVER () AS total_importe "
        "FROM por_lote p "
        "JOIN licitaciones l ON l.id_externo = p.licitacion_id "
        "LEFT JOIN organos o ON o.organo_id = l.organo_id "
        "WHERE COALESCE(o.nombre_canonico, l.organo_contratacion) IS NOT NULL "
        "GROUP BY p.licitacion_id, o.nombre_canonico, l.organo_contratacion, l.tecnologia "
        "ORDER BY importe_adjudicado DESC NULLS LAST, p.licitacion_id "
        "LIMIT %s"
    )
    fechas = [desde, hasta] if hasta else [desde]
    with connect_read() as c:
        filas = rows_to_dicts(c.execute(sql, [list(empresa_ids), list(nifs), *fechas, limite]))
    return cast(list[FilaAdjudicacionPropiaReferencia], filas)
